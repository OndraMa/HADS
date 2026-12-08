"""Katalog oprav. Kazda oprava: riziko, vratnost, zda vyzaduje zalohu, kontrola parametru,
provedeni (jen pres writer), funkcni overeni a pripadne vraceni. Nic mimo katalog HADS neprovede."""
import json, re, time

from . import addons as addons_mod, core, probes, writer
from .wsclient import HAWS

WAIT = {"poll": 3}  # testy zkracuji


def _ws_read(cmd, payload=None):
    c = probes.cfg()
    w = HAWS(core.ws_url(), c["token"], max(c["timeout"], 30))
    try:
        return w.call(cmd, payload)
    finally:
        w.close()


def _poll(fn, timeout):
    end = time.time() + timeout
    last = None
    while True:
        try:
            ok, last = fn()
            if ok:
                return True, last
        except Exception as e:
            last = probes.classify(e)[2]
        if time.time() >= end:
            return False, last
        time.sleep(WAIT["poll"])


def _addon_state(slug):
    return addons_mod._data(probes.get(f"/addons/{slug}/info")[1]).get("state")


def _entry(entry_id):
    return next((e for e in _ws_read("config_entries/get") if e.get("entry_id") == entry_id), None)


def _zha(ieee):
    return next((d for d in _ws_read("zha/devices") if d.get("ieee") == ieee), None)


def _reg(eid):
    return next((e for e in _ws_read("config/entity_registry/list") if e.get("entity_id") == eid), None)


def _cfg_get(kind, oid):
    return json.loads(probes.get(f"/core/api/config/{kind}/config/{oid}", timeout=20)[1])


SLUG = re.compile(r"^[a-z0-9_]{2,80}$")
EID = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
IEEE = re.compile(r"^([0-9a-f]{2}:){7}[0-9a-f]{2}$")
OID = re.compile(r"^[\w.\-]{1,80}$")


class A:
    id = ""
    label = ""
    risk = "low"           # low / medium / high
    reversible = True
    backup = False
    tool = ""              # cim se oprava provadi (zobrazuje se)

    def validate(self, p, g=None):
        return p

    def describe(self, p):
        return self.label

    def execute(self, p):
        raise NotImplementedError

    def verify(self, p):
        return True, "bez funkčního ověření"

    def snapshot(self, p):
        return None

    def rollback(self, p, snap):
        raise NotImplementedError("tuto opravu nelze vrátit; použij zálohu")

    def preview(self, p):
        """Nahled pred schvalenim: co presne se zmeni. Vychozi = popis; akce se zmenou konfigurace vraci rozdil."""
        return self.describe(p)


def _diff(old, new, a="současný stav", b="po opravě"):
    import difflib
    o = json.dumps(old, ensure_ascii=False, indent=1, sort_keys=True).splitlines()
    n = json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True).splitlines()
    d = list(difflib.unified_diff(o, n, a, b, lineterm="", n=2))
    return "\n".join(d[:400]) if d else "(beze změny)"


class AddonStart(A):
    id, label, tool = "addon_start", "Spustit aplikaci", "Supervisor"

    def validate(self, p, g=None):
        if not SLUG.match(str(p.get("slug", ""))):
            raise ValueError("neplatný slug aplikace")
        return {"slug": p["slug"], "name": str(p.get("name") or "")[:60]}

    def describe(self, p):
        return f"Spustit aplikaci {p.get('name') or p['slug']}"

    def execute(self, p):
        return writer.post(f"/addons/{p['slug']}/start", timeout=120)

    def verify(self, p):
        ok, st = _poll(lambda: ((s := _addon_state(p["slug"])) == "started", s), 90)
        return ok, f"stav aplikace: {st}"

    def rollback(self, p, snap):
        raise NotImplementedError("spuštění se nevrací")


class AddonRestart(AddonStart):
    id, label = "addon_restart", "Restartovat aplikaci"

    def describe(self, p):
        return f"Restartovat aplikaci {p['slug']}"

    def execute(self, p):
        return writer.post(f"/addons/{p['slug']}/restart", timeout=180)


class IntegrationReload(A):
    id, label, tool = "integration_reload", "Znovu načíst integraci", "Home Assistant (config entries)"

    def validate(self, p, g=None):
        eid = str(p.get("entry_id", ""))
        if not re.match(r"^[0-9A-Za-z_]{6,64}$", eid):
            raise ValueError("neplatné entry_id")
        if g is not None and g.entries and eid not in g.entries:
            raise ValueError("integrace s tímto entry_id neexistuje")
        return {"entry_id": eid, "title": (g.entries.get(eid, {}).get("title") if g else None) or p.get("title")}

    def describe(self, p):
        return f"Znovu načíst integraci {p.get('title') or p['entry_id']}"

    def execute(self, p):
        return writer.post(f"/core/api/config/config_entries/entry/{p['entry_id']}/reload", timeout=120)

    def verify(self, p):
        ok, st = _poll(lambda: ((s := (_entry(p["entry_id"]) or {}).get("state")) == "loaded", s), 60)
        return ok, f"stav integrace: {st}"

    def rollback(self, p, snap):
        raise NotImplementedError("reload se nevrací (nic se nemění)")


