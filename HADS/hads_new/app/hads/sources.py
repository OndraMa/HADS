"""Data z nastroju premenena na nalezy: Automation Inspector, HADocs, Watchman (soubor reportu), HABS.
Jen cteni. Struktura hlaseni Inspectoru a HADocs neni verejne zdokumentovana, proto se cte obecne a opatrne."""
import json, os, re, time

from . import addons as addons_mod, logsum, probes, providers
from .findings import F, h8

BAD = re.compile(r"\b(missing|unavailable|unknown|disabled|failed|failure|error|removed|deprecated|not[_ ]loaded|rejected|invalid|broken)\b", re.I)
MSG_KEYS = ("message", "error", "detail", "reason", "description", "title", "summary")
ID_KEYS = ("entity_id", "target", "reference", "name", "id", "service", "action")
CONFIG_DIRS = ("/homeassistant", "/config")


def addon_base(ctx_addons, rx, option_url=None):
    a = providers.find_addon({"addons": ctx_addons}, rx)
    if not a or a.get("state") != "started":
        return None, a
    try:
        i = addons_mod._data(probes.get(f"/addons/{a['slug']}/info")[1])
    except Exception:
        return None, a
    ctx = {"addons": ctx_addons, "addon_details": {a["slug"]: {"hostname": i.get("hostname"), "ingress_port": i.get("ingress_port"),
                                                             "ports": sorted((i.get("network") or {}).keys())}}}
    return providers.candidate_bases(ctx, a, option_url), a


def get_json(bases, ep, limit=4_000_000):
    last = None
    for b in bases or []:
        try:
            return json.loads(probes.get_url(b + ep, 15, limit)[1]), b
        except Exception as e:
            last = e
    raise last or RuntimeError("bez adresy")


# ---- Automation Inspector --------------------------------------------------

def _signals(node, depth=0, out=None):
    out = [] if out is None else out
    if len(out) >= 6 or depth > 7:
        return out
    if isinstance(node, dict):
        st = " ".join(str(node.get(k)) for k in ("status", "state", "severity", "result", "level") if node.get(k) is not None)
        if depth > 0 and st and BAD.search(st):
            ident = next((str(node[k]) for k in ID_KEYS if isinstance(node.get(k), str)), "")
            msg = next((str(node[k]) for k in MSG_KEYS if isinstance(node.get(k), str) and node.get(k)), "")
            out.append(logsum.mask(f"{ident} – {st}" + (f": {msg}" if msg and msg != ident else ""))[:220])
            return out
        for k, v in node.items():
            if isinstance(v, list) and re.search(r"finding|issue|problem|error|warning", k, re.I):
                for x in v[:4]:
                    if isinstance(x, str) and x.strip():
                        out.append(logsum.mask(x)[:220])
                    elif isinstance(x, dict):
                        msg = next((str(x[m]) for m in MSG_KEYS if isinstance(x.get(m), str) and x.get(m)), "")
                        if msg:
                            out.append(logsum.mask(msg)[:220])
            elif isinstance(v, (dict, list)):
                _signals(v, depth + 1, out)
    elif isinstance(node, list):
        for x in node[:200]:
            _signals(x, depth + 1, out)
    return list(dict.fromkeys(out))


def _items(rep, kind):
    v = rep.get(kind)
    if isinstance(v, dict):
        return list(v.values())
    return v if isinstance(v, list) else []


BAD_ENT = ("missing", "unavailable", "unknown", "disabled")
STATELESS = {"button", "input_button", "event", "scene", "notify", "tts", "stt", "image", "conversation"}


def inspector_item(it):
    """Polozka hlaseni Automation Inspectoru (schema 2, dependency_map.py) -> strukturovane problemy."""
    ents = [{"id": e.get("id"), "status": e.get("status"), "name": e.get("name")} for e in it.get("entities") or []
            if isinstance(e, dict) and e.get("status") in BAD_ENT and e.get("kind") != "service"]
    targets = []
    for t in it.get("targets") or []:
        for f in ("missing_devices", "missing_areas", "missing_floors", "missing_labels"):
            targets += [f"{f.replace('missing_', '')}: {x}" for x in (t.get(f) or [])] if isinstance(t, dict) else []
    compat = [str(c.get("message"))[:200] for c in it.get("compatibility_issues") or []
              if isinstance(c, dict) and c.get("severity") in ("error", "warning")]
    tr = it.get("trace") or {}
    trace_err = None
    if isinstance(tr, dict) and (tr.get("error") or tr.get("template_errors") or tr.get("script_execution") in ("error", "failed_max_runs")):
        trace_err = str(tr.get("error") or "; ".join(tr.get("template_errors") or []) or tr.get("script_execution"))[:300]
    refs = [e.get("id") for e in it.get("entities") or [] if isinstance(e, dict) and e.get("kind") != "service" and e.get("id")][:40]
    return {"entities": ents, "targets": targets, "compat": compat, "trace_error": trace_err, "refs": refs,
            "not_loaded": it.get("status") in ("not_loaded", "unavailable")}


