"""Obecne (univerzalni) akce HADS. Misto jedne akce na kazdy typ problemu: typovane primitivy se seznamy povolenych cilu.
Nova zavada tak potrebuje jen data (Claude nebo vzor vybere primitivum a parametry), ne novou verzi HADS.
Kazda akce ma: validate (schema + allowlist), snapshot, execute, verify (znovu precist stav), rollback, kde to jde.
Zapisy jdou vyhradne pres writer.py (druha vrstva allowlistu + audit)."""
import json, re, time

from . import probes, writer
from .actions import A, EID, _entry, _poll, _reg, _ws_read

# ---------------------------------------------------------------------------
# 1) Obecne volani sluzby HA – povolene domeny a sluzby. Neuvedene = zakazane.
#    Fyzicka bezpecnost (zamky, alarmy, sireny, garazova vrata) a skripty systemu se nevolaji nikdy.
SERVICE_ALLOW = {
    "homeassistant": {"update_entity", "reload_config_entry", "reload_core_config", "reload_custom_templates", "reload_all"},
    "automation": {"turn_on", "turn_off", "trigger", "reload"},
    "script": {"turn_on", "turn_off", "reload"},
    "scene": {"turn_on", "reload"},
    "light": {"turn_on", "turn_off"}, "switch": {"turn_on", "turn_off"}, "fan": {"turn_on", "turn_off"},
    "input_boolean": {"turn_on", "turn_off", "reload"}, "input_number": {"set_value", "reload"},
    "input_select": {"select_option", "reload"}, "input_text": {"set_value", "reload"}, "input_datetime": {"set_datetime", "reload"},
    "input_button": {"press", "reload"}, "button": {"press"}, "number": {"set_value"}, "select": {"select_option"},
    "counter": {"reset", "set_value"}, "timer": {"cancel", "finish", "reload"},
    "media_player": {"turn_on", "turn_off", "media_stop", "media_pause", "volume_set"},
    "group": {"reload"}, "template": {"reload"}, "frontend": {"reload_themes"}, "mqtt": {"reload"},
    "logger": {"set_level"}, "system_log": {"clear"}, "watchman": {"report"},
    "persistent_notification": {"dismiss"}, "zha_toolkit": {"execute"},
}
SERVICE_DENY_DOMAINS = {"lock", "alarm_control_panel", "siren", "cover", "hassio", "shell_command", "python_script", "rest_command",
                        "pyscript", "backup", "notify", "tts", "camera", "valve", "water_heater"}
INVERSE = {"turn_on": "turn_off", "turn_off": "turn_on"}
# ZHA Toolkit: jen cteni a neskodne obnoveni (nikdy leave/znp_restore/bind zmeny bez rucniho kroku)
ZHA_TOOLKIT_CMDS = {"scan_device", "attr_read", "conf_report_read", "binds_get", "zdo_scan_now", "zha_devices", "ieee_ping", "misc_reinitialize"}


def _check_json(v, limit=4000):
    s = json.dumps(v, ensure_ascii=False)
    if len(s) > limit:
        raise ValueError("parametry jsou příliš velké")
    return v


class HaService(A):
    id, label, risk, tool = "ha_service", "Zavolat službu Home Assistantu (povolené domény)", "medium", "Home Assistant (služby)"
    reversible = False
    doc = {"domain": "str", "service": "str", "data": "dict (volitelně)", "target": "{entity_id|device_id|area_id} (volitelně)",
           "expect": "{entity_id, state} – jak ověřit výsledek (volitelně)",
           "_povoleno": {k: sorted(v) for k, v in SERVICE_ALLOW.items()}}

    def validate(self, p, g=None):
        dom, svc = str(p.get("domain", "")), str(p.get("service", ""))
        if dom in SERVICE_DENY_DOMAINS or svc not in SERVICE_ALLOW.get(dom, set()):
            raise ValueError(f"služba {dom}.{svc} není mezi povolenými")
        data = _check_json(dict(p.get("data") or {}))
        target = _check_json(dict(p.get("target") or {}))
        if set(target) - {"entity_id", "device_id", "area_id"}:
            raise ValueError("cíl smí obsahovat jen entity_id, device_id, area_id")
        if dom == "zha_toolkit" and str(data.get("command")) not in ZHA_TOOLKIT_CMDS:
            raise ValueError(f"příkaz ZHA Toolkit {data.get('command')} není povolený (jen čtení a obnovení)")
        if dom == "logger" and not all(re.match(r"^(homeassistant\.components|custom_components)\.[a-z0-9_.]+$", k) for k in data):
            raise ValueError("logger.set_level jen pro konkrétní integrace")
        exp = p.get("expect") or {}
        if exp and not (EID.match(str(exp.get("entity_id", ""))) and "state" in exp):
            raise ValueError("expect musí mít entity_id a state")
        for e in (target.get("entity_id") if isinstance(target.get("entity_id"), list) else [target.get("entity_id")]):
            if e and (not EID.match(str(e)) or str(e).split(".")[0] in SERVICE_DENY_DOMAINS):
                raise ValueError(f"cíl {e} není povolený")
        return {"domain": dom, "service": svc, "data": data, "target": target, "expect": exp or None}

    def describe(self, p):
        t = p["target"].get("entity_id") or p["target"].get("device_id") or p["target"].get("area_id") or ""
        return f"Zavolat {p['domain']}.{p['service']}" + (f" na {t}" if t else "") + (f" s {json.dumps(p['data'], ensure_ascii=False)[:80]}" if p["data"] else "")

    def preview(self, p):
        st = self.snapshot(p)["states"]
        return self.describe(p) + ("\n\nSoučasné stavy: " + ", ".join(f"{k} = {v}" for k, v in st.items()) if st else "") + \
            (f"\nOčekávaný výsledek: {p['expect']['entity_id']} = {p['expect']['state']}" if p.get("expect") else "\nVýsledek se ověří jen tím, že služba proběhne bez chyby.") + \
            ("" if INVERSE.get(p["service"]) else "\nTuto službu nejde automaticky vrátit.")

    def snapshot(self, p):
        ents = p["target"].get("entity_id")
        ents = ents if isinstance(ents, list) else ([ents] if ents else [])
        out = {}
        for e in ents[:20]:
            try:
                out[e] = json.loads(probes.get(f"/core/api/states/{e}", timeout=10)[1]).get("state")
            except Exception:
                out[e] = None
        return {"states": out}

    def execute(self, p):
        body = dict(p["data"])
        body.update(p["target"])
        return writer.service_generic(p["domain"], p["service"], body)

    def verify(self, p):
        exp = p.get("expect")
        if not exp:
            return True, "služba proběhla bez chyby (výsledek nebyl zadán k ověření)"

        def chk():
            try:
                s = json.loads(probes.get(f"/core/api/states/{exp['entity_id']}", timeout=10)[1]).get("state")
            except Exception:
                s = None
            return str(s) == str(exp["state"]), s
        ok, s = _poll(chk, 30)
        return ok, f"{exp['entity_id']} je {s} (očekáváno {exp['state']})"

    def rollback(self, p, snap):
        inv = INVERSE.get(p["service"])
        if not inv or inv not in SERVICE_ALLOW.get(p["domain"], set()):
            raise NotImplementedError("tuto službu nejde automaticky vrátit")
        body = dict(p["target"])
        return writer.service_generic(p["domain"], inv, body)


