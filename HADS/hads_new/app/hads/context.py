"""Graf domacnosti a sber dukazu z vice zdroju (orchestr). Jen cteni.
entita -> zarizeni -> integrace (config entry) -> aplikace; k tomu stavy, historie, logy a nastroje."""
import json, re, time, unicodedata, urllib.parse

from . import addons as addons_mod, core, logsum, probes, providers
from .wsclient import HAWS


def fold(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


class Graph:
    """Snimek registru a stavu. Nacita se jednim WS spojenim."""

    def __init__(self):
        self.t = time.time()
        c = probes.cfg()
        self.states = {s["entity_id"]: s for s in json.loads(probes.get("/core/api/states", limit=8_000_000, timeout=30)[1])
                       if isinstance(s, dict) and "entity_id" in s}
        cfg = json.loads(probes.get("/core/api/config", timeout=20)[1])
        self.components = set(cfg.get("components") or [])
        ws = HAWS(core.ws_url(), c["token"], max(c["timeout"], 30))
        try:
            self.entities = {e["entity_id"]: e for e in ws.call("config/entity_registry/list") if e.get("entity_id")}
            self.devices = {d["id"]: d for d in ws.call("config/device_registry/list") if d.get("id")}
            try:
                self.entries = {e["entry_id"]: e for e in ws.call("config_entries/get") if e.get("entry_id")}
            except Exception:
                self.entries = {}
            try:
                self.area_full = {a["area_id"]: a for a in ws.call("config/area_registry/list")}
            except Exception:
                self.area_full = {}
            self.areas = {k: a.get("name") for k, a in self.area_full.items()}
            self.floors, self.labels = {}, {}
            try:  # patra a stitky: pro hledani zarizeni z hlaseni („v prizemi“, „venkovni“)
                self.floors = {f["floor_id"]: f for f in ws.call("config/floor_registry/list") or []}
                self.labels = {x["label_id"]: x for x in ws.call("config/label_registry/list") or []}
            except Exception:
                pass
            try:
                self.zha = {d.get("device_reg_id") or d.get("ieee"): d for d in ws.call("zha/devices")} if "zha" in self.components else {}
            except Exception:
                self.zha = {}
            try:
                d = ws.call("repairs/list_issues")
                self.repairs = [i for i in ((d.get("issues") if isinstance(d, dict) else d) or []) if not i.get("ignored")]
            except Exception:
                self.repairs = []
            try:
                self.syslog = ws.call("system_log/list") or []
            except Exception:
                self.syslog = []
        finally:
            ws.close()
        self.addons = []
        try:
            self.addons = addons_mod.list_addons()
        except Exception:
            pass

    # ---- dotazy
    def name(self, eid):
        s = self.states.get(eid) or {}
        e = self.entities.get(eid) or {}
        return (s.get("attributes") or {}).get("friendly_name") or e.get("name") or e.get("original_name") or eid

    def device_of(self, eid):
        e = self.entities.get(eid) or {}
        return self.devices.get(e.get("device_id"))

    def entry_of(self, eid):
        e = self.entities.get(eid) or {}
        return self.entries.get(e.get("config_entry_id"))

    def device_entities(self, dev_id):
        return [k for k, e in self.entities.items() if e.get("device_id") == dev_id]

    def zha_of_device(self, dev):
        if not dev:
            return None
        z = self.zha.get(dev["id"])
        if z:
            return z
        for ident in dev.get("identifiers") or []:
            if isinstance(ident, (list, tuple)) and len(ident) == 2 and ident[0] == "zha":
                for d in self.zha.values():
                    if d.get("ieee") == ident[1]:
                        return d
        return None

    def area(self, eid):
        e = self.entities.get(eid) or {}
        dev = self.device_of(eid) or {}
        return self.areas.get(e.get("area_id") or dev.get("area_id"))

    def dev_name(self, d):
        return d.get("name_by_user") or d.get("name") or ""

    def match_devices(self, text, limit=3):
        """Zarizeni, jejichz jmeno je v hlaseni cele (i zakazana a bez entit)."""
        words = [w for w in set(fold(text).split()) if len(w) > 2]
        full = " " + " ".join(fold(text).split()) + " "
        out = []
        for d in self.devices.values():
            nm = fold(self.dev_name(d)).split()
            if not nm:
                continue
            # sluzby (Home Assistant, Music Assistant, Supervisor, Sun…) nejsou fyzicka zarizeni: jen pri presnem jmenu
            if d.get("entry_type") == "service" and (" " + " ".join(nm) + " ") not in full:
                continue
            # slovo se shoduje cele, nebo jde o cesky pad (lisi se nejvys o 2 znaky): kuchyne ~ kuchyni, ale home ≠ homepod
            hit = sum(1 for n in nm if any(w == n or (w.startswith(n[:max(3, len(n) - 2)]) and abs(len(w) - len(n)) <= 2
                                                      and len(n) > 3) for w in words))
            if hit == len(nm) and (len(nm) > 1 or len(nm[0]) > 4):
                out.append((len(nm), d))
        out.sort(key=lambda x: -x[0])
        return [d for _, d in out[:limit]]

    def match(self, text, limit=8):
        """Najde entity podle popisu („nesviti svetlo v kuchyni“). Bez AI: shoda slov v nazvu, oblasti, entity_id."""
        stop = {"v", "ve", "na", "se", "je", "to", "a", "ne", "nefunguje", "nesviti", "nejde", "mi", "uz", "zase", "porad",
                "proc", "co", "the", "ani", "jak", "u", "do", "z", "ze", "by", "pri", "po", "od", "jsem", "neni",
                "dnes", "vcera", "rano", "vecer", "odpoledne", "cca", "kolem", "asi", "kde", "jako", "kdyz", "samo", "samovolne",
                "bylo", "byl", "byla", "bezel", "bezelo", "hral", "hralo", "hrala", "prestal", "prestalo", "prestala", "vyplo",
                "vypnul", "vyplo", "zase", "nekdy", "obcas", "hodin", "minut", "home", "assistant"}
        words = [w for w in fold(text).split() if len(w) > 1 and w not in stop and not re.match(r"^\d", w)]
        if not words:
            return []
        stems = [w[:max(3, len(w) - 2)] for w in words]  # cesky pady: kuchyni ~ kuchyn
        media = bool(MEDIA_WORDS.search(fold(text)))
        scored = []
        for eid in self.states:
            dev = self.device_of(eid) or {}
            hay = fold(" ".join([eid.replace("_", " ").replace(".", " "), self.name(eid), self.area(eid) or "",
                                 dev.get("name_by_user") or dev.get("name") or "",
                                 str((self.entities.get(eid) or {}).get("platform") or "").replace("_", " ")]))
            sc = sum(2 if re.search(r"\b" + re.escape(st), hay) else 0 for st in stems)
            if sc and dev.get("entry_type") == "service":  # entity sluzby (Home Assistant, Sun…) jen kdyz nic jineho
                sc -= 2
            if sc > 0 and media and eid.startswith("media_player."):
                sc += 3
            if sc > 0:
                st = self.states[eid].get("state")
                sc += 1 if st in ("unavailable", "unknown") else 0
                sc += 1 if eid.split(".")[0] in ("light", "switch", "climate", "cover", "media_player", "lock", "fan", "sensor", "binary_sensor") else 0
                scored.append((sc, eid))
        devs = {d["id"] for d in self.match_devices(text)}
        if devs:  # cele jmeno zarizeni v hlaseni: jeho entity maji prednost
            scored = [(sc + (10 if (self.entities.get(e) or {}).get("device_id") in devs else 0), e) for sc, e in scored]
        scored = [(sc - (2 if (self.entities.get(e) or {}).get("entity_category") else 0), e) for sc, e in scored]
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [e for _, e in scored[:limit]]


MEDIA_WORDS = re.compile(r"\b(radi|hudb|prehrav|pisn|playlist|stanic|homepod|airplay|sonos|reprak|repro|music|spotify|podcast|zvuk|media)", re.I)


def history(eid, hours=24):
    start = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - hours * 3600)) + "+00:00"
    q = urllib.parse.urlencode({"filter_entity_id": eid, "minimal_response": "", "no_attributes": ""})
    try:
        rows = json.loads(probes.get(f"/core/api/history/period/{urllib.parse.quote(start)}?{q}", limit=2_000_000, timeout=20)[1])
        rows = rows[0] if rows else []
    except Exception as e:
        return {"error": probes.classify(e)[2]}
    states = [r.get("state") for r in rows]
    una = sum(1 for s in states if s == "unavailable")
    last_ok = next((r.get("last_changed") for r in reversed(rows) if r.get("state") not in ("unavailable", "unknown")), None)
    return {"changes": len(rows), "unavailable_periods": una, "last_good": last_ok,
            "recent": [(r.get("last_changed", "")[:19], r.get("state")) for r in rows[-8:]]}


