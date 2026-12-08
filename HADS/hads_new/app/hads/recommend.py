"""Doporucena nastaveni pro plne pokryti: co je zapnute v HA-MCP, nativnim MCP serveru, integracich a co chybi.
Spousti se jen na tlacitko (nic nezatezuje v pozadi). Jen cte; obsah souboru se nikam neuklada."""
import json, re

from . import mcp as mcp_mod, probes, providers


def _item(key, label, ok, detail, how=None, why=None):
    return {"key": key, "label": label, "ok": ok, "detail": detail, "how": how or [], "why": why}


def _components():
    try:
        return set(json.loads(probes.get("/core/api/config", timeout=15)[1]).get("components") or [])
    except Exception:
        return set()


def _ha_mcp(opts):
    out = []
    url, tok = providers.resolve_mcp((opts or {}).get("ha_mcp_url"))
    if not url:
        return [_item("ha_mcp", "HA-MCP: adresa", False, "adresa HA-MCP není v nastavení HADS (ha_mcp_url)",
                      ["Zkopíruj adresu serveru z aplikace HA-MCP (Open Web UI) do nastavení HADS → ha_mcp_url."])]
    try:
        m = mcp_mod.MCP(url, tok, 20)
        info = m.initialize()
        tools = {t["name"]: t for t in m.list_tools()}
    except Exception as e:
        return [_item("ha_mcp", "HA-MCP: spojení", False, f"server neodpovídá: {probes.classify(e)[2]}",
                      ["Zkontroluj, že aplikace HA-MCP běží a adresa v nastavení HADS je aktuální."])]
    ver = ((info or {}).get("serverInfo") or {}).get("version")
    search = "ha_search_tools" in tools
    out.append(_item("ha_mcp", "HA-MCP: spojení", True, f"verze {ver}, nástrojů v katalogu {len(tools)}" +
                     (" (režim vyhledávání nástrojů)" if search else ""),
                     why="HADS přes HA-MCP čte konfiguraci a soubory a provádí úpravy, které Home Assistant API přímo nenabízí."))
    out.append(_item("ha_mcp_ro", "HA-MCP: oddělená adresa jen pro čtení", "/readonly" in url or None,
                     "HADS používá adresu jen pro čtení" if "/readonly" in url else "HADS používá plnou adresu (čtení i zápis)",
                     [] if "/readonly" in url else ["Volitelné: zápisy HADS dělá po tvém schválení, takže plná adresa je v pořádku. "
                                                    "Pro maximální bezpečnost lze použít variantu …/readonly/… (pak ale HADS přes HA-MCP nic nezapíše)."]))

    def find(name):
        if name in tools:
            return True
        if not search:
            return False
        try:
            r = m.request("tools/call", {"name": "ha_search_tools", "arguments": {"query": name}})
            return name in json.dumps(r, ensure_ascii=False)
        except Exception:
            return None
    has_files = find("ha_read_file")
    out.append(_item("ha_mcp_files", "HA-MCP: souborové nástroje (beta)", bool(has_files),
                     "ha_read_file / ha_write_file jsou dostupné" if has_files else "souborové nástroje nejsou zapnuté",
                     [] if has_files else ["HA-MCP → Open Web UI → Server Settings → zapni „Enable beta features“ a „Filesystem tools“ → Restart App.",
                                           "Nastavení → Zařízení a služby → Přidat integraci → HA-MCP → „File & YAML Tools“ (komponenta ha_mcp_tools)."],
                     "Bez nich HADS nepřečte YAML konfiguraci a nemůže uklízet soubory ve www/."))
    if has_files:
        proxy = "ha_call_read_tool" if search and "ha_read_file" not in tools else None
        try:
            args = {"name": "ha_read_file", "arguments": {"path": "configuration.yaml"}} if proxy else {"path": "configuration.yaml"}
            r = m.request("tools/call", {"name": proxy or "ha_read_file", "arguments": args})
            txt = json.dumps(r, ensure_ascii=False)
            if "USER_APPROVAL_REQUIRED" in txt:
                out.append(_item("ha_mcp_policy", "HA-MCP: čtení souborů bez schvalování", False,
                                 "čtení souborů čeká na schválení v HA-MCP (Tool Security Policy)",
                                 ["HA-MCP → Open Web UI → Tool Security Policies: u ha_read_file, ha_list_files a ha_config_get_yaml "
                                  "odeber požadavek na schválení (čtení nic nemění).",
                                  "Zápisy (ha_write_file, ha_delete_file, ha_config_set_yaml, ha_restart, ha_remove_*) nech schvalované – HADS má navíc vlastní schválení."],
                                 "Jinak každé čtení konfigurace skončí čekáním na schválení."))
            else:
                ok = not r.get("isError") and '"success": false' not in txt.replace('\\"', '"') and "COMPONENT_NOT_INSTALLED" not in txt
                if "COMPONENT_NOT_INSTALLED" in txt:
                    out.append(_item("ha_mcp_policy", "HA-MCP: integrace File & YAML Tools", False,
                                     "souborové nástroje jsou zapnuté, ale chybí integrace HA-MCP File & YAML Tools (komponenta ha_mcp_tools)",
                                     ["Nastavení → Marketplace → vyhledej „HA-MCP File & YAML Tools“ (repozitář homeassistant-ai/ha-mcp) → Stáhnout.",
                                      "Restartuj Home Assistant, pak Nastavení → Zařízení a služby → Přidat integraci → „HA-MCP File & YAML Tools“."],
                                     "Bez ní ha_read_file / ha_list_files / ha_write_file / ha_delete_file vrací chybu – HADS nepřečte YAML ani neuklidí www/."))
                else:
                    out.append(_item("ha_mcp_policy", "HA-MCP: čtení souborů bez schvalování", ok,
                                     "configuration.yaml šel přečíst (obsah se neukládá)" if ok else f"čtení selhalo: {txt[:160]}"))
        except Exception as e:
            out.append(_item("ha_mcp_policy", "HA-MCP: čtení souborů", None, f"nepodařilo se ověřit: {probes.classify(e)[2]}"))
    has_yaml = find("ha_config_set_yaml")
    out.append(_item("ha_mcp_yaml", "HA-MCP: úpravy YAML s náhledem (beta)", bool(has_yaml),
                     "ha_config_get_yaml / ha_config_set_yaml dostupné" if has_yaml else "úpravy YAML nejsou zapnuté",
                     [] if has_yaml else ["HA-MCP → Server Settings → Enable beta features → „YAML config editing“; "
                                          "„Require confirmation for YAML edits“ nech zapnuté."],
                     "Pro opravy konfigurace, která není v editoru (balíčky, YAML integrace)."))
    has_shot = find("ha_get_dashboard_screenshot")
    out.append(_item("ha_mcp_shot", "HA-MCP: snímky dashboardů (beta, volitelné)", None,
                     "dostupné" if has_shot else "vypnuté – na RPi 4 / 2 GB to tak doporučuji",
                     ["Jen pokud chceš, aby Claude kontroloval vzhled dashboardů: Server Settings → Enable beta features → Dashboard screenshots "
                      "+ aplikace WPE Screenshot Engine (lehčí než Puppet) a vlastní uživatel s dlouhodobým tokenem.",
                      "Engine nemá vlastní ochranu přístupu – nikdy ho nezpřístupňuj z internetu. Na Pi ho spouštěj jen při práci na dashboardu."],
                     "Chyby, které HADS řeší (integrace, entity, automatizace), se ze snímku nepoznají; přínos je hlavně u úprav vzhledu."))
    out.append(_item("ha_mcp_secret", "HA-MCP: maskování tajných údajů", None,
                     "HADS si to nemůže ověřit (nastavení aplikace HA-MCP)",
                     ["HA-MCP → Configuration: redact_secrets = true, backup_hint = strong; enable_security_policy_tool nech vypnuté."]))
    return out


