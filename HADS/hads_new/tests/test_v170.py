"""1.7.0: stabilizace na skutecnych datech (vzory odvozene ze snimku realneho HA)."""
import os, sys, time, unittest
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import findings, sources, collector, patterns


def states_result(unav):
    return {"key": "states", "state": "ok", "detail": {"unavailable": [{"entity_id": e, "since": "2026-12-03T10:00:00+00:00"} for e in unav],
                                                       "unavailable_total": len(unav)}}


class V170Findings(unittest.TestCase):
    def test_device_grouping(self):
        res = [states_result(["button.home_tv_x", "switch.home_tv_a", "switch.home_tv_b", "sensor.dita_baterie_2"])]
        ctx = {"ent_reg": {"button.home_tv_x": {"d": "tv", "p": "music_assistant"}, "switch.home_tv_a": {"d": "tv", "p": "music_assistant"},
                           "switch.home_tv_b": {"d": "tv", "p": "music_assistant"}, "media_player.home_tv_3": {"d": "tv", "x": True},
                           "sensor.dita_baterie_2": {"d": "dita", "p": "zha"}, "sensor.dita_baterie": {"d": "dita", "p": "zha"}},
               "dev_reg": {"tv": {"n": "Home TV"}, "dita": {"n": "Dita ovladač"}},
               "states_min": {k: {"s": "unavailable"} for k in ("button.home_tv_x", "switch.home_tv_a", "switch.home_tv_b", "sensor.dita_baterie_2")}
               | {"sensor.dita_baterie": {"s": "70"}}}
        collector._group_unavailable(res, ctx)
        f = findings.derive(res, {})
        keys = [x["key"] for x in f]
        self.assertIn("device_unavail:tv", keys)
        self.assertIn("entity:sensor.dita_baterie_2", keys)
        self.assertFalse(any(k.startswith("entity:switch.home_tv") for k in keys))
        h = patterns.diagnose_incident(next(x for x in f if x["key"] == "device_unavail:tv") | {"title": "Nedostupné zařízení Home TV (3 entit)"})
        self.assertIn("vypnutý", h[0]["cause"])

    def test_log_signals(self):
        top = [{"level": "ERROR", "name": "zhaquirks", "count": 1, "message": "Unexpected exception importing custom quirk 'tuya_vibration_tze200_iba1ckek'", "exc": "Traceback"},
               {"level": "ERROR", "name": "homeassistant.components.sensor", "count": 1,
                "message": "Platform template does not generate unique IDs. ID elektromer_kwh_kalibrovany already exists - ignoring sensor.x"},
               {"level": "ERROR", "name": "aiohttp.server", "count": 5, "message": "Error handling request from 192.168.1.50"},
               {"level": "WARNING", "name": "ha_mcp.tools.tools_security_policy", "count": 1, "message": "ha_manage_security_policy is registered: x"}]
        f = findings.derive([{"key": "system_log", "state": "ok", "detail": {"top": top}}], {})
        kinds = sorted(x["key"].split(":")[1] for x in f if x["key"].startswith("log:"))
        self.assertEqual(kinds, ["dup_unique_id", "hamcp_policy_tool", "http_client", "zha_quirk"])
        self.assertFalse(any(x["key"].startswith("syslog:aiohttp") for x in f))  # zadny duplicitni obecny nalez

    def test_hadocs_resolved_and_inspector_filters(self):
        st = {"binary_sensor.a": {"s": "off"}, "binary_sensor.b": {"s": "on"}, "sensor.c": {"s": "unavailable"}}
        summ = {"incidents": [{"title": "Integration issue: icloud", "affected_entities": ["binary_sensor.a", "binary_sensor.b"]},
                              {"title": "Broken", "affected_entities": ["sensor.c"]}]}
        f = sources.hadocs_findings(summ, {"exit_code": None}, None, None, st)
        self.assertEqual([x["title"] for x in f], ["HADocs: Broken"])
        rep = {"automations": [
            {"entity_id": "automation.homepod_off", "friendly_name": "Kuchyně - Homepod off", "enabled": True, "config_id": "1", "issue_count": 1,
             "entities": [{"id": "button.homepod_oblibena", "status": "unknown"}]},
            {"entity_id": "automation.wc", "friendly_name": "WC světlo", "enabled": False, "config_id": "2", "issue_count": 1,
             "entities": [{"id": "binary_sensor.wc_obsazeno", "status": "disabled"}]}]}
        out = sources.inspector_findings(rep, {})
        self.assertEqual(out, [], [x["title"] for x in out])


class V170Backup(unittest.TestCase):
    def test_no_room_hides_backup_proposals(self):
        d = {"potreba_gb": 60, "disk": {"free_gb": 23.8}, "plnych": 0, "log_chyby": []}
        h = patterns.diagnose_incident({"key": "sup:no_current_backup:system", "evidence": {}, "title": "x"}, None, {"zalohy": d})
        self.assertFalse(any(p["action"] == "backup_full" for x in h for p in x["proposals"]))


if __name__ == "__main__":
    unittest.main()
