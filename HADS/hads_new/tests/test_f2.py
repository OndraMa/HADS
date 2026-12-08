"""0.3.0: automaticke nalezeni HA-MCP, Music Assistant z protokolu, maskovani tajne cesty."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import providers, logsum, probes

SECRET = "private_zctpwlX7ZkIAr7oqdfLPxw"


class T(unittest.TestCase):
    def test_scheme_less(self):
        u, t = providers.resolve_mcp("192.168.1.5:9583/" + SECRET)
        self.assertEqual(u, "http://192.168.1.5:9583/" + SECRET)
        self.assertIsNone(t)
        self.assertEqual(providers.resolve_mcp("nesmysl")[0], None)

    def test_mask_secret_path(self):
        m = logsum.mask(f"MCP URL: http://192.168.1.5:9583/{SECRET} ok")
        self.assertNotIn(SECRET, m)

    def test_discover(self):
        providers._DISC.clear()
        ctx = {"addons": [{"slug": "x_ha_mcp", "name": "HA MCP", "state": "started"}],
               "addon_details": {"x_ha_mcp": {"hostname": "x-ha-mcp"}}}
        log = f"INFO your unique MCP server URL: http://192.168.1.5:9583/{SECRET}\n"
        orig = probes.get
        probes.get = lambda *a, **k: (200, log.encode())
        try:
            self.assertEqual(providers.discover_ha_mcp(ctx), f"http://x-ha-mcp:9583/{SECRET}")
        finally:
            probes.get = orig
        ctx["addons"][0]["state"] = "stopped"
        self.assertIsNone(providers.discover_ha_mcp(ctx))

    def test_ma_logs(self):
        ctx = {"addons": [{"slug": "ma", "name": "Music Assistant", "state": "started"}],
               "addon_details": {"ma": {"log": {"errors": 2, "warnings": 1, "top": [{"example": "ERROR boom"}]}}}}
        r = providers.music_assistant_logs(ctx)
        self.assertEqual(r["state"], "ok")
        self.assertIn("2 chyb", r["summary"])
        self.assertFalse(r["detail"]["repair_available"])

    def test_inspector_enrich(self):
        r = {"state": "ok", "summary": "x", "detail": {"base": "http://127.0.0.1:1"}}
        self.assertEqual(providers.inspector_enrich(r, {}, {})["summary"], "x")  # nedostupne -> beze zmeny


if __name__ == "__main__":
    unittest.main()
