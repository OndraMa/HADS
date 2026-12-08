"""0.4.0: testovaci tlacitka nastroju (falesny HA, NE skutecny HAOS)."""
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))
import test_f1 as f1
from test_f1 import R, ok, MCP_CALLS
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import selftest

ADD = lambda slug, name: {"slug": slug, "name": name, "state": "started", "version": "1"}


class F4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f1.F1.setUpClass.__func__(cls)

    def setUp(self):
        f1.F1.setUp(self)

    def run_tool(self, key, opts=None):
        return selftest.run_tool(key, opts or {})

    def by(self, t):
        return {c["label"]: c for c in t["checks"]}

    def test_absent_tool_is_unverifiable_not_ok(self):
        t = self.run_tool("spook")
        self.assertEqual(t["verdict"], "nelze ověřit")
        self.assertEqual(t["counts"]["pass"], 0)

    def test_every_tool_runs(self):
        for k in selftest.TESTS:
            t = self.run_tool(k)
            self.assertIn("verdict", t, k)
            self.assertTrue(t["checks"], k)

    def test_mcp_checks_and_write_guard(self):
        R["/addons"] = ok({"addons": [ADD("b_mcp", "HA MCP")]})
        t = self.run_tool("ha_mcp", {"ha_mcp_url": self.url + "/mcp"})
        c = self.by(t)
        self.assertEqual(c["Spojení a podání ruky"]["state"], "pass")
        self.assertEqual(c["Katalog nástrojů"]["state"], "pass")
        self.assertEqual(c["Čtení: get_overview"]["state"], "pass")
        self.assertEqual(c["Pojistka proti zápisu"]["state"], "pass")
        self.assertEqual(MCP_CALLS, ["get_overview"])
        self.assertEqual(t["verdict"], "ověřeno")

    def test_mcp_failure_is_fail(self):
        R["/addons"] = ok({"addons": [ADD("b_mcp", "HA MCP")]})
        t = self.run_tool("ha_mcp", {"ha_mcp_url": "http://127.0.0.1:9/mcp"})
        self.assertEqual(t["verdict"], "chyba")

    def test_watchman_consistency(self):
        R["/core/api/config"] = (200, {"version": "1", "components": ["watchman"]})
        t = self.run_tool("watchman")
        c = self.by(t)
        self.assertEqual(c["Senzor sensor.watchman_missing_entities"]["state"], "pass")  # stav 2 == 2 polozky
        self.assertEqual(c["Senzor sensor.watchman_missing_actions"]["state"], "fail")   # entita neexistuje
        self.assertEqual(c["Volání watchman.report"]["state"], "skip")
        self.assertEqual(t["verdict"], "chyba")

    def test_zha_cross_check(self):
        R["/core/api/config"] = (200, {"version": "1", "components": ["zha"]})
        t = self.run_tool("zha")
        c = self.by(t)
        self.assertEqual(c["Seznam zařízení"]["state"], "pass")
        self.assertEqual(c["Křížová kontrola se stavy entit"]["state"], "warn")  # 1 zarizeni nedostupne, 0 entit zha
        self.assertEqual(t["verdict"], "ověřeno s upozorněním")

    def test_inspector(self):
        R["/addons"] = ok({"addons": [ADD("x_automation_inspector", "Automation Inspector")]})
        R["/addons/x_automation_inspector/info"] = ok({"state": "started", "version": "1", "hostname": "h", "network": {}})
        R["/health"] = (200, {"ok": True}); R["/ready"] = (200, {"ready": True})
        R["/api/v1/status"] = (200, {"ready": True}); R["/api/v1/inspection"] = (200, {"schema_version": 2, "automations": [1, 2]})
        t = self.run_tool("automation_inspector", {"inspector_url": self.url})
        self.assertEqual(t["verdict"], "ověřeno", t["checks"])
        R["/api/v1/inspection"] = (200, {"neco": 1})
        t = self.run_tool("automation_inspector", {"inspector_url": self.url})
        self.assertEqual(t["verdict"], "chyba")

    def test_hadocs_summary_404_is_skip(self):
        R["/addons"] = ok({"addons": [ADD("x_hadocs", "HADocs")]})
        R["/addons/x_hadocs/info"] = ok({"state": "started", "version": "1", "hostname": "h", "network": {}})
        R["/api/status"] = (200, {"version": "0.17"})
        t = self.run_tool("hadocs", {"hadocs_url": self.url})
        c = self.by(t)
        self.assertEqual(c["Stav"]["state"], "pass")
        self.assertEqual(c["Souhrn"]["state"], "skip")
        self.assertEqual(t["verdict"], "ověřeno částečně")

    def test_no_secret_in_results(self):
        R["/addons"] = ok({"addons": [ADD("b_mcp", "HA MCP")]})
        t = self.run_tool("ha_mcp", {"ha_mcp_url": self.url + "/mcp"})
        self.assertNotIn(f1.TOKEN, json.dumps(t))

    def test_http_endpoint_and_store(self):
        import tempfile, http.client, threading, time
        from hads import main
        from hads.store import Store
        os.environ["HADS_DATA"] = tempfile.mkdtemp()
        main.APP = main.App()
        main.APP.allowed = {"127.0.0.1"}
        from http.server import ThreadingHTTPServer
        srv = ThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            def post(path, body, csrf=None):
                c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
                c.request("POST", path, json.dumps(body), {"X-HADS-CSRF": csrf or main.APP.csrf, "Content-Type": "application/json"})
                r = c.getresponse(); r.read(); return r.status
            self.assertEqual(post("/api/tools/test", {"tool": "spook"}, "zly"), 403)
            self.assertEqual(post("/api/tools/test", {"tool": "neexistuje"}), 404)
            self.assertEqual(post("/api/tools/test", {"tool": "spook"}), 202)
            for _ in range(50):
                if main.APP.store.tests().get("spook"): break
                time.sleep(0.1)
            self.assertEqual(main.APP.store.tests()["spook"]["verdict"], "nelze ověřit")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