class AutomationReload(A):
    id, label, tool = "automation_reload", "Znovu načíst automatizace", "Home Assistant"

    def validate(self, p, g=None):
        return {}

    def execute(self, p):
        return writer.service("automation", "reload")

    def rollback(self, p, snap):
        raise NotImplementedError("reload se nevrací (nic se nemění)")


class ScriptReload(AutomationReload):
    id, label = "script_reload", "Znovu načíst skripty"

    def execute(self, p):
        return writer.service("script", "reload")


class ZhaPing(A):
    id, label, tool = "zha_ping", "Ping zařízení Zigbee", "ZHA Toolkit"

    def validate(self, p, g=None):
        ieee = str(p.get("ieee", "")).lower()
        if not IEEE.match(ieee):
            raise ValueError("neplatná IEEE adresa")
        if g is not None and "zha_toolkit" not in g.components:
            raise ValueError("ZHA Toolkit není načtený")
        return {"ieee": ieee, "name": p.get("name")}

    def describe(self, p):
        return f"Ping zařízení {p.get('name') or p['ieee']} (ZHA Toolkit)"

    def execute(self, p):
        return writer.service("zha_toolkit", "ieee_ping", {"ieee": p["ieee"]})

    def verify(self, p):
        ok, st = _poll(lambda: ((d := _zha(p["ieee"])) is not None and d.get("available") is True,
                                "dostupné" if (d or {}).get("available") else "nedostupné"), 45)
        return ok, f"zařízení je {st}"

    def rollback(self, p, snap):
        raise NotImplementedError("ping nic nemění")


class ZhaReconfigure(ZhaPing):
    id, label, risk, tool = "zha_reconfigure", "Rekonfigurovat zařízení Zigbee", "medium", "ZHA"
    reversible = False

    def validate(self, p, g=None):
        ieee = str(p.get("ieee", "")).lower()
        if not IEEE.match(ieee):
            raise ValueError("neplatná IEEE adresa")
        return {"ieee": ieee, "name": p.get("name")}

    def describe(self, p):
        return f"Rekonfigurovat zařízení {p.get('name') or p['ieee']} (ZHA; obnoví vazby a hlášení)"

    def execute(self, p):
        return writer.ws("zha/devices/reconfigure", {"ieee": p["ieee"]}, timeout=180)

    def rollback(self, p, snap):
        raise NotImplementedError("rekonfiguraci nelze vrátit; zařízení se při ní jen znovu nastaví")


class EntityEnable(A):
    id, label, tool = "entity_enable", "Povolit zakázanou entitu", "registr entit"

    def validate(self, p, g=None):
        eid = str(p.get("entity_id", ""))
        if not EID.match(eid):
            raise ValueError("neplatné entity_id")
        if g is not None and eid not in g.entities:
            raise ValueError("entita není v registru")
        return {"entity_id": eid}

    def describe(self, p):
        return f"Povolit entitu {p['entity_id']}"

    def snapshot(self, p):
        return {"disabled_by": (_reg(p["entity_id"]) or {}).get("disabled_by")}

    def execute(self, p):
        return writer.ws("config/entity_registry/update", {"entity_id": p["entity_id"], "disabled_by": None})

    def verify(self, p):
        r = _reg(p["entity_id"]) or {}
        return r.get("disabled_by") is None, f"disabled_by = {r.get('disabled_by')}"

    def rollback(self, p, snap):
        return writer.ws("config/entity_registry/update", {"entity_id": p["entity_id"],
                                                            "disabled_by": (snap or {}).get("disabled_by") or "user"})


class EntityDisable(EntityEnable):
    """Vypne entitu (disabled_by: user). Entita prestane existovat ve stavech, integrace ji nevytvari; lze vratit."""
    id, label, tool = "entity_disable", "Vypnout entitu (Povolit entitu = vyp.)", "registr entit"

    def describe(self, p):
        return f"Vypnout entitu {p['entity_id']} (lze znovu povolit)"

    def execute(self, p):
        return writer.ws("config/entity_registry/update", {"entity_id": p["entity_id"], "disabled_by": "user"})

    def verify(self, p):
        r = _reg(p["entity_id"]) or {}
        return r.get("disabled_by") == "user", f"disabled_by = {r.get('disabled_by')}"

    def rollback(self, p, snap):
        return writer.ws("config/entity_registry/update", {"entity_id": p["entity_id"], "disabled_by": (snap or {}).get("disabled_by")})


