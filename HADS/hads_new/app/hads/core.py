"""Cteni Core: stavy, sluzby, registry, Repairs, systemovy log, ZHA."""
import json, os, re
from collections import Counter

from . import logsum, probes
from .wsclient import HAWS

WANTED = {"sensor.watchman_missing_entities", "sensor.watchman_missing_actions",
          "sensor.system_ha_global_health_score"}


def res(key, label, state="ok", summary="", detail=None, http=None):
    return {"key": key, "label": label, "group": "core", "state": state, "http_status": http,
            "ms": 0, "summary": summary, "detail": detail}


def fail(key, label, e):
    s, h, m = probes.classify(e)
    return res(key, label, s, m, None, h)


def read_states(ctx):
    try:
        rows = json.loads(probes.get("/core/api/states", limit=8_000_000, timeout=30)[1])
        dom, bad, wanted = Counter(), [], {}
        keep = ("friendly_name", "device_class", "chyba", "error", "installed_version", "latest_version", "title", "unit_of_measurement")
        ctx["states_min"] = {r.get("entity_id"): {"s": r.get("state"), "lc": r.get("last_changed"),
                                                  "a": {k: str((r.get("attributes") or {}).get(k))[:200] for k in keep if (r.get("attributes") or {}).get(k) is not None}}
                             for r in rows if r.get("entity_id")}
        una = unk = 0
        for r in rows:
            eid = r.get("entity_id", "")
            dom[eid.split(".")[0]] += 1
            s = r.get("state")
            if s == "unavailable":
                una += 1
                if len(bad) < 60:
                    bad.append({"entity_id": eid, "since": r.get("last_changed")})
            elif s == "unknown":
                unk += 1
            if eid in WANTED:
                a = r.get("attributes") or {}
                wanted[eid] = {"state": s, "attributes": {
                    k: (a[k][:64] if isinstance(a.get(k), list) else a.get(k))
                    for k in ("missing_entities", "missing_actions", "last_updated", "last_parse", "status") if k in a}}
        ctx["wanted"], ctx["unavailable"] = wanted, [b["entity_id"] for b in bad]
        return res("states", "Stavy entit", "ok", f"{sum(dom.values())} entit, nedostupných {una}, neznámých {unk}",
                   {"by_domain": dict(dom.most_common(15)), "unavailable": bad,
                    "unavailable_total": una, "unknown_total": unk}, 200)
    except Exception as e:
        return fail("states", "Stavy entit", e)


def read_services(ctx):
    try:
        rows = json.loads(probes.get("/core/api/services", limit=8_000_000, timeout=30)[1])
        ctx["services"] = {r["domain"]: len(r.get("services") or {}) for r in rows if isinstance(r, dict) and "domain" in r}
        ctx["services_names"] = {r["domain"]: set((r.get("services") or {}).keys()) for r in rows if isinstance(r, dict) and "domain" in r}
        return res("services", "Služby Core", "ok", f"{len(ctx['services'])} domén služeb", None, 200)
    except Exception as e:
        return fail("services", "Služby Core", e)


def ws_url():
    return os.environ.get("HADS_WS_URL", probes.cfg()["base"].replace("http://", "ws://", 1) + "/core/websocket")


LABELS = [("config_entries", "Integrace (config entries)"), ("entity_registry", "Registr entit"), ("device_registry", "Registr zařízení"),
          ("repairs", "Opravy (Repairs) v Home Assistantu"), ("system_log", "Systémový log Home Assistantu")]


def read_ws(ctx):
    c = probes.cfg()
    try:
        ws = HAWS(ws_url(), c["token"], max(c["timeout"], 30))
    except Exception as e:
        m = logsum.mask(e)[:160]
        return [res(k, l, "unavailable", m) for k, l in LABELS]
    out = []
    try:
        out.append(one(ws, "entity_registry", "Registr entit", "config/entity_registry/list", s_entities))
        disabled = set()

        def s_devices(r):
            disabled.update(d["id"] for d in r if d.get("disabled_by"))
            REG["devices"] = {d["id"]: {"n": d.get("name_by_user") or d.get("name"), "e": d.get("config_entries") or [],
                                        "x": bool(d.get("disabled_by")), "sw": d.get("sw_version"), "m": d.get("model")} for d in r if d.get("id")}
            return f"{len(r)} zařízení, zakázaných {len(disabled)}", {"disabled": len(disabled)}
        out.append(one(ws, "device_registry", "Registr zařízení", "config/device_registry/list", s_devices))
        out.append(one(ws, "repairs", "Opravy (Repairs) v Home Assistantu", "repairs/list_issues", s_repairs))
        ctx["repairs_ok"] = out[-1]["state"] == "ok"
        ctx["ent_reg"], ctx["dev_reg"] = REG.get("entities") or {}, REG.get("devices") or {}
        if out[0]["state"] == "ok":
            ctx["platform_counts"] = (out[0]["detail"] or {}).get("by_platform_all") or {}
        out.append(one(ws, "system_log", "Systémový log Home Assistantu", "system_log/list", s_syslog))
        out.append(one(ws, "config_entries", "Integrace (config entries)", "config_entries/get", s_entries))
        if out[-1]["state"] == "ok":
            ctx["entry_domains"] = set(ENTRY_DOMAINS)
        if "zha" in (ctx.get("components") or []):
            r = one(ws, "zha_devices", "Zařízení ZHA", "zha/devices", lambda rows: s_zha(rows, disabled))
            out.append(r)
            if r["state"] == "ok":
                ctx["zha"] = {"summary": r["summary"], "total": r["detail"]["total"]}
    finally:
        ws.close()
    return out


