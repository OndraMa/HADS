"""1.4.3: opravy z prvniho ostreho provozu."""
import json, os, sys, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(__file__))
import test_v1 as v1
from test_v1 import R, WS_LOG, PR, POSTS
from hads import actions, findings, patterns, sources, context


class V143(unittest.TestCase):
    def test_memory_hysteresis(self):
        f = lambda mem, held=(): [x["key"] for x in findings.derive([], {"mem_available_mib": mem, "mem_total_mib": 1841}, held)]
        self.assertIn("sys:low_memory", f(296))
        self.assertNotIn("sys:low_memory", f(320))
        self.assertIn("sys:low_memory", f(320, {"sys:low_memory"}))   # drzi se, dokud nevyskoci nad 380
        self.assertNotIn("sys:low_memory", f(400, {"sys:low_memory"}))

    def test_inspector_stale_and_grouped(self):
        def it(i, ents):
            return {"config_id": str(i), "friendly_name": f"A{i}", "entity_id": f"automation.a{i}", "issue_count": 1, "enabled": True,
                    "entities": [{"id": e, "status": s, "kind": "entity"} for e, s in ents]}
        rep = {"schema_version": 2, "automations": {str(i): it(i, [("media_player.homepod", "unavailable")]) for i in range(4)}, "scripts": {}}
        rep["automations"]["9"] = it(9, [("switch.dita", "missing")])
        f = sources.inspector_findings(rep, {"media_player.homepod": {"s": "unavailable"}})
        keys = sorted(x["key"] for x in f)
        self.assertIn("inspector_unavail:media_player.homepod", keys)
        self.assertEqual(len([k for k in keys if k.startswith("inspector:")]), 1)  # jen Dita
        f = sources.inspector_findings(rep, {"media_player.homepod": {"s": "idle"}})  # Inspector ma stary snimek
        self.assertEqual([x["key"] for x in f], [f"inspector:{sources.h8('9')}"])

    def test_spook_did_you_mean_and_public_www(self):
        txt = "- `person.petr_x` (did you mean `person.petr`?) Přítomnost /config/automation/edit/1795765119684 automation.pritomnost"
        h = patterns.diagnose_incident({"key": "repair:spook:x", "title": "t", "evidence": {"domain": "spook", "key": "automation_unknown_entity_references",
                                        "issue_id": "automation_unknown_entity_references_x", "placeholders": {"entities": txt}}})
        p = h[0]["proposals"][0]
        self.assertEqual((p["action"], p["params"]["id"], p["params"]["old"], p["params"]["new"]),
                         ("automation_replace_entity", "1795765119684", "person.petr_x", "person.petr"))
        h = patterns.diagnose_incident({"key": "repair:spook:y", "title": "t", "evidence": {"domain": "spook", "key": "lovelace_public_www_files",
                                        "issue_id": "lovelace_public_www_files_gpt", "placeholders": {"files": "- `/local/gpt_audit/latest_diagnostics.json`"}}})
        self.assertEqual(h[0]["proposals"][0]["action"], "file_delete")
        self.assertIn("BEZ přihlášení", h[0]["cause"])
        a = actions.CATALOG["file_delete"]
        self.assertEqual(a.validate(h[0]["proposals"][0]["params"])["paths"], ["www/gpt_audit/latest_diagnostics.json"])
        for bad in ("custom_components/x/__init__.py", "www/../secrets.yaml", "/config/secrets.yaml"):
            with self.assertRaises(ValueError):
                a.validate({"paths": [bad]})

    def test_wyoming_phone_satellite(self):
        h = patterns.diagnose_incident({"key": "entry:01M2", "title": "t", "evidence": {"entry_id": "01M2", "domain": "wyoming", "title": "Petrův iPhone",
                                        "state": "setup_retry", "reason": "Unable to connect to 192.168.0.113:10700."}}, None, {"addon_slugs": set()})
        self.assertIn("satelit", h[0]["cause"])
        self.assertTrue(any("očekávané" in m for m in h[0]["manual"]))

    def test_addon_stop_shows_name(self):
        a = actions.CATALOG["addon_stop"]
        self.assertIn("Studio Code Server", a.describe(a.validate({"slug": "a0d7b954_vscode", "name": "Studio Code Server"})))


FILES = {}
FS_CALLS = []