class EntityHide(EntityEnable):
    """Skryje entitu (hidden_by: user) – zustava funkcni, jen se neukazuje v dashboardech a vychozich seznamech."""
    id, label, tool = "entity_hide", "Skrýt entitu", "registr entit"

    def describe(self, p):
        return f"Skrýt entitu {p['entity_id']} (dál funguje, jen se neukazuje)"

    def snapshot(self, p):
        return {"hidden_by": (_reg(p["entity_id"]) or {}).get("hidden_by")}

    def execute(self, p):
        return writer.ws("config/entity_registry/update", {"entity_id": p["entity_id"], "hidden_by": "user"})

    def verify(self, p):
        r = _reg(p["entity_id"]) or {}
        return r.get("hidden_by") == "user", f"hidden_by = {r.get('hidden_by')}"

    def rollback(self, p, snap):
        return writer.ws("config/entity_registry/update", {"entity_id": p["entity_id"], "hidden_by": (snap or {}).get("hidden_by")})


class AddonBootManual(AddonStart):
    """Vypne automaticky start aplikace – pro aplikace, ktere zastavujes zamerne (File editor, Studio Code Server...)."""
    id, label = "addon_boot_manual", "Vypnout automatický start aplikace"

    def describe(self, p):
        return f"Vypnout automatický start aplikace {p.get('name') or p['slug']} (spouštět jen ručně)"

    def snapshot(self, p):
        return {"boot": addons_mod._data(probes.get(f"/addons/{p['slug']}/info")[1]).get("boot")}

    def execute(self, p):
        return writer.post(f"/addons/{p['slug']}/options", {"boot": "manual"})

    def verify(self, p):
        b = addons_mod._data(probes.get(f"/addons/{p['slug']}/info")[1]).get("boot")
        return b == "manual", f"automatický start: {b}"

    def rollback(self, p, snap):
        return writer.post(f"/addons/{p['slug']}/options", {"boot": (snap or {}).get("boot") or "auto"})


class DeviceEnable(A):
    id, label, tool = "device_enable", "Povolit zakázané zařízení", "registr zařízení"

    def validate(self, p, g=None):
        did = str(p.get("device_id", ""))
        if not re.match(r"^[0-9a-f]{32}$", did):
            raise ValueError("neplatné device_id")
        if g is not None:
            d = g.devices.get(did)
            if not d:
                raise ValueError("zařízení neexistuje")
            if not d.get("disabled_by"):
                raise ValueError("zařízení není zakázané")
        return {"device_id": did, "name": p.get("name") or ((g.devices.get(did) or {}).get("name_by_user") if g else None)}

    def describe(self, p):
        return f"Povolit zařízení {p.get('name') or p['device_id']}"

    def snapshot(self, p):
        d = next((x for x in _ws_read("config/device_registry/list") if x.get("id") == p["device_id"]), {})
        return {"disabled_by": d.get("disabled_by")}

    def execute(self, p):
        return writer.ws("config/device_registry/update", {"device_id": p["device_id"], "disabled_by": None})

    def verify(self, p):
        d = next((x for x in _ws_read("config/device_registry/list") if x.get("id") == p["device_id"]), {})
        return d.get("disabled_by") is None, f"disabled_by = {d.get('disabled_by')} (entity se objeví do ~30 s po povolení)"

    def rollback(self, p, snap):
        return writer.ws("config/device_registry/update", {"device_id": p["device_id"], "disabled_by": (snap or {}).get("disabled_by") or "user"})


class EntityRemove(A):
    id, label, risk, tool = "entity_remove", "Odstranit osiřelou entitu z registru", "high", "registr entit (stejné jako Spook)"
    reversible, backup = False, True

    def validate(self, p, g=None):
        eid = str(p.get("entity_id", ""))
        if not EID.match(eid):
            raise ValueError("neplatné entity_id")
        if g is not None:
            if eid not in g.entities:
                raise ValueError("entita není v registru")
            st = (g.states.get(eid) or {})
            if st and st.get("state") not in ("unavailable", "unknown"):
                raise ValueError("entita má platný stav, nejde o osiřelou entitu")
        return {"entity_id": eid}

    def describe(self, p):
        return f"Odstranit entitu {p['entity_id']} z registru"

    def execute(self, p):
        return writer.ws("config/entity_registry/remove", {"entity_id": p["entity_id"]})

    def verify(self, p):
        return _reg(p["entity_id"]) is None, "entita v registru už není"