def logbook(eid, hours=24):
    start = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - hours * 3600)) + "+00:00"
    try:
        rows = json.loads(probes.get(f"/core/api/logbook/{urllib.parse.quote(start)}?entity={urllib.parse.quote(eid)}",
                                     limit=1_000_000, timeout=20)[1])
        return [{"when": r.get("when", "")[:19], "msg": logsum.mask(r.get("message") or r.get("state") or "")[:120]}
                for r in rows[-8:]]
    except Exception as e:
        return {"error": probes.classify(e)[2]}


def syslog_for(g, needles):
    out = []
    for r in g.syslog:
        msg = r.get("message")
        msg = " ".join(msg) if isinstance(msg, list) else str(msg or "")
        hay = (str(r.get("name")) + " " + msg + " " + str(r.get("source"))).lower()
        if any(n and n.lower() in hay for n in needles):
            out.append({"level": r.get("level"), "name": r.get("name"), "count": r.get("count"),
                        "message": logsum.mask(msg)[:300]})
    return out[:8]


def tool_cache(opts):
    """Data nastroju, ktera se ctou jednou za vysetrovani (Inspector, HADocs)."""
    ctx = {"addons": [], "addon_details": {}}
    try:
        ctx["addons"] = addons_mod.list_addons()
    except Exception:
        return {}
    out = {}
    for key, rx, ep, opt in (("inspector", r"automation[-_ ]?inspector", "/api/v1/inspection", "inspector_url"),
                             ("hadocs", r"hadocs", "/api/summary", "hadocs_url")):
        a = providers.find_addon(ctx, rx)
        if not a or a.get("state") != "started":
            continue
        try:
            i = addons_mod._data(probes.get(f"/addons/{a['slug']}/info")[1])
            ctx["addon_details"][a["slug"]] = {"hostname": i.get("hostname"), "ingress_port": i.get("ingress_port"),
                                                "ports": sorted((i.get("network") or {}).keys())}
            for base in providers.candidate_bases(ctx, a, (opts or {}).get(opt)):
                try:
                    out[key] = json.loads(probes.get_url(base + ep, 15, 4_000_000)[1])
                    break
                except Exception:
                    continue
        except Exception:
            continue
    return out