def inspector_findings(rep, states=None, trace_age=None):
    """states = ctx["states_min"]: Inspector ma snimek az 5 min stary – entitu, ktera uz ma platny stav, nehlasim.
    Jedna nedostupna entita ve 3+ automatizacich = jeden nalez (spolecna pricina), ne N nalezu."""
    out, items = [], []
    for kind, cs in (("automations", "Automatizace"), ("scripts", "Skript")):
        for it in _items(rep, kind):
            if not isinstance(it, dict):
                continue
            p = inspector_item(it)
            if p["trace_error"] and trace_age and it.get("config_id"):
                try:
                    age, later_ok, ev_ts = trace_age(str(it["config_id"]))
                    p["_ev_ts"] = ev_ts
                    if later_ok or (age is not None and age > 48):
                        p["trace_error"] = None  # chyba z drivejsiho behu, novejsi probehl / je stara
                        p["_filtered"] = True
                except Exception:
                    pass
            n0 = len(p["entities"])
            # tlacitka/udalosti/sceny maji „unknown“ normalne; u vypnute automatizace neni zakazana entita problem (zamer)
            p["entities"] = [e for e in p["entities"]
                             if not (e["status"] == "unknown" and str(e["id"]).split(".")[0] in STATELESS)
                             and not (e["status"] == "disabled" and it.get("enabled") is False)]
            if len(p["entities"]) < n0:
                p["_filtered"] = True
            if states:
                n0 = len(p["entities"])
                p["entities"] = [e for e in p["entities"] if not (e["status"] in ("unavailable", "unknown") and e["id"] in states
                                                                  and (states[e["id"]] or {}).get("s") not in ("unavailable", "unknown", None))]
                p["_filtered"] = p.get("_filtered") or len(p["entities"]) < n0
            items.append((kind, cs, it, p))
    shared = {}
    for _, _, it, p in items:
        for e in p["entities"]:
            if e["status"] in ("unavailable", "unknown"):
                shared.setdefault(e["id"], []).append(it.get("friendly_name") or it.get("alias") or it.get("entity_id"))
    shared = {k: v for k, v in shared.items() if len(v) >= 3}
    for eid, names in shared.items():
        out.append(F(f"inspector_unavail:{eid}", f"Nedostupná entita {eid} blokuje {len(names)} automatizací/skriptů", "medium",
                     f"Automation Inspector: {eid} je nedostupná a používá ji: " + ", ".join(f"„{n}“" for n in names[:6]) + ("…" if len(names) > 6 else ""),
                     {"source": "Automation Inspector", "entity_id": eid, "used_by": names[:30]},
                     "Řeší se jedna příčina – proč je entita nedostupná (zařízení, integrace, síť) – ne každá automatizace zvlášť."))
    covered = 0
    for kind, cs, it, p in items:
        before = len(p["entities"])
        p["entities"] = [e for e in p["entities"] if e["id"] not in shared]
        p["_filtered"] = p.get("_filtered") or len(p["entities"]) < before
        if not (p["entities"] or p["targets"] or p["compat"] or p["trace_error"] or p["not_loaded"]) and not (it.get("issue_count") and not p.get("_filtered")):
            if it.get("issue_count"):
                covered += 1  # zamerne vynechano (filtr, nebo pokryto spolecnym nalezem entity)
            continue
        name = it.get("friendly_name") or it.get("alias") or it.get("entity_id") or it.get("config_id")
        parts = [f"{e['id']} ({e['status']})" for e in p["entities"][:4]] + p["targets"][:2] + p["compat"][:2]
        if p["trace_error"]:
            parts.append("poslední běh selhal: " + p["trace_error"])
        if p["not_loaded"]:
            parts.append("není načtená")
        sev = "medium" if (p["trace_error"] or p["not_loaded"] or any(e["status"] == "missing" for e in p["entities"])) else "low"
        if it.get("enabled") is False and not p["trace_error"]:
            sev = "info"  # vypnuta automatizace – zamer, ne zavada
        out.append(F(f"inspector:{h8(str(it.get('config_id') or it.get('entity_id') or name))}", f"{cs} „{name}“ potřebuje pozornost", sev,
                     "Automation Inspector: " + "; ".join(parts or ["hlásí problém"]) + ("" if it.get("enabled", True) else " (automatizace je vypnutá)"),
                     {"source": "Automation Inspector", "kind": kind, "entity_id": it.get("entity_id"), "id": it.get("config_id"),
                      "name": name, "enabled": it.get("enabled"), "problems": p, "signals": parts,
                      **({"last_event_ts": p.get("_ev_ts")} if p.get("trace_error") and p.get("_ev_ts") else {})},
                     "Příčinu a opravu dohledá případ (tlačítko Vyšetřit)."))
    inspector_findings.covered = covered
    return out[:25]


def inspector_sample(rep):
    for it in _items(rep, "automations"):
        if isinstance(it, dict) and it.get("issue_count"):
            return {k: (type(v).__name__ if isinstance(v, (dict, list)) else str(v)[:40]) for k, v in list(it.items())[:25]}
    return None


# ---- HADocs -------------------------------------------------------------------

SEV_MAP = {"critical": "high", "warning": "medium", "maintenance": "low", "info": "info"}


def _hadocs_age_h(status):
    try:
        import datetime as _d
        t = _d.datetime.fromisoformat(str(status.get("finished_at")).replace("Z", "+00:00"))
        return (_d.datetime.now(_d.timezone.utc) - t).total_seconds() / 3600
    except Exception:
        return None


def _hadocs_resolved(r, states):
    """HADocs drzi report z posledniho skenu; kdyz uz vetsina zasazenych entit ma platny stav (nebo je zakazana/smazana), je to stare."""
    ents = [e for e in (r.get("affected_entities") or []) if isinstance(e, str)]
    if not ents or not states:
        return False
    ok = sum(1 for e in ents if e not in states or (states[e] or {}).get("s") not in ("unavailable", "unknown", None))
    return ok >= 0.8 * len(ents)


