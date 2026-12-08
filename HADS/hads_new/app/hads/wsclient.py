"""Minimalni WebSocket klient (stdlib, jen ws://) pro Core; pouze cteci prikazy."""
import base64, hashlib, json, os, socket, struct, urllib.parse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WSError(Exception):
    pass


class WS:
    def __init__(self, url, timeout=10, max_payload=8_000_000):
        u = urllib.parse.urlparse(url)
        if u.scheme != "ws":
            raise WSError("podporováno je jen ws://")
        self.max = max_payload
        host, port = u.hostname, u.port or 80
        from .suptransport import open_ws_socket
        self.sock = open_ws_socket(host, port, timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {u.path or '/'} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk or len(buf) > 16384:
                raise WSError("neplatný handshake")
            buf += chunk
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise WSError(f"handshake odmítnut: {lines[0][:60]}")
        hdr = {k.strip().lower(): v.strip() for k, v in (l.split(":", 1) for l in lines[1:] if ":" in l)}
        want = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if hdr.get("sec-websocket-accept") != want:
            raise WSError("neplatný Sec-WebSocket-Accept")

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise WSError("spojení uzavřeno")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, opcode, payload):
        n = len(payload)
        head = bytes([0x80 | opcode])
        head += (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                 if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def send_json(self, obj):
        self._send(1, json.dumps(obj).encode())

    def recv_json(self):
        data = b""
        while True:
            b0, b1 = self._read(2)
            fin, op, ln = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read(8))[0]
            if ln > self.max:
                raise WSError("odpověď je příliš velká")
            mask = self._read(4) if b1 & 0x80 else None
            payload = self._read(ln)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 8:
                raise WSError("server ukončil spojení")
            if op == 9:
                self._send(10, payload)
                continue
            if op == 10:
                continue
            data += payload
            if len(data) > self.max:
                raise WSError("odpověď je příliš velká")
            if fin:
                return json.loads(data.decode("utf-8"))

    def close(self):
        try:
            self._send(8, b"")
        except OSError:
            pass
        self.sock.close()


class HAWS:
    READ_ONLY = {"config/entity_registry/list", "config/device_registry/list", "repairs/list_issues",
                 "system_log/list", "zha/devices", "get_config", "config_entries/get", "config/area_registry/list",
                 "config_entries/flow/progress", "trace/list", "trace/get", "recorder/validate_statistics", "recorder/get_statistics_metadata", "system_health/info", "config/floor_registry/list", "config/label_registry/list", "config/entity_registry/get_entries", "search/related", "dratek_eink/queue/list", "dratek_eink/gateways/list", "dratek_eink/automations/list"}
    # zapisove prikazy smi volat jen writer.py (po schvaleni opravy)
    WRITE = {"config/entity_registry/remove", "config/entity_registry/update", "zha/devices/reconfigure",
             "repairs/ignore_issue", "recorder/clear_statistics", "config/device_registry/update",
             "config_entries/disable", "config_entries/ignore_flow", "recorder/update_statistics_metadata",
             "recorder/change_statistics_unit"}

    def __init__(self, url, token, timeout=10):
        self.ws = WS(url, timeout)
        self.n = 0
        try:
            if self.ws.recv_json().get("type") != "auth_required":
                raise WSError("neočekávaný úvod spojení")
            self.ws.send_json({"type": "auth", "access_token": token})
            if self.ws.recv_json().get("type") != "auth_ok":
                raise WSError("ověření odmítnuto")
        except Exception:
            self.ws.close()
            raise

    def call(self, cmd, payload=None):
        if cmd not in self.READ_ONLY:
            raise WSError("příkaz není na seznamu čtecích")
        return self._req(cmd, payload)

    def call_write(self, cmd, payload):
        if cmd not in self.WRITE:
            raise WSError("zápisový příkaz není povolený")
        return self._req(cmd, payload)

    def _req(self, cmd, payload=None):
        self.n += 1
        msg = {"id": self.n, "type": cmd}
        msg.update(payload or {})
        self.ws.send_json(msg)
        while True:
            msg = self.ws.recv_json()
            if msg.get("id") == self.n and msg.get("type") == "result":
                if msg.get("success"):
                    return msg.get("result")
                raise WSError(f"příkaz odmítnut: {(msg.get('error') or {}).get('code')}")

    def close(self):
        self.ws.close()
