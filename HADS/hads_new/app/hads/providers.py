"""Registr nastroju: urovne pripravenosti a skutecne cteni. Zadna oprava neni dostupna (F1)."""
import json
import re
import time

from . import logsum, probes
from .mcp import MCP, MCPError, pick_probe_tool, is_read_only, required_params

LEVELS = ["installed", "running", "connected", "authenticated", "catalog", "read"]
LEVEL_CS = {"installed": "Nainstalováno", "running": "Spuštěno", "connected": "Připojeno",
            "authenticated": "Ověřeno", "catalog": "Katalog načten", "read": "Čtení ověřeno"}


def lev(**kw):
    return {k: kw.get(k) for k in LEVELS}


def result(key, label, levels, summary, detail=None, state=None):
    if state is None:
        if levels["read"]:
            state = "ok"
        elif levels["installed"] or levels["running"]:
            state = "partial"
        else:
            state = "absent"
    d = {"levels": levels, "repair_available": False}
    d.update(detail or {})
    return {"key": f"tool:{key}", "group": "nastroje", "label": label, "state": state,
            "http_status": None, "ms": 0, "summary": summary, "detail": d}


def find_addon(ctx, rx):
    r = re.compile(rx, re.I)
    for a in ctx.get("addons") or []:
        if r.search(a.get("slug", "")) or r.search(a.get("name", "")):
            return a
    return None


def addon_levels(ctx, rx):
    a = find_addon(ctx, rx)
    return a, bool(a), bool(a and a.get("state") == "started")


def integ(ctx, *domains):
    comps = set(ctx.get("components") or [])
    return any(d in comps for d in domains)


# ---- MCP poskytovatele -------------------------------------------------

def mcp_check(key, label, url, token, installed, running, ctx):
    r = _mcp_check(key, label, url, token, installed, running, ctx)
    if r["state"] != "ok" and any(x in r["summary"] for x in ("HTTP 502", "HTTP 503", "HTTP 504", "bez odpovědi")):
        time.sleep(3)  # Pi pod zatizenim: jeden opakovany pokus
        r = _mcp_check(key, label, url, token, installed, running, ctx)
    return r


def _mcp_check(key, label, url, token, installed, running, ctx):
    L = lev(installed=installed, running=running)
    if not url:
        hint = " Zadej adresu MCP v nastavení aplikace." if installed else ""
        return result(key, label, L, "adresa MCP není zadaná." + hint)
    det = {}
    try:
        c = MCP(url, token, max(probes.cfg()["timeout"], 25))
        init = c.initialize()
        L["connected"] = True
        L["authenticated"] = True
        det["server"] = (init.get("serverInfo") or {})
        tools = c.list_tools()
        L["catalog"] = len(tools) > 0
        det["catalog"] = [{"name": t.get("name"), "read_only": is_read_only(t),
                           "required": required_params(t)} for t in tools[:300]]
        n_ro = sum(1 for t in tools if is_read_only(t))
        t = pick_probe_tool(tools)
        if t is None:
            return result(key, label, L, f"katalog {len(tools)} nástrojů, čtecích {n_ro}, "
                          "žádný bez povinných parametrů pro zkušební čtení", det)
        r = c.call_read_only(t)
        content = r.get("content") or []
        size = sum(len(x.get("text", "")) for x in content if isinstance(x, dict))
        if r.get("isError"):
            return result(key, label, L, f"zkušební čtení nástroje {t['name']} selhalo", det)
        L["read"] = True
        det["probe_tool"] = t["name"]
        return result(key, label, L, f"katalog {len(tools)} nástrojů, čtecích {n_ro}; "
                      f"zkušební čtení {t['name']} vrátilo {size} znaků", det)
    except Exception as e:
        s, h, m = probes.classify(e)
        if "Connection refused" in m:
            m = "spojení odmítnuto: na této adrese žádný MCP server neběží"
        if isinstance(e, MCPError):
            s, m = "error", logsum.mask(str(e))[:160]
        if s == "forbidden":
            L["connected"] = True
            L["authenticated"] = False
        return result(key, label, L, m, det, state="partial" if installed or running else s)


# ---- HTTP rozhrani aplikaci ---------------------------------------------

def candidate_bases(ctx, a, option_url):
    if option_url:
        return [option_url.rstrip("/")]
    det = (ctx.get("addon_details") or {}).get(a.get("slug"), {})
    host = det.get("hostname")
    if not host:
        return []
    ports = []
    for p in det.get("ports") or []:
        try:
            ports.append(int(str(p).split("/")[0]))
        except ValueError:
            pass
    if det.get("ingress_port"):
        ports.append(int(det["ingress_port"]))
    return [f"http://{host}:{p}" for p in dict.fromkeys(ports)][:4]


