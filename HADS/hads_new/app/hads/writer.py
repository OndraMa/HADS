"""Jediny modul, ktery smi menit stav. Kazde volani: povoleny cil (allowlist) + zaznam do auditu.
Volat ho smi jen actions.py / notify.py / backup.py po schvaleni (notifikace a zaloha jsou samy o sobe neskodne)."""
import json, re, urllib.request

from . import core, logsum, probes
from .wsclient import HAWS

SUP_ALLOW = [r"^/addons/[a-z0-9_]+/(restart|start|stop|rebuild)$", r"^/backups/new/partial$", r"^/backups/new/full$", r"^/dns/options$",
             r"^/core/check$", r"^/core/restart$", r"^/resolution/suggestion/[0-9a-f-]{32,36}$"]
DELETE_ALLOW = [r"^/core/api/config/config_entries/entry/[0-9A-Za-z_]+$",
                r"^/core/api/config/config_entries/options/flow/[0-9A-Za-z]+$", r"^/core/api/repairs/issues/fix/[0-9A-Za-z]+$",
                r"^/core/api/config/automation/config/hads_[a-z0-9_]+$"]  # jen automatizace, ktere vytvoril HADS
CORE_ALLOW = [r"^/core/api/services/(automation|script)/reload$",
              r"^/core/api/services/persistent_notification/(create|dismiss)$",
              r"^/core/api/config/config_entries/entry/[0-9A-Za-z_]+/reload$",
              r"^/core/api/config/(automation|script)/config/[\w.\-]+$",
              r"^/core/api/services/zha_toolkit/ieee_ping$", r"^/core/api/services/zha/remove$",
              r"^/core/api/config/config_entries/flow/[0-9A-Za-z]+$",
              r"^/core/api/config/config_entries/options/flow(/[0-9A-Za-z]+)?$",
              r"^/core/api/repairs/issues/fix(/[0-9A-Za-z]+)?$",
              ]
META_GET = META_SET = None  # nastavi main (stav docasneho ladiciho logovani)
EXTRA_SERVICES = {("recorder", "purge_entities"), ("logger", "set_level")}
AUDIT = None  # nastavi main: funkce(what, detail)
EXTRA_ALLOW = []  # napr. sluzba HABS z nastaveni


class Refused(Exception):
    pass


def _audit(what, detail):
    if AUDIT:
        try:
            AUDIT(what, logsum.mask(json.dumps(detail, ensure_ascii=False))[:2000])
        except Exception:
            pass


def _allowed(path, rules):
    return any(re.match(r, path) for r in rules)


class WriteError(Exception):
    pass


def _open(req, timeout, limit=2_000_000):
    """urlopen s citelnou chybou: text z odpovedi Supervisoru/HA a skutecny cas cekani."""
    import socket
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(limit)
    except urllib.error.HTTPError as e:
        msg = ""
        try:
            raw = e.read(20000)
            j = json.loads(raw)
            errs = j.get("errors") if isinstance(j, dict) else None
            if isinstance(errs, list) and errs:  # HA 2026.12: konfiguracni API vraci vsechny chyby najednou
                msg = "; ".join(str(x.get("message") or x) if isinstance(x, dict) else str(x) for x in errs[:5])
            else:
                msg = j.get("message") or j.get("error") or j.get("result") or ""
        except Exception:
            pass
        raise WriteError(f"HTTP {e.code}" + (f": {str(msg)[:200]}" if msg else ""))
    except (socket.timeout, TimeoutError):
        raise WriteError(f"bez odpovědi do {timeout:.0f} s (operace může na pozadí dál běžet)")
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
            raise WriteError(f"bez odpovědi do {timeout:.0f} s (operace může na pozadí dál běžet)")
        raise


