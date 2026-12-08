"""Pripady: zalozeni (tve hlaseni / nalez), sber dukazu z vice zdroju, priciny (vzorce + Claude),
navrhy, schvaleni, provedeni se zalohou, funkcni overeni, sledovani navratu a zprava."""
import datetime as _dt
import json, re, threading, time, traceback

from . import actions, addons as addons_mod, ai, backup, context, logsum, notify, patterns, probes, resolver

EXEC_LOCK = threading.Lock()
AI_LOCK = threading.Lock()  # Claude se vola vzdy jen jednou naraz (setri Pi i limit)
CHAT_MAX_USER = 12
CHAT_BUSY = set()
_EXTRA_CACHE = {}
WATCH_H = 24
OPEN = ("vyšetřuje se", "návrh připraven", "bez návrhu", "čeká na zálohu", "provádí se", "ruční zásah", "nevyřešeno")
WAIT = {"settle": 20}
STABLE_S = 2 * 3600  # nalez musi byt pryc aspon 2 h, nez se pripad sam zavre
# Zdroje, ktere rikaji stav primo (HA Opravy, stav integrace, existence entity/automatizace): staci kratsi klid.
# Logy a nastroje (vypadky AirPlay, DNS, HADocs) mohou mlcet nahodou, tam zustava 2 h.
FAST_PREFIX = ("repair:", "entry:", "inspector:", "inspector_unavail:", "entity:", "device_unavail:", "addon_stopped:", "custom_unused")
STABLE_FAST_S = 20 * 60


IDLE_P = ("navrženo", "selhalo", "zamítnuto", "provedeno", "provedeno, neověřeno", "ručně", "zastaralé")  # nic se neprovedlo -> pripad smi zavrit samo zmizeni nalezu


def stable_s(key):
    return STABLE_FAST_S if str(key or "").startswith(FAST_PREFIX) else STABLE_S


def auto_close_at(c, inc):
    """Kdy se pripad sam zavre (nalez zmizel), nebo None."""
    if not inc or inc["status"] == "open" or c["status"] not in ("návrh připraven", "bez návrhu", "nevyřešeno") or not inc.get("recovered_at"):
        return None
    if any(p["status"] not in IDLE_P for p in c.get("proposals") or []):
        return None
    return inc["recovered_at"] + stable_s(c["incident_key"])
AUTO_CLOSE_MSG = "Závada se při kontrole už neprojevuje"


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


# ---- predmety pripadu -------------------------------------------------------

def addon_hint(slug):
    try:
        info = addons_mod._data(probes.get(f"/addons/{slug}/info")[1])
        _, body = probes.get(f"/addons/{slug}/logs", {"Range": "entries=:-80:80", "Accept": "text/plain"}, 400_000)
        txt = body.decode("utf-8", "replace")
        s = logsum.summarize(txt)
        rep = next((g["example"] for g in s.get("top", []) if g["level"] == "ERROR" and g["count"] >= 3), None)
        return {"slug": slug, "name": info.get("name") or slug, "state": info.get("state"), "boot": info.get("boot"),
                "version": info.get("version"), "log_tail": logsum.mask(txt[-1500:]), "errors": s["errors"],
                "errors_repeating": rep, "log_top": s.get("top", [])[:5]}
    except Exception as e:
        return {"slug": slug, "name": slug, "error": probes.classify(e)[2]}


def subjects_from_incident(inc, g):
    """Z nalezu vyvodi entity, aplikaci a hledane retezce."""
    key, ev = inc["key"], inc.get("evidence") or {}
    eids, slug, needles = [], None, []
    if key.startswith("entity:"):
        eids = [key[7:]]
    elif key.startswith("device_unavail:"):
        eids = (ev.get("entities") or [])[:6]
        prim = [x for x in eids if x.startswith(("media_player.", "light.", "switch.", "climate.", "cover.", "sensor."))]
        eids = prim + [x for x in eids if x not in prim]
    elif key.startswith("entities:many"):
        eids = (ev.get("sample") or [])[:6]
    elif key == "zha:unavailable":
        names = set(ev.get("devices") or [])
        want = {x.get("device_id") for x in ev.get("ids") or [] if x.get("device_id")}
        for d in g.devices.values():
            if (want and d["id"] in want) or (not want and ((d.get("name_by_user") or d.get("name")) in names or d.get("name") in names)):
                ents = g.device_entities(d["id"])
                prim = [x for x in ents if not (g.entities.get(x) or {}).get("entity_category")
                        and x.split(".")[0] not in ("button", "update", "number", "select")]
                if prim or ents:
                    eids.append(sorted(prim or ents)[0])
    elif key.split(":")[0] in ("addon_stopped", "addon_log", "addon_mem"):
        slug = key.split(":")[1]
    elif key.startswith("inspector_unavail:"):
        eids = [key.split(":", 1)[1]]
    elif key.startswith("entry:"):
        eid_ = key[6:]
        eids = sorted(k for k, x in g.entities.items() if x.get("config_entry_id") == eid_ and not x.get("disabled_by"))[:4]
        needles = [ev.get("domain")]
    elif key.startswith("esphome:offline:"):
        d = key.split(":", 2)[2]
        eids = sorted(k for k, x in g.entities.items() if x.get("device_id") == d and not x.get("entity_category"))[:4]
    elif key.startswith("dratek:"):
        eids = [ev["entity_id"]] if ev.get("entity_id") else []
    elif key.startswith("hadocs:"):
        eids = [x for x in (ev.get("affected_entities") or []) if x in g.states][:6]
        needles = (ev.get("affected_integrations") or [])[:2]
    elif key.startswith("inspector:"):
        eids = [ev["entity_id"]] if str(ev.get("entity_id", "")).startswith(("automation.", "script.")) else []
    elif key.startswith("repair:"):
        needles = [ev.get("issue_domain") or key.split(":")[1]]
        if ev.get("entry_id"):
            eids = sorted(k for k, x in g.entities.items() if x.get("config_entry_id") == ev["entry_id"] and not x.get("disabled_by"))[:4]
    elif key.startswith("syslog:"):
        needles = [key.split(":")[1]]
    return eids[:6], slug, needles


GENERIC = {"homeassistant", "hassio", "spook", "hadocs", "watchman", None, ""}


def incident_tags(inc, g=None):
    """Spolecne znaky nalezu (integrace, zarizeni), podle kterych se nalezy z ruznych zdroju spoji do jednoho pripadu."""
    key, ev = inc["key"], inc.get("evidence") or {}
    t = set()
    if key.startswith("entry:"):
        t |= {ev.get("domain"), "entry:" + key[6:]}
    elif key.startswith("repair:"):
        t |= {ev.get("issue_domain")} | ({"entry:" + ev["entry_id"]} if ev.get("entry_id") else set())
    elif key.startswith("esphome:offline:"):
        d = key.split(":", 2)[2]
        eids = sorted(k for k, x in g.entities.items() if x.get("device_id") == d and not x.get("entity_category"))[:4]
    elif key.startswith("dratek:"):
        eids = [ev["entity_id"]] if ev.get("entity_id") else []
    elif key.startswith("hadocs:"):
        t |= set(ev.get("affected_integrations") or [])
    elif key == "zha:unavailable":
        t.add("zha_unavailable")
    elif key.startswith("device_unavail:") and g is not None:
        x = g.entities.get((ev.get("entities") or [""])[0]) or {}
        t |= {x.get("platform")} | ({"entry:" + x["config_entry_id"]} if x.get("config_entry_id") else set())
    elif key.startswith("entity:") and g is not None:
        x = g.entities.get(key[7:]) or {}
        t |= {x.get("platform")} | ({"entry:" + x["config_entry_id"]} if x.get("config_entry_id") else set())
    return sorted(str(v) for v in t if v not in GENERIC)