def http_check(ctx, key, label, rx, endpoints, option_url):
    a, inst, run = addon_levels(ctx, rx)
    L = lev(installed=inst, running=run)
    if not inst:
        return result(key, label, L, "aplikace není nainstalovaná")
    if not run:
        return result(key, label, L, "aplikace je nainstalovaná, ale neběží")
    bases = candidate_bases(ctx, a, option_url)
    if not bases:
        return result(key, label, L, "adresa rozhraní není známá; zadej ji v nastavení aplikace")
    last = "žádný pokus"
    for base in bases:
        for ep in endpoints:
            try:
                st, body = probes.get_url(base + ep)
                L["connected"] = True
                L["authenticated"] = True
                obj = json.loads(body)
                keys = sorted(obj)[:20] if isinstance(obj, dict) else []
                pick = {k: obj[k] for k in ("status", "version", "schema", "generated_at", "ready")
                        if isinstance(obj, dict) and k in obj and not isinstance(obj[k], (dict, list))}
                L["catalog"] = True
                L["read"] = True
                return result(key, label, L, f"{ep} odpovědělo ({len(body)} B)" +
                              (f", {pick}" if pick else ""), {"base": base, "endpoint": ep,
                                                              "keys": keys, "fields": pick})
            except Exception as e:
                s, h, m = probes.classify(e)
                if s == "forbidden":
                    L["connected"], L["authenticated"] = True, False
                last = f"{base}{ep}: {m}"
    return result(key, label, L, f"rozhraní se nepodařilo přečíst ({last}). "
                  "Pokud je chráněno Ingressem, zadej přímou adresu v nastavení aplikace.", state="partial")


# ---- integrace -----------------------------------------------------------

def sensor_provider(ctx, key, label, domains, svc=None, sensor_keys=()):
    inst = integ(ctx, *domains)
    api_ok = inst and "wanted" in ctx  # integrace bezi uvnitr HA; spojeni = funkcni API HA
    L = lev(installed=inst, running=inst, connected=api_ok or None, authenticated=api_ok or None)
    det = {}
    svc_known = "services" in ctx
    if svc and svc_known:
        n = (ctx.get("services") or {}).get(svc, 0)
        L["catalog"] = n > 0
        det["services"] = n
    wanted = ctx.get("wanted") or {}
    found = [k for k in sensor_keys if k in wanted]
    if found:
        L["read"] = True
        det["sensors"] = {k: wanted[k] for k in found}
    if not inst:
        return result(key, label, L, "integrace není načtená")
    msg = []
    if svc and not svc_known:
        msg.append("katalog služeb se při kontrole nepodařilo přečíst (zkus „Zkontrolovat znovu“)")
    elif svc:
        msg.append(f"služeb: {det['services']}")
    if sensor_keys and "wanted" not in ctx:
        msg.append("stavy entit se při kontrole nepodařilo přečíst (zkus „Zkontrolovat znovu“)")
    if found:
        msg.append("senzory čteny")
    if key == "spook" and ctx.get("repairs_ok"):
        L["read"] = True
        msg.append("Repairs čteny")
    n_ent = (ctx.get("platform_counts") or {}).get(domains[0])
    if n_ent and not found and key != "spook":
        L["read"] = True
        msg.append(f"entit: {n_ent}")
    return result(key, label, L, ", ".join(msg) or "integrace je načtená", det)


def watchman(ctx):
    r = sensor_provider(ctx, "watchman", "Watchman", ("watchman",), None,
                        ("sensor.watchman_missing_entities", "sensor.watchman_missing_actions"))
    s = r["detail"].get("sensors") or {}
    parts = []
    for k, lab in (("sensor.watchman_missing_entities", "chybějící entity"),
                   ("sensor.watchman_missing_actions", "chybějící akce")):
        if k in s:
            a = s[k]["attributes"].get("missing_entities" if "entities" in k else "missing_actions")
            n = len(a) if isinstance(a, list) else s[k]["state"]
            parts.append(f"{lab}: {n}")
    if parts:
        r["summary"] = ", ".join(parts)
    return r


def zha(ctx):
    z = (ctx.get("zha") or {})
    inst = integ(ctx, "zha")
    L = lev(installed=inst, running=inst, connected=bool(z) or None, authenticated=bool(z) or None,
            catalog=bool(z) or None, read=bool(z) or None)
    return result("zha", "ZHA (Zigbee)", L, z.get("summary", "integrace není načtená" if not inst else "čtení zařízení neproběhlo"),
                  {"total": z.get("total")})


