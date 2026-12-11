"""1.7.2: jedna nefunkcni integrace = jeden nalez, MA 502 pri restartu HA, Tailscale adresy, pocitani testu Inspectoru."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import findings, sources, patterns


def F(k, t, ev, sev="low"):
    return findings.F(k, t, sev, "x", ev, "")


class V172Fold(unittest.TestCase):
    def test_failing_icloud_folds_into_reauth(self):
        out = [F("entry:E1", "Integrace karla@x se nenačetla", {"entry_id": "E1", "domain": "icloud", "state": "setup_error", "reason": "503"}, "high"),
               F("repair:homeassistant:config_entry_reauth_icloud_E1", "Integrace icloud (karla@x) vyžaduje nové přihlášení", {}, "high"),
               F("device_unavail:D1", "Nedostupné zařízení Karla iPhone (19 entit)", {"entry": "E1", "entities": ["a.b"]}),
               F("hadocs:abc", "HADocs: Integration issue: icloud", {}),
               F("log:auth401:xyz", "Integrace icloud: přístup odmítnut (401)", {"arg": "icloud"}, "medium"),
               F("device_unavail:D2", "Nedostupné zařízení Home TV (3 entit)", {"entry": "MA", "entities": ["x.y"]})]
        res = findings._fold_failing_entries(out)
        keys = [f["key"] for f in res]
        self.assertEqual(keys, ["repair:homeassistant:config_entry_reauth_icloud_E1", "device_unavail:D2"])
        rep = res[0]
        self.assertIn("Karla iPhone", rep["what"])
        self.assertEqual(rep["evidence"]["entry_state"], "setup_error")
        self.assertEqual(len(rep["evidence"]["related"]), 4)

    def test_two_entries_same_domain_hadocs_not_guessed(self):
        out = [F("entry:E1", "a", {"entry_id": "E1", "domain": "icloud"}), F("entry:E2", "b", {"entry_id": "E2", "domain": "icloud"}),
               F("hadocs:1", "HADocs: Integration issue: icloud", {})]
        self.assertEqual(len(findings._fold_failing_entries(out)), 3)


class V172Noise(unittest.TestCase):
    def test_ma_502_during_restart_is_info(self):
        ex = "aiohttp.client_exceptions.WSServerHandshakeError: 502, message='Invalid response status', url='ws://supervisor/core/api/websocket'"
        ex2 = "music_assistant_models.errors.SetupFailedError: 502, message='Invalid response status', url='ws://supervisor/core/api/websocket'"
        res = [{"key": "addon:ma", "group": "aplikace", "label": "Music Assistant (BETA)", "state": "ok",
                "detail": {"slug": "ma", "state": "started", "boot": "auto",
                           "log": {"top": [{"level": "ERROR", "count": 4, "fp": "1", "example": ex},
                                           {"level": "ERROR", "count": 4, "fp": "2", "example": ex2}]}}}]
        f = findings.derive(res, {})
        ma = [x for x in f if "ma" in x["key"]]
        self.assertEqual([x["key"] for x in ma], ["addon_restart502:ma"])
        self.assertEqual(ma[0]["severity"], "info")

    def test_tailscale_address(self):
        top = [{"level": "ERROR", "name": "aiohttp.server", "count": 6, "message": "Error handling request from 100.91.205.25"},
               {"level": "ERROR", "name": "aiohttp.server", "count": 6, "message": "Error handling request from 192.168.1.50"}]
        f = [x for x in findings.derive([{"key": "system_log", "state": "ok", "detail": {"top": top}}], {}) if x["key"].startswith("log:")]
        self.assertEqual(sorted(x["severity"] for x in f), ["info", "low"])
        ts = next(x for x in f if x["severity"] == "info")
        self.assertIn("Tailscale", ts["title"])
        h = patterns.diagnose_incident(ts)
        self.assertIn("Tailscale", h[0]["cause"])


class V172Inspector(unittest.TestCase):
    def test_covered_count(self):
        rep = {"automations": [
            {"entity_id": "automation.a", "friendly_name": "A", "enabled": True, "config_id": "1", "issue_count": 1,
             "entities": [{"id": "button.x", "status": "unknown"}]},
            {"entity_id": "automation.b", "friendly_name": "B", "enabled": True, "config_id": "2", "issue_count": 1,
             "entities": [{"id": "switch.gone", "status": "missing"}]}]}
        f = sources.inspector_findings(rep, {})
        self.assertEqual(len(f), 1)
        self.assertEqual(sources.inspector_findings.covered, 1)


if __name__ == "__main__":
    unittest.main()
