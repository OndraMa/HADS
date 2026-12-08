"""1.0.0: pripady, vzorce, Claude (falesne API), schvaleni, zaloha, provedeni, overeni, vraceni, navrat, oznameni.
Vse proti falesnemu Supervisoru/Core/WS/Anthropic na localhostu (NE skutecny HAOS)."""
import json, os, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(__file__))
import test_f1 as f1
from test_f1 import R, ok, WS_LOG
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import actions, ai, backup, context, engine, writer
from hads.store import Store

POSTS = []
PR = {}
_orig = f1.Fake.do_POST


def do_POST(self):
    if self.path.startswith(("/addons/", "/core/api/", "/backups", "/dns/", "/core/check", "/core/restart", "/resolution/")):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        POSTS.append((self.path, body))
        code, resp = PR.get(self.path, (200, {"result": "ok"}))
        return self._out(code, resp)
    return _orig(self)


f1.Fake.do_POST = do_POST

AI_RESP = {}


class FakeAI(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); AI_RESP["req"] = json.loads(self.rfile.read(n) or b"{}")
        AI_RESP["calls"] = AI_RESP.get("calls", 0) + 1
        AI_RESP["key"] = self.headers.get("x-api-key")
        body = AI_RESP["body"]
        if isinstance(body, list):  # vice odpovedi po sobe
            body = body.pop(0) if len(body) > 1 else body[0]
        raw = json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)


IEEE = "00:11:22:33:44:55:66:77"


def wait(fn, t=8):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return fn()