# ---------------------------------------------------------------------------
# 2) Obecne prikazy WebSocket API se zapisem – kazdy typ ma vlastni povolena pole a zpusob vraceni.
def _entry_disabled(entry_id):
    return (_entry(entry_id) or {}).get("disabled_by")


WS_TYPES = {
    "config_entries/disable": {"req": {"entry_id"}, "opt": {"disabled_by"}, "risk": "medium",
                               "label": "zapnout/vypnout integraci"},
    "config/entity_registry/update": {"req": {"entity_id"}, "opt": {"name", "icon", "area_id", "hidden_by", "disabled_by", "new_entity_id", "labels"},
                                      "risk": "medium", "label": "upravit entitu v registru"},
    "config/device_registry/update": {"req": {"device_id"}, "opt": {"name_by_user", "area_id", "disabled_by", "labels"},
                                      "risk": "medium", "label": "upravit zařízení v registru"},
    "recorder/update_statistics_metadata": {"req": {"statistic_id", "unit_of_measurement"}, "opt": set(), "risk": "high",
                                            "label": "opravit jednotku statistiky"},
    "recorder/change_statistics_unit": {"req": {"statistic_id", "new_unit_of_measurement", "old_unit_of_measurement"}, "opt": set(),
                                        "risk": "high", "label": "převést jednotku statistiky"},
    "repairs/ignore_issue": {"req": {"domain", "issue_id", "ignore"}, "opt": set(), "risk": "low", "label": "skrýt/zobrazit hlášení v Opravách"},
    "config_entries/ignore_flow": {"req": {"flow_id", "title"}, "opt": set(), "risk": "low", "label": "ignorovat nalezené zařízení"},
}
NULLABLE = {"disabled_by", "hidden_by", "area_id", "name", "icon", "name_by_user"}


