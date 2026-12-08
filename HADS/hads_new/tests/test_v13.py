"""1.3.0: nove opravy (DNS, Music Assistant, restart, stop aplikace, odebrani integrace/ZHA zarizeni, nahrada entity)
proti falesnemu Supervisoru, HA a Music Assistant (NE skutecny HAOS)."""
import base64, hashlib, json, os, socket, struct, sys, threading, time, unittest
sys.path.insert(0, os.path.dirname(__file__))
import test_v1 as v1
from test_v1 import POSTS, PR, R, ok, WS_LOG, wait

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import actions, engine, patterns, sources, writer, maclient

MA_LOG = []
MA_STATE = {"mode": "auto"}


def fake_ma():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5)

    def send(c, obj):
        p = json.dumps(obj).encode(); h = bytes([0x81])
        h += bytes([len(p)]) if len(p) < 126 else bytes([126]) + struct.pack(">H", len(p))
        c.sendall(h + p)

    def recv(c):
        b0, b1 = c.recv(2); ln = b1 & 0x7F
        if ln == 126: ln = struct.unpack(">H", c.recv(2))[0]
        mask = c.recv(4); d = b""
        while len(d) < ln: d += c.recv(ln - len(d))
        return json.loads(bytes(x ^ mask[i % 4] for i, x in enumerate(d)))

    def handle(c):
        try:
            buf = b""
            while b"\r\n\r\n" not in buf: buf += c.recv(4096)
            key = [l.split(": ")[1] for l in buf.decode().split("\r\n") if l.lower().startswith("sec-websocket-key")][0]
            acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode())
            send(c, {"server_version": "2.11.0b11", "schema_version": 28})
            authed = False
            while True:
                m = recv(c); MA_LOG.append(m)
                mid, cmd, a = m["message_id"], m["command"], m.get("args") or {}
                if cmd == "auth":
                    authed = a.get("token") == "ma-token"
                    send(c, {"message_id": mid, "result": {"authenticated": True}} if authed else {"message_id": mid, "error_code": 20, "details": "Invalid token"})
                    continue
                if not authed:
                    send(c, {"message_id": mid, "error_code": 20, "details": "auth required"}); continue
                send(c, {"event": "player_updated", "data": {}})  # udalost mezi tim
                if cmd == "config/players":
                    send(c, {"message_id": mid, "result": [{"player_id": "ap123", "name": "Homepod", "provider": "airplay"}]})
                elif cmd == "config/players/get_entries":
                    send(c, {"message_id": mid, "result": [{"key": "ap123||protocol||streaming_mode", "value": None, "default_value": "auto",
                                                            "options": [{"value": v, "title": v} for v in ("auto", "ap2_ptp", "ap2_ntp", "raop")]}]})
                elif cmd == "config/players/get":  # skutecne ulozene hodnoty (jako MA: get_entries vraci jen definice)
                    send(c, {"message_id": mid, "result": {"player_id": a["player_id"], "values": {
                        "ap123||protocol||streaming_mode": {"key": "ap123||protocol||streaming_mode", "value": MA_STATE["mode"]}}}})
                elif cmd == "config/players/save":
                    MA_STATE["mode"] = list(a["values"].values())[0]
                    send(c, {"message_id": mid, "result": {"player_id": a["player_id"]}})
                else:
                    send(c, {"message_id": mid, "error_code": 999, "details": "unknown"})
        except Exception:
            pass
        finally:
            c.close()

    def loop():
        while True:
            c, _ = srv.accept(); threading.Thread(target=handle, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv.getsockname()[1]


class V13(unittest.TestCase):
    pass
    setUp = v1.V1.setUp

    @classmethod
    def setUpClass(cls):
        v1.V1.setUpClass.__func__(cls)
        cls.ma_port = fake_ma()

    def test_writer_allowlists(self):
        for p in ("/dns/options", "/core/check", "/core/restart", "/addons/a0d7b954_vscode/stop", "/core/api/services/zha/remove"):
            self.assertTrue(writer._allowed(p, writer.SUP_ALLOW + writer.CORE_ALLOW), p)
        self.assertTrue(writer._allowed("/core/api/config/config_entries/entry/01KHAYAC8TPW0YVKWQW18V6JDY", writer.DELETE_ALLOW))
        with self.assertRaises(writer.Refused):
            writer.delete("/core/api/states/light.x")
        with self.assertRaises(writer.Refused):
            writer.post("/host/reboot")

    def test_dns_fallback(self):
        R["/dns/info"] = ok({"servers": [], "locals": ["dns://192.168.0.1"]})
        a = actions.CATALOG["dns_fallback"]
        p = a.validate({})
        snap = a.snapshot(p)
        a.execute(p)
        self.assertIn(("/dns/options", {"servers": ["dns://1.1.1.1", "dns://9.9.9.9"]}), POSTS)
        a.rollback(p, snap)
        self.assertEqual(POSTS[-1], ("/dns/options", {"servers": []}))
        with self.assertRaises(ValueError):
            a.validate({"servers": ["http://evil"]})

    def test_ma_streaming_mode_roundtrip(self):
        from hads import collector
        opts = {"music_assistant_token": "ma-token", "music_assistant_url": f"ws://127.0.0.1:{self.ma_port}/ws"}
        orig = collector.options
        collector.options = lambda: opts
        MA_STATE["mode"] = "auto"
        try:
            a = actions.CATALOG["ma_streaming_mode"]
            p = a.validate({"player": "Homepod", "mode": "ap2_ntp"})
            snap = a.snapshot(p)
            self.assertEqual(snap["value"], "auto")
            a.execute(p)
            self.assertEqual(MA_STATE["mode"], "ap2_ntp")
            self.assertTrue(a.verify(p)[0])
            a.rollback(p, snap)
            self.assertEqual(MA_STATE["mode"], "auto")
            with self.assertRaises(ValueError):
                a.snapshot(a.validate({"player": "Homepod", "mode": "ap2_compat"}))  # nenabizi
            collector.options = lambda: dict(opts, music_assistant_token="spatny")
            with self.assertRaises(maclient.MAError):
                a.snapshot(p)
        finally:
            collector.options = orig
        self.assertNotIn("ma-token", json.dumps(self.st.audit_list()))

    def test_ma_log_findings(self):
        now = time.time()
        ts = lambda h: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - h * 3600))
        log = "\n".join([f"{ts(h)}.100 WARNING (MainThread) [music_assistant.AirPlay] Homepod stopped answering native AirPlay 2 control keepalives; the stream has ended."
                         for h in (2, 30, 70)] + [f"{ts(h)}.1 WARNING x Cannot connect to host icecast8.play.cz:80 ssl:default [Timeout while contacting DNS servers]" for h in (1, 3, 5)])
        R["/addons/d5_music_assistant/logs"] = (200, log)
        f, data = sources.ma_log_findings([{"slug": "d5_music_assistant", "name": "Music Assistant", "state": "started"}])
        keys = {x["key"] for x in f}
        self.assertEqual(keys, {"ma:airplay_drops:Homepod", "net:dns_failures"})
        h = patterns.diagnose_incident(next(x for x in f if x["key"].startswith("ma:")), None, {"ma_token": True, "dns_24h": 3})
        self.assertEqual(h[0]["proposals"][0]["action"], "ma_streaming_mode")
        h = patterns.diagnose_incident(next(x for x in f if x["key"] == "net:dns_failures"), None, {})
        self.assertEqual(h[0]["proposals"][0]["action"], "dns_fallback")

    def test_orphan_integration_and_restart_and_stale(self):
        inc = {"key": "entry:01KHAYAC8TPW0YVKWQW18V6JDY", "title": "t", "evidence": {"entry_id": "01KHAYAC8TPW0YVKWQW18V6JDY", "domain": "wyoming",
               "title": "piper", "state": "setup_retry", "reason": "Unable to connect to core-piper:10200."}}
        h = patterns.diagnose_incident(inc, None, {"addon_slugs": {"core_configurator"}})
        self.assertEqual(h[0]["proposals"][0]["action"], "integration_remove")
        h = patterns.diagnose_incident(inc, None, {"addon_slugs": {"core_piper"}})
        self.assertEqual(h[0]["proposals"][0]["action"], "integration_reload")
        h = patterns.diagnose_incident({"key": "repair:marketplace:restart_required_x", "title": "t",
                                        "evidence": {"domain": "marketplace", "key": "restart_required", "issue_id": "restart_required_x"}})
        self.assertEqual(h[0]["proposals"][0]["action"], "core_restart")
        h = patterns.diagnose_incident({"key": "zha:stale", "title": "t", "evidence": {"stale": [{"name": "Relé", "days": 405, "ieee": "00:11:22:33:44:55:66:88"}]}})
        self.assertEqual(h[0]["proposals"][0]["action"], "zha_remove")
        h = patterns.diagnose_incident({"key": "sys:low_memory", "title": "t", "evidence": {"mem_available_mib": 250, "top_apps": [
            {"slug": "d5_music_assistant_beta", "name": "MA", "mem_mib": 226}, {"slug": "a0d7b954_vscode", "name": "Studio Code Server", "mem_mib": 108}]}})
        self.assertEqual([p["params"]["slug"] for p in h[0]["proposals"]], ["a0d7b954_vscode"])

    def test_core_restart_refuses_bad_config(self):
        PR["/core/check"] = (200, {"result": "error", "message": "Invalid config for automation"})
        with self.assertRaises(RuntimeError):
            actions.CATALOG["core_restart"].execute({"reason": ""})
        self.assertFalse(any(p[0] == "/core/restart" for p in POSTS))

    def test_integration_remove_delete_and_backup_flag(self):
        a = actions.CATALOG["integration_remove"]
        self.assertTrue(a.backup)
        deleted = []
        orig = writer.delete
        writer.delete = lambda path, timeout=60: deleted.append(path) or {}
        try:
            a.execute({"entry_id": "shellyent1"})
        finally:
            writer.delete = orig
        self.assertEqual(deleted, ["/core/api/config/config_entries/entry/shellyent1"])

    def test_automation_replace_entity(self):
        old = {"id": "175786", "alias": "Dita ohřívač", "triggers": [{"trigger": "time_pattern", "minutes": "/30"}],
               "actions": [{"action": "switch.toggle", "target": {"entity_id": "switch.dita_zasuvka"}},
                           {"action": "switch.turn_off", "target": {"entity_id": "switch.dita_zasuvka_led"}}]}
        R["/core/api/config/automation/config/175786"] = (200, old)
        R["/core/api/states"][1].append({"entity_id": "switch.nabijecka_zasuvka", "state": "off", "attributes": {}})
        from hads import context
        g = context.Graph()
        a = actions.CATALOG["automation_replace_entity"]
        p = a.validate({"id": "175786", "old": "switch.dita_zasuvka", "new": "switch.nabijecka_zasuvka"}, g)
        self.assertEqual(p["count"], 1)  # switch.dita_zasuvka_led se nemeni
        acts = p["config"]["actions"]
        self.assertEqual(acts[0]["target"]["entity_id"], "switch.nabijecka_zasuvka")
        self.assertEqual(acts[1]["target"]["entity_id"], "switch.dita_zasuvka_led")
        with self.assertRaises(ValueError):
            a.validate({"id": "175786", "old": "switch.dita_zasuvka", "new": "switch.neexistuje"}, g)