def _native(comps):
    base, tok = probes.cfg()["base"], probes.cfg()["token"]
    if "mcp_server" not in comps:
        return [_item("native_mcp", "Nativní MCP server Home Assistantu", False, "integrace mcp_server není nastavená",
                      ["Nastavení → Systém → AI → karta „Model Context Protocol“ → zapnout."])]
    out = []
    try:
        m = mcp_mod.MCP(base + "/core/api/mcp/homeassistant", tok, 20)
        m.initialize()
        names = {t["name"] for t in m.list_tools()}
        spook = sorted(n for n in names if n.startswith("spook__"))
        out.append(_item("native_ha", "Nativní MCP: sada „Home Assistant“", True, f"{len(names)} nástrojů" +
                         (f", z toho Spook: {', '.join(spook[:5])}" if spook else ""),
                         why="Logy Supervisoru, systémový log a kontrola odkazů Spookem před uložením změny."))
        out.append(_item("native_spook", "Spook nástroje pro AI", bool(spook), "dostupné" if spook else "chybí",
                         [] if spook else ["Aktualizuj Spook (Marketplace) na verzi pro HA 2026.11 – přidává nástroje spook__* do nativního MCP."]))
    except Exception as e:
        out.append(_item("native_ha", "Nativní MCP: sada „Home Assistant“", False, f"/api/mcp/homeassistant neodpovídá ({probes.classify(e)[2]})",
                         ["Nastavení → Zařízení a služby → Model Context Protocol Server → Konfigurovat → zaškrtni sadu „Home Assistant“ "
                          "(nebo „Expose all AI tools“). Sada je jen pro administrátora a je dostupná od HA 2026.11."]))
    return out


