"""Jeden sbeh: zaklad -> aplikace -> Core -> nastroje -> nalezy. Sekvencne, setrne k Pi."""
import json, os, time

from . import sources, addons, core, findings, probes, providers, sysinfo

MIN_FREE_MIB = 200


def options():
    try:
        with open(os.environ.get("HADS_OPTIONS", "/data/options.json")) as f:
            o = json.load(f)
            return {k: (v.strip() if isinstance(v, str) else v) for k, v in o.items()}
    except (OSError, ValueError):
        return {}


def _open_keys(store):
    try:
        return {i["key"] for i in store.incidents() if i["status"] == "open"}
    except Exception:
        return set()


def _group_unavailable(results, ctx):
    """Nedostupne entity seskupit podle zarizeni: vypnuta TV / odpojeny reproduktor = jeden nalez, ne jeden za kazdou entitu."""
    st = next((r for r in results if r["key"] == "states" and r["state"] == "ok"), None)
    ent, dev, sm = ctx.get("ent_reg") or {}, ctx.get("dev_reg") or {}, ctx.get("states_min") or {}
    if not st or not ent:
        return
    groups = {}
    for x in st["detail"].get("unavailable") or []:
        e = ent.get(x["entity_id"]) or {}
        x["device_id"], x["platform"] = e.get("d"), e.get("p")
        if e.get("d"):
            groups.setdefault(e["d"], []).append(x["entity_id"])
    full = []
    for did, lst in groups.items():
        live = [k for k, v in ent.items() if v.get("d") == did and not v.get("x") and k in sm]
        bad = [k for k in live if sm[k]["s"] == "unavailable"]
        if len(lst) >= 2 and len(bad) == len(live):
            full.append({"device_id": did, "name": (dev.get(did) or {}).get("n"), "model": (dev.get(did) or {}).get("m"),
                         "entities": sorted(lst), "platform": (ent.get(lst[0]) or {}).get("p"), "entry": (ent.get(lst[0]) or {}).get("e")})
    st["detail"]["devices_unavailable"] = full


def run(store, who="", progress=None):
    started = time.time()
    p = progress or (lambda m: None)
    ctx = {}
    results = []
    free = sysinfo.snapshot().get("mem_available_mib")
    low = free is not None and free < MIN_FREE_MIB
    extra = []

    p("základní zdroje")
    for r in probes.run_all():
        r["group"] = "zaklad"
        results.append(r)
        if r["key"] == "core_api" and r["state"] == "ok":
            ctx["components"] = (r["detail"] or {}).get("components") or []
    if low:
        results.append({"key": "skip:low_memory", "group": "zaklad", "label": "Podrobné čtení", "state": "error",
                        "http_status": None, "ms": 0, "summary": f"přeskočeno, volná paměť je jen {free} MiB (limit {MIN_FREE_MIB} MiB)",
                        "detail": None})
    else:
        try:
            lst, res = addons.read_all(p)
            ctx["addons"] = lst
            ctx["addon_details"] = {r["detail"]["slug"]: r["detail"] for r in res if r.get("detail")}
            results += res
        except Exception as e:
            s, h, m = probes.classify(e)
            results.append({"key": "addons_all", "group": "aplikace", "label": "Aplikace", "state": s, "http_status": h,
                            "ms": 0, "summary": m, "detail": None})
        p("stavy a služby Core")
        results.append(core.read_states(ctx))
        results.append(core.read_services(ctx))
        p("registry, opravy, log Core")
        results += core.read_ws(ctx)
        _group_unavailable(results, ctx)
        results += providers.check_all(ctx, options(), p)
        p("data z nástrojů (Inspector, HADocs, Watchman, HABS)")
        try:
            extra, data = sources.collect(ctx, options())
        except Exception as e:
            extra, data = [], {"error": probes.classify(e)[2]}
        results.append({"key": "tool_data", "group": "zaklad", "label": "Data z nástrojů", "state": "ok", "http_status": None, "ms": 0,
                        "summary": f"{len(extra)} nálezů z nástrojů", "detail": data})
    snap = sysinfo.snapshot()
    return started, results, findings._fold_failing_entries(findings.derive(results, snap, _open_keys(store)) + extra)