class V1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f1.F1.setUpClass.__func__(cls)
        cls.ai = ThreadingHTTPServer(("127.0.0.1", 0), FakeAI)
        threading.Thread(target=cls.ai.serve_forever, daemon=True).start()
        ai.API = f"http://127.0.0.1:{cls.ai.server_address[1]}/v1/messages"
        actions.WAIT["poll"] = 0.05
        backup.WAIT["poll"] = 0.01
        engine.WAIT["settle"] = 0
        cls.ws_orig = dict(cls.wsres)

    def setUp(self):
        f1.F1.setUp(self)
        POSTS.clear(); PR.clear(); WS_LOG.clear(); AI_RESP.clear()
        self.wsres.clear(); self.wsres.update(self.ws_orig)
        self.st = Store(os.path.join(tempfile.mkdtemp(), "v.db"))
        writer.AUDIT = self.st.audit
        states = [
            {"entity_id": "light.kuchyn_strop", "state": "unavailable", "last_changed": "2026-11-25T10:00:00",
             "attributes": {"friendly_name": "Kuchyň strop"}},
            {"entity_id": "sensor.obyvak_teplota", "state": "21.5", "attributes": {"friendly_name": "Obývák teplota"}},
            {"entity_id": "sensor.stary", "state": "unavailable", "attributes": {"restored": True, "friendly_name": "Starý senzor"}},
            {"entity_id": "switch.cerpadlo", "state": "unavailable", "attributes": {"friendly_name": "Čerpadlo"}},
        ]
        R["/core/api/states"] = (200, states)
        R["/core/api/config"] = (200, {"version": "1", "components": ["zha", "zha_toolkit", "shelly"]})
        self.wsres.update({
            "config/entity_registry/list": [
                {"entity_id": "light.kuchyn_strop", "platform": "zha", "device_id": "dev1", "config_entry_id": "zhaentry01"},
                {"entity_id": "sensor.obyvak_teplota", "platform": "zha", "device_id": "dev2", "config_entry_id": "zhaentry01"},
                {"entity_id": "sensor.stary", "platform": "old", "device_id": None, "config_entry_id": None},
                {"entity_id": "switch.cerpadlo", "platform": "shelly", "device_id": "dev3", "config_entry_id": "shellyent1"}],
            "config/device_registry/list": [
                {"id": "dev1", "name": "Strop kuchyň", "identifiers": [["zha", IEEE]], "area_id": "kuchyn"},
                {"id": "dev2", "name": "Teploměr"}, {"id": "dev3", "name": "Shelly čerpadlo"}],
            "config_entries/get": [{"entry_id": "zhaentry01", "domain": "zha", "title": "ZHA", "state": "loaded"},
                                   {"entry_id": "shellyent1", "domain": "shelly", "title": "Shelly čerpadlo", "state": "setup_retry",
                                    "reason": "timeout"}],
            "config/area_registry/list": [{"area_id": "kuchyn", "name": "Kuchyně"}],
            "zha/devices": [{"ieee": IEEE, "device_reg_id": "dev1", "name": "Strop kuchyň", "available": False,
                             "power_source": "Mains", "lqi": 80, "last_seen": "2026-11-25T09:00:00"}],
            "config/entity_registry/update": {"ok": True}, "config/entity_registry/remove": None,
            "zha/devices/reconfigure": None, "repairs/ignore_issue": None,
        })
        R["/core/api/history/period/" + "x"] = (200, [])
        self.opts = {"notify": True}

    # ---- graf a hlaseni
    def test_match_czech(self):
        g = context.Graph()
        self.assertEqual(g.match("nesvítí světlo v kuchyni")[0], "light.kuchyn_strop")
        self.assertEqual(g.match("nejde čerpadlo")[0], "switch.cerpadlo")
        self.assertEqual(g.match("a v na"), [])

    def test_report_zigbee_mains(self):
        cid = engine.case_from_report(self.st, "nesvítí světlo v kuchyni", "Petr", {"ai_on_report": False})
        c = wait(lambda: (x := self.st.case(cid)) and x["status"] != "vyšetřuje se" and x)
        self.assertEqual(c["status"], "návrh připraven")
        self.assertIn("light.kuchyn_strop", c["subjects"]["entities"])
        self.assertIn("ZHA", c["sources_used"])
        acts = [p["action"] for p in c["proposals"]]
        self.assertEqual(acts, ["zha_ping", "zha_reconfigure"])
        self.assertIn("nekomunikuje", c["hypotheses"][0]["cause"])

    def test_report_integration_not_loaded(self):
        cid = engine.case_from_report(self.st, "nejde čerpadlo", "Petr", {"ai_on_report": False})
        c = wait(lambda: (x := self.st.case(cid)) and x["status"] != "vyšetřuje se" and x)
        self.assertEqual(c["proposals"][0]["action"], "integration_reload")
        self.assertIn("setup_retry", c["hypotheses"][0]["cause"])

    # ---- provedeni a overeni
    def _case_with(self, action, params):
        cid = self.st.case_new("hlášení", "t", "t", {}, None)
        self.st.case_set(cid, subjects={"entities": ["switch.cerpadlo"]})
        a = actions.CATALOG[action]
        pid = self.st.proposal_add(cid, "vzorec", action, params, a.describe(params), a.risk, a.reversible, a.backup, "", a.tool)
        return cid, pid

    def test_execute_verify_honest(self):
        self.wsres["config_entries/get"][1]["state"] = "loaded"
        cid, pid = self._case_with("integration_reload", {"entry_id": "shellyent1", "title": "Shelly"})
        engine.decide(self.st, pid, "approve", "Petr", self.opts)
        c = wait(lambda: (x := self.st.case(cid)) and x["status"] in ("vyřešeno", "nevyřešeno") and x)
        self.assertIn(("/core/api/config/config_entries/entry/shellyent1/reload", {}), POSTS)
        steps = {s["step"]: s for s in c["executions"][0]["steps"]}
        self.assertTrue(steps["ověření opravy"]["ok"])
        self.assertFalse(steps["funkční ověření případu"]["ok"])  # entita je stale unavailable -> nevyreseno
        self.assertEqual(c["status"], "nevyřešeno")
        R["/core/api/states"][1][3]["state"] = "on"
        cid2, pid2 = self._case_with("integration_reload", {"entry_id": "shellyent1", "title": "Shelly"})
        engine.decide(self.st, pid2, "approve", "Petr", self.opts)
        c2 = wait(lambda: (x := self.st.case(cid2)) and x["status"] in ("vyřešeno", "nevyřešeno") and x)
        self.assertEqual(c2["status"], "vyřešeno")
        self.assertTrue(c2["watch_until"])
        self.assertTrue(any(p[0].endswith("persistent_notification/create") for p in POSTS))

    def test_high_risk_needs_backup(self):
        cid, pid = self._case_with("entity_remove", {"entity_id": "sensor.stary"})
        engine.decide(self.st, pid, "approve", "Petr", self.opts)
        p = wait(lambda: (x := self.st.proposal(pid)) and x["status"] == "čeká na zálohu" and x)
        self.assertTrue(p)
        self.assertFalse(any(m["type"] == "config/entity_registry/remove" for m in WS_LOG))
        PR["/backups/new/partial"] = (200, {"result": "ok", "data": {"slug": "abc123"}})
        engine.decide(self.st, pid, "approve", "Petr", self.opts, allow_ha_backup=True)
        wait(lambda: self.st.proposal(pid)["status"].startswith("provedeno"))
        self.assertTrue(any(x[0] == "/backups/new/partial" for x in POSTS))
        self.assertTrue(any(m["type"] == "config/entity_registry/remove" and m["entity_id"] == "sensor.stary" for m in WS_LOG))

    def test_habs_backup(self):
        from hads import sources
        today = time.strftime("%Y-%m-%d")
        seq = [({"version": "3.4.7", "last_backup_date": "2026-01-01", "last_result": "ok", "last_action": "backup: staré", "last_action_ok": True}),
               ({"version": "3.4.7", "last_action": "backup: požadavek přijat, ověřuji podmínky", "last_action_ok": None}),
               ({"version": "3.4.7", "last_action": "backup: Local OK: HABS_Config.7z, 59 MB", "last_action_ok": True})]
        posted = []
        orig_s, orig_p = sources.habs_status, writer.post_url
        sources.habs_status = lambda addons: (seq.pop(0) if len(seq) > 1 else seq[0], {"slug": "local_habs"}, "http://local-habs:8098")
        writer.post_url = lambda url, body=None, timeout=30: posted.append(url) or {"ok": True}
        try:
            r = backup.habs_backup({})
            self.assertTrue(r["ok"], r)
            self.assertIn("Local OK", r["detail"])
            self.assertEqual(posted, ["http://local-habs:8098/api/backup"])
            posted.clear()
            sources.habs_status = lambda addons: ({"last_backup_date": today, "last_result": "ok", "last_archive": "A.7z",
                                                  "last_finished": today + "T03:31"}, {"slug": "local_habs"}, "http://x:8098")
            r = backup.habs_backup({})
            self.assertTrue(r["ok"]); self.assertIn("jeden archiv denně", r["detail"]); self.assertFalse(posted)
            sources.habs_status = lambda addons: ({"safety_paused": True, "safety_message": "ruční zásah"}, {"slug": "local_habs"}, "http://x:8098")
            self.assertFalse(backup.habs_backup({})["ok"])
        finally:
            sources.habs_status, writer.post_url = orig_s, orig_p
        with self.assertRaises(writer.Refused):
            writer.post_url("http://evil.example/api/delete")

    def test_entry_finding_case(self):
        inc = {"key": "entry:shellyent1", "title": "Integrace Shelly se nenačetla", "severity": "medium", "what": "x",
               "evidence": {"entry_id": "shellyent1", "domain": "shelly", "title": "Shelly čerpadlo", "state": "setup_retry", "reason": "timeout"},
               "status": "open", "ignored": False}
        cid = engine.case_from_incident(self.st, inc, self.opts, background=False)
        c = self.st.case(cid)
        self.assertEqual(c["proposals"][0]["action"], "integration_reload")
        self.assertIn("switch.cerpadlo", c["subjects"]["entities"])
        self.assertIn("setup_retry", c["hypotheses"][0]["cause"])
        self.assertEqual(sum(1 for h in c["hypotheses"] if "setup_retry" in h["cause"]), 1)  # bez duplicit

    def test_repair_reauth_and_statistics(self):
        from hads import patterns
        h = patterns.diagnose_incident({"key": "repair:homeassistant:config_entry_reauth_icloud", "title": "t",
                                        "evidence": {"domain": "homeassistant", "key": "config_entry_reauth", "issue_id": "config_entry_reauth_icloud",
                                                     "placeholders": {"name": "petr@example.cz"}}})
        self.assertIn("přihlásit", h[0]["cause"]); self.assertFalse(h[0]["proposals"])
        g = context.Graph()
        h = patterns.diagnose_incident({"key": "repair:spook:orphaned_statistics", "title": "t",
                                        "evidence": {"domain": "spook", "key": "recorder_orphaned_statistics", "issue_id": "x",
                                                     "placeholders": {"entities": "- sensor.hads4_score\n- sensor.obyvak_teplota"}}}, g)
        self.assertEqual(h[0]["proposals"][0]["params"]["statistic_ids"], ["sensor.hads4_score"])  # existujici entitu nemaze
        with self.assertRaises(ValueError):
            actions.CATALOG["statistics_clear"].validate({"statistic_ids": ["sensor.obyvak_teplota"]}, g)

    def test_inspector_ma_404_correlation(self):
        from hads import patterns
        inc = {"key": "inspector:abc", "title": "t", "evidence": {"name": "Kuchyně NFC rádio", "entity_id": "automation.kuchyne_radio",
               "signals": ["automation.kuchyne_radio – error: There is nothing to play here"]}}
        log = ["2026-11-26 08:05:12 WARNING [music_assistant] Radio station 'http://icecast1.play.cz:8000/cro132aac' not found: (Server returned 404 Not Found)"]
        h = patterns.diagnose_incident(inc, None, {"ma_log": log})
        self.assertTrue(any("404" in x["cause"] for x in h))
        self.assertTrue(any("icecast1.play.cz" in " ".join(x["manual"]) for x in h))

    def test_inspector_schema2(self):
        from hads import sources
        rep = {"schema_version": 2, "summary": {"items_with_issues": 2}, "automations": {
            "automation.dita": {"entity_id": "automation.dita", "friendly_name": "Dita ohřívač", "enabled": False, "status": "disabled",
                                "config_id": "175786", "issue_count": 1, "trace": None, "compatibility_issues": [], "targets": [],
                                "entities": [{"id": "switch.dita_zasuvka", "status": "missing", "kind": "entity"},
                                             {"id": "sensor.t", "status": "ok", "kind": "entity"}]},
            "automation.radio": {"entity_id": "automation.radio", "friendly_name": "Kuchyně rádio", "enabled": True, "status": "enabled",
                                 "config_id": "1757", "issue_count": 1, "entities": [], "targets": [], "compatibility_issues": [],
                                 "trace": {"error": "There is nothing to play here", "template_errors": []}},
            "automation.ok": {"entity_id": "automation.ok", "friendly_name": "OK", "enabled": True, "issue_count": 0, "entities": [],
                              "targets": [], "compatibility_issues": [], "trace": {"error": None}}}, "scripts": {}}
        f = sources.inspector_findings(rep)
        self.assertEqual(len(f), 2)
        dita = next(x for x in f if "Dita" in x["title"])
        self.assertIn("switch.dita_zasuvka (missing)", dita["what"])
        self.assertEqual(dita["evidence"]["id"], "175786")
        from hads import patterns
        radio = next(x for x in f if "rádio" in x["title"])
        h = patterns.diagnose_incident(dict(radio, status="open"), None,
                                       {"ma_log": ["WARNING Radio station 'http://icecast1.play.cz:8000/cro132aac' not found (404 Not Found)"]})
        self.assertTrue(any("404" in x["cause"] for x in h))

    def test_hadocs_incidents_and_scan(self):
        from hads import sources
        f = sources.hadocs_findings({"incidents": [{"incident_id": "i1", "title": "Integration issue: icloud", "severity": "warning",
                                                    "root_cause": "Reauthentication required", "affected_entities": ["device_tracker.x"],
                                                    "recommendation": "Re-authenticate iCloud"}], "recommendations": []},
                                    {"running": False, "exit_code": 1, "error": None}, ["INFO ok", "ERROR PermissionError: /share/hadocs"])
        self.assertEqual([x["key"] for x in f], ["hadocs:scan_failed"])  # sken selhal -> incidenty jsou stara data
        import datetime as d
        ok = sources.hadocs_findings({"incidents": [{"incident_id": "i1", "title": "Integration issue: icloud", "severity": "warning",
                                                     "root_cause": "Reauthentication required"}]},
                                     {"running": False, "exit_code": 0, "finished_at": d.datetime.now(d.timezone.utc).isoformat()})
        self.assertEqual(ok[0]["severity"], "low")
        self.assertIn("Reauthentication", ok[0]["what"])
        scan = next(x for x in f if x["key"] == "hadocs:scan_failed")
        self.assertIn("PermissionError", scan["what"])

    def test_traceback_exception_line(self):
        from hads import logsum
        s = logsum.summarize("2026 ERROR [x] Job failed\nTraceback (most recent call last):\n  File \"a\", line 1\nValueError: bad value\n")
        self.assertEqual(s["errors"], 1)
        self.assertIn("ValueError: bad value", s["top"][0]["example"])

    def test_watchman_report_parse(self):
        from hads import sources
        txt = """-== Missing 4 entity(ies) from 177 found in your config:
| Entity ID          | State   | Location
| lovelace.lovelace  | missing | 📄 .storage/lovelace.lovelace:4
| light.is_on        | missing | 📄 automations.yaml:21,2157
| logger.log         | missing | 📄 wc-v15310x-laskakit-esp32s3.yaml:51
| switch.dita_zasuvka | missing | 📄 automations.yaml:300
"""
        rows = sources.watchman_rows(txt, {"logger": {"log"}})
        self.assertEqual(len(rows), 4)
        real = [r["entity_id"] for r in rows if not r["false_positive"]]
        self.assertEqual(real, ["switch.dita_zasuvka"])
        f = sources.watchman_findings(rows, time.time())
        self.assertEqual({x["key"] for x in f}, {"watchman_missing:switch.dita_zasuvka", "watchman:false_positives"})

    def test_zha_stale_split(self):
        from hads import core
        s, d = core.s_zha([{"name": "Relé", "available": False, "last_seen": "2025-10-01T00:00:00"},
                           {"name": "Zvonek", "available": False, "last_seen": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())},
                           {"name": "OK", "available": True}])
        self.assertEqual(d["unavailable"], ["Zvonek"])
        self.assertEqual(d["stale"][0]["name"], "Relé")

    def test_case_autoclose_when_gone(self):
        f = {"key": "entity:switch.cerpadlo", "title": "x", "severity": "high", "what": "x", "evidence": {}, "hint": ""}
        self.st.sync_incidents(1, [f])
        engine.after_run(self.st, self.opts)
        cid = self.st.case_for_incident("entity:switch.cerpadlo")
        self.st.sync_incidents(2, [])
        engine.after_run(self.st, self.opts)
        self.assertNotEqual(self.st.case(cid)["status"], "zavřeno")  # jedna kontrola bez nalezu nestaci
        self.st.sync_incidents(3, [], now=time.time() - 3 * 3600)  # pryc uz 3 h
        with self.st._conn() as c:
            c.execute("UPDATE incidents SET recovered_at=?", (time.time() - 3 * 3600,))
        engine.after_run(self.st, self.opts)
        self.assertEqual(self.st.case(cid)["status"], "zavřeno")
        self.st.sync_incidents(4, [f])  # zavada se vratila
        engine.after_run(self.st, self.opts)
        c = self.st.case(cid)
        self.assertNotEqual(c["status"], "zavřeno")
        self.assertIn("vrátila", c["report"] or "")

    def test_coverage_keeps_unread(self):
        from hads import findings
        cov = findings.coverage([{"key": "states", "state": "ok"}, {"key": "repairs", "state": "timeout"},
                                 {"key": "tool_data", "state": "ok", "detail": {"hadocs_error": "x"}}])
        self.assertTrue(cov("entity:a.b"))
        self.assertFalse(cov("repair:x:y"))
        self.assertFalse(cov("hadocs:abc"))
        self.st.sync_incidents(1, [{"key": "repair:x:y", "title": "t", "severity": "high", "what": "", "evidence": {}, "hint": ""}])
        self.st.sync_incidents(2, [], covered=cov)
        self.assertEqual(self.st.incidents()[0]["status"], "open")

    def test_writer_refuses(self):
        with self.assertRaises(writer.Refused):
            writer.post("/core/api/services/homeassistant/restart")
        self.assertFalse(POSTS)
        self.assertEqual(self.st.audit_list()[0]["what"], "odmítnuto")

    def test_rollback_entity_enable(self):
        self.wsres["config/entity_registry/list"][2]["disabled_by"] = "user"
        cid, pid = self._case_with("entity_enable", {"entity_id": "sensor.stary"})
        engine.decide(self.st, pid, "approve", "Petr", self.opts)
        c = wait(lambda: (x := self.st.case(cid)) and x["executions"] and x["executions"][0]["state"] != "probíhá" and x)
        xid = c["executions"][0]["id"]
        engine.rollback(self.st, xid, "Petr")
        ups = [m for m in WS_LOG if m["type"] == "config/entity_registry/update"]
        self.assertEqual(ups[0]["disabled_by"], None)
        self.assertEqual(ups[-1]["disabled_by"], "user")
        self.assertEqual(self.st.proposal(pid)["status"], "vráceno")

    def test_manual_and_reject(self):
        cid, pid = self._case_with("integration_reload", {"entry_id": "shellyent1"})
        self.assertEqual(engine.decide(self.st, pid, "manual", "Petr", self.opts), "ručně")
        self.assertEqual(self.st.case(cid)["status"], "ruční zásah")
        with self.assertRaises(ValueError):
            engine.decide(self.st, pid, "approve", "Petr", self.opts)
        self.assertFalse(POSTS)

    # ---- Claude
    def test_ai_validation_and_cost(self):
        AI_RESP["body"] = {"model": "claude-sonnet-5-5", "usage": {"input_tokens": 10000, "output_tokens": 1000,
                                                                   "server_tool_use": {"web_search_requests": 2}},
                           "content": [{"type": "web_search_tool_result", "content": [{"url": "https://github.com/home-assistant/core/issues/1"}]},
                                       {"type": "text", "text": json.dumps({
                                           "cause": "Shelly ztratil Wi-Fi", "confidence": "střední", "because": ["setup_retry: timeout"],
                                           "proposals": [{"action": "integration_reload", "params": {"entry_id": "shellyent1"}, "why": "x"},
                                                         {"action": "rm_rf", "params": {}, "why": "zlo"}],
                                           "manual": ["zkontroluj Wi-Fi"], "verify": "stav loaded"})}]}
        cid = engine.case_from_report(self.st, "nejde čerpadlo", "Petr", {"ai_on_report": True, "ai_api_key": "sk-test", "ai_monthly_limit_usd": 5})
        c = wait(lambda: (x := self.st.case(cid)) and x["ai"] and x)
        self.assertEqual(AI_RESP.get("key"), "sk-test", c["ai"])
        self.assertEqual(c["ai"]["cause"], "Shelly ztratil Wi-Fi")
        self.assertIn("https://github.com/home-assistant/core/issues/1", c["ai"]["sources"])
        self.assertTrue(any("rm_rf" in r for r in c["ai"]["rejected"]))
        self.assertEqual(len([p for p in c["proposals"] if p["action"] == "integration_reload"]), 1)  # duplicita s vzorcem se nepřidá
        spent, n = self.st.ai_spent_month()
        self.assertEqual(n, 1)
        self.assertAlmostEqual(spent, 10000 / 1e6 * 3 + 1000 / 1e6 * 15 + 2 * 0.01, places=5)
        self.assertNotIn("sk-test", json.dumps(c))

    def test_ai_limit(self):
        self.st.ai_add(None, "m", 4.99, {})
        cid = self.st.case_new("hlášení", "t", "t", {}, None)
        self.st.case_set(cid, evidence=[], hypotheses=[], subjects={})
        AI_RESP["body"] = {"content": []}
        engine.run_ai(self.st, cid, {"ai_api_key": "k", "ai_monthly_limit_usd": 5})
        self.assertIn("limit", self.st.case(cid)["ai"]["error"])
        self.assertNotIn("calls", AI_RESP)

    def test_ai_no_key(self):
        cid = self.st.case_new("hlášení", "t", "t", {}, None)
        self.st.case_set(cid, evidence=[], hypotheses=[], subjects={})
        engine.run_ai(self.st, cid, {})
        self.assertIn("klíč", self.st.case(cid)["ai"]["error"])

    # ---- po kontrole
    def test_after_run_case_and_recurrence(self):
        self.st.sync_incidents(1, [{"key": "entity:switch.cerpadlo", "title": "Nedostupné čerpadlo", "severity": "high",
                                    "what": "x", "evidence": {}, "hint": ""}])
        engine.after_run(self.st, self.opts)
        cid = self.st.case_for_incident("entity:switch.cerpadlo")
        self.assertTrue(cid)
        c = self.st.case(cid)
        self.assertEqual(c["proposals"][0]["action"], "integration_reload")
        self.assertTrue(any(p[0].endswith("persistent_notification/create") for p in POSTS))
        now = time.time()
        self.st.case_set(cid, status="vyřešeno", resolved_at=now - 3600, watch_until=now + 3600)
        self.st.sync_incidents(2, [{"key": "entity:switch.cerpadlo", "title": "x", "severity": "high", "what": "x", "evidence": {}, "hint": ""}])
        engine.after_run(self.st, self.opts)
        self.assertEqual(self.st.case(cid)["status"], "nevyřešeno")

    def test_automation_update_snapshot_and_rollback(self):
        old = {"id": "a1", "alias": "Světlo", "triggers": [{"trigger": "state"}], "actions": []}
        R["/core/api/config/automation/config/a1"] = (200, old)
        new = dict(old, alias="Světlo opraveno")
        a = actions.CATALOG["automation_update"]
        p = a.validate({"id": "a1", "config": new})
        snap = a.snapshot(p)
        a.execute(p)
        ok_, _ = a.verify(p)
        self.assertFalse(ok_)  # falesne API vraci starou konfiguraci -> HADS to pozna
        a.rollback(p, snap)
        bodies = [b for path, b in POSTS if path == "/core/api/config/automation/config/a1"]
        self.assertEqual(bodies[0]["alias"], "Světlo opraveno")
        self.assertEqual(bodies[-1]["alias"], "Světlo")
        with self.assertRaises(ValueError):
            a.validate({"id": "a1", "config": {"alias": "bez triggeru"}})