def mentions(obj, needle, path="", hits=None, depth=0):
    """Najde mista v JSONu nastroje, kde se objevuje entita (napr. automatizace z Inspectoru)."""
    hits = [] if hits is None else hits
    if len(hits) >= 8 or depth > 6:
        return hits
    if isinstance(obj, dict):
        label = obj.get("alias") or obj.get("name") or obj.get("entity_id") or obj.get("id") or obj.get("title")
        for k, v in obj.items():
            if isinstance(v, str) and needle in v:
                hits.append({"where": (path + "/" + str(label or k))[:120], "field": k})
                break
            mentions(v, needle, path + "/" + str(label or k), hits, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:500]:
            mentions(v, needle, path, hits, depth + 1)
    return hits


def evidence_for(g, eids, tools=None, extra_needles=()):
    """Spoji dukazy ze vsech zdroju k entitam. Vraci (dukazy, seznam pouzitych zdroju)."""
    used = {"stavy": True, "registr entit": True, "registr zařízení": True}
    items = []
    for eid in eids[:6]:
        s = g.states.get(eid) or {}
        e = g.entities.get(eid) or {}
        dev = g.device_of(eid)
        ent = g.entry_of(eid)
        it = {"entity_id": eid, "name": g.name(eid), "state": s.get("state"), "since": s.get("last_changed"),
              "area": g.area(eid), "platform": e.get("platform"), "disabled_by": e.get("disabled_by"),
              "in_registry": bool(e), "restored": (s.get("attributes") or {}).get("restored")}
        if dev:
            it["device"] = {"id": dev["id"], "name": dev.get("name_by_user") or dev.get("name"), "manufacturer": dev.get("manufacturer"),
                            "model": dev.get("model"), "sw": dev.get("sw_version"), "disabled_by": dev.get("disabled_by")}
            sib = g.device_entities(dev["id"])
            it["device"]["entities"] = len(sib)
            it["device"]["unavailable_entities"] = sum(1 for x in sib if (g.states.get(x) or {}).get("state") == "unavailable")
            z = g.zha_of_device(dev)
            if z:
                used["ZHA"] = True
                it["zha"] = {"ieee": z.get("ieee"), "available": z.get("available"), "lqi": z.get("lqi"), "rssi": z.get("rssi"),
                             "last_seen": z.get("last_seen"), "power_source": z.get("power_source"),
                             "device_type": z.get("device_type")}
        if ent:
            used["integrace"] = True
            it["integration"] = {"entry_id": ent["entry_id"], "domain": ent.get("domain"), "title": ent.get("title"),
                                 "state": ent.get("state"), "reason": ent.get("reason")}
        it["history_24h"] = history(eid)
        used["historie"] = True
        it["logbook"] = logbook(eid)
        used["logbook"] = True
        needles = [eid, e.get("platform"), (ent or {}).get("domain")]
        it["system_log"] = syslog_for(g, [n for n in needles if n])
        used["systémový log"] = True
        # nastroje
        haghs = next((x for x in g.states.values() if re.search(r"haghs|global_health_score", x["entity_id"])), None)
        if haghs:
            used["HAGHS"] = True
            z = (haghs.get("attributes") or {}).get("zombie_entities") or []
            it["haghs_zombie"] = any(eid == (x if isinstance(x, str) else (x or {}).get("entity_id")) for x in z)
        wm = g.states.get("sensor.watchman_missing_entities")
        if wm:
            used["Watchman"] = True
            lst = (wm.get("attributes") or {}).get("missing_entities")
            it["watchman_missing"] = (eid in json.dumps(lst)) if lst else "Watchman nevydává seznam, jen počet"
        ea = [k for k, x in g.entities.items() if x.get("platform") == "entity_availability" and
              eid.split(".", 1)[1][:20] in k]
        if ea:
            used["Entity Availability"] = True
            it["entity_availability"] = {k: (g.states.get(k) or {}).get("state") for k in ea[:5]}
        for tname, data in (tools or {}).items():
            used["Automation Inspector" if tname == "inspector" else "HADocs"] = True
            it[f"{tname}_mentions"] = mentions(data, eid)
        items.append(it)
    for n in extra_needles:
        if n:
            items.append({"log_search": n, "system_log": syslog_for(g, [n])})
    return items, sorted(used)