def hadocs_findings(summ, status=None, logs=None, addon_slug_hint=None, states=None):
    """HADocs: incidents.json (title, severity, root_cause, affected_*, recommendation) a stav skenu.
    Kdyz posledni sken selhal nebo je starsi nez 24 h, incidenty HADocs jsou stara data – nehlasi se (HADS to vidi sam)."""
    out = []
    age = _hadocs_age_h(status or {})
    stale = bool(status) and (status.get("exit_code") not in (None, 0) or (age is not None and age > 24))
    for r in ([] if stale else (summ.get("incidents") or [])[:15]):
        if not isinstance(r, dict) or not r.get("title"):
            continue
        if _hadocs_resolved(r, states):
            continue
        out.append(F(f"hadocs:{h8(r.get('incident_id') or r['title'])}", f"HADocs: {logsum.mask(r['title'])[:90]}",
                     "low" if str(r.get("severity")).lower() != "critical" else "medium",
                     logsum.mask(r.get("root_cause") or r.get("explanation") or "")[:300] or "Incident z HADocs.",
                     {"source": "HADocs", "category": r.get("category"), "root_cause": logsum.mask(r.get("root_cause") or "")[:300],
                      "recommendation": logsum.mask(r.get("recommendation") or "")[:300],
                      "affected_entities": (r.get("affected_entities") or [])[:10], "affected_devices": (r.get("affected_devices") or [])[:10],
                      "affected_integrations": (r.get("affected_integrations") or [])[:5]},
                     logsum.mask(r.get("recommendation") or "")[:200] or "Převzato z HADocs; HADS ověří v případu."))
    if not out and not stale:
        for r in (summ.get("recommendations") or [])[:10]:
            if isinstance(r, dict) and r.get("title"):
                out.append(F(f"hadocs:{h8(r['title'])}", f"HADocs: {logsum.mask(r['title'])[:90]}", "low",
                             logsum.mask(r.get("reason") or "")[:300] or "Doporučení HADocs.",
                             {"source": "HADocs", "related": (r.get("related_items") or [])[:10]}, ""))
    if status and not status.get("running") and status.get("exit_code") not in (None, 0):
        lg = [str(l) for l in (logs or [])]
        tb_i = max((i for i, l in enumerate(lg) if "Traceback" in l), default=None)
        tb = [logsum.mask(l)[:200] for l in lg[tb_i:tb_i + 40]] if tb_i is not None else []
        tail = [logsum.mask(l)[:200] for l in lg[-15:] if re.search(r"error|fail|traceback|exception|denied|no such", l, re.I)][-4:]
        out.append(F("hadocs:scan_failed", "HADocs: sken selhal", "low",
                     f"Poslední sken skončil s kódem {status.get('exit_code')}" + (f": {logsum.mask(status.get('error'))[:200]}" if status.get("error") else "")
                     + (". Z logu skenu: " + " | ".join(tail) if tail else "."),
                     {"source": "HADocs", "exit_code": status.get("exit_code"), "finished_at": status.get("finished_at"),
                      "error": logsum.mask(status.get("error") or "")[:300], "log_tail": tail, "traceback": tb[-25:],
                      "slug": (addon_slug_hint or "")},
                     "Dokud sken neprojde, HADS incidenty HADocs nehlásí (byla by to stará data). Příčina je v logu skenu."))
    return out


# ---- Watchman report -------------------------------------------------------------

ROW = re.compile(r"^[\s|│┃]*([a-z_]+\.[a-z0-9_]+)\s*[|│┃]\s*([\w ]+?)\s*[|│┃]\s*(.+?)\s*[|│┃]?\s*$")
FP_OBJ = {"is_on", "is_off", "turn_on", "turn_off", "toggle", "state", "execute", "log", "lovelace"}
NON_ENTITY_DOMAINS = {"lovelace", "logger", "homeassistant", "persistent_notification", "system_log", "recorder", "frontend",
                      "esphome", "delay", "wait", "globals", "id"}


def read_watchman_report():
    for d in CONFIG_DIRS:
        p = os.path.join(d, "watchman_report.txt")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    return f.read(300_000), os.path.getmtime(p)
            except OSError:
                return None, None
    return None, None


def watchman_rows(text, services=None):
    rows = []
    for line in (text or "").splitlines():
        m = ROW.match(line)
        if not m or m.group(2).strip().lower() in ("state", "status"):
            continue
        eid, state, loc = m.group(1), m.group(2).strip(), re.sub(r"^[^\w./]+", "", m.group(3)).strip()
        dom, obj = eid.split(".", 1)
        why = None
        if dom in NON_ENTITY_DOMAINS:
            why = f"„{dom}“ není doména entit"
        elif obj in FP_OBJ:
            why = f"„{obj}“ je název služby/vlastnosti, ne entity"
        elif services and obj in (services.get(dom) or set()):
            why = f"{eid} je služba, ne entita"
        elif "esphome" in loc.lower() or re.search(r"(^|/)[\w-]+\.yaml", loc) and "esp" in loc.lower():
            why = "odkaz je v konfiguraci ESPHome (jiná syntaxe než HA)"
        rows.append({"entity_id": eid, "state": state, "location": loc[:200], "false_positive": why})
    return rows


def watchman_findings(rows, mtime):
    out = []
    real = [r for r in rows if not r["false_positive"]]
    fp = [r for r in rows if r["false_positive"]]
    for r in real[:15]:
        out.append(F(f"watchman_missing:{r['entity_id']}", f"Chybí entita {r['entity_id']} (Watchman)", "medium",
                     f"Konfigurace odkazuje na neexistující entitu: {r['location']}",
                     {"source": "Watchman", "entity_id": r["entity_id"], "location": r["location"],
                      "report_age_h": round((time.time() - mtime) / 3600, 1) if mtime else None},
                     "Automatizace s tímto odkazem nemusí fungovat."))
    if fp:
        out.append(F("watchman:false_positives", f"Watchman: {len(fp)} pravděpodobně falešných hlášení", "info",
                     "Tyto položky Watchman počítá jako chybějící entity, ale nejde o entity: " +
                     "; ".join(f"{r['entity_id']} ({r['false_positive']})" for r in fp[:6]),
                     {"source": "Watchman", "rows": fp}, "Můžeš je ve Watchmanu ignorovat (ignored items) nebo označit jako očekávané."))
    return out