class V1Http(unittest.TestCase):
    setUpClass = classmethod(V1.setUpClass.__func__)
    setUp = V1.setUp

    def test_routes(self):
        import http.client
        from hads import main
        os.environ["HADS_DATA"] = tempfile.mkdtemp()
        with open(os.environ["HADS_OPTIONS"], "w") as f:
            json.dump({"ai_on_report": False}, f)
        main.APP = main.App(); main.APP.allowed = {"127.0.0.1"}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def req(method, path, body=None, csrf=None):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
            c.request(method, path, json.dumps(body) if body is not None else None,
                      {"X-HADS-CSRF": csrf or main.APP.csrf, "Content-Type": "application/json"})
            r = c.getresponse(); return r.status, json.loads(r.read() or b"{}")
        try:
            self.assertEqual(req("POST", "/api/report", {"text": "nesvítí světlo v kuchyni"}, "zly")[0], 403)
            self.assertEqual(req("POST", "/api/report", {"text": "x"})[0], 400)
            s, j = req("POST", "/api/report", {"text": "nesvítí světlo v kuchyni"})
            self.assertEqual(s, 202)
            cid = j["case_id"]
            c = wait(lambda: (x := req("GET", "/api/cases")[1]["cases"]) and x[0]["status"] != "vyšetřuje se" and x[0])
            self.assertEqual(c["id"], cid)
            self.assertFalse(req("GET", "/api/cases")[1]["ai"]["configured"])
            self.assertEqual(req("POST", "/api/proposals/decide", {"id": 9999, "decision": "approve"})[0], 404)
            pid = c["proposals"][0]["id"]
            self.assertEqual(req("POST", "/api/proposals/decide", {"id": pid, "decision": "nevim"})[0], 400)
            self.assertEqual(req("POST", "/api/proposals/decide", {"id": pid, "decision": "reject"})[0], 200)
            self.assertTrue(req("GET", "/api/audit")[1]["audit"])
            self.assertEqual(req("POST", "/api/cases/close", {"id": cid})[0], 200)
        finally:
            srv.shutdown()