class ConfigUpdate(A):
    """Uprava automatizace / skriptu pres konfiguracni API HA (jen ty s id, spravovane z UI)."""
    id, label, risk, tool = "automation_update", "Upravit automatizaci", "high", "konfigurační API HA"
    backup = True
    kind = "automation"

    def validate(self, p, g=None):
        oid = str(p.get("id", ""))
        if not OID.match(oid):
            raise ValueError("neplatné id")
        cfg = p.get("config")
        if not isinstance(cfg, dict):
            raise ValueError("chybí nová konfigurace")
        need = ("trigger", "triggers") if self.kind == "automation" else ("sequence",)
        if not any(k in cfg for k in need):
            raise ValueError("konfigurace nemá povinné části")
        if len(json.dumps(cfg)) > 40000:
            raise ValueError("konfigurace je příliš velká")
        try:
            _cfg_get(self.kind, oid)
        except Exception:
            raise ValueError("položku s tímto id nelze přes API načíst (nejspíš je jen v YAML souboru) – postup bude ruční")
        return {"id": oid, "config": cfg, "alias": cfg.get("alias")}

    def describe(self, p):
        return f"Upravit {'automatizaci' if self.kind == 'automation' else 'skript'} {p.get('alias') or p['id']}"

    def preview(self, p):
        return self.describe(p) + "\n\n" + _diff(_cfg_get(self.kind, p["id"]), p["config"])

    def snapshot(self, p):
        return {"config": _cfg_get(self.kind, p["id"])}

    def execute(self, p):
        r = writer.post(f"/core/api/config/{self.kind}/config/{p['id']}", p["config"])
        writer.service(self.kind, "reload")
        return r

    def verify(self, p):
        now = _cfg_get(self.kind, p["id"])
        same = all(now.get(k) == v for k, v in p["config"].items() if k != "id")
        return same, "uložená konfigurace odpovídá návrhu" if same else "uložená konfigurace se liší od návrhu"

    def rollback(self, p, snap):
        writer.post(f"/core/api/config/{self.kind}/config/{p['id']}", (snap or {})["config"])
        return writer.service(self.kind, "reload")


class ScriptUpdate(ConfigUpdate):
    id, label, kind = "script_update", "Upravit skript", "script"


class RepairIgnore(A):
    id, label, tool = "repair_ignore", "Skrýt hlášení v Opravách HA", "Repairs"

    def validate(self, p, g=None):
        if not p.get("domain") or not p.get("issue_id"):
            raise ValueError("chybí domain nebo issue_id")
        return {"domain": str(p["domain"])[:60], "issue_id": str(p["issue_id"])[:120]}

    def describe(self, p):
        return f"Skrýt hlášení {p['domain']}/{p['issue_id']} v Opravách HA"

    def execute(self, p):
        try:
            live = (_ws_read("repairs/list_issues") or {}).get("issues") or []
        except Exception:
            live = None
        if live is not None and not any(i.get("domain") == p["domain"] and i.get("issue_id") == p["issue_id"] for i in live):
            raise ValueError("hlášení už v Opravách HA není (mezitím se vyřešilo) – není co skrýt")
        return writer.ws("repairs/ignore_issue", {"domain": p["domain"], "issue_id": p["issue_id"], "ignore": True})

    def rollback(self, p, snap):
        return writer.ws("repairs/ignore_issue", {"domain": p["domain"], "issue_id": p["issue_id"], "ignore": False})


class StatisticsClear(A):
    id, label, risk, tool = "statistics_clear", "Smazat osiřelé dlouhodobé statistiky", "high", "rekordér HA (stejné jako oprava Spooku)"
    reversible, backup = False, True

    def validate(self, p, g=None):
        ids = [str(x) for x in (p.get("statistic_ids") or []) if EID.match(str(x))]
        if not ids:
            raise ValueError("chybí platná statistic_ids")
        if g is not None:
            live = [i for i in ids if i in g.states]
            if live:
                raise ValueError(f"tyto entity existují, jejich statistiky nemažu: {live}")
        return {"statistic_ids": ids[:50]}

    def describe(self, p):
        return f"Smazat dlouhodobé statistiky {len(p['statistic_ids'])} neexistujících entit"

    def execute(self, p):
        try:
            return writer.ws("recorder/clear_statistics", {"statistic_ids": p["statistic_ids"]}, timeout=180)
        except Exception as e:
            # rekorder na Pi byva zaneprazdneny (zaloha DB, purge): HA vrati „timeout“, ale prikaz casto dobehne pozdeji – rozhodne overeni
            if "timeout" in str(e).lower():
                return {"queued": True, "detail": str(e)[:120]}
            raise

    def verify(self, p):
        from .wsclient import HAWS
        for _ in range(12):  # az 6 min
            try:
                w = HAWS(core.ws_url(), probes.cfg()["token"], 60)
                try:
                    meta = w.call("recorder/get_statistics_metadata", {"statistic_ids": p["statistic_ids"]}) or []
                finally:
                    w.close()
                left = [m.get("statistic_id") for m in meta if m.get("statistic_id") in p["statistic_ids"]]
                if not left:
                    return True, "statistiky jsou smazané"
            except Exception:
                left = None
            time.sleep(30)
        return False, f"statistiky zatím zůstávají: {left}" if left else "nepodařilo se ověřit (rekordér neodpovídá)"