def _add_proposals(store, cid, hyps, g, origin):
    n = 0
    seen = {(p["action"], json.dumps(p["params"], sort_keys=True)) for p in store.proposals(cid)}
    for h in hyps:
        for pr in h.get("proposals") or []:
            a = actions.CATALOG.get(pr.get("action"))
            if not a:
                h.setdefault("rejected", []).append(f"neznámá akce {pr.get('action')} (není v katalogu)")
                continue
            try:
                params = a.validate(dict(pr.get("params") or {}), g)
            except Exception as e:
                h.setdefault("rejected", []).append(f"{pr.get('action')}: {e}")
                continue
            sig = (a.id, json.dumps(params, sort_keys=True))
            if sig in seen:
                continue
            seen.add(sig)
            store.proposal_add(cid, origin, a.id, params, a.describe(params), a.risk, a.reversible, a.backup,
                               str(pr.get("why") or "")[:500], a.tool)
            n += 1
    return n


def _status_after(store, cid):
    props = [p for p in store.proposals(cid) if p["status"] == "navrženo"]
    return "návrh připraven" if props else "bez návrhu"


def ma_log_lines():
    try:
        a = next((x for x in addons_mod.list_addons() if re.search(r"music[-_ ]?assistant", x.get("slug", "") + x.get("name", ""), re.I)), None)
        if not a:
            return []
        _, body = probes.get(f"/addons/{a['slug']}/logs", {"Range": "entries=:-300:300", "Accept": "text/plain"}, 1_000_000)
        return [logsum.mask(l)[:300] for l in body.decode("utf-8", "replace").splitlines() if re.search(r"WARNING|ERROR", l)][-30:]
    except Exception:
        return []


def timeline(g, eids, when, text=""):
    start, end = when
    import datetime as dt
    s, e = start - dt.timedelta(minutes=10), end + dt.timedelta(minutes=5)
    media = [x for x in eids if x.startswith("media_player.")]
    tl = {"window": [s.strftime("%d.%m. %H:%M"), e.strftime("%H:%M")], "history": context.history_window(eids[:8], s, e),
          "logbook": context.logbook_window(s, e)}
    if media or context.MEDIA_WORDS.search(context.fold(text)):
        # hlaseni o hudbe: nehledat jen podle jmena – vzit kazdy prehravac, ktery v okne opravdu hral
        # (HomePod muze byt v HA pod vice entitami: Music Assistant, Apple TV, HomeKit)
        allm = sorted(x for x in g.states if x.startswith("media_player.") and x not in media)[:40]
        h = context.history_window(allm, s, e) if allm else {}
        played = {k: v for k, v in (h.items() if isinstance(h, dict) else []) if isinstance(v, list) and any(r.get("s") == "playing" for r in v)}
        if played:
            if not isinstance(tl["history"], dict) or "error" in tl["history"]:
                tl["history"] = {}
            tl["history"].update(played)
            media += sorted(played)
            tl["hrajici_prehravace"] = sorted(played)
    if media:
        all_lines, win = context.addon_log_window(r"music[-_ ]?assistant", s, e)
        tl["ma_window"] = win
        tl["ma_all"] = [l for l in (all_lines or []) if patterns.AIRPLAY_DEAD.search(l)][-200:]
    tl["targets"] = _targets(g, tl.get("logbook") or [], list(dict.fromkeys(media + list(eids[:8]))))
    tl["platforms"] = {m: (g.entities.get(m) or {}).get("platform") for m in dict.fromkeys(media + list(eids[:8]))}
    tl["reported"] = [start.strftime("%H:%M:%S"), end.strftime("%H:%M:%S")]
    # log Core v okne, jen radky integraci predmetu (zha, esphome, shelly…) a jmen jejich zarizeni
    doms = sorted({p for p in tl["platforms"].values() if p})
    names = sorted({context.fold(g.dev_name(g.device_of(x) or {})) for x in eids[:8] if g.device_of(x)} - {""})
    tl["core_log"] = context.core_log_window(s, e, doms, names)
    # log aplikace, ktera integraci obsluhuje (Zigbee2MQTT, Matter Server, ESPHome…), kdyz neni uz vyse (MA)
    slug = addon_for_platforms(g, doms)
    if slug and not media:
        _, win = context.addon_log_window(re.escape(slug), s, e)
        tl["addon_window"] = {"slug": slug, "lines": win[-60:]}
    return tl


INTEG_ADDON = {"mqtt": r"zigbee2mqtt|mosquitto", "zwave_js": r"z-?wave", "matter": r"matter", "music_assistant": r"music",
               "esphome": r"esphome", "deconz": r"deconz", "otbr": r"openthread|otbr", "thread": r"openthread|otbr"}


def addon_for_platforms(g, doms):
    """Aplikace (doplnek), ktera obsluhuje integraci predmetu – podle znamych dvojic a podle jmena."""
    for d in doms:
        rx = INTEG_ADDON.get(d) or (r"\b" + re.escape(d.replace("_", " ")) + r"\b")
        for a in g.addons or []:
            if re.search(rx, (a.get("slug", "") + " " + a.get("name", "")).replace("_", " "), re.I) and a.get("state") != "unknown":
                return a.get("slug")
    return None


def _targets(g, logbook, media):  # media = sledovane entity (prehravace i ostatni predmety)
    """Ktere automatizace/skripty z logbooku v okne opravdu ovladaji dany prehravac (podle jejich konfigurace)."""
    out = {}
    for x in logbook:
        e = x.get("entity") if isinstance(x, dict) else None
        if not e or e in out or not e.startswith(("automation.", "script.")):
            continue
        try:
            if e.startswith("automation."):
                oid = ((g.states.get(e) or {}).get("attributes") or {}).get("id")
                cfg = json.loads(probes.get(f"/core/api/config/automation/config/{oid}", timeout=15)[1]) if oid else None
            else:
                cfg = json.loads(probes.get(f"/core/api/config/script/config/{e.split('.', 1)[1]}", timeout=15)[1])
        except Exception:
            cfg = None
        raw = json.dumps(cfg, ensure_ascii=False) if cfg else ""
        out[e] = None if not cfg else [m for m in media if m in raw]
    return out


