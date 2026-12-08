"""Spojeni se Supervisorem pres Unix socket aplikace (SUPERVISOR_SOCKET) misto TCP http://supervisor.

Supervisor 2026.12 hlasi u lokalnich aplikaci, ktere pouzivaji token pres TCP, deprecated_tcp_api_request; od HA 2027.6 to prestane
fungovat. Socket je pripojeny do kontejneru aplikace (/run/supervisor/api/supervisor.sock), adresa je http://localhost.
Bezpecny prechod: socket se pouzije jen kdyz na nem projde zkouska (GET /supervisor/ping); kdyz kdykoli selze spojeni nebo prijde
401/403, HADS se vrati na TCP a pokracuje beze zmeny. Token zustava v hlavicce (aplikace ho dal dostava)."""
import http.client, os, socket, threading, urllib.error, urllib.request

DEFAULT_SOCK = "/run/supervisor/api/supervisor.sock"
HOST = "supervisor"
_state = {"mode": None, "why": ""}  # None = nezkouseno, "socket", "tcp"
_lock = threading.Lock()


def sock_path():
    p = os.environ.get("SUPERVISOR_SOCKET") or DEFAULT_SOCK
    return p if os.path.exists(p) else None


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, timeout=None, **kw):
        super().__init__("localhost", timeout=timeout)

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if self.timeout not in (None, socket._GLOBAL_DEFAULT_TIMEOUT):
            s.settimeout(self.timeout)
        p = sock_path()
        if not p:
            s.close()
            raise ConnectionRefusedError("socket Supervisoru zmizel")
        s.connect(p)
        self.sock = s


def _probe():
    p = sock_path()
    if not p:
        return "tcp", "socket Supervisoru v kontejneru není"
    try:
        c = UnixHTTPConnection("localhost", timeout=5)
        tok = os.environ.get("SUPERVISOR_TOKEN", "")
        c.request("GET", "/supervisor/ping", headers={"Authorization": f"Bearer {tok}"} if tok else {})
        r = c.getresponse()
        r.read()
        c.close()
        return ("socket", "Unix socket") if r.status == 200 else ("tcp", f"socket odpověděl HTTP {r.status}")
    except OSError as e:
        return "tcp", f"socket nejde použít: {e}"


def mode():
    with _lock:
        if _state["mode"] is None:
            if os.environ.get("HADS_SUPERVISOR_URL"):  # testy / vlastni adresa: beze zmeny
                _state.update(mode="tcp", why="vlastní adresa Supervisoru")
            else:
                m, why = _probe()
                _state.update(mode=m, why=why)
        return _state["mode"]


def fallback(why):
    with _lock:
        _state.update(mode="tcp", why=why)


def info():
    mode()
    return dict(_state)


class SupervisorHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        if req.host.split(":")[0] == HOST and mode() == "socket":
            try:
                resp = self.do_open(UnixHTTPConnection, req)
                if resp.status in (401, 403):
                    fallback(f"socket odmítl požadavek (HTTP {resp.status})")
                    return super().http_open(req)
                return resp
            except (urllib.error.URLError, OSError) as e:
                if isinstance(e, (socket.timeout, TimeoutError)) or isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
                    raise
                fallback(f"socket selhal, zpět na TCP: {e}")
        return super().http_open(req)

    def http_error_default(self, *a):  # pragma: no cover
        return super().http_error_default(*a)


def install():
    """Zapne socket pro vsechny urllib dotazy na http://supervisor (ostatni adresy beze zmeny)."""
    urllib.request.install_opener(urllib.request.build_opener(SupervisorHandler))


def open_ws_socket(host, port, timeout):
    """Socket pro WebSocket: Unix socket, kdyz je aktivni, jinak TCP."""
    if host == HOST and mode() == "socket":
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            p = sock_path()
            if not p:
                raise ConnectionRefusedError("socket Supervisoru zmizel")
            s.connect(p)
            return s
        except OSError as e:
            fallback(f"socket pro WebSocket selhal: {e}")
    return socket.create_connection((host, port), timeout=timeout)