class WsAdmin(A):
    id, label, risk, tool = "ws_admin", "Úprava přes WebSocket API (povolené příkazy)", "medium", "Home Assistant (WebSocket)"
    doc = {"type": "jeden z: " + ", ".join(WS_TYPES), "payload": "dict s poli daného typu",
           "_pole": {k: {"povinné": sorted(v["req"]), "volitelné": sorted(v["opt"])} for k, v in WS_TYPES.items()}}

    def validate(self, p, g=None):
        t = str(p.get("type", ""))
        spec = WS_TYPES.get(t)
        if not spec:
            raise ValueError(f"příkaz {t} není mezi povolenými")
        pl = dict(p.get("payload") or {})
        if not spec["req"] <= set(pl) or set(pl) - spec["req"] - spec["opt"]:
            raise ValueError(f"{t}: povinná pole {sorted(spec['req'])}, volitelná {sorted(spec['opt'])}")
        for k in ("disabled_by", "hidden_by"):
            if k in pl and pl[k] not in (None, "user"):
                raise ValueError(f"{k} smí být jen null nebo \"user\"")
        for k in ("entity_id", "new_entity_id"):
            if k in pl and not EID.match(str(pl[k])):
                raise ValueError(f"neplatné {k}")
        _check_json(pl)
        return {"type": t, "payload": pl}

    def describe(self, p):
        return f"{WS_TYPES[p['type']]['label'].capitalize()}: {json.dumps(p['payload'], ensure_ascii=False)[:120]}"

    def preview(self, p):
        from .actions import _diff
        snap = self.snapshot(p)
        if snap is None:
            return self.describe(p)
        new = {k: v for k, v in p["payload"].items() if k in snap or k == "new_entity_id"}
        old = {k: snap.get(k) for k in new if k != "new_entity_id"}
        if "new_entity_id" in new:
            old["entity_id"] = p["payload"]["entity_id"]
        return self.describe(p) + "\n\n" + _diff(old, new)

    def snapshot(self, p):
        t, pl = p["type"], p["payload"]
        if t == "config_entries/disable":
            return {"disabled_by": _entry_disabled(pl["entry_id"])}
        if t == "config/entity_registry/update":
            r = _reg(pl["entity_id"]) or {}
            return {k: r.get(k) for k in WS_TYPES[t]["opt"] if k != "new_entity_id"} | {"entity_id": pl["entity_id"]}
        if t == "config/device_registry/update":
            d = next((x for x in (_ws_read("config/device_registry/list") or []) if x.get("id") == pl["device_id"]), {})
            return {k: d.get(k) for k in WS_TYPES[t]["opt"]}
        if t == "recorder/update_statistics_metadata":
            meta = _ws_read("recorder/get_statistics_metadata", {"statistic_ids": [pl["statistic_id"]]}) or []
            return {"unit_of_measurement": (meta[0] if meta else {}).get("statistics_unit_of_measurement")}
        if t == "repairs/ignore_issue":
            return {"ignore": not pl["ignore"]}
        return None

    def execute(self, p):
        return writer.ws(p["type"], p["payload"])

    def verify(self, p):
        t, pl = p["type"], p["payload"]
        if t == "config_entries/disable":
            want = pl.get("disabled_by")
            ok, st = _poll(lambda: ((d := _entry_disabled(pl["entry_id"])) == want, d), 30)
            return ok, f"disabled_by = {st}"
        if t == "config/entity_registry/update":
            eid = pl.get("new_entity_id") or pl["entity_id"]
            r = _reg(eid) or {}
            bad = [k for k in pl if k not in ("entity_id", "new_entity_id") and r.get(k) != pl[k]]
            return (bool(r) and not bad), (f"neodpovídá: {bad}" if bad else f"{eid} upraveno")
        if t == "config/device_registry/update":
            d = next((x for x in (_ws_read("config/device_registry/list") or []) if x.get("id") == pl["device_id"]), {})
            bad = [k for k in pl if k != "device_id" and d.get(k) != pl[k]]
            return not bad, (f"neodpovídá: {bad}" if bad else "zařízení upraveno")
        if t == "repairs/ignore_issue":
            iss = (_ws_read("repairs/list_issues") or {}).get("issues") or []
            i = next((x for x in iss if x.get("domain") == pl["domain"] and x.get("issue_id") == pl["issue_id"]), None)
            return (i is None or bool(i.get("ignored")) == bool(pl["ignore"])), "stav hlášení ověřen"
        return True, "příkaz proběhl bez chyby"

    def rollback(self, p, snap):
        t, pl = p["type"], p["payload"]
        if snap is None:
            raise NotImplementedError("tento příkaz nejde automaticky vrátit")
        if t == "config_entries/disable":
            return writer.ws(t, {"entry_id": pl["entry_id"], "disabled_by": snap.get("disabled_by")})
        if t == "config/entity_registry/update":
            back = {k: v for k, v in snap.items() if k in pl and k not in ("entity_id", "new_entity_id")}
            cur = pl.get("new_entity_id") or pl["entity_id"]
            if pl.get("new_entity_id"):
                back["new_entity_id"] = pl["entity_id"]
            return writer.ws(t, {"entity_id": cur, **back})
        if t == "config/device_registry/update":
            return writer.ws(t, {"device_id": pl["device_id"], **{k: snap.get(k) for k in pl if k != "device_id"}})
        if t == "recorder/update_statistics_metadata":
            return writer.ws(t, {"statistic_id": pl["statistic_id"], "unit_of_measurement": snap.get("unit_of_measurement")})
        if t == "repairs/ignore_issue":
            return writer.ws(t, {"domain": pl["domain"], "issue_id": pl["issue_id"], "ignore": snap["ignore"]})
        raise NotImplementedError("tento příkaz nejde automaticky vrátit")


# ---------------------------------------------------------------------------
# 3) Options flow integrace (nastaveni integrace) – jen jednokrokovy formular, bez tajnych poli.
SECRET = re.compile(r"pass|token|secret|api_?key|code|otp|pin|cookie|auth", re.I)


def _flow_get(path):
    return json.loads(probes.get(path, timeout=30)[1])