def build_case(store, cid, eids, slug, needles, opts, g=None, use_ai=False, inc=None, devices=(), when=None, text="", resolution=None):
    """Sber dukazu + vzorce (+ volitelne Claude). Bezi v pozadi."""
    try:
        g = g or context.Graph()
        tools = context.tool_cache(opts)
        items, used = context.evidence_for(g, eids, tools, needles)
        for d in devices or []:
            ents = g.device_entities(d["id"])
            items.insert(0, {"device_match": {"id": d["id"], "name": g.dev_name(d), "disabled_by": d.get("disabled_by"),
                                              "entities": len(ents), "manufacturer": d.get("manufacturer"), "model": d.get("model")}})
        if when and (eids or context.MEDIA_WORDS.search(context.fold(text or ""))):
            tl = timeline(g, eids, when, text or "")
            eids = (tl.get("hrajici_prehravace") or []) + [x for x in eids if x not in (tl.get("hrajici_prehravace") or [])]
            tl_hyps = patterns.diagnose_timeline(tl) + patterns.diagnose_state_timeline(tl, eids, {x: g.name(x) for x in eids})
            ev_tl = {k: v for k, v in tl.items() if k != "ma_all"}
            if tl.get("ma_window"):
                ev_tl["ma_window"] = patterns.ma_focus(tl)  # Claude dostane celé řádky MA kolem okamžiku zastavení, ne jen varování
            items.insert(0, {"casova_osa": ev_tl})
            used = sorted(set(used) | {"historie v nahlášeném čase", "logbook v nahlášeném čase"} |
                          ({"protokol Music Assistant"} if tl.get("ma_window") is not None else set()))
        else:
            tl_hyps = []
        hint = addon_hint(slug) if slug else None
        if hint:
            items.append({"addon": hint})
            used = sorted(set(used) | {"protokol aplikace", "Supervisor"})
        if tools:
            used = sorted(set(used) | {"Automation Inspector" if "inspector" in tools else "", "HADocs" if "hadocs" in tools else ""} - {""})
        hyps = []
        if inc:
            extra = {"system_log": context.syslog_for(g, [n for n in needles if n]),
                     "addon_slugs": {a.get("slug") for a in g.addons} | {str(a.get("slug", "")).split("_", 1)[-1] for a in g.addons},
                     "ma_token": bool((opts.get("music_assistant_token") or "").strip())}
            if inc["key"].startswith("inspector:") and ((inc.get("evidence") or {}).get("problems") or {}).get("trace_error"):
                ti = trace_info((inc.get("evidence") or {}).get("id"))
                if ti:
                    extra["trace"] = ti
                    items.append({"trace": ti})
                    used = sorted(set(used) | {"trace automatizace"})
            if inc["key"].startswith("inspector:"):
                extra["ma_log"] = ma_log_lines()
                if extra["ma_log"]:
                    items.append({"music_assistant_log": extra["ma_log"][-10:]})
                    used = sorted(set(used) | {"protokol Music Assistant"})
            if inc["key"].startswith("sup:no_current_backup"):
                from . import generic
                extra["zalohy"] = generic.backup_diag()
                items.append({"zalohy_supervisoru": extra["zalohy"]})
                used = sorted(set(used) | {"zálohy a log Supervisoru"})
            items.insert(0, {"nalez": {k: inc.get(k) for k in ("key", "title", "what", "evidence", "first_seen", "occurrences")}})
            hyps += patterns.diagnose_incident(inc, g, extra)
            if extra.get("zalohy") and patterns._no_room(extra["zalohy"]):
                # stare pokusy o plnou zalohu by skoncily stejne (malo mista) – nenabizet „Zkusit znovu“
                for p in store.proposals(cid):
                    if p["action"] in ("backup_full", "supervisor_suggestion") and p["status"] in ("selhalo", "navrženo", "provedeno, neověřeno"):
                        store.proposal_set(p["id"], status="zastaralé", note="na disku není dost místa pro plnou zálohu – nejdřív uvolni místo")
            if inc.get("evidence", {}).get("source"):
                used = sorted(set(used) | {inc["evidence"]["source"]})
        if inc and inc["key"].startswith("entry:"):
            hyps += [h for h in patterns.diagnose(items, g, hint) if not h["cause"].startswith("Integrace ")]
        else:
            hyps += patterns.diagnose(items, g, hint)
        hyps = tl_hyps + hyps
        seen, uniq = set(), []
        for h in hyps:
            sig = (h["cause"][:60], tuple(sorted(pp["action"] for pp in h.get("proposals") or [])))
            if sig not in seen:
                seen.add(sig); uniq.append(h)
        hyps = uniq
        subj = {"entities": eids, "addon": slug, "needles": needles, "tags": incident_tags(inc, g) if inc else [], "related": []}
        ch = (resolution or {}).get("chosen") or {}
        if ch.get("id"):
            kind = "device" if ch.get("kind") == "device" else "entity"
            rel = context.related(kind, ch["id"])
            ov = context.device_overview(g, ch["id"]) if kind == "device" else None
            items.insert(0, {"souvislosti": {"automatizace_skripty_sceny": rel, **({"vsechny_entity_zarizeni": ov} if ov else {})}})
            used = sorted(set(used) | {"souvislosti (automatizace, skripty)"} | ({"všechny entity zařízení"} if ov else set()))
        if resolution:
            subj["resolution"] = resolution
            if resolution.get("pinned"):
                subj["pinned"] = {k: resolution["chosen"][k] for k in ("kind", "id")}
            items.insert(0, {"rozpoznani_zarizeni": {k: v for k, v in resolution.items() if k != "pinned"}})
        store.case_set(cid, subjects=subj, evidence=items,
                       sources_used=used, hypotheses=hyps)
        _add_proposals(store, cid, hyps, g, "vzorec")
        store.case_set(cid, status=_status_after(store, cid))
        if use_ai and (opts.get("ai_api_key") or "").strip():
            run_ai(store, cid, opts, g)
    except Exception as e:
        log(f"případ {cid}: sběr selhal {type(e).__name__}: {e}")
        store.case_set(cid, status="bez návrhu", report=f"Sběr důkazů selhal: {logsum.mask(e)[:200]}")