class DnsFallback(A):
    watch_h = 7 * 24
    id, label, risk, tool = "dns_fallback", "Přidat záložní DNS servery pro Home Assistant", "medium", "Supervisor (DNS plugin)"

    def validate(self, p, g=None):
        servers = [s for s in (p.get("servers") or ["dns://1.1.1.1", "dns://9.9.9.9"]) if re.match(r"^dns://[0-9.]{7,15}$", str(s))]
        if not servers:
            raise ValueError("neplatné DNS servery")
        return {"servers": servers[:3]}

    def describe(self, p):
        return f"Nastavit záložní DNS pro HA: {', '.join(x[6:] for x in p['servers'])} (router zůstává primární přes DHCP)"

    def snapshot(self, p):
        return {"servers": addons_mod._data(probes.get("/dns/info")[1]).get("servers") or []}

    def execute(self, p):
        return writer.post("/dns/options", {"servers": p["servers"]})

    def verify(self, p):
        import socket
        cur = addons_mod._data(probes.get("/dns/info")[1]).get("servers") or []
        try:
            socket.getaddrinfo("github.com", 443)
            res = "překlad github.com funguje"
            ok = True
        except OSError as e:
            res, ok = f"překlad selhal: {e}", False
        return ok and set(p["servers"]) <= set(cur), f"DNS servery: {cur}; {res}"

    def rollback(self, p, snap):
        return writer.post("/dns/options", {"servers": (snap or {}).get("servers") or []})


class MaStreamingMode(A):
    id, label, tool = "ma_streaming_mode", "Připnout režim streamování přehrávače v Music Assistant", "Music Assistant (API)"
    risk = "medium"
    watch_h = 7 * 24  # vypadky AirPlay chodi cca 1x denne – 24 h by nic nedokazalo

    def validate(self, p, g=None):
        from . import maclient
        mode = str(p.get("mode") or "")
        if mode not in maclient.MODE_CS:
            raise ValueError(f"neznámý režim {mode}")
        if not p.get("player"):
            raise ValueError("chybí přehrávač")
        return {"player": str(p["player"])[:80], "mode": mode, "opts": None}

    def describe(self, p):
        from . import maclient
        return f"Music Assistant: přehrávač {p['player']} → režim streamování {maclient.MODE_CS[p['mode']]}"

    def _with(self, fn):
        from . import collector, maclient
        m = maclient.MA(collector.options())
        try:
            return fn(m, maclient)
        finally:
            m.close()

    def snapshot(self, p):
        def f(m, mc):
            pl = mc.find_player(m, p["player"])
            if not pl:
                raise ValueError("přehrávač v Music Assistant nenalezen")
            e = mc.mode_entry(m, pl["player_id"])
            if not e:
                raise ValueError("přehrávač nemá volbu režimu streamování (nejde o AirPlay?)")
            opts = [o.get("value") for o in e.get("options") or []]
            if p["mode"] not in opts:
                raise ValueError(f"přehrávač tento režim nenabízí; dostupné: {opts}")
            return {"player_id": pl["player_id"], "key": e["key"], "value": mc.current_value(m, pl["player_id"], e["key"], e)}
        return self._with(f)

    def execute(self, p):
        snap = self.snapshot(p)
        writer._audit("zásah (Music Assistant)", {"player": p["player"], "key": snap["key"], "value": p["mode"]})
        return self._with(lambda m, mc: m.write("config/players/save", {"player_id": snap["player_id"], "values": {snap["key"]: p["mode"]}}) and "uloženo")

    def verify(self, p):
        s = self.snapshot(p)
        return s["value"] == p["mode"], f"režim nyní: {s['value']}"

    def rollback(self, p, snap):
        writer._audit("zásah (Music Assistant)", {"player": p["player"], "key": snap["key"], "value": snap["value"]})
        return self._with(lambda m, mc: m.write("config/players/save", {"player_id": snap["player_id"], "values": {snap["key"]: snap["value"]}}))