class OptionsFlow(A):
    id, label, risk, tool = "options_flow", "Změnit nastavení integrace (options)", "medium", "Home Assistant (options flow)"
    doc = {"entry_id": "str", "changes": "dict {pole: nová hodnota} – jen pole, která formulář integrace nabízí (ne hesla)"}

    def validate(self, p, g=None):
        eid = str(p.get("entry_id", ""))
        ch = dict(p.get("changes") or {})
        if not re.match(r"^[0-9A-Za-z_]+$", eid) or not ch:
            raise ValueError("chybí entry_id nebo změny")
        if any(SECRET.search(k) for k in ch):
            raise ValueError("hesla a tokeny HADS nemění")
        _check_json(ch)
        return {"entry_id": eid, "changes": ch}

    def describe(self, p):
        return f"Nastavení integrace {p['entry_id']}: " + ", ".join(f"{k} = {v}" for k, v in p["changes"].items())[:140]

    def preview(self, p):
        from .actions import _diff
        old = (self.snapshot(p) or {}).get("values") or {}
        return self.describe(p) + "\n\n" + _diff({k: old.get(k) for k in p["changes"]}, p["changes"])

    def _open(self, entry_id):
        st = writer.post("/core/api/config/config_entries/options/flow", {"handler": entry_id, "show_advanced_options": True})
        if st.get("type") != "form":
            self._abort(st.get("flow_id"))
            raise ValueError(f"integrace nemá jednoduchý formulář nastavení (krok {st.get('type')})")
        return st

    def _abort(self, fid):
        if fid:
            try:
                writer.delete(f"/core/api/config/config_entries/options/flow/{fid}")
            except Exception:
                pass

    @staticmethod
    def _defaults(st):
        out = {}
        for f in st.get("data_schema") or []:
            n = f.get("name")
            if "default" in f:
                out[n] = f["default"]
            elif (f.get("description") or {}).get("suggested_value") is not None:
                out[n] = f["description"]["suggested_value"]
        return out

    def snapshot(self, p):
        st = self._open(p["entry_id"])
        try:
            names = {f.get("name") for f in st.get("data_schema") or []}
            miss = set(p["changes"]) - names
            if miss:
                raise ValueError(f"formulář integrace pole {sorted(miss)} nemá; nabízí {sorted(names)}")
            return {"values": {k: v for k, v in self._defaults(st).items() if not SECRET.search(str(k))}}
        finally:
            self._abort(st.get("flow_id"))

    def _submit(self, entry_id, values):
        st = self._open(entry_id)
        cur = self._defaults(st)
        if any(SECRET.search(str(f.get("name"))) and f.get("required") and f.get("name") not in cur for f in st.get("data_schema") or []):
            self._abort(st.get("flow_id"))
            raise ValueError("formulář vyžaduje tajný údaj – ručně")
        cur.update(values)
        res = writer.post(f"/core/api/config/config_entries/options/flow/{st['flow_id']}", cur, timeout=60)
        if res.get("type") == "form":
            self._abort(st.get("flow_id"))
            raise ValueError(f"integrace změnu odmítla: {res.get('errors') or 'další krok formuláře'}")
        return res.get("type")

    def execute(self, p):
        return self._submit(p["entry_id"], p["changes"])

    def verify(self, p):
        st = self._open(p["entry_id"])
        try:
            cur = self._defaults(st)
        finally:
            self._abort(st.get("flow_id"))
        bad = {k: cur.get(k) for k, v in p["changes"].items() if cur.get(k) != v}
        ok, s = _poll(lambda: ((x := (_entry(p["entry_id"]) or {}).get("state")) == "loaded", x), 60)
        return (not bad and ok), (f"neuloženo: {bad}" if bad else f"uloženo, integrace {s}")

    def rollback(self, p, snap):
        return self._submit(p["entry_id"], {k: v for k, v in ((snap or {}).get("values") or {}).items() if k in p["changes"]})


# ---------------------------------------------------------------------------
# 4) Opravny pruvodce integrace (repair fix flow) – jen potvrzovaci kroky bez zadavani udaju.
class RepairFixFlow(A):
    id, label, risk, tool = "repair_fix_flow", "Spustit opravu nabízenou Home Assistantem (Opravy → Opravit)", "medium", "Home Assistant (Opravy)"
    reversible = False
    doc = {"domain": "doména hlášení", "issue_id": "str"}

    def validate(self, p, g=None):
        d, i = str(p.get("domain", "")), str(p.get("issue_id", ""))
        if not re.match(r"^[a-z0-9_]+$", d) or not i or len(i) > 200:
            raise ValueError("neplatná doména nebo issue_id")
        return {"domain": d, "issue_id": i}

    def describe(self, p):
        return f"Spustit opravu z Oprav HA: {p['domain']} / {p['issue_id'][:60]}"

    def snapshot(self, p):
        iss = (_ws_read("repairs/list_issues") or {}).get("issues") or []
        i = next((x for x in iss if x.get("domain") == p["domain"] and x.get("issue_id") == p["issue_id"]), None)
        if not i:
            raise ValueError("hlášení už v Opravách není")
        if not i.get("is_fixable", i.get("fixable")):
            raise ValueError("toto hlášení Home Assistant opravit neumí (není „Opravit“) – postup je ruční")
        return None

    def execute(self, p):
        st = writer.post("/core/api/repairs/issues/fix", {"handler": p["domain"], "issue_id": p["issue_id"]})
        for _ in range(4):  # nanejvys par potvrzovacich kroku
            if st.get("type") in ("create_entry", "abort"):
                return f"{st.get('type')}: {st.get('reason') or ''}"
            if st.get("type") != "form":
                break
            need = [f.get("name") for f in st.get("data_schema") or [] if f.get("required") and "default" not in f]
            if need or any(SECRET.search(str(f.get("name"))) for f in st.get("data_schema") or []):
                raise ValueError(f"průvodce chce zadat {need or 'údaje'} – dokonči ho ručně v Opravách")
            st = writer.post(f"/core/api/repairs/issues/fix/{st['flow_id']}", self_defaults(st))
        raise ValueError(f"neočekávaný krok průvodce: {st.get('type')}")

    def verify(self, p):
        def gone():
            iss = (_ws_read("repairs/list_issues") or {}).get("issues") or []
            return not any(x.get("domain") == p["domain"] and x.get("issue_id") == p["issue_id"] for x in iss), None
        ok, _ = _poll(gone, 60)
        return ok, "hlášení zmizelo" if ok else "hlášení v Opravách zůstává"


def self_defaults(st):
    return {f.get("name"): f["default"] for f in st.get("data_schema") or [] if "default" in f}