# ---- HABS -------------------------------------------------------------------------

def habs_status(ctx_addons):
    bases, a = addon_base(ctx_addons, r"habs")
    if not bases:
        return None, a, None
    st, base = get_json(bases, "/api/status", 500_000)
    return st, a, base


def habs_findings(st):
    out = []
    if not st:
        return out
    if st.get("safety_paused"):
        out.append(F("habs:paused", "HABS je pozastavený", "high", f"Zálohy neběží: {logsum.mask(st.get('safety_message') or '')[:200]}",
                     {"source": "HABS"}, "V HABS stiskni „Povolit / obnovit provoz“ (po ověření příčiny)."))
    if st.get("last_result") in ("error", "blocked"):
        out.append(F("habs:local_error", "Poslední lokální záloha HABS selhala", "high",
                     logsum.mask(st.get("last_message") or "")[:300], {"source": "HABS", "last_finished": st.get("last_finished")}, ""))
    err = str(st.get("last_backup_error") or "")
    m = re.search(r"Soubor se změnil během komprese: (\S+)", err)
    # chyba z drivejsi zalohy, po ktere uz probehla uspesna, neni aktualni problem
    stale = st.get("last_result") == "ok" and err[:19] and str(st.get("last_finished") or "")[:19] > err[:19]
    if m and not stale:
        out.append(F(f"habs:changing_file:{h8(m.group(1))}", "HABS: soubor se mění během zálohy", "low",
                     f"Záloha narazila na průběžně zapisovaný soubor {m.group(1)} ({err[:19]}).",
                     {"source": "HABS", "file": m.group(1), "error": logsum.mask(err)[:300]},
                     "Soubory s průběžně zapisovaným logem je vhodné ze zálohy vyřadit (např. .ha_mcp/logs/)."))
    if st.get("cloud_result") == "error":
        out.append(F("habs:cloud", "HABS: nahrání na OneDrive selhalo", "medium", logsum.mask(st.get("cloud_message") or "")[:300],
                     {"source": "HABS"}, "Lokální zálohy pokračují; cloud se zkusí znovu."))
    return out


AIRPLAY_DEAD = re.compile(r"(\S+) stopped answering native AirPlay 2 control keepalives")
DNS_RX = re.compile(r"contacting DNS|Temporary failure in name resolution|Name or service not known|DNS lookup failed", re.I)


def ma_log_findings(addons_list):
    """Opakovane vypadky AirPlay a DNS z protokolu Music Assistant (7 dni / 24 h)."""
    a = providers.find_addon({"addons": addons_list}, r"music[-_ ]?assistant")
    if not a or a.get("state") != "started":
        return [], None
    _, body = probes.get(f"/addons/{a['slug']}/logs", {"Range": "entries=:-8000:8000", "Accept": "text/plain"}, 6_000_000, timeout=40)
    lines = re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace")).splitlines()
    now = time.time()
    drops, dns, last_ts = {}, [], {}
    for l in lines:
        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", l)
        if not m:
            continue
        try:
            ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue
        d = AIRPLAY_DEAD.search(l)
        if d and now - ts < 7 * 86400:
            drops.setdefault(d.group(1), []).append(m.group(1)[:16])
            last_ts[d.group(1)] = ts
        if DNS_RX.search(l) and now - ts < 86400:
            dns.append(logsum.mask(l)[:220])
            last_ts["__dns"] = ts
    out = []
    for player, when in drops.items():
        if len(when) >= 3:
            out.append(F(f"ma:airplay_drops:{player}", f"Přehrávač {player} opakovaně ztrácí spojení AirPlay", "medium",
                         f"Za 7 dní {len(when)}× „stopped answering AirPlay 2 keepalives“ – přehrávání se samo ukončí. Naposledy {when[-1]}.",
                         {"source": "Music Assistant", "player": player, "events": when[-12:], "last_event_ts": last_ts.get(player)},
                         "Síť mezi HA a přehrávačem (Wi-Fi, router) nebo režim streamování v MA."))
    if len(dns) >= 3:
        out.append(F("net:dns_failures", "Výpadky překladu DNS", "medium",
                     f"Za 24 h {len(dns)}× selhal DNS dotaz (protokol Music Assistant). Naposledy: {dns[-1][:120]}",
                     {"source": "Music Assistant", "count": len(dns), "examples": dns[-5:], "last_event_ts": last_ts.get("__dns")},
                     "DNS server (obvykle router) občas neodpovídá; streamy a cloudové integrace pak selhávají."))
    return out, {"airplay_drops": {k: len(v) for k, v in drops.items()}, "dns_24h": len(dns)}


# ---- DRATEK eInk (integrace dratek_eink) a ESPHome --------------------------------

def _platform_entities(ctx, platform):
    reg, st = ctx.get("ent_reg") or {}, ctx.get("states_min") or {}
    return {e: (r, st.get(e) or {}) for e, r in reg.items() if r.get("p") == platform and not r.get("x")}


