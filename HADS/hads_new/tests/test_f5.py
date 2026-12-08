"""0.4.1: opakovani pri 502, poctiva hlaseni, HA-MCP bez aplikace."""
import os, sys, unittest, urllib.error
sys.path.insert(0, os.path.dirname(__file__))
import test_f1 as f1
from test_f1 import R, ok
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import probes, providers, selftest


class F5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f1.F1.setUpClass.__func__(cls)

    def setUp(self):
        f1.F1.setUp(self)

    def test_retry_on_502(self):
        calls = []
        orig = probes._request

        def fake(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.HTTPError("u", 502, "bad", {}, None)
            return 200, b"{}"
        probes._request = fake
        orig_sleep = probes.time.sleep
        probes.time.sleep = lambda s: None
        try:
            self.assertEqual(probes.get("/x")[0], 200)
            self.assertEqual(len(calls), 2)
            calls.clear()

            def always(*a, **k):
                calls.append(1)
                raise urllib.error.HTTPError("u", 404, "nf", {}, None)
            probes._request = always
            with self.assertRaises(urllib.error.HTTPError):
                probes.get("/x")
            self.assertEqual(len(calls), 1)  # 404 se neopakuje
        finally:
            probes._request = orig
            probes.time.sleep = orig_sleep

    def test_refused_message(self):
        r = providers.mcp_check("ha_mcp", "HA-MCP", "http://127.0.0.1:9/mcp", None, True, False, {})
        self.assertIn("neběží", r["summary"])

    def test_services_unknown_is_not_zero(self):
        r = providers.sensor_provider({"components": ["spook"]}, "spook", "Spook", ("spook",), "spook")
        self.assertIn("nepodařilo přečíst", r["summary"])
        self.assertNotIn("služeb: 0", r["summary"])

    def test_ha_mcp_without_addon(self):
        R["/addons"] = ok({"addons": []}); R["/core/api/config"] = (200, {"version": "1", "components": ["ha_mcp_tools"]})
        t = selftest.run_tool("ha_mcp", {})
        self.assertEqual(t["verdict"], "nelze ověřit")
        self.assertIn("ha_mcp_tools", t["checks"][0]["got"])
        t = selftest.run_tool("ha_mcp", {"ha_mcp_url": "http://127.0.0.1:9/mcp"})
        self.assertEqual(t["verdict"], "chyba")


if __name__ == "__main__":
    unittest.main()
