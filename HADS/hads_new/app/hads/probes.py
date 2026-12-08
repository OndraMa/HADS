"""Cteci kontroly zdroju. Kazda ma vlastni vysledek; nedostupny zdroj
neznamena 'bez problemu'. Zadne zapisy, tokeny se nikdy neukladaji."""
import json
import os
import socket
import time
import urllib.error
import urllib.request

STATES = {
    "ok": "Úspěšně přečteno",
    "forbidden": "Chybí oprávnění",
    "notfound": "Rozhraní nenalezeno",
    "unavailable": "Zdroj nedostupný",
    "timeout": "Vypršel čas",
    "invalid": "Neplatná data",
    "error": "Chyba zdroje",
    "partial": "Částečně připraveno",
    "absent": "Nenalezeno v domácnosti",
}


def cfg():
    return {
        "base": os.environ.get("HADS_SUPERVISOR_URL", "http://supervisor").rstrip("/"),
        "token": os.environ.get("SUPERVISOR_TOKEN", ""),
        "timeout": float(os.environ.get("HADS_TIMEOUT", "8")),
    }


def mask(text, token):
    text = str(text)
    return text.replace(token, "***") if token else text


def _data(obj):
    if isinstance(obj, dict) and obj.get("result") == "ok" and "data" in obj:
        return obj["data"]
    raise ValueError("neocekavana odpoved")


def s_info(d):
    return (f"Supervisor {d.get('supervisor')}, Core {d.get('homeassistant')}, "
            f"HAOS {d.get('hassos')}, {d.get('arch')}")


def s_supervisor(d):
    return f"verze {d.get('version')}, zdravý: {'ano' if d.get('healthy') else 'ne'}, podporovaný: {'ano' if d.get('supported') else 'ne'}"


def s_core(d):
    return f"verze {d.get('version')}, nejnovější {d.get('version_latest')}"


def s_host(d):
    free, total = d.get("disk_free"), d.get("disk_total")
    disk = f", disk volný {free} z {total} GB" if free is not None else ""
    return f"{d.get('operating_system')}, kernel {d.get('kernel')}{disk}"


def s_os(d):
    return f"HAOS {d.get('version')}, deska {d.get('board')}"


def s_resolution(d):
    return (f"nezdravé: {len(d.get('unhealthy') or [])}, nepodporované: "
            f"{len(d.get('unsupported') or [])}, nálezy: {len(d.get('issues') or [])}")


def s_addons(d):
    items = d.get("addons") or []
    run = sum(1 for a in items if a.get("state") == "started")
    return f"{len(items)} aplikací, z toho běží {run}"


def d_addons(d):
    return [
        {"slug": a.get("slug"), "name": a.get("name"), "state": a.get("state"),
         "version": a.get("version"), "update": a.get("update_available")}
        for a in (d.get("addons") or [])
    ]


def s_config(d):
    return (f"Core {d.get('version')}, stav {d.get('state')}, "
            f"časové pásmo {d.get('time_zone')}, komponent {len(d.get('components') or [])}")


def d_config(d):
    return {"components": sorted(c for c in (d.get("components") or []) if isinstance(c, str))[:2000],
            "version": d.get("version"), "time_zone": d.get("time_zone")}


# key, label, path, wrap(Supervisor obal result/data), summary, detail
PROBES = [
    ("info", "Základní informace", "/info", True, s_info, None),
    ("supervisor", "Supervisor", "/supervisor/info", True, s_supervisor, None),
    ("core", "Home Assistant Core", "/core/info", True, s_core, None),
    ("host", "Hostitel", "/host/info", True, s_host, None),
    ("os", "Operační systém", "/os/info", True, s_os, None),
    ("resolution", "Zdraví a nálezy Supervisoru", "/resolution/info", True, s_resolution, None),
    ("addons", "Seznam aplikací", "/addons", True, s_addons, d_addons),
    ("core_api", "Core REST API", "/core/api/config", False, s_config, d_config),
]
LOG_PROBE = ("core_logs", "Protokol Core (posledních 20 záznamů)", "/core/logs")