def dratek_findings(ctx):
    ents = _platform_entities(ctx, "dratek_eink")
    if not ents:
        return [], None
    devs = ctx.get("dev_reg") or {}
    out, info = [], {"entities": len(ents)}
    fails = [(e, s) for e, (r, s) in ents.items() if e.endswith("_last_job") or "posledni_prenos" in e]
    for e, s in fails:
        err = (s.get("a") or {}).get("chyba")
        if err and err != "None" or str(s.get("s")).lower() in ("failed", "error", "selhalo", "chyba"):
            out.append(F(f"dratek:last_job:{h8(e)}", "DRATEK eInk: poslední přenos na displej selhal", "medium",
                         f"Stav {s.get('s')}" + (f", chyba: {logsum.mask(err)[:200]}" if err and err != "None" else ""),
                         {"source": "DRATEK eInk", "entity_id": e, "state": s.get("s"), "error": err}, "Displej neukazuje aktuální data."))
    for e, (r, s) in ents.items():
        name = (devs.get(r.get("d")) or {}).get("n") or e
        if e.startswith("binary_sensor.") and (s.get("a") or {}).get("device_class") == "connectivity" and s.get("s") == "off":
            out.append(F(f"dratek:offline:{h8(e)}", f"DRATEK eInk: displej {name} není v dosahu", "low",
                         f"Bluetooth ho delší dobu neviděl (od {str(s.get('lc'))[:16]}).", {"source": "DRATEK eInk", "entity_id": e, "device": name},
                         "Baterie, vzdálenost od Bluetooth adaptéru/proxy nebo rušení."))
        if e.startswith("sensor.") and (s.get("a") or {}).get("device_class") == "battery":
            try:
                v = float(s.get("s"))
            except (TypeError, ValueError):
                continue
            if v < 20:
                out.append(F(f"dratek:battery:{h8(e)}", f"DRATEK eInk: slabá baterie displeje {name} ({v:.0f} %)", "low",
                             "Při vybité baterii přestane displej přijímat obrázky.", {"source": "DRATEK eInk", "entity_id": e, "device": name, "battery": v}, ""))
    q = next(((e, s) for e, (r, s) in ents.items() if e.endswith("_queue") or "fronta" in e), None)
    if q:
        info["queue"] = q[1].get("s")
    return out, info


def esphome_findings(ctx):
    devs = ctx.get("dev_reg") or {}
    ents = _platform_entities(ctx, "esphome")
    if not ents:
        return [], None
    by_dev = {}
    for e, (r, s) in ents.items():
        by_dev.setdefault(r.get("d"), []).append((e, r, s))
    out, offline, updates = [], [], []
    for d, lst in by_dev.items():
        prim = [x for x in lst if not x[1].get("c")]
        if prim and all(x[2].get("s") in ("unavailable", None) for x in prim):
            dv = devs.get(d) or {}
            if dv.get("x"):
                continue
            offline.append({"device_id": d, "name": dv.get("n") or d, "entry": (dv.get("e") or [None])[0],
                            "since": min((str(x[2].get("lc")) for x in prim), default=None), "sw": dv.get("sw")})
        for e, r, s in lst:
            if e.startswith("update.") and s.get("s") == "on":
                updates.append({"entity_id": e, "device": (devs.get(d) or {}).get("n"), "from": (s.get("a") or {}).get("installed_version"),
                                "to": (s.get("a") or {}).get("latest_version")})
    for o in offline:
        out.append(F(f"esphome:offline:{o['device_id']}", f"ESPHome zařízení {o['name']} je offline", "medium",
                     f"Všechny entity jsou nedostupné od {str(o['since'])[:16]}. Firmware {o.get('sw') or '?'}.",
                     dict(o, source="ESPHome"), "Napájení, Wi-Fi, nebo zařízení s deep sleep (pak je to očekávané)."))
    if updates:
        out.append(F("esphome:updates", f"ESPHome: dostupná aktualizace firmwaru ({len(updates)} zařízení)", "info",
                     "; ".join(f"{u['device']}: {u['from']} → {u['to']}" for u in updates[:6]), {"source": "ESPHome", "updates": updates},
                     "Aktualizace se nahrává přes ESPHome Device Builder (teď je zastavený)."))
    return out, {"devices": len(by_dev), "offline": len(offline), "updates": len(updates)}


# ---- HEDS (tvoje aplikace: kalibrace elektromeru) --------------------------------

HEDS_DIAG = {"insufficient": "zatím málo dat", "raw_only_waiting_for_quality_power": "čeká na kvalitní výkonová data",
             "raw_power_trend_building": "výkonový trend se potvrzuje", "energy_counter_or_quirk": "podezření na čítač energie / quirk",
             "device_measurement_or_common_scaling": "podezření na měření zařízení / společné škálování",
             "energy_and_power_disagree": "energie z elektroměru a integrace výkonu si odporují", "no_clear_fault": "bez jednoznačné chyby"}
HEDS_BAD = {"energy_counter_or_quirk", "device_measurement_or_common_scaling", "energy_and_power_disagree"}


def heds_status(addons_list):
    """GET /api/status aplikace HEDS (heds.py 1.4.x). Pozn.: HEDS pri kazdem status() prepise sve HA helpery stejnymi hodnotami."""
    bases, a = addon_base(addons_list, r"heds")
    if not bases:
        return None
    st, _ = get_json(bases, "/api/status", 3_000_000)
    return st if isinstance(st, dict) and "diagnostics" in st else None