class CoreRestart(A):
    id, label, risk, tool = "core_restart", "Restartovat Home Assistant", "medium", "Supervisor"
    reversible = False

    def validate(self, p, g=None):
        return {"reason": str(p.get("reason") or "")[:120]}

    def describe(self, p):
        return "Restartovat Home Assistant (po kontrole konfigurace)" + (f" – {p['reason']}" if p.get("reason") else "")

    def execute(self, p):
        chk = writer.post("/core/check", {}, timeout=300)
        if isinstance(chk, dict) and chk.get("result") == "error":
            raise RuntimeError(f"kontrola konfigurace selhala, restart neprovedu: {chk.get('message')}")
        return writer.post("/core/restart", {}, timeout=600)

    def verify(self, p):
        ok, st = _poll(lambda: ((s := json.loads(probes.get("/core/api/config", timeout=10)[1]).get("state")) == "RUNNING", s), 300)
        return ok, f"stav Home Assistantu: {st}"


class AddonStop(AddonStart):
    id, label = "addon_stop", "Zastavit aplikaci (uvolnit paměť)"
    reversible = True

    def describe(self, p):
        return f"Zastavit aplikaci {p.get('name') or p['slug']}" + (f" ({p['slug']})" if p.get("name") else "")

    def execute(self, p):
        return writer.post(f"/addons/{p['slug']}/stop", timeout=120)

    def verify(self, p):
        ok, st = _poll(lambda: ((s := _addon_state(p["slug"])) != "started", s), 60)
        return ok, f"stav aplikace: {st}"

    def rollback(self, p, snap):
        return writer.post(f"/addons/{p['slug']}/start", timeout=180)


class IntegrationRemove(IntegrationReload):
    id, label, risk, tool = "integration_remove", "Odebrat nefunkční integraci", "high", "Home Assistant (config entries)"
    reversible, backup = False, True

    def describe(self, p):
        return f"Odebrat integraci {p.get('title') or p['entry_id']} (nelze vrátit, jen ze zálohy)"

    def execute(self, p):
        return writer.delete(f"/core/api/config/config_entries/entry/{p['entry_id']}")

    def verify(self, p):
        return _entry(p["entry_id"]) is None, "integrace už v HA není"


class ZhaRemove(ZhaPing):
    id, label, risk, tool = "zha_remove", "Odebrat zařízení ze ZHA", "high", "ZHA"
    reversible, backup = False, True

    def validate(self, p, g=None):
        ieee = str(p.get("ieee", "")).lower()
        if not IEEE.match(ieee):
            raise ValueError("neplatná IEEE adresa")
        return {"ieee": ieee, "name": p.get("name")}

    def describe(self, p):
        return f"Odebrat zařízení {p.get('name') or p['ieee']} ze ZHA (zpět jen novým spárováním)"

    def execute(self, p):
        return writer.service("zha", "remove", {"ieee": p["ieee"]})

    def verify(self, p):
        return _zha(p["ieee"]) is None, "zařízení už v ZHA není"


class AutomationReplaceEntity(ConfigUpdate):
    """Nahradi v automatizaci (spravovane z UI) jednu entitu jinou. Puvodni konfigurace se ulozi pro vraceni."""
    id, label = "automation_replace_entity", "Nahradit entitu v automatizaci"

    def validate(self, p, g=None):
        oid, old, new = str(p.get("id", "")), str(p.get("old", "")), str(p.get("new", ""))
        if not (OID.match(oid) and EID.match(old) and EID.match(new)):
            raise ValueError("neplatné id nebo entity")
        if g is not None and new not in g.states:
            raise ValueError(f"nová entita {new} neexistuje")
        try:
            cur = _cfg_get("automation", oid)
        except Exception:
            raise ValueError("automatizaci nejde načíst přes API (je jen v YAML souboru) – postup bude ruční")
        raw = json.dumps(cur, ensure_ascii=False)
        if old not in raw:
            raise ValueError(f"automatizace entitu {old} neobsahuje")
        cfg = json.loads(re.sub(r"(?<![\w.])" + re.escape(old) + r"(?![\w])", new, raw))
        return {"id": oid, "config": cfg, "alias": cur.get("alias"), "old": old, "new": new,
                "count": len(re.findall(r"(?<![\w.])" + re.escape(old) + r"(?![\w])", raw))}

    def describe(self, p):
        return f"V automatizaci „{p.get('alias') or p['id']}“ nahradit {p['old']} → {p['new']} ({p.get('count', 1)}×)"


def _step_at(cfg, path):
    """Krok automatizace podle cesty z trace (action/0/choose/2/sequence/4)."""
    segs = [s for s in str(path).split("/") if s]
    if not segs or segs[0] not in ("action", "actions"):
        raise ValueError("cesta nevede do akcí automatizace")
    cur = cfg.get("actions", cfg.get("action"))
    for s in segs[1:]:
        if isinstance(cur, list):
            if not s.isdigit() or int(s) >= len(cur):
                raise ValueError(f"krok {path} v konfiguraci není")
            cur = cur[int(s)]
        elif isinstance(cur, dict):
            k = s if s in cur else (s + "s" if s + "s" in cur else None)
            if k is None:
                raise ValueError(f"krok {path} v konfiguraci není")
            cur = cur[k]
        else:
            raise ValueError(f"krok {path} v konfiguraci není")
    if not isinstance(cur, dict) or not (cur.get("action") or cur.get("service")):
        raise ValueError("na této cestě není volání akce")
    return cur


