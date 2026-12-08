"""Cteni vsech aplikaci pres Supervisor: info, zatez, shrnuti protokolu."""
import json

from . import logsum, probes

MAX_ADDONS = 60


def _data(body):
    obj = json.loads(body)
    if obj.get("result") != "ok":
        raise ValueError("Supervisor vrátil chybu")
    return obj.get("data") or {}


def list_addons():
    return _data(probes.get("/addons")[1]).get("addons") or []


def read_addon(a):
    slug = a.get("slug")
    out = {"key": f"addon:{slug}", "group": "aplikace", "label": a.get("name") or slug, "state": "ok",
           "http_status": 200, "ms": 0, "summary": "", "detail": None}
    det = {"slug": slug, "state": a.get("state"), "version": a.get("version")}
    try:
        info = _data(probes.get(f"/addons/{slug}/info")[1])
        det.update({"hostname": info.get("hostname"), "ingress_port": info.get("ingress_port"),
                    "boot": info.get("boot"), "state": info.get("state"),
                    "ports": sorted((info.get("network") or {}).keys()),
                    "update": bool(info.get("update_available"))})
        running = info.get("state") == "started"
        parts = [("běží" if running else "zastaveno") + f", v{info.get('version')}"]
        if det["update"]:
            parts.append("čeká aktualizace")
        if running:
            try:
                st = _data(probes.get(f"/addons/{slug}/stats")[1])
                mem = (st.get("memory_usage") or 0) / 1048576
                det.update(cpu=st.get("cpu_percent"), mem_mib=round(mem, 1),
                           mem_limit_mib=round((st.get("memory_limit") or 0) / 1048576, 1))
                parts.append(f"CPU {st.get('cpu_percent')} %, paměť {mem:.0f} MiB")
            except Exception as e:
                det["stats_error"] = probes.classify(e)[0]
            try:
                _, body = probes.get(f"/addons/{slug}/logs", {"Range": "entries=:-200:200", "Accept": "text/plain"}, 1_000_000)
                det["log"] = logsum.summarize(body.decode("utf-8", "replace"))
                parts.append(f"log: {det['log']['errors']} chyb, {det['log']['warnings']} varování")
            except Exception as e:
                det["log_error"] = probes.classify(e)[0]
                parts.append("log nečitelný")
        out["summary"] = ", ".join(parts)
    except Exception as e:
        out["state"], out["http_status"], out["summary"] = probes.classify(e)
    out["detail"] = det
    return out


def read_all(progress=None):
    addons = list_addons()[:MAX_ADDONS]
    res = []
    for i, a in enumerate(addons, 1):
        if progress:
            progress(f"aplikace {i}/{len(addons)}")
        res.append(read_addon(a))
    return addons, res