class V13Devices(unittest.TestCase):
    def test_dratek_and_esphome_findings(self):
        ctx = {"ent_reg": {
            "sensor.dratek_posledni_prenos": {"p": "dratek_eink", "d": "dk1"},
            "binary_sensor.cenovka_kuchyn_pripojeni": {"p": "dratek_eink", "d": "dk2"},
            "sensor.cenovka_kuchyn_baterie": {"p": "dratek_eink", "d": "dk2"},
            "sensor.wc_vzdalenost": {"p": "esphome", "d": "es1"}, "sensor.wc_wifi": {"p": "esphome", "d": "es1", "c": "diagnostic"},
            "update.wc_firmware": {"p": "esphome", "d": "es1", "c": "config"},
            "sensor.eink_teplota": {"p": "esphome", "d": "es2"}},
            "dev_reg": {"dk2": {"n": "Cenovka kuchyň"}, "es1": {"n": "WC senzor", "e": ["entWC"], "sw": "2026.11.0"}, "es2": {"n": "E-ink počasí"}},
            "states_min": {
                "sensor.dratek_posledni_prenos": {"s": "failed", "a": {"chyba": "BLE timeout while writing"}},
                "binary_sensor.cenovka_kuchyn_pripojeni": {"s": "off", "lc": "2026-11-26T10:00", "a": {"device_class": "connectivity"}},
                "sensor.cenovka_kuchyn_baterie": {"s": "12", "a": {"device_class": "battery"}},
                "sensor.wc_vzdalenost": {"s": "unavailable", "lc": "2026-11-27T01:00"}, "sensor.wc_wifi": {"s": "unavailable"},
                "update.wc_firmware": {"s": "on", "a": {"installed_version": "2025.10.0", "latest_version": "2026.11.1"}},
                "sensor.eink_teplota": {"s": "21.5"}}}
        f, info = sources.dratek_findings(ctx)
        self.assertEqual(sorted(x["key"].split(":")[1] for x in f), ["battery", "last_job", "offline"])
        h = patterns.diagnose_incident(next(x for x in f if "last_job" in x["key"]))
        self.assertIn("BLE timeout", h[0]["cause"])
        self.assertTrue(any("Bluetooth" in m for m in h[0]["manual"]))
        f, info = sources.esphome_findings(ctx)
        keys = {x["key"] for x in f}
        self.assertEqual(keys, {"esphome:offline:es1", "esphome:updates"})
        h = patterns.diagnose_incident(next(x for x in f if x["key"] == "esphome:offline:es1"))
        self.assertEqual(h[0]["proposals"][0]["action"], "integration_reload")
        self.assertTrue(any("deep sleep" in m for m in h[0]["manual"]))

    def test_heds(self):
        ctx = {"states_min": {"sensor.heds_diagnostika": {"s": "energy_and_power_disagree"}, "sensor.heds_freshness_vykonu": {"s": "stale"},
                              "sensor.heds_stari_vykonoveho_reportu": {"s": "277.6"}, "sensor.heds_kalibracni_koeficient": {"s": "1.027008"},
                              "sensor.heds_integracni_koeficient": {"s": "1.04097"}, "sensor.heds_posledni_kalibrace_schvalena": {"s": "no"},
                              "sensor.elektromer_kwh_srovnane_cost": {"s": "unavailable"}}}
        f, info = sources.heds_findings(ctx)
        self.assertEqual({x["key"] for x in f}, {"heds:diag:energy_and_power_disagree", "heds:power_stale", "heds:cost_unavailable"})
        api = {"version": "1.4.1", "options": {"max_fresh_gap_seconds": 120, "power_entity": "sensor.vykon_celkem"},
               "live": {"freshness": {"state": "stale", "age_seconds": 277.6, "average_report_gap_s": 290.0, "rejected_gap_count": 41}},
               "diagnostics": {"diagnosis": "energy_and_power_disagree", "confidence": "high", "power_confidence": "medium",
                               "rolling_raw_factor": 1.0231, "integrated_factor": 1.04097, "factor_approved": False}}
        f, info = sources.heds_findings(ctx, api)
        self.assertEqual(info["zdroj"], "HEDS /api/status")
        h = patterns.diagnose_incident(next(x for x in f if x["key"].startswith("heds:diag")))
        self.assertTrue(any("max_fresh_gap_seconds" in m for m in h[0]["manual"]))

    def test_core_log_conn_and_custom(self):
        now = time.time()
        ts = lambda h: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - h * 3600))
        lines = [f"{ts(h)}.1 WARNING (MainThread) [custom_components.meross_lan.msl430_2211] HTTP: ClientConnectorError(Cannot connect to host 192.168.0.101:80 ssl:default) in async_connect"
                 for h in (1, 10, 30)]
        lines += [f"{ts(0.1)}.1 WARNING (SyncWorker_0) [homeassistant.loader] We found a custom integration meross_cloud which has not been tested",
                  f"{ts(0.1)}.1 WARNING (SyncWorker_0) [homeassistant.loader] We found a custom integration meross_lan which has not been tested"]
        R["/core/logs"] = (200, "\n".join(lines))
        ctx = {"entry_domains": {"meross_lan"}, "components": ["meross_lan"],
               "ent_reg": {"sensor.lampicka_signal_strength": {"p": "meross_lan"}},
               "states_min": {"sensor.lampicka_signal_strength": {"s": "39.0"}}}
        import tempfile
        tmp = tempfile.mkdtemp(); os.makedirs(os.path.join(tmp, "custom_components", "meross_cloud"))
        orig_dirs = sources.CONFIG_DIRS; sources.CONFIG_DIRS = (tmp,)
        try:
            f, info = sources.core_log_findings(ctx)
        finally:
            sources.CONFIG_DIRS = orig_dirs
        keys = {x["key"] for x in f}
        self.assertEqual(keys, {"conn:meross_lan:192.168.0.101", "custom_unused"})
        cu = next(x for x in f if x["key"] == "custom_unused")
        self.assertEqual([r["integration"] for r in cu["evidence"]["items"]], ["meross_cloud"])
        h = patterns.diagnose_incident(next(x for x in f if x["key"].startswith("conn:")))
        self.assertEqual(h[0]["confidence"], "vysoká")
        self.assertTrue(any("slabý" in m for m in h[0]["manual"]))

    def test_smartthings_limit_and_dlna(self):
        h = patterns.diagnose_incident({"key": "entry:01K8", "title": "t", "evidence": {"entry_id": "01K8", "domain": "smartthings", "title": "Můj domov",
                                        "state": "setup_retry", "reason": "Could not create a new SmartThings subscription: Reached limit of subscriptions."}})
        self.assertIn("limit", h[0]["cause"])
        self.assertFalse(h[0]["proposals"])
        h = patterns.diagnose([{"entity_id": "media_player.tv_home_tv", "state": "unavailable", "platform": "dlna_dmr", "in_registry": True}])
        self.assertIn("očekávané", h[0]["cause"])
