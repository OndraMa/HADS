"""F0 testy. Bezi proti FALESNEMU Supervisoru na localhostu (ne proti skutecnemu HAOS)."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

TOKEN = "SECRET-TOKEN-123"
ROUTES = {}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.seen_auth = self.headers.get("Authorization")
        ROUTES.setdefault("_auth", []).append(self.seen_auth)
        r = ROUTES.get(self.path)
        if r is None:
            self.send_response(404); self.end_headers(); return
        code, body = r[0], r[1]
        if len(r) > 2:
            time.sleep(r[2])
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)


def ok(data):
    return (200, {"result": "ok", "data": data})


class F0(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        os.environ["HADS_SUPERVISOR_URL"] = f"http://127.0.0.1:{cls.fake.server_address[1]}"
        os.environ["SUPERVISOR_TOKEN"] = TOKEN
        os.environ["HADS_TIMEOUT"] = "1"
        os.environ["HADS_DATA"] = tempfile.mkdtemp()
        os.environ["HADS_PORT"] = "0"

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()

    def setUp(self):
        ROUTES.clear()
        ROUTES.update({
            "/info": ok({"supervisor": "2026.11.1", "homeassistant": "2026.11.0", "hassos": "16.3", "arch": "aarch64"}),
            "/supervisor/info": ok({"version": "2026.11.1", "healthy": True, "supported": True}),
            "/core/info": ok({"version": "2026.11.0", "version_latest": "2026.11.1"}),
            "/host/info": ok({"operating_system": "HAOS 16.3", "kernel": "6.12", "disk_free": 10.5, "disk_total": 28.0}),
            "/os/info": ok({"version": "16.3", "board": "rpi4-64"}),
            "/resolution/info": ok({"unhealthy": [], "unsupported": ["x"], "issues": [1, 2]}),
            "/addons": ok({"addons": [{"slug": "a", "name": "A", "state": "started", "version": "1"},
                                      {"slug": "b", "name": "B", "state": "stopped", "version": "2"}]}),
            "/core/api/config": (200, {"version": "2026.11.0", "state": "RUNNING", "time_zone": "Europe/Prague", "components": ["a", "b"]}),
            "/core/logs": (200, "line1\nline2\n\nline3\n"),
        })

    def results(self):
        from hads import probes
        return {r["key"]: r for r in probes.run_all()}

    def test_all_ok(self):
        r = self.results()
        self.assertEqual({v["state"] for v in r.values()}, {"ok"})
        self.assertIn("běží 1", r["addons"]["summary"])
        self.assertEqual(len(r["addons"]["detail"]), 2)
        self.assertIn("3 řádků", r["core_logs"]["summary"])
        self.assertIn("nepodporované: 1", r["resolution"]["summary"])

    def test_token_sent_and_not_stored(self):
        from hads import probes
        from hads.store import Store
        res = probes.run_all()
        self.assertTrue(all(a == f"Bearer {TOKEN}" for a in ROUTES["_auth"]))
        st = Store(os.path.join(tempfile.mkdtemp(), "t.db"))
        st.save_run(time.time(), res)
        self.assertNotIn(TOKEN, json.dumps(st.latest()))

    def test_forbidden_notfound_invalid_error(self):
        ROUTES["/host/info"] = (403, "x")
        ROUTES["/os/info"] = (404, "x")
        ROUTES["/core/info"] = (200, "tohle neni json")
        ROUTES["/supervisor/info"] = (200, {"result": "error", "message": "boom"})
        ROUTES["/info"] = (500, "x")
        r = self.results()
        self.assertEqual(r["host"]["state"], "forbidden")
        self.assertEqual(r["os"]["state"], "notfound")
        self.assertEqual(r["core"]["state"], "invalid")
        self.assertEqual(r["supervisor"]["state"], "invalid")
        self.assertEqual(r["info"]["state"], "error")
        self.assertEqual(r["addons"]["state"], "ok")  # jedna chyba neshodi ostatni

    def test_timeout(self):
        ROUTES["/os/info"] = (200, {"result": "ok", "data": {}}, 2.5)
        t = time.time()
        r = self.results()
        self.assertEqual(r["os"]["state"], "timeout")
        self.assertLess(time.time() - t, 6)

    def test_unavailable_source(self):
        from hads import probes
        old = os.environ["HADS_SUPERVISOR_URL"]
        os.environ["HADS_SUPERVISOR_URL"] = "http://127.0.0.1:9"  # nic tam neposloucha
        try:
            res = probes.run_all()
        finally:
            os.environ["HADS_SUPERVISOR_URL"] = old
        self.assertEqual({r["state"] for r in res}, {"unavailable"})

    def test_store_retention_and_rerun_not_duplicating(self):
        from hads.store import Store, KEEP_RUNS
        st = Store(os.path.join(tempfile.mkdtemp(), "r.db"))
        for _ in range(KEEP_RUNS + 10):
            st.save_run(time.time(), [{"key": "k", "label": "l", "state": "ok", "summary": "s"}])
        with st._conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM runs").fetchone()[0], KEEP_RUNS)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM results").fetchone()[0], KEEP_RUNS)



if __name__ == "__main__":
    unittest.main(verbosity=2)