class AutomationContinueOnError(ConfigUpdate):
    """U jednoho kroku automatizace nastavi continue_on_error: true – kdyz jedno zarizeni neodpovi, zbytek se provede."""
    id, label, risk = "automation_continue_on_error", "Nastavit u kroku automatizace „pokračovat při chybě“", "medium"

    def validate(self, p, g=None):
        oid, path = str(p.get("id", "")), str(p.get("path", ""))
        if not OID.match(oid) or not re.match(r"^actions?(/[\w]+)+$", path):
            raise ValueError("neplatné id nebo cesta")
        try:
            cfg = _cfg_get("automation", oid)
        except Exception:
            raise ValueError("automatizaci nejde načíst přes API (je jen v YAML) – postup bude ruční")
        step = _step_at(cfg, path)
        if step.get("continue_on_error") is True:
            raise ValueError("krok už continue_on_error má")
        step["continue_on_error"] = True
        return {"id": oid, "config": cfg, "alias": cfg.get("alias"), "path": path,
                "call": str(step.get("action") or step.get("service"))}

    def describe(self, p):
        return f"V automatizaci „{p.get('alias') or p['id']}“ nastavit u kroku {p['path']} ({p.get('call')}) continue_on_error: true"


class FileDelete(A):
    """Smaze soubory ve www/ pres HA-MCP. Obsah se pred smazanim precte, vraceni ho zapise zpet."""
    id, label, risk, tool = "file_delete", "Smazat soubory ve www/ (přes HA-MCP)", "medium", "HA-MCP (souborové nástroje)"

    def validate(self, p, g=None):
        from . import mcpfiles
        paths = [mcpfiles.safe_path(x) for x in (p.get("paths") or [])][:20]
        if not paths:
            raise ValueError("chybí soubory")
        return {"paths": paths, "why": str(p.get("why") or "")[:120]}

    def describe(self, p):
        return f"Smazat {len(p['paths'])} soubor(y) ve www/: " + ", ".join(p["paths"][:3]) + ("…" if len(p["paths"]) > 3 else "")

    def _f(self):
        from . import collector, mcpfiles
        return mcpfiles.Files(collector.options())

    def snapshot(self, p):
        f = self._f()
        if not f.available():
            from . import mcpfiles
            raise ValueError("HA-MCP nemá zapnuté souborové nástroje. " + mcpfiles.HELP)
        snap = {}
        for x in p["paths"]:
            c = f.read(x)
            if isinstance(c, str) and len(c) < 1_500_000:
                snap[x] = c
        return {"files": snap}

    def execute(self, p):
        f = self._f()
        done = []
        for x in p["paths"]:
            f.delete(x)
            done.append(x)
        return f"smazáno {len(done)}"

    def verify(self, p):
        f = self._f()
        left = [x for x in p["paths"] if f.exists(x)]
        return not left, ("soubory zmizely" if not left else f"stále existuje: {left}")

    def rollback(self, p, snap):
        f = self._f()
        for x, c in ((snap or {}).get("files") or {}).items():
            f.write(x, c)
        return "obnoveno ze snímku"


class IntegrationReauth(A):
    """Dokonci cekajici ověření integrace (reauth), jen kdyz formular nepotrebuje zadne nove udaje.
    Hesla ani kody HADS nikdy nezadava – pokud je formular chce, nic neodesle a necha to na tobe."""
    id, label, tool = "integration_reauth", "Dokončit ověření integrace (bez zadávání hesla)", "Home Assistant (config flow)"
    SECRET = re.compile(r"pass|token|secret|code|otp|pin|key", re.I)

    def validate(self, p, g=None):
        return IntegrationReload().validate(p, g)

    def describe(self, p):
        return f"Dokončit ověření integrace {p.get('title') or p['entry_id']} (jako tlačítko „Přenastavit“, bez hesla)"

    def _flow(self, entry_id):
        for fl in _ws_read("config_entries/flow/progress") or []:
            ctx = fl.get("context") or {}
            if ctx.get("source") == "reauth" and ctx.get("entry_id") == entry_id:
                return fl
        return None

    def execute(self, p):
        fl = self._flow(p["entry_id"])
        if not fl:
            raise ValueError("Home Assistant nemá pro tuto integraci rozpracované ověření (zkus ho spustit tlačítkem v Opravách)")
        step = json.loads(probes.get(f"/core/api/config/config_entries/flow/{fl['flow_id']}", timeout=30)[1])
        if step.get("type") != "form":
            raise ValueError(f"neočekávaný krok ověření: {step.get('type')}")
        data = {}
        for fld in step.get("data_schema") or []:
            name = str(fld.get("name"))
            if self.SECRET.search(name) or fld.get("type") == "password" or (fld.get("selector") or {}).get("text", {}).get("type") == "password":
                if fld.get("required") or "default" not in fld:
                    raise ValueError(f"formulář chce „{name}“ – heslo ani kód HADS nezadává, klikni na Přenastavit sám")
                continue
            if fld.get("required") and "default" not in fld:
                raise ValueError(f"formulář chce vyplnit „{name}“ – postup bude ruční")
        res = writer.post(f"/core/api/config/config_entries/flow/{fl['flow_id']}", data, timeout=120)
        if res.get("type") == "form" and res.get("errors"):
            raise ValueError(f"ověření odmítnuto: {res.get('errors')}")
        return f"{res.get('type')}: {res.get('reason') or res.get('step_id') or ''}"

    def verify(self, p):
        ok, st = _poll(lambda: ((s := (_entry(p["entry_id"]) or {}).get("state")) == "loaded", s), 90)
        return ok, f"stav integrace: {st}"

    def rollback(self, p, snap):
        raise NotImplementedError("ověření se nevrací")