class FakeHaMcp(BaseHTTPRequestHandler):
    """HA-MCP v rezimu vyhledavani nastroju: souborove nastroje jen pres proxy ha_call_*_tool."""
    def log_message(self, *a): pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); msg = json.loads(self.rfile.read(n))
        m, i = msg.get("method"), msg.get("id")
        if i is None:
            self.send_response(202); self.send_header("Content-Length", "0"); self.end_headers(); return
        px = {"type": "object", "properties": {"name": {"type": "string"}, "arguments": {"type": "object"}}, "required": ["name"]}
        if m == "initialize":
            res = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "ha-mcp", "version": "9.3.0"}}
        elif m == "tools/list":
            res = {"tools": [{"name": "ha_search_tools", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object"}}] +
                   [{"name": f"ha_call_{k}_tool", "inputSchema": px} for k in ("read", "write", "delete")]}
        elif m == "tools/call":
            name, a = msg["params"]["name"], msg["params"]["arguments"]
            inner, args = a["name"], a["arguments"]
            FS_CALLS.append((name, inner, args.get("path")))
            path = args["path"]
            if inner == "ha_read_file":
                out = {"success": True, "content": FILES[path]} if path in FILES else {"success": False, "error": "File not found"}
            elif inner == "ha_delete_file":
                out = {"success": FILES.pop(path, None) is not None}
            elif inner == "ha_write_file":
                FILES[path] = args["content"]; out = {"success": True}
            res = {"content": [{"type": "text", "text": json.dumps(out)}], "isError": not out.get("success")}
        raw = json.dumps({"jsonrpc": "2.0", "id": i, "result": res}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)


class V144Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeHaMcp)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    def test_file_delete_via_proxy_and_rollback(self):
        from hads import collector, writer
        log = []
        writer.AUDIT = lambda w, d: log.append((w, d))
        FILES.clear(); FILES["www/gpt_audit/a.json"] = '{"tajne": 1}'; FILES["www/gpt_audit/b.md"] = "# report"
        orig = collector.options
        collector.options = lambda: {"ha_mcp_url": f"http://127.0.0.1:{self.srv.server_address[1]}/private_x"}
        try:
            a = actions.CATALOG["file_delete"]
            p = a.validate({"paths": ["/local/gpt_audit/a.json", "www/gpt_audit/b.md"]})
            snap = a.snapshot(p)
            self.assertEqual(set(snap["files"]), {"www/gpt_audit/a.json", "www/gpt_audit/b.md"})
            a.execute(p)
            self.assertEqual(FILES, {})
            self.assertTrue(a.verify(p)[0])
            a.rollback(p, snap)
            self.assertEqual(FILES["www/gpt_audit/a.json"], '{"tajne": 1}')
            self.assertTrue(all(c[0].startswith("ha_call_") for c in FS_CALLS))
            self.assertTrue(any(w == "zásah (HA-MCP)" for w, _ in log))
            with self.assertRaises(writer.Refused):
                writer.mcp_audit("ha_delete_file", "custom_components/x/manifest.json")
        finally:
            collector.options = orig


class V144Reauth(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def _flow(self, schema):
        self.wsres["config_entries/flow/progress"] = [{"flow_id": "f1", "handler": "icloud", "context": {"source": "reauth", "entry_id": "shellyent1"}}]
        R["/core/api/config/config_entries/flow/f1"] = (200, {"type": "form", "flow_id": "f1", "step_id": "reauth_confirm", "data_schema": schema})
        PR["/core/api/config/config_entries/flow/f1"] = (200, {"type": "abort", "reason": "reauth_successful"})

    def test_reauth_submits_only_without_secrets(self):
        a = actions.CATALOG["integration_reauth"]
        p = a.validate({"entry_id": "shellyent1"})
        self._flow([])
        self.assertIn("reauth_successful", a.execute(p))
        self.assertEqual(POSTS[-1], ("/core/api/config/config_entries/flow/f1", {}))
        POSTS.clear()
        self._flow([{"name": "password", "type": "string", "required": True}])
        with self.assertRaises(ValueError) as e:
            a.execute(p)
        self.assertIn("nezadává", str(e.exception))
        self.assertEqual(POSTS, [])


if __name__ == "__main__":
    unittest.main()


class V143Live(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def tearDown(self):
        if hasattr(v1.V1, "tearDown"):
            v1.V1.tearDown(self)

    def test_repair_ignore_gone(self):
        self.wsres["repairs/list_issues"] = {"issues": []}
        a = actions.CATALOG["repair_ignore"]
        with self.assertRaises(ValueError) as e:
            a.execute(a.validate({"domain": "spook", "issue_id": "x"}))
        self.assertIn("není co skrýt", str(e.exception))
        self.assertFalse(any(m.get("type") == "repairs/ignore_issue" for m in WS_LOG if isinstance(m, dict)))
        self.wsres["repairs/list_issues"] = {"issues": [{"domain": "spook", "issue_id": "x"}]}
        a.execute(a.validate({"domain": "spook", "issue_id": "x"}))

    def test_rebuild_report_keeps_devices_and_time(self):
        from hads import engine
        seen = {}
        orig = engine.build_case
        engine.build_case = lambda *a, **k: seen.update(k)
        try:
            cid = self.st.case_new("hlášení", "t", "Včera v 19:11 nesvítí strop kuchyň", {}, None, "Petr")
            self.st.case_set(cid, status="nevyřešeno")
            engine.rebuild_case(self.st, cid, {}, background=False)
        finally:
            engine.build_case = orig
        self.assertIsNotNone(seen.get("when"))
        self.assertEqual([d["id"] for d in seen.get("devices")], ["dev1"])


class V145(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_undo_reject(self):
        from hads import engine
        cid = self.st.case_new("nález", "t", "", {}, None, "HADS")
        engine._add_proposals(self.st, cid, [{"cause": "x", "proposals": [{"action": "integration_reload", "params": {"entry_id": "shellyent1"}, "why": "x"}]}],
                              context.Graph(), "vzorec")
        pid = self.st.case(cid)["proposals"][0]["id"]
        engine.decide(self.st, pid, "reject", "Petr", {})
        self.assertEqual(self.st.proposal(pid)["status"], "zamítnuto")
        engine.decide(self.st, pid, "undo", "Petr", {})
        self.assertEqual(self.st.proposal(pid)["status"], "navrženo")
        with self.assertRaises(ValueError):
            engine.decide(self.st, pid, "undo", "Petr", {})

    def test_log_window_finding_does_not_fake_recurrence(self):
        from hads import engine
        now = time.time()
        f = {"key": "ma:airplay_drops:Homepod", "title": "t", "severity": "medium", "what": "w", "hint": "",
             "evidence": {"player": "Homepod", "events": ["2026-11-26 19:13"], "last_event_ts": now - 20 * 3600}}
        self.st.sync_incidents(1, [f], now=now - 100)
        cid = self.st.case_new("nález", "t", "", {}, f["key"], "HADS")
        self.st.case_set(cid, status="vyřešeno", resolved_at=now - 500, watch_until=now + 7 * 86400)
        self.st.sync_incidents(2, [f], now=now)  # nalez stale "visi" kvuli starym udalostem
        engine.after_run(self.st, {"notify": False})
        self.assertEqual(self.st.case(cid)["status"], "vyřešeno")
        f["evidence"]["last_event_ts"] = now  # novy vypadek po oprave
        self.st.sync_incidents(3, [f], now=now + 10)
        engine.after_run(self.st, {"notify": False})
        self.assertEqual(self.st.case(cid)["status"], "nevyřešeno")


class V145b(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_resolved_outside_hads(self):
        from hads import engine
        now = time.time()
        k = "repair:homeassistant:config_entry_reauth_icloud_01M3YPDWQT97FNZEXMMSP4NMX4"
        f = {"key": k, "title": "t", "severity": "high", "what": "w", "hint": "", "evidence": {}}
        self.st.sync_incidents(1, [f], now=now - 3000)
        cid = self.st.case_new("nález", "t", "", {}, k, "HADS")
        engine._add_proposals(self.st, cid, [{"cause": "x", "proposals": [{"action": "integration_reload", "params": {"entry_id": "shellyent1"}, "why": "x"}]}],
                              context.Graph(), "vzorec")
        self.st.case_set(cid, status="návrh připraven")
        self.st.sync_incidents(2, [], now=now - 1500)  # hlaseni zmizelo (Petr to opravil v HA)
        pid = self.st.case(cid)["proposals"][0]["id"]
        with self.assertRaises(ValueError) as e:
            engine.decide(self.st, pid, "approve", "Petr", {})
        self.assertIn("neprojevuje", str(e.exception))
        inc = next(i for i in self.st.incidents() if i["key"] == k)
        self.assertAlmostEqual(engine.auto_close_at(self.st.case(cid), inc), now - 1500 + 20 * 60, delta=2)
        engine.after_run(self.st, {"notify": False})  # 25 min klidu > 20 min
        self.assertEqual(self.st.case(cid)["status"], "zavřeno")


class V147Export(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_export_read_only_and_masked(self):
        from hads import export
        k = "repair:homeassistant:x"
        self.st.sync_incidents(1, [{"key": k, "title": "Reauth", "severity": "high", "what": "token=abc123secretvalue",
                                    "hint": "", "evidence": {"url": "http://host:9583/private_SECRETPATH123/mcp"}}])
        cid = self.st.case_new("hlášení", "Zkouška", "nejde světlo", {"entities": ["light.kuchyn_strop"]}, k, "Petr")
        self.st.case_set(cid, status="bez návrhu", ai={"cause": "Wi-Fi", "confidence": "nízká", "_meta": {"usd": 0.1}, "sources": ["https://x.y"]})
        snap = (len(self.st.audit_list(1000)), json.dumps(self.st.cases(), default=str), json.dumps(self.st.incidents(), default=str))
        txt = export.build(self.st, {"ai_api_key": "sk-ant-api03-SECRETKEY", "ai_model": "claude-sonnet-5-5", "ai_monthly_limit_usd": 5})
        self.assertIn("#%d [bez návrhu] Zkouška" % cid, txt)
        self.assertIn("příčina (Claude", txt)
        self.assertIn("[high] " + k, txt)
        for secret in ("SECRETKEY", "abc123secretvalue", "SECRETPATH123"):
            self.assertNotIn(secret, txt)
        self.assertEqual(snap, (len(self.st.audit_list(1000)), json.dumps(self.st.cases(), default=str), json.dumps(self.st.incidents(), default=str)))


class V148Trace(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_continue_on_error_action(self):
        cfg = {"id": "1769165740909", "alias": "Dveře", "triggers": [{"trigger": "state"}],
               "actions": [{"choose": [{"sequence": []}, {"sequence": []},
                                       {"sequence": [{"delay": 1}, {}, {}, {}, {"action": "light.turn_off", "target": {"area_id": ["chodba"]}}, {"action": "media_player.media_stop"}]}]}]}
        R["/core/api/config/automation/config/1769165740909"] = (200, cfg)
        a = actions.CATALOG["automation_continue_on_error"]
        p = a.validate({"id": "1769165740909", "path": "action/0/choose/2/sequence/4"})
        self.assertTrue(p["config"]["actions"][0]["choose"][2]["sequence"][4]["continue_on_error"])
        self.assertNotIn("continue_on_error", p["config"]["actions"][0]["choose"][2]["sequence"][5])
        self.assertIn("light.turn_off", a.describe(p))
        with self.assertRaises(ValueError):
            a.validate({"id": "1769165740909", "path": "action/0/choose/9/sequence/4"})

    def test_stale_trace_error_and_proposal(self):
        ev = {"id": "1754169929589", "kind": "automations", "name": "Vypnout všechna světla", "enabled": True,
              "problems": {"trace_error": "Failed to send request: device did not respond", "entities": [], "refs": []}, "signals": []}
        inc = {"key": "inspector:x", "title": "t", "evidence": ev}
        h = patterns.diagnose_incident(inc, None, {"trace": {"runs": 2, "error_runs": 1, "last_error": "2026-11-05T19:41:03+00:00", "age_h": 530, "later_ok": False}})
        self.assertIn("stará", h[0]["cause"])
        self.assertEqual(h[0]["proposals"], [])
        h = patterns.diagnose_incident(inc, None, {"trace": {"runs": 5, "error_runs": 1, "last_error": "2026-11-27T14:31:01+00:00", "age_h": 1.3,
                                                             "later_ok": False, "failed": [{"path": "action/0/choose/2/sequence/4", "call": "light.turn_off", "target": {}}]}})
        self.assertEqual(h[0]["proposals"][0]["action"], "automation_continue_on_error")


class V148Migrate(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_false_reopen_restored(self):
        from hads import engine
        now = time.time()
        f = {"key": "ma:airplay_drops:Homepod", "title": "t", "severity": "medium", "what": "w", "hint": "",
             "evidence": {"last_event_ts": now - 20 * 3600}}
        self.st.sync_incidents(1, [f], now=now)
        cid = self.st.case_new("nález", "t", "", {}, f["key"], "HADS")
        self.st.case_set(cid, status="nevyřešeno", resolved_at=now - 1800,
                         report="Oprava: x\nVýsledek: ověřeno, funguje\nZávada se během sledování vrátila – oprava nepomohla.")
        self.st.meta_set("engine_version", "1.4.4")
        engine.after_run(self.st, {"notify": False})
        c = self.st.case(cid)
        self.assertEqual(c["status"], "vyřešeno")
        self.assertIn("chybné", c["report"])
        self.assertGreater(c["watch_until"], now + 6 * 86400)


class V149(unittest.TestCase):
    def test_stale_trace_item_disappears(self):
        it = {"config_id": "1754169929589", "friendly_name": "Vypnout", "entity_id": "automation.v", "issue_count": 1, "enabled": True,
              "entities": [{"id": "light.a", "status": "ok", "kind": "entity"}], "trace": {"error": "Failed to send request: device did not respond"}}
        rep = {"schema_version": 2, "automations": {"1": it}, "scripts": {}}
        f = sources.inspector_findings(rep, {"light.a": {"s": "on"}}, lambda oid: (530.0, False, 1762371663.0))
        self.assertEqual(f, [])
        f = sources.inspector_findings(rep, {"light.a": {"s": "on"}}, lambda oid: (1.0, False, 1795800000.0))
        self.assertEqual(f[0]["evidence"]["last_event_ts"], 1795800000.0)

    def test_many_unavailable_grouped_by_reauth_entry(self):
        class G:
            states = {f"sensor.karla_{i}": {"state": "unavailable"} for i in range(8)}
            states.update({"binary_sensor.remote_ui": {"state": "unavailable"}, "light.x": {"state": "on"}})
            repairs = [{"issue_id": "config_entry_reauth_icloud_E1", "translation_key": "config_entry_reauth", "entry_id": "E1"}]
            def entry_of(self, e):
                return {"entry_id": "E1", "domain": "icloud", "title": "petrjanosova", "state": "loaded"} if "karla" in e else \
                       {"entry_id": "C", "domain": "cloud", "title": "Cloud", "state": "loaded"}
        h = patterns.diagnose_incident({"key": "entities:many_unavailable", "title": "t", "evidence": {"count": 9}}, G(), {})
        self.assertIn("8 z 9", h[0]["cause"])
        self.assertIn("přihlášení", h[0]["cause"])
        self.assertEqual(h[0]["proposals"], [])


class V150(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_writer_options_only_boot(self):
        from hads import writer
        with self.assertRaises(writer.Refused):
            writer.post("/addons/core_configurator/options", {"boot": "manual", "options": {"x": 1}})
        with self.assertRaises(writer.Refused):
            writer.post("/addons/core_configurator/options", {"options": {}})

    def test_mobile_app_sensor_proposes_disable(self):
        it = {"entity_id": "sensor.karla_iphone_current_pace", "state": "unavailable", "since": "2026-11-28T07:26:06+00:00",
              "platform": "mobile_app", "in_registry": True, "device": {"id": "d", "name": "Karla- iPhone", "entities": 30, "unavailable_entities": 2}}
        h = patterns.diagnose([it])
        self.assertEqual([p["action"] for p in h[0]["proposals"]], ["entity_disable", "entity_hide"])
        it["device"]["unavailable_entities"] = 30  # telefon je cely offline -> to neni vec jednoho senzoru
        self.assertNotIn("entity_disable", [p["action"] for x in patterns.diagnose([it]) for p in x["proposals"]])

    def test_disable_and_hide_actions(self):
        for name, field, val in (("entity_disable", "disabled_by", "user"), ("entity_hide", "hidden_by", "user")):
            a = actions.CATALOG[name]
            p = a.validate({"entity_id": "sensor.karla_iphone_current_pace"})
            a.execute(p)
            sent = [m for m in WS_LOG if isinstance(m, dict) and m.get("type") == "config/entity_registry/update"][-1]
            self.assertEqual(sent.get(field), val)