def heds_findings(ctx, api=None):
    st = ctx.get("states_min") or {}
    out = []
    if api:
        d, live = api.get("diagnostics") or {}, api.get("live") or {}
        fr, o = live.get("freshness") or {}, api.get("options") or {}
        info = {"diagnostika": d.get("diagnosis"), "duvera": d.get("confidence"), "duvera_vykonu": d.get("power_confidence"),
                "freshness_vykonu": fr.get("state"), "stari_vykonoveho_reportu": round(fr.get("age_seconds") or 0, 1),
                "prumerny_interval_s": round(fr.get("average_report_gap_s") or 0, 1), "max_fresh_gap": o.get("max_fresh_gap_seconds"),
                "odmitnute_mezery": fr.get("rejected_gap_count"), "kalibracni_koeficient": d.get("suggested_factor"),
                "integracni_koeficient": d.get("integrated_factor"), "rolling_raw": d.get("rolling_raw_factor"),
                "odchylka_raw_procent": d.get("raw_error_pct"), "koeficient_schvalen": d.get("factor_approved"),
                "power_entity": o.get("power_entity"), "verze": api.get("version"), "zdroj": "HEDS /api/status"}
    else:
        h = {k[len("sensor.heds_"):]: str((v or {}).get("s") or "") for k, v in st.items() if k.startswith("sensor.heds_")}
        if not h:
            return [], None
        info = {"diagnostika": h.get("diagnostika"), "duvera": h.get("duvera"), "duvera_vykonu": h.get("duvera_vykonu"),
                "freshness_vykonu": h.get("freshness_vykonu"), "stari_vykonoveho_reportu": h.get("stari_vykonoveho_reportu"),
                "kalibracni_koeficient": h.get("kalibracni_koeficient"), "integracni_koeficient": h.get("integracni_koeficient"),
                "odchylka_raw_procent": h.get("odchylka_raw_procent"), "koeficient_schvalen": None, "zdroj": "senzory HEDS v HA"}
    diag = str(info.get("diagnostika") or "")
    if diag in HEDS_BAD:
        out.append(F(f"heds:diag:{diag}", f"HEDS: {HEDS_DIAG.get(diag, diag)}", "low",
                     f"Důvěra výkonu {info.get('duvera_vykonu')}, koeficient z elektroměru {info.get('rolling_raw') or info.get('kalibracni_koeficient')}, "
                     f"z výkonu {info.get('integracni_koeficient')}.", {"source": "HEDS", **info}, "HEDS v tomto stavu nový koeficient sám neschválí."))
    if str(info.get("freshness_vykonu")) in ("stale", "very_stale"):
        out.append(F("heds:power_stale", "HEDS: výkonový senzor nehlásí čerstvá data", "low",
                     f"Poslední report před {info.get('stari_vykonoveho_reportu')} s" +
                     (f", průměrný interval reportů {info.get('prumerny_interval_s')} s (limit {info.get('max_fresh_gap')} s), odmítnutých mezer {info.get('odmitnute_mezery')}."
                      if info.get("prumerny_interval_s") else "."), {"source": "HEDS", **info}, "Mezery delší než limit HEDS do integrace výkonu nezapočítá."))
    cost = st.get("sensor.elektromer_kwh_srovnane_cost")
    if cost and cost.get("s") == "unavailable":
        out.append(F("heds:cost_unavailable", "Cenový senzor sensor.elektromer_kwh_srovnane_cost je nedostupný", "low",
                     "Senzor ceny k srovnané energii (vytváří ho panel Energie) nemá hodnotu; funguje sensor.elektromer_kwh_kalibrovany_cost.",
                     {"source": "HEDS", "entity_id": "sensor.elektromer_kwh_srovnane_cost"}, "Nejspíš zůstal po dřívějším nastavení panelu Energie."))
    return out, info


# ---- protokol Home Assistant Core: integrace, ktere ztraceji spojeni; nepouzite vlastni integrace ----

CONN_RX = re.compile(r"ClientConnectorError|Cannot connect to host|ConnectionTimeoutError|TimeoutError|Server disconnected|No transport available|"
                     r"Connection refused|Host is unreachable|ConnectTimeout|ReadTimeout|Connection reset", re.I)
COMP_RX = re.compile(r"\[(?:custom_components|homeassistant\.components)\.([a-z0-9_]+)")
IP_RX = re.compile(r"(?:host |//)(\d{1,3}(?:\.\d{1,3}){3})")
CUSTOM_RX = re.compile(r"We found a custom integration ([a-z0-9_]+)")


def _yaml_text(limit=3_000_000):
    """Text YAML konfigurace HA (jen cteni) – aby integrace nastavena v YAML nebyla oznacena jako nepouzita."""
    buf, n = [], 0
    for d in CONFIG_DIRS:
        if not os.path.isdir(d):
            continue
        for root, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("custom_components", "www", "deps", "tts", "backups", "esphome", "node_modules")]
            for f in files:
                if f.endswith((".yaml", ".yml")) and n < limit:
                    try:
                        with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                            t = fh.read(400_000)
                    except OSError:
                        continue
                    buf.append(t)
                    n += len(t)
        break
    return "\n".join(buf)


