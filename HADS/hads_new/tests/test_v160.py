"""1.6.0: univerzalni rozpoznani zarizeni z hlaseni (bez znalosti konkretniho zarizeni predem)."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))
from home_fixture import Home, NOW
from hads import resolver


def top(text, when_changed=None, **kw):
    r = resolver.Resolver(Home(), kw.get("aliases"))
    res = r.resolve(text, when_changed)
    return res, (res["candidates"][0] if res["candidates"] else None)


CASES = [
    ("Dnes cca 19:57 se samovolně vyplo rádio jako HomePod kde běžel Music Assistant", "d_homepod"),
    ("nesvítí světlo v kuchyni na stropě", "d_kstrop"),
    ("senzor obsazenosti na wc pořád ukazuje obsazeno", "d_wc"),
    ("Karlin iPhone ukazuje že není doma", "d_karla"),
    ("teploměr v ložnici se neaktualizuje", "d_tloz"),
    ("e-ink displej nezobrazuje počasí", "d_eink"),
    ("zásuvka u pračky vypadává", "d_pracka"),
    ("lampa v ložnici nejde zapnout", "d_lamp"),
    ("venkovní teploměr ukazuje nesmysl", "d_venku"),
    ("nový senzor přítomnosti co jsem přidal včera je nedostupný", "d_new"),
    ("teplota v koupelně", "d_tkoup"),
    ("led pásek v kuchyni bliká", "d_kled"),
    ("nefunguje zvonek zásuvka", "d_zvonek"),
]


class V160Resolve(unittest.TestCase):
    def test_real_reports(self):
        bad = []
        for text, want in CASES:
            res, c = top(text)
            if not c or c["id"] != want or res["confidence"] not in ("vysoká", "střední"):
                bad.append((text, want, c and c["id"], res["confidence"], [(x["id"], x["score"]) for x in res["candidates"][:3]]))
        self.assertEqual(bad, [])

    def test_service_devices_never_win(self):
        for text, _ in CASES:
            res, c = top(text)
            self.assertNotIn(c["id"], ("d_ha", "d_ma", "d_sm"), text)

    def test_ambiguous_gives_candidates(self):
        res, c = top("světlo nefunguje")
        self.assertEqual(res["confidence"], "nízká")
        self.assertGreaterEqual(len(res["candidates"]), 3)
        self.assertTrue(all(x["why"] for x in res["candidates"]))

    def test_time_window_breaks_tie(self):
        res, c = top("světlo se samo zhaslo", {"light.lampa_loznice"})
        self.assertEqual(c["id"], "d_lamp")
        self.assertIn("v nahlášeném čase změnila stav", c["why"])

    def test_alias_from_voice_assistant(self):
        res, c = top("nefunguje lustr nad linkou", aliases={"light.kuchyn_strop": ["lustr nad linkou"]})
        self.assertEqual(c["id"], "d_kstrop")
        self.assertIn("alias", " ".join(c["why"]))

    def test_device_added_tomorrow_works_without_code(self):
        h = Home()
        h.devices["d_x"] = {"id": "d_x", "name": "Shelly Plug S Gen3", "name_by_user": "Zásuvka akvárium", "area_id": "obyvak",
                            "manufacturer": "Shelly", "model": "S3PL", "created_at": NOW - 3600}
        h.entities["switch.zasuvka_akvarium"] = {"entity_id": "switch.zasuvka_akvarium", "device_id": "d_x", "platform": "shelly",
                                                 "created_at": NOW - 3600}
        h.states["switch.zasuvka_akvarium"] = {"entity_id": "switch.zasuvka_akvarium", "state": "unavailable",
                                               "attributes": {"friendly_name": "Zásuvka akvárium"}}
        res = resolver.Resolver(h).resolve("zásuvka u akvária je offline")
        self.assertEqual(res["candidates"][0]["id"], "d_x")
        self.assertEqual(res["confidence"], "vysoká")

    def test_subject_entities_prefer_matching_primary(self):
        r = resolver.Resolver(Home())
        c = r.resolve("teploměr v ložnici se neaktualizuje")["candidates"][0]
        ents = r.subject_entities(c, "teploměr v ložnici se neaktualizuje")
        self.assertEqual(ents[0], "sensor.teplomer_loznice_temperature")


if __name__ == "__main__":
    unittest.main()


from hads import patterns, engine


class V160Timeline(unittest.TestCase):
    def tl(self, seq, lb=(), targets=None):
        return {"history": {"light.lampa_loznice": seq}, "logbook": list(lb), "targets": targets or {},
                "reported": ["21:10:00", "21:10:00"], "window": ["01.12. 21:00", "21:15"]}

    def test_dropout_with_gap(self):
        h = patterns.diagnose_state_timeline(self.tl([{"t": "21:00:00", "s": "on"}, {"t": "21:09:50", "s": "unavailable"},
                                                      {"t": "21:11:20", "s": "off"}]), ["light.lampa_loznice"], {"light.lampa_loznice": "Lampa"})
        self.assertIn("přestal komunikovat", h[0]["cause"])
        self.assertIn("90 s", h[0]["cause"])

    def test_change_by_automation(self):
        h = patterns.diagnose_state_timeline(self.tl([{"t": "21:00:00", "s": "on"}, {"t": "21:10:02", "s": "off"}],
                                                     [{"t": "21:10:02", "entity": "light.lampa_loznice", "state": "off",
                                                       "by": "automation.vecer_zhasnout", "by_name": "Večer zhasnout"}]),
                                             ["light.lampa_loznice"])
        self.assertIn("Večer zhasnout", h[0]["cause"])
        self.assertEqual(h[0]["confidence"], "vysoká")

    def test_change_without_command(self):
        h = patterns.diagnose_state_timeline(self.tl([{"t": "21:00:00", "s": "on"}, {"t": "21:10:05", "s": "off"}]), ["light.lampa_loznice"])
        self.assertIn("bez příkazu z Home Assistantu", h[0]["cause"])

    def test_no_change_says_ha_does_not_know(self):
        h = patterns.diagnose_state_timeline(self.tl([{"t": "20:55:00", "s": "on"}]), ["light.lampa_loznice"])
        self.assertIn("nezměnil", h[0]["cause"])

    def test_ha_restart(self):
        h = patterns.diagnose_state_timeline(self.tl([{"t": "21:00:00", "s": "on"}, {"t": "21:10:00", "s": "unavailable"},
                                                      {"t": "21:11:00", "s": "on"}],
                                                     [{"t": "21:09:58", "entity": "", "msg": "stopped"}]), ["light.lampa_loznice"])
        self.assertIn("restartu Home Assistantu", h[0]["cause"])

    def test_addon_for_platform_word_boundary(self):
        class G: addons = [{"slug": "prometheus", "name": "Prometheus"}, {"slug": "45df7312_zigbee2mqtt", "name": "Zigbee2MQTT"}]
        self.assertIsNone(engine.addon_for_platforms(G(), ["met"]))
        self.assertEqual(engine.addon_for_platforms(G(), ["mqtt"]), "45df7312_zigbee2mqtt")


import json
import test_v1 as v1
from test_v1 import AI_RESP, wait


class V160Flow(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def test_pinned_device_rebuild(self):
        cid = engine.case_from_report(self.st, "něco tu blbne", "Petr", {"ai_on_report": False})
        c = wait(lambda: (x := self.st.case(cid)) and x["status"] != "vyšetřuje se" and x)
        self.assertEqual(c["subjects"]["entities"], [])
        self.assertFalse(c["subjects"]["resolution"].get("chosen"))
        subj = dict(c["subjects"]); subj["pinned"] = {"kind": "device", "id": "dev3"}
        self.st.case_set(cid, subjects=subj)
        engine.rebuild_case(self.st, cid, {"ai_on_report": False}, background=False)
        c = self.st.case(cid)
        self.assertEqual(c["subjects"]["entities"], ["switch.cerpadlo"])
        self.assertTrue(c["subjects"]["resolution"]["pinned"])
        self.assertEqual(c["subjects"]["pinned"], {"kind": "device", "id": "dev3"})
        self.assertIn("integration_reload", [p["action"] for p in c["proposals"]])

    def test_claude_picks_when_unsure(self):
        AI_RESP["body"] = {"model": "claude-sonnet-5-5", "usage": {"input_tokens": 500, "output_tokens": 20},
                           "content": [{"type": "text", "text": json.dumps({"pick": 0, "why": "teplota"})}]}
        cid = engine.case_from_report(self.st, "čidlo blbne", "Petr",
                                      {"ai_on_report": True, "ai_api_key": "sk-test", "ai_monthly_limit_usd": 5})
        c = wait(lambda: (x := self.st.case(cid)) and x["status"] != "vyšetřuje se" and x.get("ai") and x)
        res = c["subjects"]["resolution"]
        self.assertEqual(res["chosen"]["by"], "Claude")
        self.assertTrue(c["subjects"]["entities"])


from hads import generic, actions
from test_v1 import R
from test_f1 import ok


class V161Backup(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp

    def base(self, log):
        R["/backups"] = ok({"backups": [{"date": "2026-12-03T03:00:00", "type": "partial", "name": "HABS", "size": 50}]})
        R["/host/info"] = ok({"disk_free": 12.5, "disk_used": 14, "total": 29})
        R["/jobs/info"] = ok({"jobs": []})
        R["/supervisor/logs"] = (200, log)

    def test_verdict_from_supervisor_log(self):
        self.base("2026-12-03 07:10:00 INFO (MainThread) [supervisor.backups.manager] Creating new full backup with slug abc\n"
                  "2026-12-03 07:31:12 ERROR (MainThread) [supervisor.backups.manager] Backup abc error: Can't backup add-on d5369777_music_assistant_beta\n")
        d = generic.backup_diag()
        self.assertEqual(d["plnych"], 0)
        kind, why = generic.backup_verdict(d)
        self.assertEqual(kind, "chyba")
        self.assertIn("music_assistant_beta", why)

    def test_verdict_removed_by_retention(self):
        self.base("2026-12-03 08:00:00 INFO (MainThread) [supervisor.backups.manager] Removing backup abc\n")
        self.assertEqual(generic.backup_verdict(generic.backup_diag())[0], "smazána")

    def test_verify_job_gone_reports_reason(self):
        self.base("2026-12-03 07:31:12 ERROR (MainThread) [supervisor.backups.manager] Backup abc error: No space left on device\n")
        generic.BackupFull._job = "deadbeef"   # /jobs/deadbeef -> 404 (Supervisor ulohu uklidil)
        import hads.generic as gm
        t = gm.time.time
        try:
            clock = [t()]
            def fake_sleep(s): clock[0] += s
            gm.time.time = lambda: clock[0]; gm.time.sleep = fake_sleep
            okk, msg = actions.CATALOG["backup_full"].verify({"exclude_database": False})
        finally:
            gm.time.time = t
            import time as _t; gm.time.sleep = _t.sleep
        self.assertFalse(okk)
        self.assertIn("došlo místo", msg)

    def test_incident_case_explains_failure(self):
        self.base("2026-12-03 07:31:12 ERROR (MainThread) [supervisor.backups.manager] Backup abc error: Can't backup add-on core_x\n")
        from hads import patterns
        inc = {"key": "sup:no_current_backup:system", "evidence": {}, "title": "x"}
        h = patterns.diagnose_incident(inc, None, {"zalohy": generic.backup_diag()})
        self.assertIn("nevznikla", h[0]["cause"])
        self.assertIn("core_x", h[0]["cause"])


class V163Socket(unittest.TestCase):
    def test_socket_then_fallback(self):
        import socketserver, tempfile, threading, urllib.request
        from http.server import BaseHTTPRequestHandler
        from hads import suptransport
        d = tempfile.mkdtemp(); sp = os.path.join(d, "s.sock"); hits = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def address_string(self): return "unix"
            def do_GET(self):
                hits.append(self.path); b = b'{"result":"ok","data":{}}'
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): pass
        srv = S(sp, H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        old = {k: os.environ.get(k) for k in ("SUPERVISOR_SOCKET", "HADS_SUPERVISOR_URL")}
        try:
            os.environ["SUPERVISOR_SOCKET"] = sp; os.environ.pop("HADS_SUPERVISOR_URL", None)
            suptransport._state.update(mode=None, why="")
            op = urllib.request.build_opener(suptransport.SupervisorHandler)
            self.assertEqual(op.open("http://supervisor/supervisor/info", timeout=5).status, 200)
            self.assertEqual(suptransport.mode(), "socket")
            self.assertIn("/supervisor/info", hits)
            srv.shutdown(); srv.server_close(); os.remove(sp)
            with self.assertRaises(Exception):
                op.open("http://supervisor/supervisor/info", timeout=2)
            self.assertEqual(suptransport.mode(), "tcp")
        finally:
            for k, v in old.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
            suptransport._state.update(mode=None, why="")