def one(ws, key, label, cmd, summ):
    try:
        summary, detail = summ(ws.call(cmd))
        return res(key, label, "ok", summary, detail)
    except Exception as e:
        return res(key, label, "error", logsum.mask(e)[:160])


REG = {}


def s_entities(rows):
    REG["entities"] = {r["entity_id"]: {"p": r.get("platform"), "d": r.get("device_id"), "e": r.get("config_entry_id"),
                                        "c": r.get("entity_category"), "x": bool(r.get("disabled_by"))} for r in rows if r.get("entity_id")}
    dis = sum(1 for r in rows if r.get("disabled_by"))
    cnt = Counter(r.get("platform") for r in rows)
    return (f"{len(rows)} entit, zakázaných {dis}",
            {"disabled": dis, "by_platform": dict(cnt.most_common(15)), "by_platform_all": dict(cnt)})


def _reauth_domain(issue_id):
    m = re.match(r"config_entry_reauth_([a-z0-9_]+?)_([0-9A-Za-z]{20,})$", str(issue_id or ""))
    return m.group(1) if m else None


def _reauth_entry(issue_id):
    m = re.match(r"config_entry_reauth_([a-z0-9_]+?)_([0-9A-Za-z]{20,})$", str(issue_id or ""))
    return m.group(2) if m else None


def s_repairs(data):
    issues = (data or {}).get("issues") if isinstance(data, dict) else data
    issues = issues or []
    rows = [{"domain": i.get("domain"), "issue_id": i.get("issue_id"), "severity": i.get("severity"),
             "key": i.get("translation_key"), "fixable": i.get("is_fixable"), "ignored": i.get("ignored"),
             "placeholders": {k: logsum.mask(v)[:1500] for k, v in (i.get("translation_placeholders") or {}).items()},
             "url": i.get("learn_more_url"), "issue_domain": i.get("issue_domain") or _reauth_domain(i.get("issue_id")),
             "entry_id": _reauth_entry(i.get("issue_id"))}
            for i in issues[:50]]
    active = [r for r in rows if not r["ignored"]]
    return f"{len(active)} aktivních z {len(issues)}", {"issues": rows}


BAD_ENTRY = ("setup_error", "setup_retry", "failed_unload", "migration_error")


ENTRY_DOMAINS = set()


def s_entries(rows):
    ENTRY_DOMAINS.clear()
    ENTRY_DOMAINS.update(e.get("domain") for e in rows or [] if e.get("domain"))
    bad = [{"entry_id": e.get("entry_id"), "domain": e.get("domain"), "title": logsum.mask(e.get("title") or "")[:80],
            "state": e.get("state"), "reason": logsum.mask(e.get("reason") or "")[:200]}
           for e in rows or [] if e.get("state") in BAD_ENTRY and not e.get("disabled_by")]
    return f"{len(rows or [])} integrací, nenačtených {len(bad)}", {"bad": bad, "total": len(rows or [])}


def s_syslog(rows):
    items, lv = [], Counter()
    for r in rows or []:
        lv[r.get("level")] += int(r.get("count") or 1)
        msg = r.get("message")
        msg = msg[0] if isinstance(msg, list) and msg else str(msg or "")
        items.append({"level": r.get("level"), "name": r.get("name"), "count": r.get("count"),
                      "last": r.get("timestamp"), "message": logsum.mask(msg)[:300],
                      "exc": logsum.mask(str(r.get("exception") or ""))[-300:]})
    items.sort(key=lambda x: (x["level"] != "ERROR", -(x["count"] or 0)))
    return (f"{len(items)} různých záznamů, chyb {lv.get('ERROR', 0)}, varování {lv.get('WARNING', 0)}", {"top": items[:40]})


STALE_DAYS = 30


def _days(ts):
    from .patterns import _age_h
    h = _age_h(ts)
    return None if h is None else h / 24


def s_zha(rows, disabled=()):
    """Zakazana zarizeni (disabled_by) se nepocitaji jako zavada – vypnul je uzivatel."""
    una, stale, ids = [], [], []
    skipped = 0
    for d in rows:
        if d.get("available") is False and d.get("device_reg_id") in disabled:
            skipped += 1
            continue
        if d.get("available") is False:
            name = d.get("user_given_name") or d.get("name")
            days = _days(d.get("last_seen"))
            if days is not None and days > STALE_DAYS:
                stale.append({"name": name, "days": round(days), "ieee": d.get("ieee"), "device_id": d.get("device_reg_id")})
            else:
                una.append(name)
                ids.append({"name": name, "ieee": d.get("ieee"), "device_id": d.get("device_reg_id")})
    return (f"{len(rows)} zařízení, nedostupných {len(una) + len(stale)}" + (f" (z toho {len(stale)} déle než {STALE_DAYS} dní)" if stale else "")
            + (f"; {skipped} zakázaných přeskočeno" if skipped else ""),
            {"unavailable": una[:40], "unavailable_ids": ids[:40], "stale": stale[:40], "total": len(rows)})
