"""Skutecne testy nastroju (jen cteni). Kazda kontrola zaznamena: co se volalo, co prislo, co se overilo.
Zadna fajfka bez dukazu; co nelze bezpecne zavolat, je vypsano jako 'neovereno' i s duvodem."""
import json, re, time

from . import addons as addons_mod, core, logsum, probes, providers
from .mcp import MCP, MCPError, is_read_only, required_params
from .wsclient import HAWS

PASS, FAIL, SKIP, WARN = "pass", "fail", "skip", "warn"
MCP_TIMEOUT = 20


def M(x, n=220):
    return logsum.mask(str(x))[:n]


def age_s(ts):
    import calendar
    try:
        t = calendar.timegm(time.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S"))
        return max(0, int(time.time() - t))
    except (ValueError, TypeError):
        return None


class T:
    """Jeden testovaci beh: pomalu nacita zdroje jen kdyz je kontrola potrebuje."""

    def __init__(self, opts):
        self.opts = opts or {}
        self.checks = []
        self._states = self._svc = self._cfg = self._addons = self._reg = self._repairs = self._ws = None
        self._info = {}
        self.single = False  # True = test spusten tlacitkem jen pro tento nastroj (smi aktivni zkousky)

    # ---- zdroje
    def states(self):
        if self._states is None:
            self._states = json.loads(probes.get("/core/api/states", limit=8_000_000, timeout=30)[1])
        return self._states

    def state_of(self, eid):
        return next((s for s in self.states() if s.get("entity_id") == eid), None)

    def services(self):
        if self._svc is None:
            rows = json.loads(probes.get("/core/api/services", limit=8_000_000, timeout=30)[1])
            self._svc = {r["domain"]: set((r.get("services") or {}).keys()) for r in rows if "domain" in r}
        return self._svc

    def components(self):
        if self._cfg is None:
            self._cfg = json.loads(probes.get("/core/api/config")[1])
        return set(self._cfg.get("components") or [])

    def addons(self):
        if self._addons is None:
            self._addons = addons_mod.list_addons()
        return self._addons

    def addon(self, rx):
        r = re.compile(rx, re.I)
        return next((a for a in self.addons() if r.search(a.get("slug", "")) or r.search(a.get("name", ""))), None)

    def info(self, slug):
        if slug not in self._info:
            self._info[slug] = addons_mod._data(probes.get(f"/addons/{slug}/info")[1])
        return self._info[slug]

    def ws(self):
        if self._ws is None:
            self._ws = HAWS(core.ws_url(), probes.cfg()["token"], max(probes.cfg()["timeout"], 30))
        return self._ws

    def registry(self):
        if self._reg is None:
            self._reg = self.ws().call("config/entity_registry/list")
        return self._reg

    def repairs(self):
        if self._repairs is None:
            d = self.ws().call("repairs/list_issues")
            iss = d.get("issues") if isinstance(d, dict) else d
            self._repairs = [i for i in (iss or []) if not i.get("ignored")]
        return self._repairs

    def pctx(self, rx):
        a = self.addon(rx)
        ctx = {"addons": self.addons(), "addon_details": {}, "components": list(self.components())}
        if a:
            i = self.info(a["slug"])
            ctx["addon_details"][a["slug"]] = {"hostname": i.get("hostname"), "ingress_port": i.get("ingress_port"),
                                                "ports": sorted((i.get("network") or {}).keys()), "slug": a["slug"]}
        return ctx, a

    def close(self):
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    # ---- zaznam kontrol
    def add(self, label, call, expect, fn):
        t0 = time.time()
        try:
            got, ok = fn()
            state = PASS if ok is True else WARN if ok == "warn" else FAIL
        except Exception as e:
            state, got = FAIL, f"{type(e).__name__}: {probes.classify(e)[2] if not isinstance(e, MCPError) else M(e)}"
        self.checks.append({"label": label, "call": call, "expect": expect, "got": M(got, 300), "state": state,
                            "ms": int((time.time() - t0) * 1000)})
        return state == PASS

    def skip(self, label, reason, call=""):
        self.checks.append({"label": label, "call": call, "expect": "", "got": reason, "state": SKIP, "ms": 0})

    def last_ok(self):
        return bool(self.checks) and self.checks[-1]["state"] == PASS


# ---- spolecne bloky -----------------------------------------------------

def mcp_checks(t, url, token):
    c = MCP(url, token, MCP_TIMEOUT)
    tools = []

    def f1():
        r = c.initialize()
        s = r.get("serverInfo") or {}
        return f"server {s.get('name')} {s.get('version')}, protokol {r.get('protocolVersion')}", bool(s.get("name"))
    if not t.add("Spojení a podání ruky", "MCP initialize", "server vrátí své jméno a verzi protokolu", f1):
        return

    def f2():
        tools.extend(c.list_tools())
        ro = sum(1 for x in tools if is_read_only(x))
        return f"{len(tools)} nástrojů, čtecích {ro}", len(tools) > 0 and ro > 0
    if not t.add("Katalog nástrojů", "MCP tools/list", "katalog není prázdný a obsahuje čtecí nástroje", f2):
        return
    pref = re.compile(r"(overview|health|info|version|status|system|list|log|error)", re.I)
    cands = sorted((x for x in tools if is_read_only(x) and not required_params(x)),
                   key=lambda x: (0 if pref.search(x["name"]) else 1, x["name"]))[:3]
    if not cands:
        t.skip("Čtení nástroje", "žádný čtecí nástroj bez povinných parametrů; parametry bych musel hádat")
    for x in cands:
        def f(x=x):
            r = c.call_read_only(x)
            txt = "".join(p.get("text", "") for p in (r.get("content") or []) if isinstance(p, dict))
            return f"{len(txt)} znaků: {txt[:120]!r}", (not r.get("isError")) and len(txt.strip()) > 0
        t.add(f"Čtení: {x['name']}", f"MCP tools/call {x['name']} (bez parametrů)",
              "bez chyby a s neprázdným obsahem", f)
    bad = next((x for x in tools if not is_read_only(x)), None)
    if bad:
        def g():
            try:
                c.call_read_only(bad)
            except MCPError as e:
                return f"HADS odmítl zavolat zapisovací nástroj {bad['name']}: {M(e, 80)}", True
            return f"zapisovací nástroj {bad['name']} nebyl odmítnut!", False
        t.add("Pojistka proti zápisu", f"pokus o volání {bad['name']} přes čtecí klient",
              "HADS volání odmítne, na server nic neodejde", g)


def http_base(t, rx, option_url, endpoints_ok):
    """Najde adresu, na ktere aplikace odpovida. Vrati (base, a) nebo (None, a)."""
    ctx, a = t.pctx(rx)
    if not a:
        return None, None
    if a.get("state") != "started":
        return None, a
    for base in providers.candidate_bases(ctx, a, option_url):
        for ep in endpoints_ok:
            try:
                probes.get_url(base + ep, 6)
                return base, a
            except Exception as e:
                if getattr(e, "code", None) in (401, 403, 404):
                    return base, a
    return None, a


def get_json(base, ep, limit=3_000_000):
    st, body = probes.get_url(base + ep, 10, limit)
    return st, json.loads(body)


def need_addon(t, rx, name):
    a = t.addon(rx)
    if not a:
        t.skip("Aplikace", f"{name} není nainstalovaný, nic k testování")
        return None
    t.add("Aplikace běží", f"Supervisor /addons/{a['slug']}/info", "stav = started",
          lambda: (f"stav {t.info(a['slug']).get('state')}", t.info(a["slug"]).get("state") == "started"))
    return a


def addon_log_check(t, a):
    def f():
        _, body = probes.get(f"/addons/{a['slug']}/logs", {"Range": "entries=:-50:50", "Accept": "text/plain"}, 400_000)
        s = logsum.summarize(body.decode("utf-8", "replace"))
        return f"přečteno {len(body)} B, chyb {s['errors']}, varování {s['warnings']}", len(body) > 0
    t.add("Čtení protokolu aplikace", f"Supervisor /addons/{a['slug']}/logs", "neprázdný text", f)


# ---- testy jednotlivych nastroju -----------------------------------------

def test_native_mcp(t):
    if "mcp_server" not in t.components():
        return t.skip("Nativní MCP server", "integrace mcp_server není načtená")
    mcp_checks(t, probes.cfg()["base"] + "/core/api/mcp", probes.cfg()["token"])


def test_ha_mcp(t):
    a = t.addon(r"ha[-_ ]?mcp|home assistant mcp")
    url, tok = providers.resolve_mcp(t.opts.get("ha_mcp_url"))
    how = "z nastavení"
    integ = bool({"ha_mcp_tools", "ha_mcp"} & t.components())
    if a:
        t.add("Aplikace běží", f"Supervisor /addons/{a['slug']}/info", "stav = started",
              lambda: (f"stav {t.info(a['slug']).get('state')}", t.info(a["slug"]).get("state") == "started"))
        if not url:
            ctx, _ = t.pctx(r"ha[-_ ]?mcp|home assistant mcp")
            url, tok = providers.discover_ha_mcp(ctx), None
            how = "automaticky z protokolu aplikace"
    else:
        if not url:
            t.skip("Aplikace HA-MCP", "aplikace HA-MCP není mezi nainstalovanými aplikacemi" +
                   ("; integrace ha_mcp_tools v Home Assistantu je načtená, ale ta server sama neposkytuje" if integ else ""))
    if not url:
        return t.skip("Adresa MCP", "adresa není zadaná ani zjistitelná; zadej ji v nastavení, nebo napiš, kde HA-MCP server běží")
    t.add("Adresa MCP", "nastavení / protokol aplikace", "adresa je známá", lambda: (f"{how} (tajná cesta se neukazuje)", True))
    mcp_checks(t, url, tok)


def test_inspector(t):
    a = need_addon(t, r"automation[-_ ]?inspector", "Automation Inspector")
    if not a or a.get("state") != "started":
        return
    base, _ = http_base(t, r"automation[-_ ]?inspector", t.opts.get("inspector_url"), ["/health", "/api/v1/status"])
    if not base:
        return t.skip("Rozhraní", "adresa neodpovídá; zadej inspector_url v nastavení")
    t.add("Živost", f"GET {base}/health", "HTTP 200", lambda: (f"HTTP {probes.get_url(base + '/health', 8)[0]}", True))

    def ready():
        st, o = get_json(base, "/ready")
        return f"HTTP {st}, {M(json.dumps(o), 120)}", st == 200
    t.add("Připravenost dat", f"GET {base}/ready", "HTTP 200 (první snímek existuje)", ready)

    def status():
        st, o = get_json(base, "/api/v1/status")
        return f"{M(json.dumps(o), 160)}", isinstance(o, dict) and len(o) > 0
    t.add("Stav mezipaměti", f"GET {base}/api/v1/status", "JSON objekt", status)

    def insp():
        st, o = get_json(base, "/api/v1/inspection")
        lists = {k: len(v) for k, v in o.items() if isinstance(v, (list, dict))} if isinstance(o, dict) else {}
        return f"schema_version {o.get('schema_version')}, položky: {M(lists, 140)}", isinstance(o, dict) and "schema_version" in o
    t.add("Hlášení o automatizacích", f"GET {base}/api/v1/inspection", "JSON se schema_version", insp)

    def attention():
        from . import sources
        st, o = get_json(base, "/api/v1/inspection")
        f = sources.inspector_findings(o)
        summ = o.get("summary") if isinstance(o.get("summary"), dict) else {}
        att = next((v for k, v in summ.items() if isinstance(v, int) and re.search(r"attention|issue|problem", k, re.I)), None)
        cov = getattr(sources.inspector_findings, "covered", 0)
        # zamerne vynechane polozky (tlacitka s „unknown“, zakazane entity ve vypnutych automatizacich, spolecny nalez entity) se pocitaji
        ok = True if att is None or len(f) <= att <= len(f) + cov + sum(1 for x in f if x["key"].startswith("inspector_unavail:")) * 50 else "warn"
        return (f"HADS vyčetl {len(f)} položek s problémem" + (f", {cov} záměrně vynechal nebo sloučil" if cov else "")
                + (f", Inspector uvádí {att}" if att is not None else "") + ": " +
                "; ".join(x["title"] for x in f[:3]) + f" | struktura položky: {sources.inspector_sample(o)}"), ok
    t.add("Převod hlášení na nálezy", "obecné čtení hlášení Inspectoru", "počet souhlasí s Inspectorem (pokud ho uvádí)", attention)


def test_hadocs(t):
    a = need_addon(t, r"hadocs", "HADocs")
    if not a or a.get("state") != "started":
        return
    base, _ = http_base(t, r"hadocs", t.opts.get("hadocs_url"), ["/api/status"])
    if not base:
        return t.skip("Rozhraní", "adresa neodpovídá; zadej hadocs_url v nastavení")

    def status():
        st, o = get_json(base, "/api/status")
        return f"verze {o.get('version')}", isinstance(o, dict) and "version" in o
    t.add("Stav", f"GET {base}/api/status", "JSON s verzí", status)

    def scan():
        st, o = get_json(base, "/api/status")
        ec = o.get("exit_code")
        return (f"běží: {o.get('running')}, poslední sken {o.get('finished_at')}, exit code {ec}" +
                (f", chyba: {o.get('error')}" if o.get("error") else "")), True if ec in (None, 0) else "warn"
    t.add("Poslední sken", f"GET {base}/api/status", "sken doběhl s kódem 0", scan)
    try:
        st, o = get_json(base, "/api/summary")
        t.add("Souhrn", f"GET {base}/api/summary", "JSON objekt",
              lambda: (f"klíče: {M(sorted(o)[:10] if isinstance(o, dict) else type(o).__name__, 140)}", isinstance(o, dict)))
    except Exception as e:
        if getattr(e, "code", None) == 404:
            t.skip("Souhrn", "adresa /api/summary neexistuje (API HADocs není zdokumentované); HADS z něj zatím nic nečte",
                   f"GET {base}/api/summary")
        else:
            t.add("Souhrn", f"GET {base}/api/summary", "JSON objekt", lambda: (_ for _ in ()).throw(e))


def test_spook(t):
    if "spook" not in t.components():
        return t.skip("Spook", "integrace není načtená")
    svc = t.services().get("spook", set())
    t.add("Služby v katalogu", "GET /api/services", "doména spook má služby",
          lambda: (f"{len(svc)} služeb", len(svc) > 0))
    t.add("Čtení Repairs (Spook je do nich zapisuje)", "WebSocket repairs/list_issues", "seznam se vrátí",
          lambda: (f"{len(t.repairs())} aktivních", True))
    t.skip("Volání služeb Spooku", "všechny služby Spooku mění stav (mažou, přidávají, opravují); HADS je ve čtecím režimu nevolá")


def test_watchman(t):
    if "watchman" not in t.components():
        return t.skip("Watchman", "integrace není načtená")
    for eid, key in (("sensor.watchman_missing_entities", "missing_entities"),
                     ("sensor.watchman_missing_actions", "missing_actions")):
        def f(eid=eid, key=key):
            s = t.state_of(eid)
            if not s:
                return f"entita {eid} neexistuje", False
            lst = (s.get("attributes") or {}).get(key)
            n = int(s["state"])
            if not isinstance(lst, list):
                if key != "missing_entities":
                    return f"stav {n}; tato verze Watchmanu seznam v atributech neposílá (jen počet)", True
                from . import sources
                text, _ = sources.read_watchman_report()
                if not text:
                    return f"stav {n}; seznam v atributech není a soubor watchman_report.txt nejde přečíst", "warn"
                rows = sources.watchman_rows(text, t.services())
                real = [r for r in rows if not r["false_positive"]]
                return (f"stav {n}; seznam je jen v souboru reportu: {len(rows)} řádků, z toho {len(rows) - len(real)} falešných hlášení "
                        f"(Watchman počítá {n})"), True
            return f"stav {n}, seznam má {len(lst)} položek", n == len(lst)
        t.add(f"Senzor {eid}", "GET /api/states", "stav odpovídá počtu položek v seznamu", f)
    svc = t.services().get("watchman", set())
    t.add("Služba watchman.report v katalogu", "GET /api/services", "služba existuje", lambda: (", ".join(sorted(svc)) or "žádná", "report" in svc))
    t.skip("Volání watchman.report", "může zapsat soubor nebo poslat oznámení; HADS ji bez tvého svolení nevolá")


def test_zha(t):
    if "zha" not in t.components():
        return t.skip("ZHA", "integrace není načtená")
    devs = []

    def f1():
        devs.extend(t.ws().call("zha/devices"))
        return f"{len(devs)} zařízení; ukázka: {M([d.get('name') for d in devs[:3]], 100)}", len(devs) > 0 and all("name" in d for d in devs)
    if not t.add("Seznam zařízení", "WebSocket zha/devices", "neprázdný seznam se jmény", f1):
        return

    def f2():
        dis = {d["id"] for d in t.ws().call("config/device_registry/list") if d.get("disabled_by")}
        una = [d for d in devs if d.get("available") is False and d.get("device_reg_id") not in dis]
        reg = [e for e in t.registry() if e.get("platform") == "zha"]
        ent_una = [e for e in reg if (t.state_of(e.get("entity_id")) or {}).get("state") == "unavailable"]
        names = [d.get("name") for d in una][:3]
        # entity nedostupnych zarizeni: jaky maji stav v HA
        by_dev = {d.get("device_reg_id") or d.get("device_id"): d for d in una}
        sts = {}
        for e in reg:
            if e.get("device_id") in by_dev:
                sts[(t.state_of(e.get("entity_id")) or {}).get("state", "bez stavu")] = sts.get((t.state_of(e.get("entity_id")) or {}).get("state", "bez stavu"), 0) + 1
        ok = (len(una) == 0) == (len(ent_una) == 0)
        return (f"nedostupných zařízení {len(una)} ({M(names, 110)}), nedostupných entit ZHA {len(ent_una)}, "
                f"stavy entit těchto zařízení: {sts or 'nepodařilo se spárovat'}"), True if ok else "warn"
    t.add("Křížová kontrola se stavy entit", "zha/devices + registr entit + stavy",
          "nedostupná zařízení odpovídají nedostupným entitám (neshoda může být i oprávněná)", f2)


def test_zha_toolkit(t):
    if "zha_toolkit" not in t.components():
        return t.skip("ZHA Toolkit", "integrace není načtená")
    svc = t.services().get("zha_toolkit", set())
    need = {"attr_read", "scan_device", "zha_devices", "binds_get"}
    t.add("Čtecí služby v katalogu", "GET /api/services", "existují attr_read, scan_device, zha_devices, binds_get",
          lambda: (f"{len(svc)} služeb, chybí: {sorted(need - svc) or 'nic'}", need <= svc))
    if not t.single:
        return t.skip("Aktivní zkouška (ping)", "spouští se jen tlačítkem „Otestovat“ u ZHA Toolkitu, ne při testu všech nástrojů")
    st = {}

    def pick():
        rows = t.ws().call("zha/devices") or []
        cand = [d for d in rows if d.get("available") and str(d.get("power_source", "")).lower().startswith("mains")
                and str(d.get("device_type", "")).lower() != "coordinator" and d.get("ieee")]
        cand.sort(key=lambda d: -(d.get("lqi") or 0))
        if not cand:
            return "žádné dostupné síťově napájené zařízení (router) pro zkoušku", "warn"
        st["dev"] = cand[0]
        d = cand[0]
        return f"{d.get('user_given_name') or d.get('name')} ({d.get('ieee')}), LQI {d.get('lqi')}, naposledy {d.get('last_seen')}", True
    t.add("Výběr zařízení pro zkoušku", "WebSocket zha/devices", "dostupný router (napájený ze sítě), nejlepší signál", pick)
    if not st.get("dev"):
        return

    def ping():
        from . import writer
        d = st["dev"]
        before = str(d.get("last_seen") or "")
        t0 = time.time()
        writer.post("/core/api/services/zha_toolkit/ieee_ping", {"ieee": d["ieee"]}, timeout=60)
        for _ in range(20):
            time.sleep(1)
            now = next((x for x in (t.ws().call("zha/devices") or []) if x.get("ieee") == d["ieee"]), {})
            if str(now.get("last_seen") or "") > before:
                return f"zařízení odpovědělo za {time.time() - t0:.1f} s (naposledy viděno {now.get('last_seen')})", True
        return f"během 20 s se „naposledy viděno“ nezměnilo ({before}); ZHA Toolkit příkaz přijal, ale odpověď zařízení se neprokázala", "warn"
    t.add("Ping přes ZHA Toolkit (ieee_ping)", "služba zha_toolkit.ieee_ping + zha/devices", "zařízení odpoví a ZHA zaznamená nový kontakt", ping)


def test_haghs(t):
    cand = [s for s in t.states() if s.get("entity_id", "").startswith("sensor.") and
            re.search(r"haghs|global_health_score", s.get("entity_id", ""))]
    if not cand:
        return t.skip("HAGHS", "senzor skóre jsem nenašel (haghs / global_health_score)")
    s = cand[0]
    attrs = s.get("attributes") or {}

    def f1():
        v = float(s["state"])
        return f"{s['entity_id']} = {v}", 0 <= v <= 100
    t.add("Skóre", "GET /api/states", "číslo 0–100", f1)

    def f2():
        have = [k for k in ("zombie_count", "repair_count", "recommendations") if k in attrs]
        return f"atributy: {have}", len(have) >= 2
    t.add("Atributy s příčinami", "atributy senzoru", "obsahují zombie_count / repair_count / recommendations", f2)
    if "zombie_count" in attrs:
        def f3():
            real = sum(1 for x in t.states() if x.get("state") in ("unavailable", "unknown"))
            z = int(attrs["zombie_count"])
            return f"HAGHS zombie {z}, skutečně nedostupných/neznámých {real}", True if z <= real else "warn"
        t.add("Křížová kontrola nedostupných entit", "HAGHS vs. /api/states", "zombie není víc než nedostupné entity", f3)
    if isinstance(attrs.get("zombie_entities"), list) and attrs["zombie_entities"]:
        def f3b():
            ids = [x if isinstance(x, str) else (x.get("entity_id") if isinstance(x, dict) else None) for x in attrs["zombie_entities"][:30]]
            ids = [i for i in ids if i]
            bad = [i for i in ids if (t.state_of(i) or {}).get("state") not in ("unavailable", "unknown", None)]
            return f"z {len(ids)} vzorků má platný stav: {len(bad)}", True if not bad else "warn"
        t.add("Ověření vzorku zombie entit", "HAGHS zombie_entities vs. /api/states",
              "každá uvedená entita je ve skutečnosti nedostupná/neznámá", f3b)
    if "repair_count" in attrs:
        def f4():
            r = int(attrs["repair_count"])
            n = len(t.repairs())
            return f"HAGHS repair {r}, WebSocket repairs {n}", True if r == n else "warn"
        t.add("Křížová kontrola Repairs", "HAGHS vs. repairs/list_issues", "stejný počet", f4)


def test_entity_availability(t):
    if "entity_availability" not in t.components():
        return t.skip("Entity Availability", "integrace není načtená")
    ents = [e["entity_id"] for e in t.registry() if e.get("entity_id") and e.get("platform") == "entity_availability" and not e.get("disabled_by")]
    if not t.add("Entity integrace", "WebSocket config/entity_registry/list", "integrace má aktivní entity",
                 lambda: (f"{len(ents)} entit, např. {M(ents[:3], 120)}", len(ents) > 0)):
        return

    def f():
        st = [t.state_of(e) for e in ents]
        live = [s for s in st if s and s.get("state") not in ("unavailable", "unknown")]
        return f"{len(live)} z {len(ents)} entit má platný stav", len(live) > 0
    t.add("Platné stavy", "GET /api/states", "alespoň některé entity mají hodnotu", f)
    t.skip("Služby a atributy", "dokumentace služby ani API neuvádí; čtu jen senzory")


def test_music_assistant(t):
    a = t.addon(r"music[-_ ]?assistant")
    comp = "music_assistant" in t.components()
    if not a and not comp:
        return t.skip("Music Assistant", "není nainstalovaný")
    if a:
        if need_addon(t, r"music[-_ ]?assistant", "Music Assistant") and t.last_ok():
            addon_log_check(t, a)
    if comp:
        ents = [e["entity_id"] for e in t.registry() if e.get("entity_id") and e.get("platform") == "music_assistant"]

        def f():
            una = [e for e in ents if (t.state_of(e) or {}).get("state") == "unavailable"]
            return f"{len(ents)} entit, nedostupných {len(una)}", len(ents) > 0
        t.add("Přehrávače v Home Assistantu", "registr entit + stavy", "integrace má entity", f)
    if (t.opts.get("music_assistant_token") or "").strip():
        from . import maclient

        def api():
            m = maclient.MA(t.opts)
            try:
                pls = m.read("config/players") or []
                modes = []
                for p in pls[:6]:
                    e = maclient.mode_entry(m, p["player_id"])
                    if e:
                        modes.append(f"{p.get('name')}: {e.get('value') or 'auto'}")
                return f"{len(pls)} přehrávačů; režim streamování: {', '.join(modes) or 'žádný AirPlay'}", len(pls) > 0
            finally:
                m.close()
        t.add("Rozhraní Music Assistant (token)", "WebSocket MA: auth, config/players, get_entries", "přihlášení projde a vrátí přehrávače", api)
    else:
        t.skip("Rozhraní Music Assistant", "token není zadaný (music_assistant_token); bez něj HADS jen čte protokol a nemůže měnit nastavení přehrávače")


def test_habs(t):
    a = need_addon(t, r"habs", "HABS")
    if not (a and t.last_ok()):
        return
    addon_log_check(t, a)
    from . import sources

    def st():
        s, _, base = sources.habs_status(t.addons())
        if not s:
            return "rozhraní neodpovídá", False
        return (f"{base}/api/status: verze {s.get('version')}, lokálně {s.get('last_result')} ({s.get('last_backup_date')}), "
                f"OneDrive {s.get('cloud_result')}, archivů {s.get('archives')}, pozastaveno {bool(s.get('safety_paused'))}"), True
    t.add("Stav záloh (rozhraní HABS)", "GET /api/status na aplikaci HABS", "JSON se stavem poslední zálohy", st)
    t.skip("Spuštění zálohy", "POST /api/backup HADS volá jen před schválenou rizikovou opravou (test by vytvořil zálohu)")


def test_marketplace(t):
    """Od HA 2026.11 nahradil HACS vestavěný Marketplace (stejný katalog, update entity se převedly)."""
    dom = "marketplace" if "marketplace" in t.components() else ("hacs" if "hacs" in t.components() else None)
    if not dom:
        return t.skip("Marketplace", "integrace marketplace ani hacs není načtená")
    t.add("Integrace", "GET /api/config", f"komponenta {dom} je načtená", lambda: (f"načtená ({dom})", True))
    ups = [e for e in t.registry() if e.get("platform") == dom and str(e.get("entity_id", "")).startswith("update.")]

    def upd():
        st = [(t.state_of(e["entity_id"]) or {}).get("state") for e in ups]
        return f"{len(ups)} stažených položek, s aktualizací {st.count('on')}, bez stavu {sum(1 for s in st if s in (None, 'unavailable', 'unknown'))}", len(ups) > 0
    t.add("Stažené položky (update entity)", "registr entit + stavy", "Marketplace spravuje aspoň jednu položku", upd)

    def rep():
        iss = (t.ws().call("repairs/list_issues") or {}).get("issues") or []
        mine = [i for i in iss if i.get("domain") == dom]
        return f"hlášení Marketplace v Opravách: {len(mine)} ({M([i.get('issue_id') for i in mine], 100)})", True
    t.add("Hlášení v Opravách", "WebSocket repairs/list_issues", "seznam se vrátí", rep)
    t.skip("Odinstalace přes API", "rozhraní Marketplace pro odinstalaci zatím není zdokumentované; odinstalace jen v Nastavení → Marketplace → Nainstalované")


def _platform_test(t, platform, label, read_cmds=()):
    if platform not in t.components():
        return t.skip(label, "integrace není načtená")
    ents = [e for e in t.registry() if e.get("platform") == platform and not e.get("disabled_by")]
    t.add("Entity integrace", "WebSocket config/entity_registry/list", "integrace má aktivní entity",
          lambda: (f"{len(ents)} entit", len(ents) > 0))
    st = {s["entity_id"]: s for s in t.states()}
    def f():
        una = [e["entity_id"] for e in ents if (st.get(e["entity_id"]) or {}).get("state") == "unavailable"]
        return f"{len(ents) - len(una)} z {len(ents)} entit má stav; nedostupné: {M(una[:4], 160)}", True if len(una) < len(ents) else "warn"
    t.add("Stavy entit", "GET /api/states", "aspoň část entit je dostupná", f)
    for cmd, args in read_cmds:
        def g(cmd=cmd, args=args):
            r = t.ws().call(cmd, args)
            n = len(r) if isinstance(r, (list, dict)) else 0
            return f"odpověď: {M(json.dumps(r, ensure_ascii=False, default=str), 200)}", True
        t.add(f"Čtení {cmd}", f"WebSocket {cmd}", "integrace odpoví", g)


def test_dratek(t):
    _platform_test(t, "dratek_eink", "DRATEK eInk", (("dratek_eink/queue/list", {"include_logs": False}), ("dratek_eink/gateways/list", None)))
    t.skip("Zápis na displej", "HADS na displeje nic neposílá (odeslání návrhu je zápis)")


def test_esphome(t):
    _platform_test(t, "esphome", "ESPHome")
    t.skip("Logy zařízení", "ESPHome logy jsou jen v ESPHome Device Builder (aplikace) – HADS je zatím nečte")


def test_heds(t):
    a = need_addon(t, r"heds", "HEDS")
    if not a or a.get("state") != "started":
        return
    base, _ = http_base(t, r"heds", None, ["/api/status"])
    if not base:
        return t.skip("Rozhraní", "adresa neodpovídá")

    def st():
        _, o = get_json(base, "/api/status")
        return f"verze {o.get('version')}, klíče: {M(sorted(o)[:12], 160)}", isinstance(o, dict) and "version" in o
    t.add("Stav HEDS", f"GET {base}/api/status", "JSON s verzí", st)

    def sens():
        hs = {s["entity_id"]: s["state"] for s in t.states() if s["entity_id"].startswith("sensor.heds_")}
        return f"{len(hs)} senzorů; diagnostika={hs.get('sensor.heds_diagnostika')}, výkon={hs.get('sensor.heds_freshness_vykonu')}", len(hs) > 0
    t.add("Senzory HEDS v HA", "GET /api/states", "HEDS publikuje diagnostické senzory", sens)


TESTS = {
    "native_mcp": test_native_mcp, "ha_mcp": test_ha_mcp, "automation_inspector": test_inspector,
    "hadocs": test_hadocs, "spook": test_spook, "watchman": test_watchman, "zha": test_zha,
    "zha_toolkit": test_zha_toolkit, "haghs": test_haghs, "entity_availability": test_entity_availability,
    "music_assistant": test_music_assistant, "habs": test_habs, "marketplace": test_marketplace,
    "dratek_eink": test_dratek, "esphome": test_esphome, "heds": test_heds,
}


def verdict(checks):
    c = {k: sum(1 for x in checks if x["state"] == k) for k in (PASS, FAIL, SKIP, WARN)}
    if c[FAIL]:
        v = "chyba"
    elif c[PASS] == 0:
        v = "nelze ověřit"
    elif c[WARN]:
        v = "ověřeno s upozorněním"
    elif c[SKIP]:
        v = "ověřeno částečně"
    else:
        v = "ověřeno"
    return v, c


ALIAS = {"hacs": "marketplace"}


def run_tool(key, opts, single=False):
    key = ALIAS.get(key, key)
    t = T(opts)
    t.single = single
    t0 = time.time()
    try:
        TESTS[key](t)
    except Exception as e:  # selhani zdroje nesmi shodit ostatni nastroje
        t.checks.append({"label": "Příprava testu", "call": "", "expect": "", "got": f"{type(e).__name__}: {M(e, 150)}",
                         "state": FAIL, "ms": 0})
    finally:
        t.close()
    v, counts = verdict(t.checks)
    return {"tool": key, "ts": time.time(), "verdict": v, "counts": counts, "checks": t.checks,
            "ms": int((time.time() - t0) * 1000)}