# ---------------------------------------------------------------------------
# 5) Navrh opravy od Supervisoru (Nastaveni → System → Opravy na urovni systemu)
class SupervisorSuggestion(A):
    id, label, risk, tool = "supervisor_suggestion", "Provést opravu navrženou Supervisorem", "medium", "Supervisor (resolution)"
    reversible = False
    doc = {"uuid": "uuid návrhu ze Supervisor /resolution/info", "type": "typ návrhu (pro popis)"}

    def validate(self, p, g=None):
        u = str(p.get("uuid", ""))
        if not re.match(r"^[0-9a-f]{32}$|^[0-9a-f-]{36}$", u):
            raise ValueError("neplatné uuid")
        return {"uuid": u, "type": str(p.get("type") or "")[:60], "context": str(p.get("context") or "")[:80]}

    def describe(self, p):
        return f"Supervisor: provést návrh {p.get('type') or p['uuid']}" + (f" ({p['context']})" if p.get("context") else "")

    @staticmethod
    def _sugs():
        d = json.loads(probes.get("/resolution/info", timeout=20)[1])
        return (d.get("data") or d).get("suggestions") or []

    def snapshot(self, p):
        if not any(s.get("uuid") == p["uuid"] for s in self._sugs()):
            raise ValueError("Supervisor už tento návrh nenabízí")
        return None

    def execute(self, p):
        return writer.post(f"/resolution/suggestion/{p['uuid']}", None, timeout=600)

    def verify(self, p):
        ok, _ = _poll(lambda: (not any(s.get("uuid") == p["uuid"] for s in self._sugs()), None), 120)
        return ok, "návrh vyřízen" if ok else "Supervisor návrh stále nabízí"


# ---------------------------------------------------------------------------
# 6) Docasne ladici logovani integrace (automaticky se vrati)
class LoggerDebug(A):
    id, label, risk, tool = "logger_debug", "Dočasně zapnout podrobné logování integrace", "low", "Home Assistant (logger)"
    diagnostic = True  # sbira data, nic neopravuje – pripad se nesmi tvarit jako vyreseny
    doc = {"integration": "doména integrace (např. zha, icloud, meross_lan)", "minutes": "jak dlouho (5–120, výchozí 30)",
           "custom": "true pro vlastní integraci (custom_components)"}

    def validate(self, p, g=None):
        d = str(p.get("integration", ""))
        if not re.match(r"^[a-z0-9_]+$", d):
            raise ValueError("neplatná integrace")
        m = max(5, min(120, int(p.get("minutes") or 30)))
        return {"integration": d, "minutes": m, "custom": bool(p.get("custom"))}

    def _logger(self, p):
        return ("custom_components." if p["custom"] else "homeassistant.components.") + p["integration"]

    def describe(self, p):
        return f"Zapnout podrobné logování {p['integration']} na {p['minutes']} min (pak se samo vrátí)"

    def execute(self, p):
        r = writer.service_generic("logger", "set_level", {self._logger(p): "debug"})
        pending = json.loads(writer.META_GET("logger_revert") or "{}") if writer.META_GET else {}
        pending[self._logger(p)] = {"until": time.time() + p["minutes"] * 60, "case": p.get("_case")}
        if writer.META_SET:
            writer.META_SET("logger_revert", json.dumps(pending))
        return r

    def verify(self, p):
        return True, f"logování {self._logger(p)} = debug do {time.strftime('%H:%M', time.localtime(time.time() + p['minutes'] * 60))}"

    def rollback(self, p, snap):
        return writer.service_generic("logger", "set_level", {self._logger(p): "warning"})


def revert_loggers():
    """Volat z kazde kontroly: vrati ladici logovani, kteremu vyprsel cas."""
    if not (writer.META_GET and writer.META_SET):
        return []
    pending = json.loads(writer.META_GET("logger_revert") or "{}")
    now, done = time.time(), []
    for lg, v in list(pending.items()):
        v = v if isinstance(v, dict) else {"until": v, "case": None}
        if v["until"] <= now:
            try:
                writer.service_generic("logger", "set_level", {lg: "warning"})
                done.append((lg, v.get("case")))
                pending.pop(lg)
            except Exception:
                pass
    writer.META_SET("logger_revert", json.dumps(pending))
    return done


# ---------------------------------------------------------------------------
# 7) Vycisteni historie entity v recorderu (nevratne -> zaloha)
class RecorderPurgeEntities(A):
    id, label, risk, tool = "recorder_purge_entities", "Smazat historii vybraných entit z databáze", "high", "Home Assistant (recorder)"
    reversible, backup = False, True
    doc = {"entity_id": ["sensor.x"], "keep_days": "kolik dní historie ponechat (0–30)"}

    def validate(self, p, g=None):
        ents = [str(e) for e in (p.get("entity_id") or [])][:20]
        if not ents or not all(EID.match(e) for e in ents):
            raise ValueError("chybí platné entity")
        return {"entity_id": ents, "keep_days": max(0, min(30, int(p.get("keep_days") or 0)))}

    def describe(self, p):
        return f"Smazat historii {', '.join(p['entity_id'][:3])}" + ("…" if len(p["entity_id"]) > 3 else "") + f" (ponechat {p['keep_days']} d)"

    def execute(self, p):
        return writer.service_generic("recorder", "purge_entities", {"entity_id": p["entity_id"], "keep_days": p["keep_days"]})

    def verify(self, p):
        return True, "recorder příkaz přijal (mazání běží na pozadí)"


# ---------------------------------------------------------------------------
# 8) Plna zaloha Supervisoru – na pozadi (background), prubeh se sleduje, nic se neceka v jednom pozadavku
def _backups():
    d = json.loads(probes.get("/backups", timeout=30)[1])
    return (d.get("data") or d).get("backups") or []