def post(path, body=None, timeout=30):
    """POST pres Supervisor (/addons..., /backups..., /core/api/...)."""
    rules = SUP_ALLOW + CORE_ALLOW + EXTRA_ALLOW
    if re.match(r"^/addons/[a-z0-9_]+/options$", path):  # jen prepnuti automatickeho startu, nic z konfigurace aplikace
        if not isinstance(body, dict) or set(body) != {"boot"} or body["boot"] not in ("manual", "auto"):
            _audit("odmítnuto", {"path": path, "body": body})
            raise Refused("u nastavení aplikace smí HADS měnit jen automatický start")
        rules = rules + [r"^/addons/[a-z0-9_]+/options$"]
    if not _allowed(path, rules):
        _audit("odmítnuto", {"path": path})
        raise Refused(f"cíl {path} není na seznamu povolených zásahů")
    c = probes.cfg()
    req = urllib.request.Request(c["base"] + path, data=json.dumps(body or {}).encode(),
                                 headers={"Authorization": f"Bearer {c['token']}", "Content-Type": "application/json"},
                                 method="POST")
    _audit("zásah", {"path": path, "body": body})
    raw = _open(req, timeout)
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {"raw": raw[:200].decode("utf-8", "replace")}


def delete(path, timeout=60):
    if not _allowed(path, DELETE_ALLOW):
        _audit("odmítnuto", {"path": path, "method": "DELETE"})
        raise Refused(f"cíl {path} není na seznamu povolených zásahů")
    c = probes.cfg()
    req = urllib.request.Request(c["base"] + path, headers={"Authorization": f"Bearer {c['token']}"}, method="DELETE")
    _audit("zásah (DELETE)", {"path": path})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(200_000)
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}


ADDON_ALLOW = [r"^http://[a-z0-9\-]+(:\d+)?/api/backup$"]  # HABS: vytvorit zalohu


def post_url(url, body=None, timeout=30):
    """POST na rozhrani jine aplikace (jen HABS zaloha)."""
    if not _allowed(url, ADDON_ALLOW):
        _audit("odmítnuto", {"url": url})
        raise Refused(f"cíl {url} není na seznamu povolených zásahů")
    req = urllib.request.Request(url, data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"}, method="POST")
    _audit("zásah", {"url": url})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(200_000)
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}


def ws(cmd, payload, timeout=90):
    c = probes.cfg()
    w = HAWS(core.ws_url(), c["token"], timeout)
    try:
        _audit("zásah (WebSocket)", {"cmd": cmd, "payload": payload})
        return w.call_write(cmd, payload)
    finally:
        w.close()


def service_generic(domain, svc, data=None):
    """Obecne volani sluzby – druha kontrola stejneho allowlistu jako v generic.py (obrana do hloubky)."""
    from . import generic
    if domain in generic.SERVICE_DENY_DOMAINS or not (svc in generic.SERVICE_ALLOW.get(domain, set()) or (domain, svc) in EXTRA_SERVICES):
        _audit("odmítnuto", {"service": f"{domain}.{svc}"})
        raise Refused(f"služba {domain}.{svc} není povolená")
    if not re.match(r"^[a-z0-9_]+$", domain) or not re.match(r"^[a-z0-9_]+$", svc):
        raise Refused("neplatná služba")
    c = probes.cfg()
    path = f"/core/api/services/{domain}/{svc}"
    req = urllib.request.Request(c["base"] + path, data=json.dumps(data or {}).encode(),
                                 headers={"Authorization": f"Bearer {c['token']}", "Content-Type": "application/json"}, method="POST")
    _audit("zásah (služba)", {"service": f"{domain}.{svc}", "data": data})
    raw = _open(req, 60, 500_000)
    try:
        return {"changed": len(json.loads(raw) or [])} if raw.strip() else {}
    except ValueError:
        return {}


def service(domain, svc, data=None):
    return post(f"/core/api/services/{domain}/{svc}", data or {})


MCP_FILE_RX = re.compile(r"^www/[\w.\-/ ]+$")


def mcp_audit(tool, path):
    """Souborove zasahy pres HA-MCP: jen www/ a jen ha_write_file / ha_delete_file."""
    if tool not in ("ha_write_file", "ha_delete_file") or ".." in str(path).split("/") or not MCP_FILE_RX.match(str(path)):
        _audit("odmítnuto", {"mcp": tool, "path": path})
        raise Refused(f"{tool} {path}: mimo povolené soubory")
    _audit("zásah (HA-MCP)", {"tool": tool, "path": path})