def habs(ctx):
    a, inst, run = addon_levels(ctx, r"habs")
    L = lev(installed=inst, running=run)
    if not run:
        return result("habs", "HABS (záloha, tvoje aplikace)", L, "nainstalováno, neběží" if inst else "aplikace není nainstalovaná")
    try:
        from . import sources
        st, _, base = sources.habs_status(ctx.get("addons") or [])
    except Exception as e:
        return result("habs", "HABS (záloha, tvoje aplikace)", L, f"rozhraní HABS neodpovídá: {probes.classify(e)[2]}")
    if not st:
        return result("habs", "HABS (záloha, tvoje aplikace)", L, "rozhraní HABS neodpovídá")
    L.update(connected=True, authenticated=True, catalog=True, read=True)
    return result("habs", "HABS (záloha, tvoje aplikace)", L,
                  f"verze {st.get('version')}, poslední lokální záloha {st.get('last_backup_date')} ({st.get('last_result')}), "
                  f"OneDrive {st.get('cloud_result')}, archivů {st.get('archives')}" + (", POZASTAVENO" if st.get("safety_paused") else ""),
                  {"base": base})


def resolve_mcp(value):
    """Adresa z nastaveni -> (url, token). Cesta /api/mcp/... (i zkopirovana jako cela URL z HA) jde pres
    Core proxy Supervisoru s jeho tokenem; jina adresa se vola bez tokenu."""
    import urllib.parse
    if not value:
        return None, None
    if re.match(r"^[A-Za-z0-9._-]+:\d+(/|$)", value):  # 192.168.1.5:9583/cesta bez http://
        value = "http://" + value
    u = urllib.parse.urlparse(value)
    path = u.path if u.scheme else value
    if path == "/api/mcp" or path.startswith("/api/mcp/"):
        if u.query or u.fragment:
            return None, None
        return probes.cfg()["base"] + "/core" + path, probes.cfg()["token"]
    if u.scheme in ("http", "https") and u.hostname:
        return value, None
    return None, None


_DISC = {}
MCP_URL_RX = re.compile(r"https?://[^\s'\"<>]+:9583(/[^\s'\"<>]+)")


def discover_ha_mcp(ctx):
    """HA-MCP vypisuje do logu svou tajnou cestu; z hostname aplikace a portu 9583 slozime vnitrni adresu.
    Tajna cesta se nikdy neukazuje ve vysledcich ani v UI."""
    a = find_addon(ctx, r"ha[-_ ]?mcp|home assistant mcp")
    if not a or a.get("state") != "started":
        return None
    det = (ctx.get("addon_details") or {}).get(a.get("slug"), {})
    host = det.get("hostname")
    if not host:
        return None
    if _DISC.get("host") == host:
        return _DISC["url"]
    try:
        _, body = probes.get(f"/addons/{a['slug']}/logs", {"Range": "entries=:-3000:3000", "Accept": "text/plain"}, 3_000_000)
    except Exception:
        return None
    found = MCP_URL_RX.findall(body.decode("utf-8", "replace"))
    if not found:
        return None
    _DISC.update(host=host, url=f"http://{host}:9583{found[-1]}")
    return _DISC["url"]


def music_assistant_logs(ctx):
    """Music Assistant se cte pres protokol aplikace (bez MCP klienta)."""
    a, inst, run = addon_levels(ctx, r"music[-_ ]?assistant")
    comp = integ(ctx, "music_assistant")
    L = lev(installed=inst or comp, running=run or comp)
    if not (inst or comp):
        return result("music_assistant", "Music Assistant", L, "není nainstalovaný")
    det = (ctx.get("addon_details") or {}).get((a or {}).get("slug"), {}) if a else {}
    lg = det.get("log")
    if not run:
        return result("music_assistant", "Music Assistant", L, "aplikace neběží" if inst else "jen integrace v HA")
    if not lg:
        return result("music_assistant", "Music Assistant", L, "protokol aplikace se nepodařilo přečíst")
    L["connected"] = L["authenticated"] = L["catalog"] = L["read"] = True
    top = (lg.get("top") or [{}])[0].get("example", "")
    msg = f"protokol: {lg['errors']} chyb, {lg['warnings']} varování"
    if top:
        msg += f"; nejčastější: {top[:100]}"
    return result("music_assistant", "Music Assistant (protokol)", L, msg,
                  {"log": lg, "source": "protokol aplikace", "mcp": "nepoužito"})


