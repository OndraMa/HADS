"""F1 testy: falesny Supervisor, falesny WebSocket Core a falesny MCP na localhostu (NE skutecny HAOS)."""
import base64, hashlib, http.client, json, os, socket, struct, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
TOKEN = "SECRET-TOKEN-123"
R = {}
MCP_TOOLS = [
    {"name": "get_overview", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {}}},
    {"name": "call_service", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object"}},
    {"name": "delete_thing", "inputSchema": {"type": "object"}},
]
MCP_CALLS = []
WS_LOG = []


def ok(d):
    return 200, {"result": "ok", "data": d}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _out(self, code, body, ctype="application/json"):
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_GET(self):
        r = R.get(self.path)
        if r is None: return self._out(404, "x")
        self._out(r[0], r[1])

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); msg = json.loads(self.rfile.read(n))
        m, i = msg.get("method"), msg.get("id")
        if i is None: self.send_response(202); self.send_header("Content-Length", "0"); self.end_headers(); return
        if m == "initialize":
            res = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "fake-mcp", "version": "1"}}
        elif m == "tools/list":
            res = {"tools": MCP_TOOLS}
        elif m == "tools/call":
            MCP_CALLS.append(msg["params"]["name"])
            res = {"content": [{"type": "text", "text": "ahoj svete"}]}
        else:
            return self._out(200, {"jsonrpc": "2.0", "id": i, "error": {"message": "neznamo"}})
        body = "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": i, "result": res}) + "\n\n"
        self._out(200, body, "text/event-stream")