BACKUP_LOG = re.compile(r"backup|Backup|záloh", re.I)
BACKUP_FAIL = re.compile(r"(error|fail|can.t|cannot|not enough|no space|timeout|abort|exception|removing backup|remove backup|deleted)", re.I)


def disk_usage():
    """Co zabira disk (Supervisor /host/disks/default/usage, jako stranka Uloziste). Vraci [(nazev, GB)] serazene sestupne."""
    try:
        d = json.loads(probes.get("/host/disks/default/usage", timeout=180)[1])  # max_depth=2 Supervisor odmita; vypocet na Pi trva
        d = d.get("data") or d
    except Exception:
        return []
    out = []

    def walk(n, depth):
        for c in n.get("children") or []:
            gb = round((c.get("used_bytes") or c.get("used") or 0) / 1e9, 2)
            if gb >= 0.05:
                out.append((str(c.get("label") or c.get("id")), gb, c.get("id")))
            if depth < 1:
                walk(c, depth + 1)
    walk(d, 0)
    return sorted(out, key=lambda x: -x[1])[:15]


BACKUP_SKIP = {"backup", "system", "os", "docker", "overlay", "free"}


def backup_need_gb(usage):
    """Odhad mista pro plnou zalohu: data HA, aplikaci, share, media, ssl (bez stavajicich zaloh a systemu); tar + komprese ~ stejne."""
    top = [u for u in usage if u[2] and "/" not in str(u[2])] or usage
    return round(sum(gb for _, gb, i in top if str(i).lower() not in BACKUP_SKIP), 1)