class AddonRebuild(AddonStart):
    id, label, risk = "addon_rebuild", "Znovu sestavit aplikaci (stáhne aktuální obraz)", "medium"
    reversible = False

    def describe(self, p):
        return f"Znovu sestavit aplikaci {p.get('name') or p['slug']} (Supervisor rebuild)"

    def execute(self, p):
        return writer.post(f"/addons/{p['slug']}/rebuild", timeout=900)

    def verify(self, p):
        ok, st = _poll(lambda: ((s := _addon_state(p["slug"])) == "started", s), 300)
        return ok, f"stav aplikace: {st}"


CATALOG = {c.id: c() for c in (DnsFallback, MaStreamingMode, CoreRestart, AddonStop, IntegrationRemove, ZhaRemove,
                               AutomationReplaceEntity, StatisticsClear, DeviceEnable, AddonStart, AddonRestart, IntegrationReload, AutomationReload, ScriptReload, ZhaPing,
                               ZhaReconfigure, EntityEnable, EntityRemove, ConfigUpdate, ScriptUpdate, RepairIgnore,
                               FileDelete, IntegrationReauth, AddonRebuild, AutomationContinueOnError,
                               EntityDisable, EntityHide, AddonBootManual)}
RISK_CS = {"low": "nízké", "medium": "střední", "high": "vysoké"}


def catalog_doc():
    """Popis katalogu pro AI (aby navrhovala jen to, co HADS umi)."""
    return {k: {"popis": a.label, "riziko": a.risk, "vratne": a.reversible, "zaloha": a.backup,
                **({"parametry": a.doc} if getattr(a, "doc", None) else {})} for k, a in CATALOG.items()} | {
        "_pravidla": ("Konkrétní akce má přednost před obecnou (ha_service, ws_admin). Obecné akce použij, když konkrétní neexistuje. "
                      "U ha_service vždy vyplň expect, pokud jde výsledek ověřit stavem entity. Nikdy nenavrhuj nic mimo katalog."),
        "_parametry": {"addon_start/addon_restart": {"slug": "str"}, "integration_reload": {"entry_id": "str"},
                       "zha_ping/zha_reconfigure": {"ieee": "aa:bb:..", "name": "str"}, "entity_enable/entity_remove": {"entity_id": "str"},
                       "automation_update/script_update": {"id": "str", "config": "kompletní nová konfigurace (dict)"},
                       "repair_ignore": {"domain": "str", "issue_id": "str"}, "automation_reload/script_reload": {},
                       "statistics_clear": {"statistic_ids": ["sensor.x"]}, "device_enable": {"device_id": "str"},
                       "dns_fallback": {"servers": ["dns://1.1.1.1"]}, "ma_streaming_mode": {"player": "jméno", "mode": "auto|ap2_ptp|ap2_ntp|ap2_compat|raop"},
                       "core_restart": {"reason": "str"}, "addon_stop": {"slug": "str"}, "integration_remove": {"entry_id": "str"},
                       "zha_remove": {"ieee": "aa:bb:.."}, "automation_replace_entity": {"id": "config_id", "old": "entity", "new": "entity"},
                       "entity_disable/entity_hide": {"entity_id": "str"}, "addon_boot_manual/addon_rebuild": {"slug": "str", "name": "str"},
                       "integration_reauth": {"entry_id": "str"}, "automation_continue_on_error": {"id": "config_id", "path": "action/0/..."},
                       "file_delete": {"paths": ["www/..."]}}}


from . import generic as _generic  # noqa: E402  (registruje obecne akce do CATALOG)