# ---- casove okno ("vcera kolem 19:11") -------------------------------------------

import datetime as _dt


def parse_when(text, now=None):
    """Z ceskeho textu vytahne cas udalosti. Vraci (start, konec) jako datetime v mistnim case, nebo None."""
    now = now or _dt.datetime.now()
    t = fold(text)
    times = re.findall(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b", text)
    if not times:
        return None
    day = now.date()
    if re.search(r"\bpredevcirem\b", t):
        day -= _dt.timedelta(days=2)
    elif re.search(r"\bvcera\b", t):
        day -= _dt.timedelta(days=1)
    pts = [_dt.datetime.combine(day, _dt.time(int(h), int(m))) for h, m in times[:2]]
    if not re.search(r"\b(vcera|predevcirem|dnes)\b", t) and pts[0] > now:
        pts = [p - _dt.timedelta(days=1) for p in pts]
    return min(pts), max(pts)


def _iso(d):
    return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def history_window(eids, start, end):
    q = urllib.parse.urlencode({"filter_entity_id": ",".join(eids), "end_time": _iso(end), "significant_changes_only": "0"})
    try:
        rows = json.loads(probes.get(f"/core/api/history/period/{urllib.parse.quote(_iso(start))}?{q}", limit=3_000_000, timeout=30)[1])
    except Exception as e:
        return {"error": probes.classify(e)[2]}
    out = {}
    for seq in rows or []:
        if not seq:
            continue
        eid = seq[0].get("entity_id")
        out[eid] = [{"t": _local(r.get("last_changed") or r.get("last_updated")), "s": r.get("state"),
                     "title": (r.get("attributes") or {}).get("media_title"), "vol": (r.get("attributes") or {}).get("volume_level")}
                    for r in seq][:60]
    return out


def _local(ts):
    try:
        return _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone().strftime("%H:%M:%S")
    except (ValueError, TypeError):
        return str(ts)[:19]


def logbook_window(start, end, eids=None):
    q = "?" + urllib.parse.urlencode({"end_time": _iso(end)})
    try:
        rows = json.loads(probes.get(f"/core/api/logbook/{urllib.parse.quote(_iso(start))}{q}", limit=3_000_000, timeout=30)[1])
    except Exception as e:
        return {"error": probes.classify(e)[2]}
    out = []
    for r in rows:
        e = r.get("entity_id") or ""
        if e.startswith(("sensor.", "person.", "weather.", "notify.", "input_datetime.")):
            continue
        out.append({"t": _local(r.get("when")), "entity": e, "state": r.get("state"), "msg": logsum.mask(r.get("message") or "")[:140],
                    "by": r.get("context_entity_id") or r.get("context_user_id") and "uživatel" or None,
                    "by_name": r.get("context_name"), "event": r.get("context_event_type")})
    return out[:150]


def related(kind, item_id):
    """Co s predmetem souvisi (automatizace, skripty, sceny, skupiny) – WS search/related, jen cteni."""
    try:
        ws = HAWS(core.ws_url(), probes.cfg()["token"], 20)
        try:
            r = ws.call("search/related", {"item_type": kind, "item_id": item_id}) or {}
        finally:
            ws.close()
        return {k: sorted(v)[:15] for k, v in r.items() if k in ("automation", "script", "scene", "group", "automation_blueprint") and v}
    except Exception as e:
        return {"chyba": probes.classify(e)[2]}


def device_overview(g, dev_id, cap=25):
    """Vsechny entity zarizeni se stavem – i ty, ktere hlaseni nezminuje (baterie, signal, dostupnost)."""
    out = []
    for x in sorted(g.device_entities(dev_id))[:cap]:
        st, e = g.states.get(x) or {}, g.entities.get(x) or {}
        out.append({"entity_id": x, "state": st.get("state") if st else ("zakázaná" if e.get("disabled_by") else None),
                    "changed": (st.get("last_changed") or "")[:19], "category": e.get("entity_category")})
    return out


def core_log_window(start, end, domains, names=(), cap=60):
    """Radky logu HA Core v okne, ktere patri integracim predmetu nebo zminuji jmeno zarizeni (vsechny urovne)."""
    if not domains and not names:
        return []
    try:
        _, body = probes.get("/core/logs", {"Accept": "text/plain", "Range": "entries=:-8000:8000"}, 6_000_000, timeout=40)
    except Exception as e:
        return [f"(log Core nejde přečíst: {probes.classify(e)[2]})"]
    rx = re.compile("|".join([rf"\[(homeassistant\.components|custom_components)\.{re.escape(d)}\b" for d in domains] +
                             [re.escape(n) for n in names if len(n) > 3]) or "$^", re.I)
    out = []
    for l in re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace")).splitlines():
        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", l)
        if not m:
            continue
        try:
            ts = _dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if start <= ts <= end and (rx.search(l) or rx.search(fold(l))):
            out.append(logsum.mask(l)[:300])
    return out[-cap:]


def addon_log_window(rx, start, end, pad_s=60):
    """Radky protokolu aplikace v okne (cas na zacatku radku, mistni)."""
    try:
        a = next((x for x in addons_mod.list_addons() if re.search(rx, x.get("slug", "") + " " + x.get("name", ""), re.I)), None)
        if not a:
            return None, []
        _, body = probes.get(f"/addons/{a['slug']}/logs", {"Range": "entries=:-20000:20000", "Accept": "text/plain"}, 8_000_000, timeout=40)
    except Exception:
        return None, []
    lines = re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace")).splitlines()
    s, e = start - _dt.timedelta(seconds=pad_s), end + _dt.timedelta(seconds=pad_s)
    win = []
    for l in lines:
        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", l)
        if m:
            try:
                ts = _dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if s <= ts <= e:
                win.append(logsum.mask(l)[:300])
    return lines, win[-1500:]