class V1Rebuild(unittest.TestCase):
    setUpClass = classmethod(V1.setUpClass.__func__)
    setUp = V1.setUp

    def test_rebuild_and_version(self):
        cid = engine.case_from_report(self.st, "nejde čerpadlo", "Petr", {"ai_on_report": False})
        wait(lambda: self.st.case(cid)["status"] != "vyšetřuje se")
        self.st.proposal_add(cid, "vzorec", "zha_ping", {"ieee": IEEE}, "staré", "low", 1, 0, "", "x")
        engine.rebuild_case(self.st, cid, self.opts, background=False)
        acts = [p["action"] for p in self.st.case(cid)["proposals"]]
        self.assertEqual(acts, ["integration_reload"])
        self.st.meta_set("engine_version", "0")
        engine.after_run(self.st, self.opts)
        from hads import VERSION
        self.assertEqual(self.st.meta_get("engine_version"), VERSION)


class V1Orchestra(unittest.TestCase):
    setUpClass = classmethod(V1.setUpClass.__func__)
    setUp = V1.setUp

    def test_reauth_domain_and_merge(self):
        from hads import core
        _, d = core.s_repairs({"issues": [{"domain": "homeassistant", "issue_id": "config_entry_reauth_icloud_01KABCDEFGHIJKLMNOPQRSTUV",
                                           "translation_key": "config_entry_reauth", "translation_placeholders": {"name": "petr@x.cz"}}]})
        i = d["issues"][0]
        self.assertEqual((i["issue_domain"], i["entry_id"]), ("icloud", "01KABCDEFGHIJKLMNOPQRSTUV"))
        self.st.sync_incidents(1, [
            {"key": "repair:homeassistant:config_entry_reauth_icloud_01K", "title": "Integrace icloud vyžaduje nové přihlášení",
             "severity": "high", "what": "x", "evidence": dict(i), "hint": ""}])
        engine.after_run(self.st, self.opts)
        host = self.st.case_for_incident("repair:homeassistant:config_entry_reauth_icloud_01K")
        self.assertIn("icloud", self.st.case(host)["subjects"]["tags"])
        self.st.sync_incidents(2, [
            {"key": "repair:homeassistant:config_entry_reauth_icloud_01K", "title": "x", "severity": "high", "what": "x", "evidence": dict(i), "hint": ""},
            {"key": "hadocs:abc", "title": "HADocs: Integration issue: icloud", "severity": "medium", "what": "icloud",
             "evidence": {"source": "HADocs", "affected_integrations": ["icloud"]}, "hint": ""}])
        engine.after_run(self.st, self.opts)
        self.assertIsNone(self.st.case_for_incident("hadocs:abc"))
        rel = self.st.case(host)["subjects"]["related"]
        self.assertEqual(rel[0]["key"], "hadocs:abc")

    def test_inspector_device_not_responding(self):
        from hads import patterns
        g = context.Graph()
        inc = {"key": "inspector:x", "title": "t", "evidence": {"name": "Vypnout všechna světla", "enabled": True,
               "problems": {"entities": [], "trace_error": "Failed to send request: device did not respond",
                            "refs": ["light.kuchyn_strop", "sensor.obyvak_teplota"]}, "signals": []}}
        h = patterns.diagnose_incident(inc, g, {})
        self.assertIn("Strop kuchyň", h[0]["cause"])