def trace_info(oid):
    """Posledni chybovy beh automatizace: kdy, jak je stary, zda pak prosel jiny beh, ktere kroky selhaly."""
    if not oid:
        return None
    try:
        from .wsclient import HAWS
        from . import core
        ws = HAWS(core.ws_url(), probes.cfg()["token"], 30)
    except Exception:
        return None
    try:
        runs = sorted(ws.call("trace/list", {"domain": "automation", "item_id": str(oid)}) or [],
                      key=lambda r: str((r.get("timestamp") or {}).get("start") or ""))
        bad = [r for r in runs if r.get("error")]
        if not bad:
            return {"runs": len(runs), "error_runs": 0}
        last = bad[-1]
        start = str((last.get("timestamp") or {}).get("start") or "")
        later_ok = any(str((r.get("timestamp") or {}).get("start") or "") > start and not r.get("error") and r.get("state") == "stopped"
                       for r in runs)
        try:
            age_h = (_dt.datetime.now(_dt.timezone.utc) - _dt.datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds() / 3600
        except ValueError:
            age_h = None
        tr = ws.call("trace/get", {"domain": "automation", "item_id": str(oid), "run_id": last.get("run_id")}) or {}
        failed = []
        for path, steps in (tr.get("trace") or {}).items():
            for s in steps if isinstance(steps, list) else []:
                pr = (s.get("result") or {}).get("params") or {}
                if s.get("error") and pr.get("service"):
                    failed.append({"path": path, "call": f"{pr.get('domain')}.{pr.get('service')}", "target": pr.get("target")})
        return {"runs": len(runs), "error_runs": len(bad), "last_error": start, "age_h": round(age_h, 1) if age_h is not None else None,
                "later_ok": later_ok, "error": str(last.get("error"))[:200], "failed": failed[:4]}
    except Exception as e:
        return {"chyba": probes.classify(e)[2]}
    finally:
        ws.close()


def _trace_summary(ws, oid):
    """Posledni behy automatizace z trace: kdy, jak dopadly a ktery krok selhal (na ktere entite)."""
    runs = ws.call("trace/list", {"domain": "automation", "item_id": oid}) or []
    runs = sorted(runs, key=lambda r: str((r.get("timestamp") or {}).get("start") or ""))[-5:]
    out = [{"start": (r.get("timestamp") or {}).get("start"), "state": r.get("state"), "error": r.get("error"),
            "script_execution": r.get("script_execution")} for r in runs]
    bad = next((r for r in reversed(runs) if r.get("error")), None)
    if bad:
        tr = ws.call("trace/get", {"domain": "automation", "item_id": oid, "run_id": bad.get("run_id")}) or {}
        failed = []
        for path, steps in (tr.get("trace") or {}).items():
            for s in steps if isinstance(steps, list) else []:
                if s.get("error"):
                    failed.append({"krok": path, "chyba": str(s.get("error"))[:200],
                                   "parametry": json.dumps((s.get("result") or {}).get("params") or {}, ensure_ascii=False)[:300]})
        out.append({"selhane_kroky": failed[:6]})
    return out


def _ai_extra(c, g):
    """Data, ktera Claude jinak nema: konfigurace a trace automatizaci, udaje ZHA o zarizenich, verze a log MA."""
    extra = {}
    eids = list((c["subjects"] or {}).get("entities") or [])
    try:
        from .wsclient import HAWS
        from . import core
        ws = HAWS(core.ws_url(), probes.cfg()["token"], 30)
    except Exception:
        ws = None
    try:
        autos = [e for e in eids if e.startswith("automation.")][:2]
        for a in autos:
            oid = ((g.states.get(a) or {}).get("attributes") or {}).get("id")
            if not oid:
                continue
            item = {}
            try:
                item["konfigurace"] = logsum.mask(probes.get(f"/core/api/config/automation/config/{oid}", timeout=15)[1].decode("utf-8", "replace"))[:6000]
            except Exception as e:
                item["konfigurace"] = f"nečitelná ({probes.classify(e)[2]}) – automatizace je asi jen v YAML"
            if ws:
                try:
                    item["trace"] = _trace_summary(ws, oid)
                except Exception as e:
                    item["trace"] = f"nečitelné: {probes.classify(e)[2]}"
            extra[a] = item
        if ws and "zha" in g.components:
            want = set()
            for e in eids + [x for v in extra.values() for x in re.findall(r"[a-z_]+\.[a-z0-9_]+", str(v.get("trace", "")) + str(v.get("konfigurace", "")))]:
                d = (g.entities.get(e) or {}).get("device_id")
                if d:
                    want.add(d)
            if want:
                rows = ws.call("zha/devices") or []
                extra["zha_zarizeni"] = [{"jmeno": r.get("user_given_name") or r.get("name"), "ieee": r.get("ieee"), "lqi": r.get("lqi"),
                                          "rssi": r.get("rssi"), "dostupne": r.get("available"), "naposledy": r.get("last_seen"),
                                          "napajeni": r.get("power_source"), "model": r.get("model")}
                                         for r in rows if r.get("device_reg_id") in want][:15]
    except Exception as e:
        extra["chyba_doplneni"] = probes.classify(e)[2]
    finally:
        if ws:
            ws.close()
    # diagnostika integrace (stejna jako „Stáhnout diagnostiku“ v HA; integrace tajne udaje samy redigují, HADS navic maskuje)
    try:
        entry_ids = []
        k = str(c.get("incident_key") or "")
        if k.startswith("entry:"):
            entry_ids.append(k[6:])
        for e in eids[:6]:
            en = g.entry_of(e)
            if en and en.get("entry_id") not in entry_ids:
                entry_ids.append(en["entry_id"])
        for eid_ in entry_ids[:2]:
            try:
                raw = probes.get(f"/core/api/diagnostics/config_entry/{eid_}", timeout=30, limit=400_000)[1]
                extra.setdefault("diagnostika_integrace", {})[eid_] = logsum.mask(raw.decode("utf-8", "replace"))[:6000]
            except Exception as e:
                extra.setdefault("diagnostika_integrace", {})[eid_] = f"nedostupná ({probes.classify(e)[2]})"
    except Exception:
        pass
    if str(c.get("incident_key") or "").startswith(("ma:", "net:")) or any(e.startswith("media_player.") for e in eids):
        try:
            a = next((x for x in addons_mod.list_addons() if re.search(r"music[-_ ]?assistant", x.get("slug", "") + x.get("name", ""), re.I)), None)
            if a:
                info = addons_mod._data(probes.get(f"/addons/{a['slug']}/info")[1])
                _, body = probes.get(f"/addons/{a['slug']}/logs", {"Range": "entries=:-3000:3000", "Accept": "text/plain"}, 3_000_000, timeout=40)
                lines = re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace")).splitlines()
                hits = [logsum.mask(l)[:260] for l in lines if re.search(r"airplay|keepalive|rtsp|DNS|stream|WARNING|ERROR", l, re.I)][-40:]
                extra["music_assistant"] = {"verze": info.get("version"), "verze_dostupna": info.get("version_latest"),
                                            "stav": info.get("state"), "log_vyber": hits}
        except Exception as e:
            extra["music_assistant"] = f"nečitelné: {probes.classify(e)[2]}"
    return extra


def _extra_cached(c, g, ttl=600):
    """Doplnena data (trace, ZHA, log MA, diagnostika) jsou drahe na sber – pro chat se drzi 10 min."""
    hit = _EXTRA_CACHE.get(c["id"])
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    extra = _ai_extra(c, g)
    _EXTRA_CACHE[c["id"]] = (time.time(), extra)
    return extra


def chat_precheck(store, cid, opts):
    if not (opts.get("ai_api_key") or "").strip():
        return "Claude API klíč není zadaný v nastavení aplikace"
    if cid in CHAT_BUSY:
        return "Claude ještě odpovídá na předchozí zprávu"
    if sum(1 for m in store.chat(cid) if m["role"] == "user") >= CHAT_MAX_USER:
        return f"limit {CHAT_MAX_USER} zpráv u jednoho případu je vyčerpán (ochrana rozpočtu) – založ nové hlášení"
    return None


def case_chat(store, cid, message, opts):
    CHAT_BUSY.add(cid)
    try:
        with AI_LOCK:
            c = store.case(cid)
            g = context.Graph()
            spent, _ = store.ai_spent_month()
            case_desc = {"nazev": c["title"], "stav": c["status"], "hlaseni_uzivatele": c["text"], "predmety": c["subjects"],
                         "hypotezy_HADS": [{"pricina": h["cause"], "jistota": h["confidence"]} for h in (c["hypotheses"] or [])],
                         "vysetreni_Claude": {k: (c["ai"] or {}).get(k) for k in ("cause", "confidence", "manual")} if c["ai"] else None,
                         "navrhy": [{"akce": p["action"], "popis": p["label"], "stav": p["status"], "poznamka": p.get("note")} for p in c["proposals"]],
                         "provedeni": [{"stav": x["state"], "kroky": [f"{s['step']}: {s['detail'][:120]}" for s in x["steps"]]} for x in c["executions"]][-3:],
                         "zprava": (c["report"] or "")[:600]}
            extra = _extra_cached(c, g)
            ev = {"doplnena_data_HADS": extra} if extra else {}
            if isinstance(c["evidence"], dict):
                ev.update(c["evidence"])
            elif c["evidence"]:
                ev["dukazy"] = c["evidence"]
            history = [m for m in store.chat(cid)][:-1]  # posledni je prave odeslana zprava
            out, meta = ai.chat(case_desc, ev, history, message, opts, spent)
        store.ai_add(cid, meta.get("model"), meta["usd"], dict(meta, kind="chat"))
        hyp = {"proposals": out.get("proposals") or []}
        added = _add_proposals(store, cid, [hyp], g, "Claude (chat)")
        if out.get("note"):
            evd = c["evidence"] if isinstance(c["evidence"], dict) else {"dukazy": c["evidence"]}
            evd.setdefault("poznamky_uzivatele", []).append(str(out["note"])[:300])
            store.case_set(cid, evidence=evd)
        store.chat_add(cid, "claude", str(out.get("reply") or "")[:6000],
                       {"usd": meta["usd"], "s": meta["s"], "searches": meta["searches"], "added": added,
                        "rejected": hyp.get("rejected", []), "case": out.get("case"), "sources": out.get("sources") or []})
        if added and store.case(cid)["status"] in ("bez návrhu", "nevyřešeno"):
            store.case_set(cid, status=_status_after(store, cid))
    except ai.AIError as e:
        store.chat_add(cid, "system", f"Claude neodpověděl: {e}")
    except Exception as e:
        store.chat_add(cid, "system", f"Chyba: {type(e).__name__}: {probes.classify(e)[2]}")
    finally:
        CHAT_BUSY.discard(cid)


def run_ai(store, cid, opts, g=None):
    c = store.case(cid)
    spent, _ = store.ai_spent_month()
    case_desc = {"nazev": c["title"], "hlaseni_uzivatele": c["text"], "predmety": c["subjects"],
                 "hypotezy_HADS_bez_AI": [{"pricina": h["cause"], "jistota": h["confidence"]} for h in (c["hypotheses"] or [])]}
    store.case_set(cid, status="vyšetřuje se")
    try:
        g = g or context.Graph()
        extra = _ai_extra(c, g)
        ev = {"doplnena_data_HADS": extra} if extra else {}
        if isinstance(c["evidence"], dict):
            ev.update(c["evidence"])
        elif c["evidence"]:
            ev["dukazy"] = c["evidence"]
        with AI_LOCK:
            out, meta = ai.investigate(case_desc, ev, opts, spent)
    except ai.AIError as e:
        store.case_set(cid, ai={"error": str(e)}, status=_status_after(store, cid))
        return False
    except Exception as e:
        store.case_set(cid, ai={"error": f"{type(e).__name__}: {probes.classify(e)[2]}"}, status=_status_after(store, cid))
        return False
    store.ai_add(cid, meta.get("model"), meta["usd"], meta)
    out["_meta"] = meta
    if "cause" in out:
        hyp = {"cause": out.get("cause"), "confidence": out.get("confidence"), "because": out.get("because") or [],
               "proposals": out.get("proposals") or [], "manual": out.get("manual") or [], "verify": out.get("verify") or "",
               "sources": out.get("sources") or [], "origin": "Claude"}
        g = g or context.Graph()
        _add_proposals(store, cid, [hyp], g, "Claude")
        out["rejected"] = hyp.get("rejected", [])
    store.case_set(cid, ai=out, status=_status_after(store, cid))
    c = store.case(cid)
    notify.send(f"case_{cid}", f"HADS: vyšetřeno – {c['title']}",
                f"Příčina: {out.get('cause') or out.get('error')}\nNávrhů ke schválení: "
                f"{sum(1 for p in c['proposals'] if p['status'] == 'navrženo')}", opts.get("notify", True))
    return True


def _report_addon(g, text, eids):
    """Aplikace k hlaseni: jmenovana v textu, nebo ta, ktera obsluhuje integraci predmetu (MA, Zigbee2MQTT, Matter…)."""
    try:
        return resolver.match_addon(g, text) or addon_for_platforms(g, sorted({(g.entities.get(x) or {}).get("platform") for x in eids} - {None}))
    except Exception:
        return None


def _chosen_devices(g, res):
    ch = (res or {}).get("chosen") or {}
    return [g.devices[ch["id"]]] if ch.get("kind") == "device" and ch.get("id") in g.devices else []


def resolve_subject(store, cid, g, text, when, opts, pinned=None, allow_ai=True):
    """Univerzalni rozpoznani zarizeni (resolver). Kdyz neni jasne a Claude je zapnuty, rozhodne ze seznamu kandidatu."""
    eids, res = resolver.resolve_report(g, text, when, pinned)
    if not eids and res.get("candidates") and allow_ai and (opts.get("ai_api_key") or "").strip() and opts.get("ai_on_report", True):
        try:
            spent, _ = store.ai_spent_month()
            with AI_LOCK:
                pick, meta = ai.pick_subject(text, res["candidates"], opts, spent)
            store.ai_add(cid, meta.get("model"), meta["usd"], dict(meta, purpose="rozpoznání zařízení"))
            if pick is not None and 0 <= pick < len(res["candidates"]):
                res["chosen"] = dict(res["candidates"][pick], by="Claude")
                res["confidence"] = "Claude"
                eids = resolver.Resolver(g).subject_entities(res["chosen"], text)
        except Exception as e:
            res["ai_error"] = str(e)[:200]
    return eids, res


def case_from_report(store, text, who, opts):
    text = text.strip()[:1000]
    cid = store.case_new("hlášení", text[:80], text, {}, None, who)
    store.audit("nové hlášení", f"případ {cid}: {text[:200]}")

    def work():
        g = context.Graph()
        when = context.parse_when(text)
        eids, res = resolve_subject(store, cid, g, text, when, opts)
        words = [w for w in context.fold(text).split() if len(w) > 4][:3]
        build_case(store, cid, eids, _report_addon(g, text, eids), words if not eids else [], opts, g,
                   use_ai=bool(opts.get("ai_on_report", True)) and bool(eids or when), devices=_chosen_devices(g, res),
                   when=when, text=text, resolution=res)
    threading.Thread(target=work, daemon=True).start()
    return cid


def case_from_incident(store, inc, opts, use_ai=False, background=True):
    old = store.case_for_incident(inc["key"])
    if old and store.case(old)["status"] in OPEN:
        return old
    cid = store.case_new("nález", inc["title"], inc.get("what") or "", {}, inc["key"], "HADS")

    def work():
        g = context.Graph()
        eids, slug, needles = subjects_from_incident(inc, g)
        build_case(store, cid, eids, slug, needles, opts, g, use_ai, inc)
    if background:
        threading.Thread(target=work, daemon=True).start()
    else:
        work()
    return cid


def rebuild_case(store, cid, opts, background=True, keep_ai=False):
    """Znovu vysetrit (nove vzorce, cerstva data). Rozhodnute navrhy zustavaji. keep_ai: rozbor Clauda zustane (prepocet po aktualizaci)."""
    c = store.case(cid)
    if not c:
        raise KeyError("případ neexistuje")
    if c["status"] in ("provádí se", "vyšetřuje se"):
        raise RuntimeError("případ se právě zpracovává")
    store.proposals_drop_pending(cid)
    if keep_ai:
        store.case_set(cid, status="vyšetřuje se", hypotheses=[])
    else:
        store.case_set(cid, status="vyšetřuje se", hypotheses=[], ai=None)
    inc = next((i for i in store.incidents() if i["key"] == c["incident_key"]), None) if c["incident_key"] else None

    def work():
        g = context.Graph()
        if inc:
            eids, slug, needles = subjects_from_incident(inc, g)
            build_case(store, cid, eids, slug, needles, opts, g, False, inc)
        else:  # hlaseni: stejne jako pri zalozeni (zarizeni + cas vztazeny k okamziku hlaseni)
            text = c["text"] or c["title"]
            ref = _dt.datetime.fromtimestamp(c["created"]) if c.get("created") else None
            when = context.parse_when(text, ref)
            pinned = (c.get("subjects") or {}).get("pinned")
            eids, res = resolve_subject(store, cid, g, text, when, opts, pinned=pinned, allow_ai=False)
            words = [w for w in context.fold(text).split() if len(w) > 4][:3]
            build_case(store, cid, eids, _report_addon(g, text, eids), words if not eids else [], opts, g, False,
                       devices=_chosen_devices(g, res), when=when, text=text, resolution=res)
    if background:
        threading.Thread(target=work, daemon=True).start()
    else:
        work()


# ---- schvaleni a provedeni -----------------------------------------------------

def decide(store, pid, decision, who, opts, allow_ha_backup=False):
    p = store.proposal(pid)
    if not p:
        raise KeyError("návrh neexistuje")
    now = time.time()
    if decision == "undo":  # omylem zamitnuto / „udelam rucne“ -> zpet k rozhodnuti
        if p["status"] not in ("zamítnuto", "ručně"):
            raise ValueError(f"rozhodnutí ve stavu {p['status']} nejde vrátit")
        store.proposal_set(pid, status="navrženo", decided_at=None, decided_by=None)
        store.audit("rozhodnutí vráceno", f"návrh {pid}: {p['label']} – zpět na navrženo ({who})")
        store.case_set(p["case_id"], status=_status_after(store, p["case_id"]))
        return "navrženo"
    if p["status"] not in ("navrženo", "čeká na zálohu", "selhalo", "vráceno"):
        raise ValueError(f"návrh je ve stavu {p['status']}")
    if decision == "reject":
        store.proposal_set(pid, status="zamítnuto", decided_at=now, decided_by=who)
        store.audit("zamítnuto", f"návrh {pid}: {p['label']} ({who})")
        store.case_set(p["case_id"], status=_status_after(store, p["case_id"]))
        return "zamítnuto"
    if decision == "manual":
        store.proposal_set(pid, status="ručně", decided_at=now, decided_by=who)
        store.audit("provede ručně", f"návrh {pid}: {p['label']} ({who})")
        store.case_set(p["case_id"], status="ruční zásah")
        return "ručně"
    if decision != "approve":
        raise ValueError("neznámé rozhodnutí")
    c0 = store.case(p["case_id"])
    inc0 = next((i for i in store.incidents() if i["key"] == c0["incident_key"]), None) if c0 and c0["incident_key"] else None
    if inc0 and inc0["status"] != "open" and p["status"] == "navrženo":
        raise ValueError("Problém se od " + time.strftime("%d. %m. %H:%M", time.localtime(inc0["recovered_at"] or time.time())) +
                         " neprojevuje (nejspíš vyřešen mimo HADS), oprava by nic neřešila. Případ zavři, nebo dej Znovu vyšetřit.")
    if not EXEC_LOCK.acquire(blocking=False):
        raise RuntimeError("právě probíhá jiná oprava")
    store.proposal_set(pid, status="schváleno", decided_at=now, decided_by=who)
    store.audit("schváleno", f"návrh {pid}: {p['label']} ({who})")

    def work():
        try:
            execute(store, p, opts, allow_ha_backup)
        except Exception as e:
            log(f"oprava {pid} selhala: {traceback.format_exc()[-400:]}")
            store.proposal_set(pid, status="selhalo", note=logsum.mask(e)[:300])
        finally:
            EXEC_LOCK.release()
    threading.Thread(target=work, daemon=True).start()
    return "schváleno"


STATELESS = {"button", "input_button", "event", "scene", "notify", "tts", "stt", "conversation", "image", "update", "wake_word", "ai_task"}
# akce, po kterych entita zamerne zmizi nebo prestane hlasit stav – „funkcni overeni stavem“ u nich nema smysl
NO_STATE_CHECK = {"entity_remove", "entity_disable", "entity_hide", "integration_remove", "integration_disable", "device_remove",
                  "automation_create", "backup_full", "repair_ignore", "statistics_clear", "recorder_purge_entities",
                  "file_delete", "dns_fallback", "logger_debug"}


def _subject_check(store, cid):
    c = store.case(cid)
    eids = (c["subjects"] or {}).get("entities") or []
    if not eids:
        return None, "případ nemá konkrétní entity, ověřuje se jen samotná oprava"
    try:
        states = {s["entity_id"]: s.get("state") for s in json.loads(probes.get("/core/api/states", limit=8_000_000, timeout=30)[1])}
    except Exception as e:
        return False, f"stavy entit nešlo přečíst: {probes.classify(e)[2]}"
    # tlacitka, udalosti, sceny…: „unknown“ je jejich normalni stav (dokud je nikdo nezmackne)
    bad = {e: states.get(e, "neexistuje") for e in eids
           if states.get(e) in ("unavailable", None) or (states.get(e) == "unknown" and e.split(".")[0] not in STATELESS)}
    # odstranena entita je u entity_remove v poradku
    return (not bad), ("všechny entity případu mají platný stav" if not bad else f"stále bez platného stavu: {bad}")


def execute(store, p, opts, allow_ha_backup=False):
    a = actions.CATALOG[p["action"]]
    cid = p["case_id"]
    xid = store.exec_new(p["id"], cid)
    steps = []

    def step(name, ok, detail):
        steps.append({"ts": time.time(), "step": name, "ok": ok, "detail": logsum.mask(detail)[:500]})
        store.exec_set(xid, steps=steps)

    store.case_set(cid, status="provádí se")
    params = dict(p["params"])
    if getattr(a, "diagnostic", False):
        params["_case"] = cid
    if a.backup:
        b = backup.habs_backup(opts)
        if not b["ok"] and allow_ha_backup:
            step("záloha HABS", False, b["detail"])
            b = backup.ha_backup(p["label"])
        step(f"záloha ({b['method']})", b["ok"], b["detail"])
        if not b["ok"]:
            store.exec_set(xid, state="zastaveno – bez zálohy", finished=time.time())
            store.proposal_set(p["id"], status="čeká na zálohu", note=b["detail"])
            store.case_set(cid, status="čeká na zálohu")
            notify.send(f"case_{cid}", "HADS: oprava čeká na zálohu", f"{p['label']}\n{b['detail']}", opts.get("notify", True))
            return
    snap = None
    try:
        snap = a.snapshot(params)
        if snap is not None:
            store.exec_set(xid, snapshot=snap)
            step("snímek původního stavu", True, "uložen pro případné vrácení")
    except Exception as e:
        step("snímek původního stavu", False, probes.classify(e)[2])
        if a.reversible:
            store.exec_set(xid, state="zastaveno", finished=time.time())
            store.proposal_set(p["id"], status="selhalo", note="nelze uložit původní stav pro vrácení")
            store.case_set(cid, status=_status_after(store, cid))
            return
    try:
        r = a.execute(params)
        step("provedení", True, f"{a.describe(params)} → {json.dumps(r, ensure_ascii=False, default=str)[:200]}")
    except Exception as e:
        step("provedení", False, f"{type(e).__name__}: {probes.classify(e)[2]}")
        store.exec_set(xid, state="selhalo", finished=time.time())
        store.proposal_set(p["id"], status="selhalo", note=probes.classify(e)[2])
        store.case_set(cid, status="nevyřešeno", report=f"Oprava „{p['label']}“ se nepodařila provést: {probes.classify(e)[2]}")
        return
    try:
        ok, detail = a.verify(params)
    except Exception as e:
        ok, detail = False, probes.classify(e)[2]
    step("ověření opravy", ok, detail)
    time.sleep(WAIT["settle"])
    if a.id in NO_STATE_CHECK or (a.id == "ws_admin" and params.get("type") in ("config_entries/disable",)):
        sok, sdetail = None, "tahle oprava stav entit nemění (odstranění, skrytí, pojistka, záloha…) – ověřuje se jen samotná oprava"
    else:
        sok, sdetail = _subject_check(store, cid)
    step("funkční ověření případu", sok, sdetail)
    if getattr(a, "diagnostic", False):  # sber dat, ne oprava
        store.exec_set(xid, state="hotovo" if ok else "neověřeno", finished=time.time())
        store.proposal_set(p["id"], status="provedeno" if ok else "provedeno, neověřeno")
        store.case_set(cid, status="sbírá data", report=f"{p['label']}: {detail}.\nNic se neopravuje – po skončení HADS sám přidá zachycený log "
                                                       "k důkazům a připomene „Vyšetřit s Claudem znovu“.")
        store.audit("sběr dat spuštěn", f"případ {cid}: {p['label']}")
        return
    success = ok and sok is not False
    store.exec_set(xid, state="hotovo" if success else "neověřeno", finished=time.time())
    store.proposal_set(p["id"], status="provedeno" if success else "provedeno, neověřeno")
    now = time.time()
    wh = getattr(a, "watch_h", WATCH_H)
    functional = sok is True  # entity pripadu maji platny stav = funkcne overeno; jinak jen overene nastaveni
    verdict = ("ověřeno, funguje" if functional else "nastavení ověřeno – jestli to závadu odstranilo, ukáže sledování") if success \
        else "provedeno, ale ověření neprošlo"
    watch_txt = f"{wh} h" if wh < 48 else f"{round(wh / 24)} dní"
    report = (f"Oprava: {p['label']}\nNástroj: {a.tool}\nVýsledek: {verdict}\n"
              f"Ověření: {detail}; {sdetail}\n" + (f"HADS bude {watch_txt} sledovat, zda se závada nevrátí." if success else
                                                  "Případ zůstává otevřený; zkus jiný návrh nebo vyšetření s Claudem."))
    store.case_set(cid, status="vyřešeno" if success else "nevyřešeno", report=report,
                   resolved_at=now if success else None, watch_until=now + wh * 3600 if success else None)
    store.audit("oprava dokončena" if success else "oprava neověřena", f"případ {cid}, návrh {p['id']}: {p['label']}")
    notify.send(f"case_{cid}", f"HADS: {'opraveno' if success else 'oprava neověřena'} – {store.case(cid)['title']}", report,
                opts.get("notify", True))


def rollback(store, xid, who):
    with store._conn() as c:
        r = c.execute("SELECT proposal_id, case_id FROM executions WHERE id=?", (xid,)).fetchone()
    if not r:
        raise KeyError("provedení neexistuje")
    p = store.proposal(r[0])
    a = actions.CATALOG[p["action"]]
    snap = store.exec_snapshot(xid)
    a.rollback(p["params"], snap)
    store.proposal_set(p["id"], status="vráceno", note=f"vráceno ({who})")
    store.case_set(r[1], status="nevyřešeno", report=f"Oprava „{p['label']}“ byla vrácena zpět ({who}).")
    store.audit("vráceno", f"provedení {xid}: {p['label']} ({who})")


# ---- po kazde kontrole -----------------------------------------------------------

def _relate(store, case, key, title):
    subj = dict(case["subjects"] or {})
    rel = list(subj.get("related") or [])
    if key not in [r.get("key") for r in rel]:
        rel.append({"key": key, "title": title})
        subj["related"] = rel[-10:]
        store.case_set(case["id"], subjects=subj)
        store.audit("související nález", f"případ {case['id']}: {title}")


def after_run(store, opts):
    """Automaticke pripady pro vazne nalezy, sledovani navratu, overeni rucnich zasahu, denni souhrn."""
    incs = {i["key"]: i for i in store.incidents()}
    now = time.time()
    from . import VERSION
    if store.meta_get("engine_version") != VERSION:
        store.meta_set("engine_version", VERSION)
        for c in store.cases(limit=100):
            inc = incs.get(c["incident_key"]) if c["incident_key"] else None
            ev_ts = ((inc or {}).get("evidence") or {}).get("last_event_ts")
            if c["status"] == "nevyřešeno" and c.get("resolved_at") and ev_ts and ev_ts < c["resolved_at"] \
                    and "vrátila během sledování" in str(c["report"] or "").replace("se během sledování vrátila", "vrátila během sledování"):
                wh = 7 * 24
                store.case_set(c["id"], status="vyřešeno", watch_until=c["resolved_at"] + wh * 3600,
                               report=str(c["report"]).split("\nZávada se během sledování vrátila")[0]
                               + "\nOprava: hlášení „závada se vrátila“ bylo chybné (staré výpadky z doby před opravou). Sledování pokračuje 7 dní.")
                store.audit("případ opraven", f"případ {c['id']}: chybné „závada se vrátila“ zrušeno")
        for c in store.cases(limit=100):
            inc = incs.get(c["incident_key"]) if c["incident_key"] else None
            # kazdy otevreny pripad se po aktualizaci prepocita novymi vzorci (rozhodnute navrhy i rozbor Clauda zustavaji);
            # u nalezu jen kdyz se porad projevuje, u hlaseni vzdy
            live = inc is None or inc["status"] == "open"
            stuck = c["status"] == "nevyřešeno"
            if c["status"] in ("návrh připraven", "bez návrhu", "nevyřešeno") and live:
                try:
                    rebuild_case(store, c["id"], opts, background=False, keep_ai=True)
                    if stuck and store.case(c["id"])["status"] == "bez návrhu":
                        store.case_set(c["id"], status="nevyřešeno")
                except Exception as ex:
                    log(f"přepočet případu {c['id']} selhal: {ex}")
    # navrat / overeni
    for c in store.cases(limit=100):
        k = c["incident_key"]
        inc = incs.get(k) if k else None
        aggregate = bool(k) and k.startswith(("entities:many", "inspector_unavail:", "hadocs:"))
        if c["status"] == "vyřešeno" and c["watch_until"] and now < c["watch_until"] and inc and aggregate:
            pass  # souhrnny nalez (napr. hromadne nedostupne po restartu HA) neni navrat zavady opravene jednou entitou
        elif c["status"] == "vyřešeno" and c["watch_until"] and now < c["watch_until"] and inc:
            ev_ts = (inc.get("evidence") or {}).get("last_event_ts")
            back = (ev_ts > (c["resolved_at"] or 0) + 60) if ev_ts else (inc["last_seen"] > (c["resolved_at"] or 0) + 60)
            if inc["status"] == "open" and back:
                store.case_set(c["id"], status="nevyřešeno", watch_until=None,
                               report=(c["report"] or "") + "\nZávada se během sledování vrátila – oprava nepomohla.")
                store.audit("závada se vrátila", f"případ {c['id']}")
                notify.send(f"case_{c['id']}", f"HADS: závada se vrátila – {c['title']}", "Oprava nepomohla. Případ je znovu otevřený.",
                            opts.get("notify", True))
        if c["status"] == "ruční zásah":
            fixed = (inc and inc["status"] != "open") if k else _subject_check(store, c["id"])[0]
            if fixed:
                store.case_set(c["id"], status="vyřešeno", resolved_at=now, watch_until=now + WATCH_H * 3600,
                               report="Po tvém ručním zásahu kontrola potvrdila, že se závada neprojevuje. HADS 24 h sleduje návrat.")
                notify.dismiss(f"case_{c['id']}")
        if c["status"] == "vyřešeno" and c["watch_until"] and now >= c["watch_until"]:
            store.case_set(c["id"], status="zavřeno", watch_until=None)
            notify.dismiss(f"case_{c['id']}")
    # pripady, jejichz nalez sam zmizel a nikdo nerozhodl
    for c in store.cases(limit=100):
        k = c["incident_key"]
        st_s = stable_s(k)
        gone = k and (k not in incs or (incs[k]["status"] != "open" and now - (incs[k]["recovered_at"] or now) > st_s))
        if gone and c["status"] in ("návrh připraven", "bez návrhu", "nevyřešeno"):
            if not any(p["status"] not in IDLE_P for p in c["proposals"]):
                dur = f"{st_s // 60} min" if st_s < 3600 else f"{st_s // 3600} h"
                store.case_set(c["id"], status="zavřeno", report=AUTO_CLOSE_MSG + f" déle než {dur} (zmizela sama nebo jsi ji vyřešil mimo HADS; HADS nic neprováděl).")
                notify.dismiss(f"case_{c['id']}")
    # slouceni: pripad z nastroje (HADocs) se stejnou integraci jako pripad HADS -> jen souvisejici nalez
    open_cases = [c for c in store.cases(limit=100) if c["status"] in OPEN]
    for c in open_cases:
        if not str(c["incident_key"] or "").startswith("hadocs:"):
            continue
        tags = set((c["subjects"] or {}).get("tags") or [])
        host = next((o for o in open_cases if o["id"] != c["id"] and not str(o["incident_key"] or "").startswith("hadocs:")
                     and tags & set((o["subjects"] or {}).get("tags") or [])), None)
        if host and all(p["status"] == "navrženo" for p in c["proposals"]):
            _relate(store, host, c["incident_key"], c["title"])
            store.case_set(c["id"], status="zavřeno", report=f"Sloučeno s případem „{host['title']}“ (stejná integrace).")
            notify.dismiss(f"case_{c['id']}")
    # nove pripady pro vazne nalezy
    made = 0
    for i in incs.values():
        if made >= 3:
            break
        if i["status"] != "open" or i["ignored"] or i["severity"] not in ("high", "medium"):
            continue
        old = store.case_for_incident(i["key"])
        if old:
            oc = store.case(old)
            ev_ts = (i.get("evidence") or {}).get("last_event_ts")
            if oc["status"] == "zavřeno" and oc.get("resolved_at") and ev_ts and ev_ts > oc["resolved_at"] + 60 \
                    and not str(oc["report"] or "").startswith(AUTO_CLOSE_MSG):
                store.case_set(old, status="nevyřešeno", report=(oc["report"] or "") + "\nZávada se po sledování vrátila – případ znovu otevřen.")
                store.audit("případ znovu otevřen", f"případ {old}: {oc['title']} (nová událost po opravě)")
                made += 1
                continue
            if oc["status"] == "zavřeno" and str(oc["report"] or "").startswith(AUTO_CLOSE_MSG):
                store.case_set(old, report="Závada se vrátila – případ znovu otevřen.")
                store.audit("případ znovu otevřen", f"případ {old}: {oc['title']}")
                try:
                    rebuild_case(store, old, opts, background=False)
                except Exception as ex:
                    log(f"znovuotevření {old} selhalo: {ex}")
                made += 1
            continue
        tags = set(incident_tags(i))
        host = next((o for o in store.cases(limit=100) if o["status"] in OPEN and tags & set((o["subjects"] or {}).get("tags") or [])), None)
        if host:
            if i["key"] not in [r.get("key") for r in (host["subjects"] or {}).get("related") or []]:
                _relate(store, host, i["key"], i["title"])
            continue
        cid = case_from_incident(store, i, opts, use_ai=bool(opts.get("ai_auto_high")) and i["severity"] == "high", background=False)
        made += 1
        c = store.case(cid)
        if (i["severity"] == "high" or c["proposals"]) and not i["key"].startswith(("hadocs:", "watchman", "inspector:")):
            notify.send(f"case_{cid}", f"HADS: {i['title']}",
                        f"{i.get('what') or ''}\nNávrhů ke schválení: {sum(1 for p in c['proposals'] if p['status'] == 'navrženo')}",
                        opts.get("notify", True))
    # denni souhrn (jednou denne po 8. hodine)
    day = time.strftime("%Y-%m-%d")
    if time.localtime().tm_hour >= 8 and store.meta_get("summary_day") != day:
        store.meta_set("summary_day", day)
        open_cases = [c for c in store.cases(limit=100) if c["status"] in OPEN]
        if open_cases:
            notify.send("summary", "HADS: denní souhrn", "Otevřené případy:\n" + "\n".join(
                f"- {c['title']} ({c['status']})" for c in open_cases[:10]), opts.get("notify", True))