def backup_diag(since_ts=None, log_lines=60):
    """Vse k zalohovani na jednom miste (jen cte): zalohy Supervisoru, volne misto, bezici ulohy a radky logu Supervisoru o zalohach.
    Bez toho se neda zjistit, proc plna zaloha nevznikla (selhala, byla smazana, nedobehla)."""
    out = {}
    try:
        bs = _backups()
        out["zalohy"] = [{"date": str(b.get("date", ""))[:19], "type": b.get("type"), "name": b.get("name"), "size_mb": b.get("size"),
                          "location": b.get("location") or b.get("locations")} for b in sorted(bs, key=lambda b: str(b.get("date", "")))][-12:]
        out["plnych"] = sum(1 for b in bs if b.get("type") == "full")
    except Exception as e:
        out["zalohy_chyba"] = str(e)[:160]
    try:
        h = json.loads(probes.get("/host/info", timeout=15)[1])
        h = h.get("data") or h
        out["disk"] = {"free_gb": h.get("disk_free"), "used_gb": h.get("disk_used"), "total_gb": h.get("disk_total")}
    except Exception as e:
        out["disk_chyba"] = str(e)[:160]
    u = disk_usage()
    if u:
        out["obsazeni_disku"] = [{"co": a, "gb": b} for a, b, _ in u]
        out["potreba_gb"] = backup_need_gb(u)
    try:
        j = json.loads(probes.get("/jobs/info", timeout=15)[1])
        jobs = (j.get("data") or j).get("jobs") or []

        def flat(xs):
            for x in xs:
                yield x
                yield from flat(x.get("child_jobs") or [])
        out["ulohy"] = [{"name": x.get("name"), "done": x.get("done"), "progress": x.get("progress"), "stage": x.get("stage"),
                         "errors": [e.get("message") for e in x.get("errors") or []]} for x in flat(jobs) if "backup" in str(x.get("name"))][-10:]
    except Exception as e:
        out["ulohy_chyba"] = str(e)[:160]
    try:
        _, body = probes.get("/supervisor/logs", {"Accept": "text/plain", "Range": "entries=:-6000:6000"}, 4_000_000, timeout=40)
        lines = [l for l in re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace")).splitlines() if BACKUP_LOG.search(l)]
        out["log_supervisoru"] = lines[-log_lines:]
        out["log_chyby"] = [l for l in lines if BACKUP_FAIL.search(l)][-15:]
    except Exception as e:
        out["log_chyba"] = str(e)[:160]
    return out


def backup_verdict(d):
    """Lidske vysvetleni z backup_diag: proc neni plna zaloha."""
    errs = d.get("log_chyby") or []
    jobs = [j for j in d.get("ulohy") or [] if j.get("errors")]
    run = [j for j in d.get("ulohy") or [] if not j.get("done")]
    free = (d.get("disk") or {}).get("free_gb")
    if run:
        j = run[0]
        return "běží", f"záloha stále běží ({j.get('name')}, {j.get('progress')} %, krok {j.get('stage') or '?'})"
    if jobs:
        return "chyba", "Supervisor ukončil zálohu chybou: " + "; ".join(str(e) for e in jobs[-1]["errors"])[:300]
    removed = [l for l in errs if re.search(r"remov|delet", l, re.I)]
    if removed:
        return "smazána", "záloha vznikla, ale byla smazána (retence jiného nástroje?): " + removed[-1][-220:]
    if errs:
        nospace = [l for l in errs if re.search(r"No space left|Errno 28|not enough", l, re.I)]
        if nospace:
            top = ", ".join(f"{x['co']} {x['gb']} GB" for x in (d.get("obsazeni_disku") or [])[:5])
            return "místo", (f"při zálohování došlo místo na disku (Errno 28). Volno {free} GB, záloha by potřebovala asi "
                             f"{d.get('potreba_gb', '?')} GB" + (f"; nejvíc zabírá: {top}" if top else ""))
        return "chyba", "v logu Supervisoru je chyba zálohy: " + errs[-1][-260:]
    if free is not None and float(free) < 2:
        return "místo", f"na disku je jen {free} GB volného místa"
    return "nejasné", "Supervisor o zálohách nic chybového nezapsal"


class BackupFull(A):
    """Supervisor pocita jako „aktualni zalohu“ jen PLNOU zalohu Supervisoru; archivy HABS ani castecne zalohy se nepocitaji."""
    id, label, risk, tool = "backup_full", "Vytvořit plnou zálohu Supervisoru", "low", "Supervisor (zálohy)"
    reversible = False
    doc = {"exclude_database": "true = bez databáze historie (menší a rychlejší záloha)"}
    MIN_FREE_GB = 2.0

    def validate(self, p, g=None):
        return {"exclude_database": bool(p.get("exclude_database"))}

    def describe(self, p):
        return "Vytvořit plnou zálohu Supervisoru" + (" (bez databáze historie)" if p["exclude_database"] else "")

    def preview(self, p):
        try:
            h = json.loads(probes.get("/host/info", timeout=15)[1])
            free = (h.get("data") or h).get("disk_free")
        except Exception:
            free = None
        full = [b for b in _backups() if b.get("type") == "full"]
        last = max((b.get("date") or "" for b in full), default="žádná")
        return (self.describe(p) + f"\n\nVolné místo: {free} GB · poslední plná záloha: {last[:16]}"
                "\nZáloha poběží na pozadí (na RPi 4 několik minut až desítky minut, zatíží SD kartu/disk). HADS průběh sleduje."
                "\nUloží se lokálně do /backup; kopii mimo Pi zajistí HABS / OneDrive podle tvého nastavení.")

    def snapshot(self, p):
        try:
            h = json.loads(probes.get("/host/info", timeout=15)[1])
            free = float((h.get("data") or h).get("disk_free") or 99)
        except Exception:
            free = 99
        if free < self.MIN_FREE_GB:
            raise ValueError(f"na disku je jen {free} GB volného místa – záloha by mohla disk zaplnit")
        u = disk_usage()
        need = backup_need_gb(u) if u else 0
        if p.get("exclude_database"):
            need = max(0, need - sum(gb for n, gb, i in u if re.search(r"database|databáz|home-assistant_v2", str(n) + str(i), re.I)))
        if need and free < need * 1.1:
            top = ", ".join(f"{a} {b} GB" for a, b, _ in u[:5])
            raise ValueError(f"plná záloha potřebuje asi {need} GB, volno je {free} GB – skončila by „No space left“. Nejvíc zabírá: {top}")
        jobs = json.loads(probes.get("/jobs/info", timeout=15)[1])
        running = [j for j in ((jobs.get("data") or jobs).get("jobs") or []) if not j.get("done") and "backup" in str(j.get("name"))]
        if running:
            raise ValueError("už běží jiná záloha – počkej, až doběhne")
        return {"slugs": [b.get("slug") for b in _backups()], "t0": time.time()}

    def execute(self, p):
        body = {"name": "HADS " + time.strftime("%Y-%m-%d %H:%M"), "background": True, "compressed": True}
        if p["exclude_database"]:
            body["homeassistant_exclude_database"] = True
        r = writer.post("/backups/new/full", body, timeout=60)
        BackupFull._job = ((r.get("data") or r) if isinstance(r, dict) else {}).get("job_id")
        return {"job_id": BackupFull._job}

    def verify(self, p):
        t0, last_err, job_seen = time.time(), None, False
        while time.time() - t0 < 45 * 60:
            try:
                new = [b for b in _backups() if b.get("type") == "full" and b.get("name", "").startswith("HADS ")
                       and str(b.get("date", "")) >= time.strftime("%Y-%m-%d", time.gmtime(t0 - 86400))]
                job = getattr(BackupFull, "_job", None)
                if job:
                    try:
                        j = json.loads(probes.get(f"/jobs/{job}", timeout=15)[1])
                        j = j.get("data") or j
                        job_seen = True
                    except Exception as e:  # uloha uz neexistuje (Supervisor ji po skonceni uklidil) -> rozhodne seznam zaloh a log
                        last_err = f"/jobs/{job}: {e}"
                        if new:
                            b = max(new, key=lambda b: b.get("date") or "")
                            return True, f"záloha {b.get('name')} ({b.get('size')} MB) hotová"
                        if job_seen or time.time() - t0 > 120:
                            kind, why = backup_verdict(backup_diag())
                            if kind != "běží":
                                return False, "úloha zálohy skončila a záloha v seznamu není – " + why
                        time.sleep(15)
                        continue
                    if j.get("done"):
                        errs = j.get("errors") or []
                        if errs:
                            return False, "záloha skončila chybou: " + "; ".join(str(e.get("message")) for e in errs)[:200]
                        b = max(new, key=lambda b: b.get("date") or "", default=None)
                        return bool(b), (f"záloha {b.get('name')} ({b.get('size')} MB) hotová" if b else "úloha hotová, záloha se v seznamu nenašla")
                elif new:
                    b = max(new, key=lambda b: b.get("date") or "")
                    return True, f"záloha {b.get('name')} ({b.get('size')} MB) hotová"
            except Exception as e:
                last_err = str(e)[:160]
            time.sleep(15)
        kind, why = backup_verdict(backup_diag())
        return False, f"záloha nedoběhla do 45 min – {why}" + (f" (poslední chyba dotazu: {last_err})" if last_err else "")


def collect_debug_log(logger, limit=250):
    """Po skonceni ladiciho logovani: radky toho loggeru z logu HA Core (posledni den)."""
    _, body = probes.get("/core/logs", {"Accept": "text/plain", "Range": "entries=:-5000:5000"}, 4_000_000, timeout=60)
    txt = re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace"))
    short = logger.split(".")[-1]
    lines = [l for l in txt.splitlines() if f"[{logger}" in l or f".{short}]" in l or f".{short}." in l]
    return lines[-limit:]


# ---------------------------------------------------------------------------
# Nova automatizace (jen se jmenem hads_…, aby sla poznat a smazat). Sablony pro caste pojistky + volna konfigurace s kontrolou.
TEMPLATES = {
    "resume_after_drop": lambda eid, name: {
        "alias": f"HADS – obnovit přehrávání po výpadku ({name})",
        "description": "Vytvořil HADS. Když přehrávač při hraní na chvíli vypadne (unavailable) a vrátí se pozastavený nebo nečinný, "
                       "pustí přehrávání znovu. Ruční vypnutí (hraje → pauza/stop) ji nespustí.",
        "mode": "single",
        "triggers": [{"trigger": "state", "entity_id": eid, "from": "playing", "to": "unavailable"}],
        "conditions": [],
        "actions": [
            {"wait_for_trigger": [{"trigger": "state", "entity_id": eid, "from": "unavailable"}],
             "timeout": "00:03:00", "continue_on_timeout": False},
            {"delay": "00:00:05"},
            {"condition": "state", "entity_id": eid, "state": ["idle", "paused"]},
            {"action": "media_player.media_play", "target": {"entity_id": eid}},
        ],
    },
}
HADS_OID = re.compile(r"^hads_[a-z0-9_]{3,60}$")


def _calls(cfg):
    """Vsechny volane sluzby v konfiguraci (action/service), i vnorene."""
    out = []
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            if k in ("action", "service") and isinstance(v, str) and "." in v:
                out.append(v)
            else:
                out += _calls(v)
    elif isinstance(cfg, list):
        for x in cfg:
            out += _calls(x)
    return out


class AutomationCreate(A):
    id, label, risk, tool = "automation_create", "Vytvořit pojistnou automatizaci", "medium", "konfigurační API HA"
    doc = ("Nová automatizace (id vždy hads_…). params: {template: 'resume_after_drop', entity_id: 'media_player.x'} "
           "nebo {id: 'hads_nazev', config: {alias, triggers, actions…}}. Zakázané domény služeb jako u ha_service. Vrácení = smazání.")

    def validate(self, p, g=None):
        if p.get("template"):
            t = TEMPLATES.get(p["template"])
            eid = str(p.get("entity_id", ""))
            if not t or not EID.match(eid):
                raise ValueError("neznámá šablona nebo neplatná entita")
            if g is not None and eid not in g.states:
                raise ValueError(f"entita {eid} neexistuje")
            name = (g.name(eid) if g is not None else eid)
            cfg = t(eid, name)
            oid = "hads_" + p["template"] + "_" + eid.split(".", 1)[1]
        else:
            cfg, oid = p.get("config"), str(p.get("id", ""))
            if not isinstance(cfg, dict) or not any(k in cfg for k in ("trigger", "triggers")) or not any(k in cfg for k in ("action", "actions")):
                raise ValueError("konfigurace musí mít spouštěč i akce")
        oid = oid[:65]
        if not HADS_OID.match(oid):
            raise ValueError("id nové automatizace musí začínat hads_")
        bad = [c for c in _calls(cfg) if c.split(".")[0] in SERVICE_DENY_DOMAINS]
        if bad:
            raise ValueError("automatizace by volala zakázané služby: " + ", ".join(sorted(set(bad))))
        if len(json.dumps(cfg)) > 20000:
            raise ValueError("konfigurace je příliš velká")
        try:
            probes.get(f"/core/api/config/automation/config/{oid}", timeout=15)
            raise ValueError("automatizace s tímto id už existuje")
        except ValueError:
            raise
        except Exception:
            pass  # 404 = neexistuje, v poradku
        return {"id": oid, "config": cfg, "alias": cfg.get("alias"), "template": p.get("template"), "entity_id": p.get("entity_id")}

    def describe(self, p):
        return f"Vytvořit automatizaci „{p.get('alias') or p['id']}“"

    def preview(self, p):
        return self.describe(p) + "\n\n" + json.dumps(p["config"], ensure_ascii=False, indent=1)

    def snapshot(self, p):
        return {"created": p["id"]}

    def execute(self, p):
        r = writer.post(f"/core/api/config/automation/config/{p['id']}", p["config"])
        writer.service("automation", "reload")
        return r

    def verify(self, p):
        try:
            now = json.loads(probes.get(f"/core/api/config/automation/config/{p['id']}", timeout=15)[1])
        except Exception as e:
            return False, f"automatizaci po uložení nejde načíst: {e}"
        ok = now.get("alias") == p["config"].get("alias")
        return ok, "automatizace je uložená a zapnutá v Nastavení → Automatizace" if ok else "uložená automatizace se liší"

    def rollback(self, p, snap):
        writer.delete(f"/core/api/config/automation/config/{p['id']}")
        return writer.service("automation", "reload")


GENERIC = (HaService, WsAdmin, OptionsFlow, RepairFixFlow, SupervisorSuggestion, LoggerDebug, RecorderPurgeEntities, BackupFull, AutomationCreate)


from . import actions as _actions  # noqa: E402
_actions.CATALOG.update({c.id: c() for c in GENERIC})