def _request(url, token, timeout, headers=None, limit=2_000_000, auth=True):
    h = dict(headers or {})
    if auth and token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=h, method="GET")  # HADS cte, nikdy nezapisuje
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(limit)


def retriable(e):
    if isinstance(e, urllib.error.HTTPError):
        return e.code in (502, 503, 504)
    return isinstance(e, (socket.timeout, TimeoutError)) or (
        isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)))


def get(path, headers=None, limit=2_000_000, timeout=None, retries=1):
    """Cteni pres Supervisor; pri 502/503/504 a vyprsenem case jeden opakovany pokus (Pi bywa zatizene)."""
    c = cfg()
    for i in range(retries + 1):
        try:
            return _request(c["base"] + path, c["token"], timeout or c["timeout"], headers, limit)
        except Exception as e:
            if i >= retries or not retriable(e):
                raise
            time.sleep(2)


def get_url(url, timeout=4, limit=400_000):
    return _request(url, "", timeout, None, limit, auth=False)


def classify(e, c=None):
    c = c or cfg()
    if isinstance(e, urllib.error.HTTPError):
        st = "forbidden" if e.code in (401, 403) else "notfound" if e.code == 404 else "error"
        return st, e.code, f"HTTP {e.code}"
    if type(e).__name__ == "WriteError":
        return "error", None, mask(e, c["token"])[:220]
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "timeout", None, f"vypršel čas odpovědi ({mask(e, c['token'])[:60] or 'timeout'})"
    if isinstance(e, urllib.error.URLError):
        reason = getattr(e, "reason", e)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "timeout", None, f"bez odpovědi do {c['timeout']:.0f} s"
        return "unavailable", None, mask(reason, c["token"])[:160]
    if isinstance(e, (ValueError, KeyError, TypeError, AttributeError)):
        return "invalid", None, mask(e, c["token"])[:160]
    return "error", None, mask(e, c["token"])[:160]


def run_one(key, label, path, wrap, summarize, detailer, headers=None, text=False):
    c = cfg()
    t0 = time.time()
    out = {"key": key, "label": label, "state": "error", "http_status": None,
           "ms": None, "summary": "", "detail": None}
    try:
        status, body = _request(c["base"] + path, c["token"], c["timeout"], headers)
        out["http_status"] = status
        if text:
            n = len([ln for ln in body.decode("utf-8", "replace").splitlines() if ln.strip()])
            out["summary"] = f"{n} řádků, {len(body)} B (obsah se nikam neukládá)"
            out["state"] = "ok"
        else:
            obj = json.loads(body)
            data = _data(obj) if wrap else obj
            out["summary"] = summarize(data)
            out["detail"] = detailer(data) if detailer else None
            out["state"] = "ok"
    except urllib.error.HTTPError as e:
        out["http_status"] = e.code
        out["state"] = ("forbidden" if e.code in (401, 403)
                        else "notfound" if e.code == 404 else "error")
        out["summary"] = f"HTTP {e.code}"
    except (socket.timeout, TimeoutError):
        out["state"] = "timeout"
        out["summary"] = f"bez odpovědi do {c['timeout']:.0f} s"
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            out["state"] = "timeout"
            out["summary"] = f"bez odpovědi do {c['timeout']:.0f} s"
        else:
            out["state"] = "unavailable"
            out["summary"] = mask(reason, c["token"])[:160]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        out["state"] = "invalid"
        out["summary"] = mask(e, c["token"])[:160]
    out["ms"] = int((time.time() - t0) * 1000)
    return out


def run_all():
    """Sekvencne (jedno spojeni naraz) kvuli pomalemu Raspberry Pi."""
    results = [run_one(k, l, p, w, s, d) for k, l, p, w, s, d in PROBES]
    k, l, p = LOG_PROBE
    results.append(run_one(k, l, p, False, None, None,
                           headers={"Range": "entries=:-20:20", "Accept": "text/plain"},
                           text=True))
    return results
