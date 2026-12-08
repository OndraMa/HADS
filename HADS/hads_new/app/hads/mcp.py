"""Minimalni MCP klient (Streamable HTTP). Vola jen nastroje oznacene jako cteci."""
import json, re, urllib.request

PROTOCOLS = {"2025-06-18", "2025-03-26", "2024-11-05"}
MUTATING = re.compile(
    r"(^|[_\-./])(set|call|create|update|delete|remove|restart|reload|reboot|shutdown|write|apply|install|"
    r"uninstall|add|enable|disable|toggle|turn|trigger|run|execute|reset|clear|backup|restore|rename|move|"
    r"bulk|send|play|stop|pause)([_\-./]|$)", re.I)


class MCPError(Exception):
    pass


def is_read_only(tool):
    ann = tool.get("annotations") or {}
    return (ann.get("readOnlyHint") is True and ann.get("destructiveHint") is not True
            and not MUTATING.search(str(tool.get("name", ""))))


def required_params(tool):
    return list((tool.get("inputSchema") or {}).get("required") or [])


class MCP:
    def __init__(self, url, token=None, timeout=10):
        self.url, self.token, self.timeout = url, token, timeout
        self.session = None
        self.n = 0
        self.protocol = None

    def _post(self, payload):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if self.session:
            h["Mcp-Session-Id"] = self.session
        if self.protocol:
            h["MCP-Protocol-Version"] = self.protocol
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=h, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            sid = r.headers.get("Mcp-Session-Id")
            if sid and not self.session:
                self.session = sid
            body = r.read(4_000_000)
            ctype = r.headers.get("Content-Type", "")
            if r.status == 202 or not body.strip():
                return None
        want = payload.get("id")
        if "text/event-stream" in ctype:
            data = []
            for line in body.decode("utf-8", "replace").splitlines() + [""]:
                if line.startswith("data:"):
                    data.append(line[5:].strip())
                elif not line and data:
                    try:
                        msg = json.loads("".join(data))
                    except ValueError:
                        msg = None
                    data = []
                    if isinstance(msg, dict) and msg.get("id") == want and "method" not in msg:
                        return msg
            raise MCPError("v odpovědi chybí výsledek")
        msg = json.loads(body)
        if isinstance(msg, list):
            msg = next((m for m in msg if m.get("id") == want), None)
        if not isinstance(msg, dict):
            raise MCPError("neplatná odpověď")
        return msg

    def request(self, method, params=None):
        self.n += 1
        msg = self._post({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        if msg is None or "error" in msg:
            raise MCPError(f"{method}: {(msg or {}).get('error', {}).get('message', 'bez odpovědi')}"[:160])
        return msg.get("result") or {}

    def initialize(self):
        res = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "hads", "version": "0.2.0"}})
        self.protocol = res.get("protocolVersion")
        if self.protocol not in PROTOCOLS:
            raise MCPError(f"nepodporovaná verze protokolu {self.protocol}")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return res

    def list_tools(self):
        tools, cursor = [], None
        for _ in range(10):
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools += [t for t in res.get("tools", []) if isinstance(t, dict)]
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_read_only(self, tool, args=None):
        if not is_read_only(tool):
            raise MCPError("nástroj není označen jako čtecí")
        if [p for p in required_params(tool) if p not in (args or {})]:
            raise MCPError("chybí povinné parametry")
        return self.request("tools/call", {"name": tool["name"], "arguments": args or {}})


def pick_probe_tool(tools):
    cands = [t for t in tools if is_read_only(t) and not required_params(t)]
    pref = re.compile(r"(overview|health|info|version|status|system|list)", re.I)
    cands.sort(key=lambda t: (0 if pref.search(t["name"]) else 1, t["name"]))
    return cands[0] if cands else None