def core_log_findings(ctx):
    _, body = probes.get("/core/logs", {"Range": "entries=:-6000:6000", "Accept": "text/plain"}, 6_000_000, timeout=40)
    lines = re.sub(r"\x1b\[[0-9;]*m", "", body.decode("utf-8", "replace")).splitlines()
    now = time.time()
    conn, custom = {}, set()
    for l in lines:
        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", l)
        if not m:
            continue
        try:
            ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue
        cm = CUSTOM_RX.search(l)
        if cm:
            custom.add(cm.group(1))
            continue
        if now - ts > 48 * 3600 or not re.search(r"WARNING|ERROR", l) or not CONN_RX.search(l):
            continue
        comp = COMP_RX.search(l)
        if not comp or comp.group(1) in ("music_assistant", "hassio", "websocket_api", "http", "aiohttp"):
            continue
        ip = (IP_RX.search(l) or [None, ""])[1]
        k = (comp.group(1), ip)
        conn.setdefault(k, []).append((m.group(1)[5:16], logsum.mask(l[24:])[:240]))
    out = []
    st, reg = ctx.get("states_min") or {}, ctx.get("ent_reg") or {}
    for (comp, ip), ev in conn.items():
        if len(ev) < 3:
            continue
        sig = [(e, (st.get(e) or {}).get("s")) for e, r in reg.items() if r.get("p") == comp and re.search(r"signal|rssi|wifi", e)]
        out.append(F(f"conn:{comp}:{ip or 'x'}", f"Integrace {comp} opakovaně ztrácí spojení" + (f" se zařízením {ip}" if ip else ""), "low",
                     f"Za 48 h {len(ev)}× chyba spojení, naposledy {ev[-1][0]}: {ev[-1][1][:140]}",
                     {"source": "protokol HA Core", "integration": comp, "ip": ip, "count": len(ev), "last": [x[1] for x in ev[-4:]],
                      "times": [x[0] for x in ev[-8:]], "signal": sig[:3]},
                     "Zařízení je občas nedostupné po síti (Wi-Fi signál, IP adresa, přetížení zařízení)."))
    domains, comps = ctx.get("entry_domains"), set(ctx.get("components") or [])
    if domains is not None and comps:
        loaded = comps | {c.split(".")[-1] for c in comps} | {c.split(".")[0] for c in comps}
        plats = {r.get("p") for r in (ctx.get("ent_reg") or {}).values()}
        yaml_txt = _yaml_text()
        rows = []
        for c in sorted(custom):
            if c in domains or c in loaded or c in plats:
                continue
            in_yaml = bool(re.search(r"(^|\n)\s*(" + re.escape(c) + r":|platform:\s*" + re.escape(c) + r"\b)", yaml_txt))
            folder = any(os.path.isdir(os.path.join(d, "custom_components", c)) for d in CONFIG_DIRS)
            if not in_yaml and folder:  # bez slozky (napr. soucasti Spooku) neni co odinstalovat
                rows.append({"integration": c, "folder_seen": folder})
        if rows:
            out.append(F("custom_unused", f"Nenačtené vlastní integrace: {len(rows)}", "info",
                         "Tyto vlastní integrace jsou v custom_components, ale Home Assistant je nenačetl: žádný config entry, žádné entity, "
                         "nejsou v YAML konfiguraci: " + ", ".join(r["integration"] for r in rows),
                         {"source": "protokol HA Core", "items": rows},
                         "Při každém startu se zbytečně kontrolují. Pokud je nepoužíváš, odinstaluj je v Marketplace (Nastavení → Marketplace → Nainstalované)."))
    return out, {"conn_groups": len(conn), "custom": sorted(custom)}


def _trace_age(oid):
    from . import engine
    ti = engine.trace_info(oid) or {}
    if not ti.get("last_error"):
        return ((None, True, None) if ti.get("runs") else (None, False, None))
    try:
        import datetime as _d
        ts = _d.datetime.fromisoformat(ti["last_error"].replace("Z", "+00:00")).timestamp()
    except ValueError:
        ts = None
    return ti.get("age_h"), bool(ti.get("later_ok")), ts


# ---- Supervisor: systemove nalezy a jeho vlastni navrhy oprav (resolution center) ----
SUP_TYPES = {"free_space": "Dochází místo na disku", "corrupt_docker": "Poškozené obrazy Dockeru", "dns_server_failed": "DNS server Supervisoru selhává",
             "dns_loop": "Smyčka DNS", "ipv4_connection_problem": "Problém s připojením IPv4", "no_current_backup": "Chybí aktuální záloha", "deprecated_tcp_api_request": "starý způsob volání Supervisoru (TCP s tokenem)",
             "pwned": "Uniklé heslo v nastavení", "trust": "Nedůvěryhodný zdroj", "update_failed": "Aktualizace selhala",
             "corrupt_repository": "Poškozený repozitář aplikací", "detached_addon_missing": "Aplikace chybí v obchodě",
             "detached_addon_removed": "Aplikace byla z obchodu odstraněna", "multiple_data_disks": "Více datových disků",
             "mount_failed": "Připojení úložiště selhalo", "fatal_error": "Kritická chyba Supervisoru", "boot_fail": "Aplikace se nespustila"}


def supervisor_findings():
    d = json.loads(probes.get("/resolution/info", timeout=20)[1])
    d = d.get("data") or d
    sugs = d.get("suggestions") or []
    out = []
    for i in (d.get("issues") or [])[:10]:
        rel = [s for s in sugs if s.get("context") == i.get("context") and (s.get("reference") == i.get("reference") or not i.get("reference"))]
        t = i.get("type")
        sev = "high" if t in ("free_space", "fatal_error", "pwned", "corrupt_docker") else "medium"
        if t == "deprecated_tcp_api_request" and str(i.get("reference") or "").endswith("hads_new"):
            from . import suptransport
            if suptransport.info().get("mode") == "socket":
                sev = "info"  # HADS uz jede pres socket; Supervisor hlaseni zrusi sam (do 2027.6 bez dopadu)
        out.append(F(f"sup:{t}:{i.get('reference') or i.get('context')}", f"Supervisor: {SUP_TYPES.get(t, t)}" +
                     (f" ({i.get('reference')})" if i.get("reference") else ""), sev,
                     f"Supervisor hlásí {t} (kontext {i.get('context')}).",
                     {"source": "Supervisor", "type": t, "context": i.get("context"), "reference": i.get("reference"),
                      "suggestions": [{"uuid": s.get("uuid"), "type": s.get("type"), "auto": s.get("auto")} for s in rel]},
                     "Supervisor k tomu nabízí vlastní opravu." if rel else "Supervisor k tomu nemá automatickou opravu."))
    for u in (d.get("unhealthy") or [])[:5]:
        out.append(F(f"sup:unhealthy:{u}", f"Systém je označen jako nezdravý: {u}", "high", f"Supervisor: unhealthy = {u}",
                     {"source": "Supervisor", "unhealthy": u}, "Dokud je systém nezdravý, Supervisor může blokovat aktualizace."))
    for u in (d.get("unsupported") or [])[:5]:
        out.append(F(f"sup:unsupported:{u}", f"Systém je označen jako nepodporovaný: {u}", "low", f"Supervisor: unsupported = {u}",
                     {"source": "Supervisor", "unsupported": u}, "Nepodporovaný stav neblokuje provoz, ale omezuje podporu."))
    return out


