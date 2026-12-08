"""1.5.1: obecne akce (univerzalni katalog), Supervisor resolution, kontrola statistik, chat k pripadu, doporucena nastaveni.
Vse proti falesnemu Supervisoru/Core/WS/Anthropic (NE skutecny HAOS)."""
import json, os, sys, time, unittest
sys.path.insert(0, os.path.dirname(__file__))
import test_v1 as v1
from test_v1 import R, WS_LOG, PR, POSTS, AI_RESP
from hads import actions, engine, generic, patterns, sources, writer, recommend


class Base(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp


class V151Generic(Base):
    def test_ha_service_allowlist_two_layers(self):
        a = actions.CATALOG["ha_service"]
        for bad in ({"domain": "lock", "service": "unlock"}, {"domain": "homeassistant", "service": "restart"},
                    {"domain": "light", "service": "turn_off", "target": {"entity_id": "lock.dvere"}},
                    {"domain": "zha_toolkit", "service": "execute", "data": {"command": "leave"}},
                    {"domain": "shell_command", "service": "x"}):
            with self.assertRaises(ValueError, msg=bad):
                a.validate(bad)
        p = a.validate({"domain": "light", "service": "turn_off", "target": {"entity_id": "light.kuchyn_strop"},
                        "expect": {"entity_id": "light.kuchyn_strop", "state": "off"}})
        a.execute(p)
        self.assertEqual(POSTS[-1][0], "/core/api/services/light/turn_off")
        with self.assertRaises(writer.Refused):  # druha vrstva i pri obejiti validate
            writer.service_generic("lock", "unlock", {})
        R["/core/api/states/light.kuchyn_strop"] = (200, {"state": "off"})
        self.assertTrue(a.verify(p)[0])
        a.rollback(p, None)
        self.assertEqual(POSTS[-1][0], "/core/api/services/light/turn_on")

    def test_ws_admin_fields_and_rollback(self):
        a = actions.CATALOG["ws_admin"]
        with self.assertRaises(ValueError):
            a.validate({"type": "config/core/update", "payload": {}})
        with self.assertRaises(ValueError):
            a.validate({"type": "config/entity_registry/update", "payload": {"entity_id": "sensor.stary", "platform": "x"}})
        with self.assertRaises(ValueError):
            a.validate({"type": "config_entries/disable", "payload": {"entry_id": "e1", "disabled_by": "integration"}})
        p = a.validate({"type": "config/entity_registry/update", "payload": {"entity_id": "sensor.stary", "hidden_by": "user"}})
        snap = a.snapshot(p)
        a.execute(p)
        sent = [m for m in WS_LOG if isinstance(m, dict) and m.get("type") == "config/entity_registry/update"][-1]
        self.assertEqual(sent["hidden_by"], "user")
        a.rollback(p, snap)
        sent = [m for m in WS_LOG if isinstance(m, dict) and m.get("type") == "config/entity_registry/update"][-1]
        self.assertIsNone(sent["hidden_by"])

    def test_repair_fix_flow_confirm_only(self):
        a = actions.CATALOG["repair_fix_flow"]
        self.wsres["repairs/list_issues"] = {"issues": [{"domain": "spook", "issue_id": "x", "is_fixable": True}]}
        p = a.validate({"domain": "spook", "issue_id": "x"})
        a.snapshot(p)
        PR["/core/api/repairs/issues/fix"] = (200, {"type": "form", "flow_id": "f9", "data_schema": []})
        PR["/core/api/repairs/issues/fix/f9"] = (200, {"type": "create_entry"})
        self.assertIn("create_entry", a.execute(p))
        PR["/core/api/repairs/issues/fix"] = (200, {"type": "form", "flow_id": "f9", "data_schema": [{"name": "password", "required": True}]})
        with self.assertRaises(ValueError):
            a.execute(p)
        self.wsres["repairs/list_issues"] = {"issues": [{"domain": "spook", "issue_id": "x", "is_fixable": False}]}
        with self.assertRaises(ValueError):
            a.snapshot(p)

    def test_options_flow(self):
        a = actions.CATALOG["options_flow"]
        with self.assertRaises(ValueError):
            a.validate({"entry_id": "e1", "changes": {"api_key": "x"}})
        p = a.validate({"entry_id": "shellyent1", "changes": {"scan_interval": 60}})
        PR["/core/api/config/config_entries/options/flow"] = (200, {"type": "form", "flow_id": "o1",
                                                                     "data_schema": [{"name": "scan_interval", "default": 30}]})
        self.assertEqual(a.snapshot(p), {"values": {"scan_interval": 30}})
        PR["/core/api/config/config_entries/options/flow/o1"] = (200, {"type": "create_entry"})
        self.assertEqual(a.execute(p), "create_entry")
        self.assertEqual(POSTS[-1], ("/core/api/config/config_entries/options/flow/o1", {"scan_interval": 60}))

    def test_supervisor_suggestion_and_finding(self):
        uuid = "a" * 32
        R["/resolution/info"] = (200, {"data": {"issues": [{"uuid": "b" * 32, "type": "corrupt_repository", "context": "store", "reference": "abc"}],
                                                "suggestions": [{"uuid": uuid, "type": "execute_reset", "context": "store", "reference": "abc"}],
                                                "unhealthy": [], "unsupported": []}})
        f = sources.supervisor_findings()
        self.assertEqual(f[0]["key"], "sup:corrupt_repository:abc")
        h = patterns.diagnose_incident(f[0])
        self.assertEqual(h[0]["proposals"][0]["action"], "supervisor_suggestion")
        a = actions.CATALOG["supervisor_suggestion"]
        p = a.validate(h[0]["proposals"][0]["params"])
        a.snapshot(p)
        a.execute(p)
        self.assertEqual(POSTS[-1][0], f"/resolution/suggestion/{uuid}")

    def test_stats_findings_and_proposals(self):
        self.wsres["recorder/validate_statistics"] = {
            "sensor.voda": [{"type": "units_changed", "data": {"statistic_id": "sensor.voda", "state_unit": "m³", "metadata_unit": "L"}}],
            "sensor.zmizely": [{"type": "no_state", "data": {"statistic_id": "sensor.zmizely"}}]}
        sources._STATS.update(ts=0, rows=None)
        f, info = sources.stats_findings()
        keys = sorted(x["key"] for x in f)
        self.assertEqual(keys, ["stats:no_state", "stats:units_changed"])
        u = next(x for x in f if x["key"] == "stats:units_changed")
        h = patterns.diagnose_incident(u)
        pr = h[0]["proposals"][0]
        self.assertEqual(pr["params"]["payload"], {"statistic_id": "sensor.voda", "unit_of_measurement": "m³"})
        actions.CATALOG["ws_admin"].validate(pr["params"])

    def test_logger_debug_auto_revert(self):
        a = actions.CATALOG["logger_debug"]
        writer.META_GET, writer.META_SET = self.st.meta_get, self.st.meta_set
        p = a.validate({"integration": "icloud", "minutes": 5})
        a.execute(p)
        self.assertEqual(POSTS[-1], ("/core/api/services/logger/set_level", {"homeassistant.components.icloud": "debug"}))
        pend = json.loads(self.st.meta_get("logger_revert"))
        pend["homeassistant.components.icloud"]["until"] = time.time() - 1
        self.st.meta_set("logger_revert", json.dumps(pend))
        self.assertEqual(generic.revert_loggers(), [("homeassistant.components.icloud", None)])
        self.assertEqual(POSTS[-1], ("/core/api/services/logger/set_level", {"homeassistant.components.icloud": "warning"}))

    def test_catalog_doc_lists_generic(self):
        d = actions.catalog_doc()
        for k in ("ha_service", "ws_admin", "options_flow", "repair_fix_flow", "supervisor_suggestion", "logger_debug"):
            self.assertIn("parametry", d[k])


class V151Chat(Base):
    def _ai(self, payload, usage=None):
        AI_RESP["body"] = {"model": "claude-sonnet-5-5", "usage": usage or {"input_tokens": 3000, "output_tokens": 300},
                           "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}

    def test_chat_reply_note_and_proposal(self):
        opts = {"ai_api_key": "sk-test", "ai_monthly_limit_usd": 5}
        cid = self.st.case_new("nález", "Nedostupná entita sensor.stary", "", {"entities": ["sensor.stary"]}, None, "HADS")
        self.st.case_set(cid, status="bez návrhu")
        self.assertIsNone(engine.chat_precheck(self.st, cid, opts))
        self.st.chat_add(cid, "user", "Ten senzor nepotřebuju")
        self._ai({"reply": "Rozumím, navrhuji ho vypnout.", "proposals": [{"action": "entity_disable", "params": {"entity_id": "sensor.stary"}, "why": "nepoužívá"},
                                                                           {"action": "neexistuje", "params": {}}],
                  "case": "očekávané", "note": "Uživatel senzor sensor.stary nepotřebuje."})
        engine.case_chat(self.st, cid, "Ten senzor nepotřebuju", opts)
        c = self.st.case(cid)
        last = c["chat"][-1]
        self.assertEqual(last["role"], "claude")
        self.assertEqual(last["meta"]["added"], 1)
        self.assertEqual(last["meta"]["case"], "očekávané")
        self.assertTrue(last["meta"]["rejected"])
        self.assertEqual([p["action"] for p in c["proposals"]], ["entity_disable"])
        self.assertEqual(c["proposals"][0]["origin"], "Claude (chat)")
        self.assertIn("nepotřebuje", json.dumps(c["evidence"], ensure_ascii=False))
        self.assertEqual(c["status"], "návrh připraven")
        req = AI_RESP["req"]
        self.assertEqual(req["system"][1]["cache_control"], {"type": "ephemeral"})  # dukazy v cache
        self.assertEqual(req["messages"][-1]["role"], "user")
        self.assertIn("nepotřebuju", req["messages"][-1]["content"])

    def test_chat_limits(self):
        opts = {"ai_api_key": "sk-test", "ai_monthly_limit_usd": 5}
        cid = self.st.case_new("nález", "t", "", {}, None, "HADS")
        for i in range(engine.CHAT_MAX_USER):
            self.st.chat_add(cid, "user", f"m{i}")
        self.assertIn("limit", engine.chat_precheck(self.st, cid, opts))
        self.assertIn("klíč", engine.chat_precheck(self.st, cid, {}))

    def test_chat_budget_guard(self):
        opts = {"ai_api_key": "sk-test", "ai_monthly_limit_usd": 0.001}
        cid = self.st.case_new("nález", "t", "", {}, None, "HADS")
        self.st.chat_add(cid, "user", "ahoj")
        engine.case_chat(self.st, cid, "ahoj", opts)
        self.assertEqual(self.st.case(cid)["chat"][-1]["role"], "system")
        self.assertNotIn("calls", AI_RESP)


class V151Recommend(Base):
    def test_recommend_runs_without_crash(self):
        R["/addons/self/info"] = (200, {"data": {"hassio_role": "manager"}})
        g = recommend.check({"ai_api_key": ""})
        titles = [x["title"] for x in g]
        self.assertIn("HA-MCP", titles)
        flat = {i["key"]: i for x in g for i in x["items"]}
        self.assertFalse(flat["ha_mcp"]["ok"])  # adresa neni zadana
        self.assertTrue(flat["sec_role"]["ok"])
        self.assertFalse(flat["int_spook"]["ok"])
        self.assertTrue(flat["int_zha_toolkit"]["ok"])



class V153(Base):
    def test_backup_full_background_and_verify(self):
        R["/host/info"] = (200, {"data": {"disk_free": 80.5}})
        R["/jobs/info"] = (200, {"data": {"jobs": []}})
        R["/backups"] = (200, {"data": {"backups": []}})
        PR["/backups/new/full"] = (200, {"data": {"job_id": "j1"}})
        a = actions.CATALOG["backup_full"]
        p = a.validate({})
        a.snapshot(p)
        self.assertEqual(a.execute(p), {"job_id": "j1"})
        self.assertEqual(POSTS[-1][0], "/backups/new/full")
        self.assertTrue(POSTS[-1][1]["background"])
        R["/jobs/j1"] = (200, {"data": {"done": True, "errors": []}})
        R["/backups"] = (200, {"data": {"backups": [{"slug": "s1", "type": "full", "name": "HADS 2026-11-30 12:00",
                                                       "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "size": 812.4}]}})
        ok, d = a.verify(p)
        self.assertTrue(ok, d)
        R["/host/info"] = (200, {"data": {"disk_free": 0.8}})
        with self.assertRaises(ValueError):
            a.snapshot(p)

    def test_no_current_backup_proposes_full_backup(self):
        h = patterns.diagnose_incident({"key": "sup:no_current_backup:system", "title": "t",
                                        "evidence": {"type": "no_current_backup", "suggestions": [{"uuid": "5d" * 16, "type": "create_full_backup"}]}})
        self.assertEqual([p["action"] for p in h[0]["proposals"]], ["backup_full", "backup_full"])
        self.assertIn("HABS", h[0]["cause"])

    def test_write_error_has_supervisor_message(self):
        PR["/backups/new/full"] = (400, {"result": "error", "message": "Backup already in progress"})
        with self.assertRaises(writer.WriteError) as e:
            writer.post("/backups/new/full", {"background": True})
        self.assertIn("Backup already in progress", str(e.exception))

    def test_diagnostic_action_does_not_resolve_case(self):
        cid = self.st.case_new("nález", "MA spojení", "", {}, None, "HADS")
        engine._add_proposals(self.st, cid, [{"cause": "x", "proposals": [{"action": "logger_debug", "params": {"integration": "music_assistant", "minutes": 5}}]}],
                              None, "Claude")
        writer.META_GET, writer.META_SET = self.st.meta_get, self.st.meta_set
        pid = self.st.case(cid)["proposals"][0]["id"]
        engine.execute(self.st, self.st.proposal(pid), {"notify": False})
        c = self.st.case(cid)
        self.assertEqual(c["status"], "sbírá data")
        self.assertFalse(c["watch_until"])
        pend = json.loads(self.st.meta_get("logger_revert"))
        self.assertEqual(pend["homeassistant.components.music_assistant"]["case"], cid)


if __name__ == "__main__":
    unittest.main()


class V152(Base):
    def test_zha_toolkit_active_ping_only_single(self):
        from hads import selftest
        r = selftest.run_tool("zha_toolkit", {}, single=False)
        self.assertTrue(any(c["label"].startswith("Aktivní zkouška") and c["state"] == "skip" for c in r["checks"]))
        calls = {"n": 0}
        dev = {"ieee": "00:11:22:33:44:55:66:77", "available": True, "power_source": "Mains", "device_type": "Router",
               "lqi": 120, "user_given_name": "Zásuvka", "last_seen": "2026-11-28T10:00:00"}

        class W:
            def call(self, cmd, payload=None):
                calls["n"] += 1
                d = dict(dev)
                if calls["n"] > 2:
                    d["last_seen"] = "2026-11-28T10:00:05"
                return [d, {"ieee": "aa:aa:aa:aa:aa:aa:aa:aa", "device_type": "Coordinator", "available": True, "power_source": "Mains"}]
        orig = selftest.T.ws
        selftest.T.ws = lambda self: W()
        try:
            r = selftest.run_tool("zha_toolkit", {}, single=True)
        finally:
            selftest.T.ws = orig
        ping = next(c for c in r["checks"] if c["label"].startswith("Ping"))
        self.assertEqual(ping["state"], "pass", ping)
        self.assertEqual(POSTS[-1], ("/core/api/services/zha_toolkit/ieee_ping", {"ieee": dev["ieee"]}))

    def test_preview_diff_for_automation_and_ws(self):
        cfg = {"id": "a1", "alias": "Test", "triggers": [{"trigger": "state"}], "actions": [{"action": "light.turn_off"}]}
        R["/core/api/config/automation/config/a1"] = (200, cfg)
        a = actions.CATALOG["automation_update"]
        new = json.loads(json.dumps(cfg)); new["actions"][0]["continue_on_error"] = True
        txt = a.preview(a.validate({"id": "a1", "config": new}))
        self.assertIn('+   "continue_on_error": true', txt)
        w = actions.CATALOG["ws_admin"]
        txt = w.preview(w.validate({"type": "config/entity_registry/update", "payload": {"entity_id": "sensor.stary", "hidden_by": "user"}}))
        self.assertIn('"hidden_by": "user"', txt)
        h = actions.CATALOG["ha_service"]
        txt = h.preview(h.validate({"domain": "homeassistant", "service": "update_entity", "target": {"entity_id": "sensor.obyvak_teplota"}}))
        self.assertIn("nejde automaticky vrátit", txt)