class V1Disabled(unittest.TestCase):
    setUpClass = classmethod(V1.setUpClass.__func__)
    setUp = V1.setUp

    def test_disabled_device_report_and_zha(self):
        from hads import core
        self.wsres["config/device_registry/list"].append(
            {"id": "b65abc8d49c33d16065677293826b075", "name": "SONOFF S60ZBTPF", "name_by_user": "Zvonek zásuvka", "disabled_by": "user"})
        cid = engine.case_from_report(self.st, "Nefunguje zvonek zásuvka, nejde zapnout", "Petr", {"ai_on_report": False})
        c = wait(lambda: (x := self.st.case(cid)) and x["status"] != "vyšetřuje se" and x)
        self.assertIn("zakázané", c["hypotheses"][0]["cause"])
        self.assertEqual(c["proposals"][0]["action"], "device_enable")
        s, d = core.s_zha([{"name": "SONOFF", "user_given_name": "Zvonek zásuvka", "available": False,
                            "device_reg_id": "b65abc8d49c33d16065677293826b075"}], {"b65abc8d49c33d16065677293826b075"})
        self.assertEqual(d["unavailable"], [])
        self.assertIn("zakázaných přeskočeno", s)


class V1Timeline(unittest.TestCase):
    def test_parse_when(self):
        import datetime as dt
        now = dt.datetime(2026, 11, 27, 7, 59)
        s, e = context.parse_when("Včera kolem 19:11 až 19:13 se na HomePodu vypnulo rádio", now)
        self.assertEqual((s, e), (dt.datetime(2026, 11, 26, 19, 11), dt.datetime(2026, 11, 26, 19, 13)))
        s, _ = context.parse_when("v 22:30 zhaslo světlo", now)
        self.assertEqual(s.date(), dt.date(2026, 11, 26))  # cas v budoucnu bez "dnes" = vcera
        self.assertIsNone(context.parse_when("nesvítí světlo", now))

    def test_airplay_drop_diagnosis(self):
        from hads import patterns
        tl = {"history": {"media_player.homepod": [{"t": "19:12:13", "s": "playing", "title": "Express FM"},
                                                   {"t": "19:13:30", "s": "idle", "title": "Express FM"}]},
              "logbook": [{"t": "19:12:13", "entity": "script.radio_express", "state": "on", "by": "automation.homepod_ovladac", "by_name": "HomePod ovladač"},
                          {"t": "19:13:30", "entity": "media_player.homepod", "state": "idle", "by": None}],
              "ma_window": ["2026-11-26 19:12:07.987 WARNING (MainThread) [music_assistant.streams.audio] ICY radio stream reconnect produced no data (1/25): Cannot connect to host icecast8.play.cz:80 ssl:default [Timeout while contacting DNS servers]",
                            "2026-11-26 19:13:30.292 WARNING (MainThread) [music_assistant.AirPlay] Homepod stopped answering native AirPlay 2 control keepalives; the stream has ended."],
              "ma_all": ["2026-11-25 20:30:54.173 x RTSP channel failed", "2026-11-26 19:13:30.292 Homepod stopped answering native AirPlay 2"]}
        h = patterns.diagnose_timeline(tl)
        self.assertIn("výpadek spojení", h[0]["cause"])
        self.assertTrue(any("DNS" in b for b in h[0]["because"]))
        self.assertTrue(any("2 dní" in b for b in h[0]["because"]))
        tl["ma_window"] = []
        tl["logbook"].append({"t": "19:13:29", "entity": "automation.kuchyne_homepod_off", "state": None, "msg": "triggered", "by": "x", "by_name": "Kuchyně off"})
        h = patterns.diagnose_timeline(tl)
        self.assertIn("zastavil Home Assistant", h[0]["cause"])