# ---- statistiky recorderu: kontrola jako Nastroje pro vyvojare → Statistiky (nejvys jednou za 6 h, setri Pi) ----
_STATS = {"ts": 0, "rows": None}
STATS_TYPES = {"units_changed": "změnila se jednotka", "state_class_removed": "entita už nemá state_class",
               "entity_no_longer_recorded": "entita se už nezaznamenává", "entity_not_recorded": "entita je vyřazená z recorderu",
               "no_state": "entita neexistuje", "mean_type_changed": "změnil se typ průměru"}


def stats_findings(every_s=6 * 3600):
    if _STATS["rows"] is None or time.time() - _STATS["ts"] > every_s:
        from .wsclient import HAWS
        from . import core
        ws = HAWS(core.ws_url(), probes.cfg()["token"], 60)
        try:
            _STATS["rows"] = ws.call("recorder/validate_statistics") or {}
        finally:
            ws.close()
        _STATS["ts"] = time.time()
    by = {}
    for sid, issues in (_STATS["rows"] or {}).items():
        for i in issues or []:
            by.setdefault(i.get("type"), []).append({"statistic_id": sid, **{k: v for k, v in (i.get("data") or {}).items() if k != "statistic_id"}})
    out = []
    for t, rows in by.items():
        out.append(F(f"stats:{t}", f"Statistiky: {STATS_TYPES.get(t, t)} ({len(rows)}×)", "low",
                     f"Kontrola statistik (jako Nástroje pro vývojáře → Statistiky): {STATS_TYPES.get(t, t)} – " +
                     ", ".join(r["statistic_id"] for r in rows[:6]) + ("…" if len(rows) > 6 else ""),
                     {"source": "recorder", "type": t, "items": rows[:30]}, "Graf energie/statistik těchto entit může být chybný nebo se nedoplňuje."))
    return out, {"checked": _STATS["ts"], "types": {k: len(v) for k, v in by.items()}}


def collect(ctx, opts):
    """Vrati (nalezy, data_pro_nastroje). Kazdy zdroj zvlast, selhani jednoho nezastavi ostatni."""
    finds, data = [], {}
    addons_list = ctx.get("addons") or []
    try:
        bases, _ = addon_base(addons_list, r"automation[-_ ]?inspector", opts.get("inspector_url"))
        if bases:
            rep, _ = get_json(bases, "/api/v1/inspection")
            finds += inspector_findings(rep, ctx.get("states_min"), _trace_age)
            data["inspector_sample"] = inspector_sample(rep)
    except Exception as e:
        data["inspector_error"] = probes.classify(e)[2]
    try:
        bases, _ = addon_base(addons_list, r"hadocs", opts.get("hadocs_url"))
        if bases:
            summ, base = get_json(bases, "/api/summary")
            status, logs = None, None
            try:
                status, _ = get_json([base], "/api/status", 200_000)
                if status and status.get("exit_code") not in (None, 0):
                    logs = (get_json([base], "/api/logs", 500_000)[0] or {}).get("logs")
            except Exception:
                pass
            if isinstance(summ, dict):
                slug_h = next((a.get("slug") for a in addons_list if re.search(r"hadocs", a.get("slug", ""))), None)
                finds += hadocs_findings(summ, status, logs, slug_h, ctx.get("states_min"))
                data["hadocs_status"] = status
    except Exception as e:
        data["hadocs_error"] = probes.classify(e)[2]
    try:
        f2, ma = ma_log_findings(addons_list)
        finds += f2
        data["ma_log"] = ma
    except Exception as e:
        data["ma_log_error"] = probes.classify(e)[2]
    try:
        f4, info = core_log_findings(ctx)
        finds += f4
        data["core_log"] = info
    except Exception as e:
        data["core_log_error"] = probes.classify(e)[2]
    try:
        heds_api = heds_status(addons_list)
    except Exception as e:
        heds_api, data["heds_api_error"] = None, probes.classify(e)[2]
    for name, fn in (("dratek", dratek_findings), ("esphome", esphome_findings), ("heds", lambda c: heds_findings(c, heds_api))):
        try:
            f3, info = fn(ctx)
            finds += f3
            if info is not None:
                data[name] = info
        except Exception as e:
            data[f"{name}_error"] = probes.classify(e)[2]
    try:
        finds += supervisor_findings()
        data["supervisor"] = True
    except Exception as e:
        data["supervisor_error"] = probes.classify(e)[2]
    try:
        f5, info = stats_findings()
        finds += f5
        data["stats"] = info
    except Exception as e:
        data["stats_error"] = probes.classify(e)[2]
    text, mtime = read_watchman_report()
    if text:
        rows = watchman_rows(text, ctx.get("services_names"))
        data["watchman_rows"] = rows
        finds += watchman_findings(rows, mtime)
    else:  # report neexistuje = neni co hlasit; stare nalezy z nej se smi uzavrit
        data["watchman_rows"] = []
        data["watchman_report"] = "soubor watchman_report.txt neexistuje"
    try:
        st, _, _ = habs_status(addons_list)
        if st:
            data["habs"] = {k: st.get(k) for k in ("version", "last_result", "last_message", "last_finished", "last_backup_date",
                                                    "cloud_result", "safety_paused", "archives")}
            finds += habs_findings(st)
    except Exception as e:
        data["habs_error"] = probes.classify(e)[2]
    return finds, data