def ws_server(port_holder, results):
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5); port_holder.append(srv.getsockname()[1])

    def send(c, obj):
        p = json.dumps(obj).encode(); h = bytes([0x81])
        h += bytes([len(p)]) if len(p) < 126 else bytes([126]) + struct.pack(">H", len(p)) if len(p) < 65536 else bytes([127]) + struct.pack(">Q", len(p))
        c.sendall(h + p)

    def recv(c):
        b0, b1 = c.recv(2); ln = b1 & 0x7F
        if ln == 126: ln = struct.unpack(">H", c.recv(2))[0]
        mask = c.recv(4); d = b""
        while len(d) < ln: d += c.recv(ln - len(d))
        return json.loads(bytes(x ^ mask[i % 4] for i, x in enumerate(d)))

    def handle(c):
        try:
            buf = b""
            while b"\r\n\r\n" not in buf: buf += c.recv(4096)
            key = [l.split(": ")[1] for l in buf.decode().split("\r\n") if l.lower().startswith("sec-websocket-key")][0]
            acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode())
            send(c, {"type": "auth_required"}); a = recv(c)
            if a.get("access_token") != TOKEN: send(c, {"type": "auth_invalid"}); return
            send(c, {"type": "auth_ok"})
            while True:
                m = recv(c)
                WS_LOG.append(m)
                if m["type"] in results: send(c, {"id": m["id"], "type": "result", "success": True, "result": results[m["type"]]})
                else: send(c, {"id": m["id"], "type": "result", "success": False, "error": {"code": "unknown"}})
        except Exception: pass
        finally: c.close()

    def loop():
        while True:
            try: c, _ = srv.accept()
            except OSError: return
            threading.Thread(target=handle, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv


class F1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.fake.server_address[1]}"
        cls.wsres = {
            "config/entity_registry/list": [{"platform": "zha", "disabled_by": None}, {"platform": "hue", "disabled_by": "user"}],
            "config/device_registry/list": [{}, {}, {}],
            "repairs/list_issues": {"issues": [{"domain": "zha", "issue_id": "x", "severity": "error", "translation_key": "k", "is_fixable": False, "ignored": False}]},
            "system_log/list": [{"level": "ERROR", "name": "homeassistant.components.foo", "count": 5, "timestamp": 1, "message": ["boom password=abc123 token"]}],
            "zha/devices": [{"name": "Tlacitko", "available": False}, {"name": "Svetlo", "available": True}],
        }
        cls.wsport = []
        cls.wssrv = ws_server(cls.wsport, cls.wsres)
        os.environ.update(HADS_SUPERVISOR_URL=cls.url, SUPERVISOR_TOKEN=TOKEN, HADS_TIMEOUT="2",
                          HADS_WS_URL=f"ws://127.0.0.1:{cls.wsport[0]}/core/websocket",
                          HADS_DATA=tempfile.mkdtemp(), HADS_OPTIONS=os.path.join(tempfile.mkdtemp(), "o.json"))

    def setUp(self):
        R.clear(); MCP_CALLS.clear()
        logtxt = "2026-11-24 10:00:01 ERROR (MainThread) [x] fail 1\n2026-11-24 10:00:02 ERROR (MainThread) [x] fail 2\n2026-11-24 10:00:03 ERROR (MainThread) [x] fail 3\nWARNING ok\n"
        states = [{"entity_id": "sensor.a", "state": "1"}, {"entity_id": "light.b", "state": "unavailable", "last_changed": "t"},
                  {"entity_id": "sensor.watchman_missing_entities", "state": "2", "attributes": {"missing_entities": ["sensor.x", "sensor.y"]}}]
        R.update({
            "/info": ok({"supervisor": "s", "homeassistant": "h", "hassos": "o", "arch": "aarch64"}),
            "/supervisor/info": ok({"version": "1", "healthy": True, "supported": True}),
            "/core/info": ok({"version": "1", "version_latest": "1"}),
            "/host/info": ok({"operating_system": "HAOS", "kernel": "6"}), "/os/info": ok({"version": "1", "board": "rpi4"}),
            "/resolution/info": ok({"unhealthy": [], "unsupported": [], "issues": []}),
            "/addons": ok({"addons": [{"slug": "core_a", "name": "Aplikace A", "state": "started", "version": "1"},
                                      {"slug": "b_mcp", "name": "HA MCP", "state": "started", "version": "2"},
                                      {"slug": "c_stop", "name": "Stopnuta", "state": "stopped", "version": "3"}]}),
            "/addons/core_a/info": ok({"state": "started", "version": "1", "boot": "auto", "hostname": "core-a", "network": {"8099/tcp": 8099}}),
            "/addons/b_mcp/info": ok({"state": "started", "version": "2", "boot": "auto", "hostname": "b-mcp", "network": {}}),
            "/addons/c_stop/info": ok({"state": "stopped", "version": "3", "boot": "auto", "hostname": "c-stop", "network": {}}),
            "/addons/core_a/stats": ok({"cpu_percent": 1.5, "memory_usage": 95 * 1048576, "memory_limit": 100 * 1048576}),
            "/addons/b_mcp/stats": ok({"cpu_percent": 0.1, "memory_usage": 10 * 1048576, "memory_limit": 500 * 1048576}),
            "/addons/core_a/logs": (200, logtxt), "/addons/b_mcp/logs": (200, "quiet\n"),
            "/core/api/config": (200, {"version": "1", "state": "RUNNING", "time_zone": "Europe/Prague", "components": ["zha", "watchman"]}),
            "/core/api/states": (200, states), "/core/api/services": (200, [{"domain": "light", "services": {"turn_on": {}}}]),
            "/core/logs": (200, "x\n"),
        })

    def collect(self, opts=None):
        from hads import collector
        with open(os.environ["HADS_OPTIONS"], "w") as f: json.dump(opts or {}, f)
        _, res, finds = collector.run(None)
        return {r["key"]: r for r in res}, finds

    def test_full_collection(self):
        r, finds = self.collect()
        self.assertEqual(r["addon:core_a"]["detail"]["log"]["errors"], 3)
        self.assertIn("paměť 95 MiB", r["addon:core_a"]["summary"])
        self.assertEqual(r["states"]["detail"]["unavailable_total"], 1)
        self.assertEqual(r["entity_registry"]["detail"]["disabled"], 1)
        self.assertEqual(r["repairs"]["state"], "ok")
        self.assertNotIn("abc123", json.dumps(r["system_log"]))
        self.assertEqual(r["zha_devices"]["detail"]["unavailable"], ["Tlacitko"])
        self.assertEqual(r["tool:zha"]["state"], "ok")
        self.assertEqual(r["tool:watchman"]["state"], "ok")
        self.assertIn("chybějící entity: 2", r["tool:watchman"]["summary"])
        self.assertEqual(r["tool:spook"]["state"], "absent")

    def test_ws_unavailable_is_gap_not_ok(self):
        os.environ["HADS_WS_URL"] = "ws://127.0.0.1:9/x"
        try: r, _ = self.collect()
        finally: os.environ["HADS_WS_URL"] = f"ws://127.0.0.1:{self.wsport[0]}/core/websocket"
        self.assertEqual(r["repairs"]["state"], "unavailable")
        self.assertEqual(r["states"]["state"], "ok")  # ostatni dal funguje

    def test_ws_bad_token(self):
        os.environ["SUPERVISOR_TOKEN"] = "jiny"
        try: r, _ = self.collect()
        finally: os.environ["SUPERVISOR_TOKEN"] = TOKEN
        self.assertEqual(r["repairs"]["state"], "unavailable")
        self.assertNotIn("jiny", json.dumps(r))

    def test_mcp_levels_and_readonly_only(self):
        r, _ = self.collect({"ha_mcp_url": self.url + "/mcp"})
        m = r["tool:ha_mcp"]
        self.assertEqual(m["state"], "ok")
        L = m["detail"]["levels"]
        self.assertTrue(all(L[k] for k in ("installed", "running", "connected", "catalog", "read")))
        self.assertEqual(MCP_CALLS, ["get_overview"])  # call_service ani delete_thing se nevola
        ro = {t["name"]: t["read_only"] for t in m["detail"]["catalog"]}
        self.assertEqual(ro, {"get_overview": True, "call_service": False, "delete_thing": False})
        self.assertFalse(m["detail"]["repair_available"])

    def test_mcp_missing_url_is_partial(self):
        r, _ = self.collect()
        self.assertEqual(r["tool:ha_mcp"]["state"], "partial")
        self.assertFalse(r["tool:ha_mcp"]["detail"]["levels"]["read"])

    def test_http_provider_inspector(self):
        R["/api/v1/status"] = (200, {"status": "ready", "version": "1.2", "schema": 2})
        r, _ = self.collect({"inspector_url": self.url})
        self.assertEqual(r["tool:automation_inspector"]["state"], "absent")  # aplikace neni nainstalovana
        R["/addons"] = ok({"addons": [{"slug": "x_automation_inspector", "name": "Automation Inspector", "state": "started", "version": "1"}]})
        R["/addons/x_automation_inspector/info"] = ok({"state": "started", "version": "1", "boot": "auto", "hostname": "h", "network": {}})
        R["/addons/x_automation_inspector/stats"] = ok({}); R["/addons/x_automation_inspector/logs"] = (200, "")
        r, _ = self.collect({"inspector_url": self.url})
        self.assertEqual(r["tool:automation_inspector"]["state"], "ok")

    def test_findings_and_incident_lifecycle(self):
        from hads.store import Store
        st = Store(os.path.join(tempfile.mkdtemp(), "i.db"))
        _, finds = self.collect()
        keys = {f["key"] for f in finds}
        self.assertIn("entity:light.b", keys); self.assertIn("addon_mem:core_a", keys)
        self.assertIn("zha:unavailable", keys); self.assertIn("watchman:sensor.watchman_missing_entities", keys)
        self.assertIn("addon_stopped:c_stop", keys)
        self.assertEqual(len(keys), len(finds))  # stabilni, unikatni klice
        st.sync_incidents(1, finds); st.sync_incidents(1, finds)  # opakovane cteni stejneho behu
        inc = {i["key"]: i for i in st.incidents()}
        self.assertEqual(inc["entity:light.b"]["occurrences"], 1)
        st.sync_incidents(2, finds)
        self.assertEqual({i["key"]: i for i in st.incidents()}["entity:light.b"]["occurrences"], 2)
        st.sync_incidents(3, [])  # zmizelo -> obnoveno, ne opraveno
        inc = {i["key"]: i for i in st.incidents()}
        self.assertEqual(inc["entity:light.b"]["status"], "recovered")
        st.sync_incidents(4, finds)  # navrat -> stejny pripad znovu otevren
        inc = {i["key"]: i for i in st.incidents()}
        self.assertEqual(inc["entity:light.b"]["status"], "open"); self.assertEqual(inc["entity:light.b"]["reopened"], 1)
        self.assertEqual(inc["entity:light.b"]["occurrences"], 3)

    def test_mcp_path_via_core_proxy(self):
        from hads import providers
        base = os.environ["HADS_SUPERVISOR_URL"]
        u, tok = providers.resolve_mcp("http://192.168.0.102:8123/api/mcp/ha_mcp_tools-X-toolsearch")
        self.assertEqual((u, tok), (base + "/core/api/mcp/ha_mcp_tools-X-toolsearch", TOKEN))
        self.assertEqual(providers.resolve_mcp("/api/mcp/abc")[0], base + "/core/api/mcp/abc")
        self.assertEqual(providers.resolve_mcp("http://x:9583/s/mcp"), ("http://x:9583/s/mcp", None))
        self.assertEqual(providers.resolve_mcp("/etc/passwd"), (None, None))
        self.assertEqual(providers.resolve_mcp("/api/mcp/a?x=1"), (None, None))
        self.assertEqual(providers.resolve_mcp(""), (None, None))

    def test_ignore_incident(self):
        from hads.store import Store
        st = Store(os.path.join(tempfile.mkdtemp(), "g.db"))
        f = [{"key": "k1", "title": "t", "severity": "low", "what": "w", "evidence": {}, "hint": ""}]
        st.sync_incidents(1, f)
        st.set_ignored("k1", True)
        self.assertTrue(st.incidents()[0]["ignored"])
        st.sync_incidents(2, f)  # dalsi beh pripad neodignoruje
        self.assertTrue(st.incidents()[0]["ignored"])
        st.set_ignored("k1", False)
        self.assertFalse(st.incidents()[0]["ignored"])

    def test_config_yaml_valid(self):
        import re
        txt = open(os.path.join(os.path.dirname(__file__), "..", "config.yaml"), encoding="utf-8").read()
        try:
            import yaml
        except ImportError:
            yaml = None
        if yaml:
            c = yaml.safe_load(txt)
            for k in ("name", "version", "slug", "description", "arch"):
                self.assertIn(k, c)
            self.assertEqual(c["slug"], "hads_new")
        else:  # bez PyYAML: hodnoty s ': ' musi byt v uvozovkach
            for line in txt.splitlines():
                m = re.match(r"^[a-z_]+: (.*)$", line)
                if m and not m.group(1).startswith(('"', "'")):
                    self.assertNotIn(": ", m.group(1), line)

    def test_fingerprint_stable(self):
        from hads import logsum
        a = logsum.fingerprint("2026-11-24 10:00:01 ERROR timeout after 30 s id 1234")
        b = logsum.fingerprint("2026-11-25 11:11:11 ERROR timeout after 45 s id 9999")
        self.assertEqual(a, b)
        self.assertNotIn("hunter2", logsum.mask("password=hunter2 Bearer abcdef"))

    def test_write_commands_refused(self):
        from hads.wsclient import HAWS, WSError
        ws = HAWS(os.environ["HADS_WS_URL"], TOKEN, 2)
        with self.assertRaises(WSError): ws.call("config/entity_registry/update")
        ws.close()

    def test_http_flow(self):
        from hads import main
        main.APP = main.App(); main.APP.allowed = {"127.0.0.1"}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]

        def call(method, path, h=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request(method, path, headers=h or {}); r = c.getresponse(); b = r.read(); c.close(); return r.status, b
        self.assertEqual(call("POST", "/api/readiness/run")[0], 403)
        self.assertEqual(call("POST", "/api/readiness/run", {"X-HADS-CSRF": main.APP.csrf})[0], 202)
        for _ in range(100):
            s, b = call("GET", "/api/readiness"); j = json.loads(b)
            if not j["running"] and j["latest"]: break
            time.sleep(0.2)
        self.assertTrue(j["latest"] and not j["running"])
        self.assertGreater(len(j["incidents"]), 0)
        self.assertNotIn(TOKEN, b.decode())
        main.APP.allowed = {"172.30.32.2"}
        self.assertEqual(call("GET", "/api/readiness")[0], 403)
        srv.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