def _integrations(comps):
    rows = [("spook", "Spook", "Hledání „duchů“ (neexistujících odkazů) a desítky opravných akcí v registru. Bez nároku na RAM.",
             ["Nastavení → Marketplace → vyhledat Spook → Stáhnout → restart → Přidat integraci Spook."]),
            ("systemmonitor", "System Monitor", "Teplota CPU, disk, paměť jako entity s historií (lepší důkazy u pomalosti a pádů).",
             ["Nastavení → Zařízení a služby → Přidat integraci → System Monitor (součást HA, bez další aplikace)."]),
            ("watchman", "Watchman", "Chybějící entity a akce v konfiguraci.", ["Marketplace → Watchman."]),
            ("zha_toolkit", "ZHA Toolkit", "Čtení vazeb a hlášení Zigbee zařízení, ping.", ["Marketplace → ZHA Toolkit (jen pokud máš ZHA)."])]
    out = []
    for dom, name, why, how in rows:
        if dom == "zha_toolkit" and "zha" not in comps:
            continue
        ok = dom in comps
        out.append(_item(f"int_{dom}", name, ok, "nainstalováno a načteno" if ok else "není nainstalováno", [] if ok else how, why))
    return out


def _security():
    out = []
    try:
        me = json.loads(probes.get("/addons/self/info", timeout=15)[1])
        me = me.get("data") or me
        role = me.get("hassio_role")
        out.append(_item("sec_role", "HADS: oprávnění Supervisoru", role == "manager", f"role {role}",
                         [] if role == "manager" else ["HADS má mít roli manager (vše potřebné, bez zbytečně širokých práv)."]))
    except Exception as e:
        out.append(_item("sec_role", "HADS: oprávnění Supervisoru", None, probes.classify(e)[2]))
    try:
        d = json.loads(probes.get("/addons", timeout=15)[1])
        for a in (d.get("data") or d).get("addons") or []:
            if re.search(r"_ssh$", a.get("slug", "")):
                info = json.loads(probes.get(f"/addons/{a['slug']}/info", timeout=15)[1])
                info = info.get("data") or info
                prot = info.get("protected")
                out.append(_item("sec_ssh", f"{a.get('name')}: ochranný režim", prot is not False,
                                 "zapnutý" if prot is not False else "VYPNUTÝ – aplikace má přístup k Dockeru (root na hostiteli)",
                                 [] if prot is not False else ["Pokud ho nepotřebuješ, zapni v aplikaci „Protection mode“. HADS shell nikdy nepoužívá."]))
    except Exception:
        pass
    return out


def check(opts):
    comps = _components()
    groups = []
    for title, fn in (("HA-MCP", lambda: _ha_mcp(opts)), ("Nativní MCP server", lambda: _native(comps)),
                      ("Integrace", lambda: _integrations(comps)), ("Bezpečnost", _security)):
        try:
            groups.append({"title": title, "items": fn()})
        except Exception as e:
            groups.append({"title": title, "items": [_item("err", title, None, f"kontrola selhala: {probes.classify(e)[2]}")]})
    try:
        d = json.loads(probes.get("/backups", timeout=20)[1])
        full = sorted((b for b in (d.get("data") or d).get("backups") or [] if b.get("type") == "full"), key=lambda b: b.get("date") or "")
        last = full[-1] if full else None
        groups.append({"title": "Zálohy", "items": [_item("bk_full", "Plná záloha Supervisoru", bool(last),
                       f"poslední {str(last.get('date'))[:16]} ({last.get('size')} MB)" if last else "žádná plná záloha",
                       [] if last else ["HADS ji vytvoří na pozadí: případ „Supervisor: Chybí aktuální záloha“ → Vytvořit plnou zálohu.",
                                        "Trvale: Nastavení → Systém → Zálohy → automatické zálohy."],
                       "Supervisor počítá jen plné zálohy; archivy HABS jsou jiný (vlastní) formát.")]})
    except Exception as e:
        groups.append({"title": "Zálohy", "items": [_item("bk_full", "Plná záloha Supervisoru", None, probes.classify(e)[2])]})
    groups.append({"title": "Claude", "items": [_item("ai", "Claude API klíč", bool((opts.get("ai_api_key") or "").strip()),
                                                     "zadaný" if (opts.get("ai_api_key") or "").strip() else "chybí",
                                                     [] if (opts.get("ai_api_key") or "").strip() else ["Nastavení aplikace HADS → ai_api_key."])]})
    groups.append({"title": "Neinstalovat (zbytečná zátěž nebo riziko na RPi 4 / 2 GB)", "items": [
        _item("no_heavy", "Node-RED, InfluxDB + Grafana, Glances, Portainer, Puppet (snímky dashboardů)", None,
              "HADS je nepotřebuje – stejná data dá HA API, recorder a Supervisor; každá aplikace bere stovky MB."),
        _item("no_ssh", "Advanced SSH s vypnutým ochranným režimem jako „nástroj pro AI“", None,
              "Přístup k Dockeru = root na hostiteli; pro AI asistenta nepřezkoumatelné riziko."),
        _item("no_compile", "Kompilace ESPHome firmwaru na Pi", None,
              "Kompilace bere 1–3 GB RAM; ESPHome Device Builder používej jen pro logy a diagnostiku, kompiluj jinde.")]})
    return groups