def inspector_enrich(r, ctx, opts):
    """Z hlaseni Inspectoru vezme jen pocty polozek v seznamech."""
    d = r.get("detail") or {}
    base = d.get("base")
    if not base or r["state"] != "ok":
        return r
    try:
        _, body = probes.get_url(base + "/api/v1/inspection", 8, 3_000_000)
        obj = json.loads(body)
    except Exception:
        return r
    if isinstance(obj, dict):
        counts = {k: len(v) for k, v in obj.items() if isinstance(v, (list, dict)) and len(v)}
        d["report_counts"] = dict(sorted(counts.items(), key=lambda kv: -kv[1])[:20])
        r["summary"] += "; hlášení načteno" + (f" ({', '.join(f'{k} {v}' for k, v in list(d['report_counts'].items())[:4])})" if counts else "")
    return r


def check_all(ctx, opts, progress=None):
    token = probes.cfg()["token"]
    out = []
    ha_url, ha_tok = resolve_mcp(opts.get("ha_mcp_url"))
    ha_bad = bool(opts.get("ha_mcp_url")) and not ha_url
    if not ha_url and not ha_bad:
        ha_url = discover_ha_mcp(ctx)
    steps = [
        lambda: (result("ha_mcp", "HA-MCP", lev(installed=True, running=True),
                        "adresa v nastavení má neplatný tvar (čekám http://host:9583/cesta)") if ha_bad else
                 mcp_check("ha_mcp", "HA-MCP", ha_url, ha_tok,
                          bool(find_addon(ctx, r"ha[-_ ]?mcp|home assistant mcp")) or integ(ctx, "ha_mcp_tools", "ha_mcp"),
                          bool((find_addon(ctx, r"ha[-_ ]?mcp|home assistant mcp") or {}).get("state") == "started")
                          or integ(ctx, "ha_mcp_tools", "ha_mcp"), ctx)),
        lambda: mcp_check("native_mcp", "Nativní MCP server Home Assistantu",
                          __import__("os").environ.get("HADS_NATIVE_MCP_URL",
                                                       probes.cfg()["base"] + "/core/api/mcp") if integ(ctx, "mcp_server") else None,
                          token, integ(ctx, "mcp_server"), integ(ctx, "mcp_server"), ctx),
        lambda: music_assistant_logs(ctx),
        lambda: inspector_enrich(http_check(ctx, "automation_inspector", "Automation Inspector", r"automation[-_ ]?inspector",
                           ["/api/v1/status", "/api/v1/inspection"], opts.get("inspector_url")), ctx, opts),
        lambda: http_check(ctx, "hadocs", "HADocs", r"hadocs", ["/api/status", "/api/summary"], opts.get("hadocs_url")),
        lambda: sensor_provider(ctx, "spook", "Spook", ("spook",), "spook"),
        lambda: watchman(ctx),
        lambda: zha(ctx),
        lambda: sensor_provider(ctx, "zha_toolkit", "ZHA Toolkit", ("zha_toolkit",), "zha_toolkit"),
        lambda: sensor_provider(ctx, "haghs", "Home Assistant Global Health Score", ("haghs",), None,
                                ("sensor.system_ha_global_health_score",)),
        lambda: sensor_provider(ctx, "entity_availability", "Entity Availability", ("entity_availability",)),
        lambda: sensor_provider(ctx, "dratek_eink", "DRATEK eInk (displeje)", ("dratek_eink",), "dratek_eink"),
        lambda: sensor_provider(ctx, "esphome", "ESPHome (zařízení)", ("esphome",), "esphome"),
        lambda: http_check(ctx, "heds", "HEDS (elektroměr, tvoje aplikace)", r"heds", ["/api/status"], None),
        lambda: sensor_provider(ctx, "marketplace", "Marketplace (komunitní integrace, dříve HACS)", ("marketplace", "hacs")),
        lambda: habs(ctx),
    ]
    for i, fn in enumerate(steps, 1):
        if progress:
            progress(f"nástroje {i}/{len(steps)}")
        try:
            out.append(fn())
        except Exception as e:  # jeden nastroj nesmi shodit ostatni
            out.append({"key": f"tool:chyba{i}", "group": "nastroje", "label": "Nástroj", "state": "error",
                        "http_status": None, "ms": 0, "summary": logsum.mask(str(e))[:160],
                        "detail": {"levels": lev(), "repair_available": False}})
    return out
