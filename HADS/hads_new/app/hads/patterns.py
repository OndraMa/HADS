"""Katalog znamych pricin (bez AI). Z dukazu vyvodi hypotezy: pricina, jistota, na cem stoji, navrhy oprav.
Navrh = akce z katalogu (provede HADS) nebo rucni krok (provedes ty)."""
import json, time


def P(action, params, why):
    return {"action": action, "params": params, "why": why}


def H(cause, confidence, because, proposals=(), manual=(), verify=""):
    return {"cause": cause, "confidence": confidence, "because": list(because), "proposals": list(proposals),
            "manual": list(manual), "verify": verify}


def _age_h(ts):
    if ts is None:
        return None
    try:
        if isinstance(ts, (int, float)):
            return max(0.0, (time.time() - ts) / 3600)
        from datetime import datetime, timezone
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if d.tzinfo is None:  # ZHA uvadi mistni cas bez zony
            return max(0.0, (datetime.now() - d).total_seconds() / 3600)
        return max(0.0, (datetime.now(timezone.utc) - d).total_seconds() / 3600)
    except (ValueError, TypeError):
        return None


def _age_days(since):
    try:
        import datetime as _d
        t = _d.datetime.fromisoformat(str(since).replace("Z", "+00:00"))
        return (_d.datetime.now(_d.timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return None


def diagnose(items, g=None, addon_hint=None):
    out = []
    for it in items:
        if it.get("entity_id") == "binary_sensor.remote_ui":
            out.append(H("binary_sensor.remote_ui (vzdálený přístup Home Assistant Cloud) je nedostupný – bez aktivního Nabu Casa / vzdáleného přístupu je to normální.",
                         "vysoká", ["platforma cloud"], [], ["Pokud vzdálený přístup přes Nabu Casa nepoužíváš (máš Tailscale), entitu můžeš zakázat nebo nález skrýt."]))
            continue
        dm = it.get("device_match")
        if dm and dm.get("disabled_by"):
            out.append(H(f"Zařízení {dm['name']} je v Home Assistantu zakázané (disabled_by: {dm['disabled_by']}), proto nemá žádné entity a nejde ovládat.",
                         "vysoká", [f"registr zařízení: disabled_by = {dm['disabled_by']}", f"entit: {dm['entities']}"],
                         [P("device_enable", {"device_id": dm["id"], "name": dm["name"]}, "Povolí zařízení; entity se vrátí. Lze vrátit.")]
                         if dm["disabled_by"] == "user" else [],
                         ["Nebo ručně: Nastavení → Zařízení → " + dm["name"] + " → Povolit."] +
                         ([] if dm["disabled_by"] == "user" else ["Zařízení zakázala integrace, povol ho v jejím nastavení."]),
                         "zařízení není zakázané a jeho entity mají stav"))
        if "entity_id" not in it:
            continue
        eid, st = it["entity_id"], it.get("state")
        integ, dev, z = it.get("integration") or {}, it.get("device") or {}, it.get("zha")
        bad = st in ("unavailable", "unknown")
        # 1) integrace se nenacetla
        if integ and integ.get("state") not in (None, "loaded"):
            out.append(H(f"Integrace {integ.get('title') or integ.get('domain')} není načtená (stav {integ.get('state')}"
                         + (f", důvod: {integ['reason']}" if integ.get("reason") else "") + ").", "vysoká",
                         [f"config entry {integ['entry_id']}: {integ.get('state')}", f"entita {eid} je {st}"],
                         [P("integration_reload", {"entry_id": integ["entry_id"], "title": integ.get("title")},
                            "Znovu načtení integrace často vyřeší přechodnou chybu spojení nebo startu.")],
                         ["Pokud se integrace znovu nenačte: zkontroluj přihlašovací údaje a síťovou dostupnost zařízení/služby."],
                         "integrace ve stavu loaded a entita má platný stav"))
            continue
        # 2) Zigbee
        if z and z.get("available") is False:
            batt = str(z.get("power_source") or "").lower().startswith("batt")
            age = _age_h(z.get("last_seen"))
            because = [f"ZHA: zařízení {dev.get('name')} dostupné = {z.get('available')}",
                       f"naposledy viděno před {age:.1f} h" if age is not None else "poslední kontakt neznámý",
                       f"napájení: {z.get('power_source')}", f"LQI {z.get('lqi')}, RSSI {z.get('rssi')}"]
            if age is not None and age > 24 * 30:
                out.append(H(f"Zařízení {dev.get('name')} se neozvalo {age / 24:.0f} dní – nejspíš už neexistuje nebo je trvale bez napájení.",
                             "vysoká", because, [],
                             ["Pokud ho už nemáš: Nastavení → Zařízení → " + str(dev.get("name")) + " → ⋮ → Odebrat.",
                              "Pokud ho máš: vyměň baterii / zapoj ho a znovu spáruj. Ping ani rekonfigurace nepomůžou."]))
                continue
            if batt:
                out.append(H(f"Bateriové zařízení {dev.get('name')} se přestalo hlásit: nejčastěji vybitá baterie nebo ztráta dosahu.",
                             "střední" if age and age > 6 else "nízká", because,
                             [P("zha_ping", {"ieee": z["ieee"], "name": dev.get("name")}, "Ověří, zda zařízení odpoví (probudí se při stisku).")],
                             ["Vyměň baterii.", "Pokud nepomůže: přibliž zařízení k routeru nebo přidej router (zásuvku Zigbee).",
                              "Krajní řešení: znovu spárovat (ZHA → Přidat zařízení), entity zůstanou zachovány."],
                             "zařízení je v ZHA dostupné a entita má platný stav"))
            else:
                out.append(H(f"Síťově napájené zařízení {dev.get('name')} nekomunikuje: výpadek napájení, odpojení nebo ztracené vazby.",
                             "střední", because,
                             [P("zha_ping", {"ieee": z["ieee"], "name": dev.get("name")}, "Nejdřív zkusit, zda odpoví."),
                              P("zha_reconfigure", {"ieee": z["ieee"], "name": dev.get("name")}, "Obnoví vazby a nastavení hlášení.")],
                             ["Zkontroluj, že má zařízení proud (vypínač, jistič).",
                              "Pokud je napájené a stále nekomunikuje: vypni a zapni ho, případně znovu spáruj."],
                             "zařízení je v ZHA dostupné"))
            continue
        if z and isinstance(z.get("lqi"), int) and z["lqi"] < 60:
            out.append(H(f"Slabý signál Zigbee u {dev.get('name')} (LQI {z['lqi']}).", "střední",
                         [f"LQI {z['lqi']}, RSSI {z.get('rssi')}"], [],
                         ["Přidej mezi zařízení a koordinátor síťově napájený router Zigbee.",
                          "Zkontroluj rušení Wi-Fi (kanál Zigbee vs. Wi-Fi) a USB prodlužku u koordinátoru."]))
        # 2b) DLNA renderer televize: nedostupny, kdyz je TV vypnuta
        if bad and it.get("platform") == "dlna_dmr":
            out.append(H(f"{eid} je DLNA přehrávač televize; když je TV vypnutá, je nedostupný – to je očekávané.", "vysoká",
                         ["platforma dlna_dmr"], [], ["Označ nález jako očekávaný (tlačítko u nálezu). Ovládání TV zůstává přes integraci samsungtv."]))
            continue
        # 3) zakazana entita
        if it.get("disabled_by"):
            out.append(H(f"Entita {eid} je zakázaná ({it['disabled_by']}).", "vysoká", [f"registr: disabled_by = {it['disabled_by']}"],
                         [P("entity_enable", {"entity_id": eid}, "Povolí entitu; lze vrátit.")] if it["disabled_by"] == "user" else [],
                         [] if it["disabled_by"] == "user" else ["Entitu zakázala integrace; povol ji v nastavení integrace."],
                         "entita není zakázaná"))
            continue
        # 4) osirela entita
        if bad and it.get("in_registry") and (it.get("restored") or (not dev and not integ)):
            _ad = _age_days(it.get("since"))
            age_h = _ad * 24 if _ad is not None else 99
            if it.get("restored") and age_h < 1:
                out.append(H(f"Entita {eid} je po nedávném restartu zatím jen obnovená z minula – integrace ji možná ještě nevytvořila.", "nízká",
                             [f"stav restored od {str(it.get('since'))[:16]}"], [],
                             ["Počkej hodinu; pokud zůstane restored, HADS ji vyhodnotí jako osiřelou."], "entita má platný stav"))
                continue
            live_twin = None
            if g is not None:
                base = _re.sub(r"_\d+$", "", eid)
                devid = (g.entities.get(eid) or {}).get("device_id")
                live_twin = next((x for x in (g.device_entities(devid) if devid else [])
                                  if x != eid and _re.sub(r"_\d+$", "", x) == base
                                  and (g.states.get(x) or {}).get("state") not in ("unavailable", "unknown", None)), None)
            why = ["stav obnoven z minula (restored) – integrace ji při startu nevytvořila" if it.get("restored") else "bez zařízení a bez integrace"]
            if live_twin:
                why.append(f"stejná entita žije pod jménem {live_twin} – tohle je pozůstatek (duplikát)")
            out.append(H(f"Entita {eid} je osiřelá: integrace ji už neposkytuje, zůstal jen záznam v registru."
                         + (f" Funkční náhrada je {live_twin}." if live_twin else ""), "vysoká" if live_twin else "střední",
                         why + ([f"zmíněno v nástroji: {it.get('inspector_mentions')}"] if it.get("inspector_mentions") else []),
                         [P("entity_remove", {"entity_id": eid},
                            "Odstraní záznam z registru (před tím záloha HABS). Kdyby ji integrace později znovu nabídla, HA ji vytvoří sám.")],
                         ["Pokud entitu používají automatizace, uprav je (viz zmínky z Inspectoru)."],
                         "entita není v registru"))
            continue
        # 4b) dlouhodobe nedostupny senzor mobilni aplikace (iOS: Current Pace/Cadence apod. hodnoty nikdy nedostanou)
        days = _age_days(it.get("since"))
        partial = dev and dev.get("entities") and (dev.get("unavailable_entities") or 0) < dev.get("entities")
        if bad and it.get("platform") == "mobile_app" and partial:  # telefon je online, jen tenhle senzor nema data
            out.append(H(f"{eid} je senzor mobilní aplikace, který nemá hodnotu, i když ostatní senzory téhož telefonu fungují – aplikace mu data neposílá"
                         + (f" (nedostupný {days:.0f} d)" if days and days >= 1 else "") + ". U iOS je to typické pro Current Pace/Cadence.",
                         "střední", [f"platforma mobile_app, nedostupný od {str(it.get('since'))[:16]}"],
                         [P("entity_disable", {"entity_id": eid}, "Vypne entitu – zmizí z nedostupných. Lze znovu povolit."),
                          P("entity_hide", {"entity_id": eid}, "Jen skryje z dashboardů; v nálezech zůstane.")],
                         ["Pokud senzor používáš v automatizaci, nespoléhej na něj. Reload ani restart HA nepomůže – příčina je v aplikaci.",
                          "Po aktualizaci Companion App se vypnutý senzor může znovu povolit."], "entita není mezi nedostupnými"))
            continue
        # 5) vsechny entity zarizeni nedostupne (mimo ZHA)
        if bad and dev and dev.get("entities") and dev.get("unavailable_entities") == dev.get("entities"):
            props = [P("integration_reload", {"entry_id": integ["entry_id"], "title": integ.get("title")},
                       "Zařízení je nedostupné celé; znovu načtení integrace obnoví spojení.")] if integ else []
            out.append(H(f"Celé zařízení {dev.get('name')} je nedostupné (všech {dev['entities']} entit).", "střední",
                         [f"{dev['unavailable_entities']}/{dev['entities']} entit nedostupných",
                          f"integrace {integ.get('domain')} je načtená" if integ else "integrace neznámá"], props,
                         ["Zkontroluj napájení a síť zařízení (Wi-Fi/IP adresa).", "Podívej se do protokolu integrace v nastavení HA."],
                         "entity zařízení mají platný stav"))
            continue
        if bad and it.get("system_log"):
            out.append(H(f"Entita {eid} je {st} a integrace hlásí chyby v systémovém logu.", "nízká",
                         [x["message"][:140] for x in it["system_log"][:2]],
                         [P("integration_reload", {"entry_id": integ["entry_id"], "title": integ.get("title")}, "Pokus o obnovení.")] if integ else [],
                         ["Chybu z logu je třeba dohledat (GitHub/fórum), nech to vyšetřit Claudem."]))
    if addon_hint:
        a = addon_hint
        if a.get("boot") == "auto" and a.get("state") != "started":
            oom = any(k in (a.get("log_tail") or "").lower() for k in ("out of memory", "killed", "exit code 137", "oom"))
            out.append(H(f"Aplikace {a['name']} neběží" + (" – v logu jsou známky nedostatku paměti." if oom else "."),
                         "vysoká" if oom else "střední", [f"stav {a.get('state')}, boot auto"],
                         [P("addon_start", {"slug": a["slug"], "name": a["name"]}, "Spustí aplikaci znovu."),
                          P("addon_boot_manual", {"slug": a["slug"], "name": a["name"]},
                            "Pokud ji zastavuješ záměrně: vypne automatický start, HADS ji pak nebude hlásit. Lze vrátit.")],
                         (["Pokud znovu spadne: zkontroluj paměť (záložka Zátěž) a omez náročné aplikace."] if oom else []) +
                         ["Stav „chyba“ po ručním zastavení je u některých aplikací normální – rozhoduje, zda ji chceš mít spuštěnou."],
                         "aplikace běží"))
        elif a.get("errors_repeating"):
            out.append(H(f"Aplikace {a['name']} opakovaně hlásí stejnou chybu.", "nízká", [a["errors_repeating"][:160]],
                         [P("addon_restart", {"slug": a["slug"]}, "Restart často odstraní zaseknutý stav.")],
                         ["Pokud se chyba vrátí, je potřeba najít příčinu (nech vyšetřit Claudem)."], "aplikace běží a chyba se neopakuje"))
    return out


# ---- pravidla podle typu nalezu (data z nastroju, integrace, Repairs, HABS, pamet) ----------------

import re as _re
import difflib as _dl

EID_RX = _re.compile(r"\b([a-z_]+\.[a-z0-9_]+)\b")
ENTITY_DOMAINS = {"light", "switch", "sensor", "binary_sensor", "climate", "cover", "media_player", "lock", "fan", "input_boolean",
                  "input_number", "input_select", "input_text", "input_datetime", "button", "number", "select", "scene", "script",
                  "automation", "person", "device_tracker", "zone", "camera", "vacuum", "humidifier", "water_heater", "alarm_control_panel",
                  "remote", "siren", "update", "event", "weather", "calendar", "todo", "timer", "counter", "tts", "image", "valve", "text"}


def similar_entities(g, eid, n=3):
    if not g:
        return []
    dom, obj = eid.split(".", 1)
    same = [e for e in g.states if e.split(".", 1)[1] == obj and e != eid]
    # zarizeni prejmenovane: jine entity se stejnym zakladem (sensor.dita_zasuvka_napeti) -> stejna domena na tom zarizeni
    for e in list(g.entities):
        if e.split(".", 1)[1].startswith(obj + "_"):
            dev = (g.entities.get(e) or {}).get("device_id")
            if dev:
                same += [x for x in g.device_entities(dev) if x.startswith(dom + ".") and x != eid]
    cands = [e for e in g.states if e.startswith(dom + ".")]
    return list(dict.fromkeys(same + _dl.get_close_matches(eid, cands, n=n, cutoff=0.75)))[:n]


MEDIA_PLATFORMS = {"music_assistant", "dlna_dmr", "cast", "sonos", "apple_tv", "webostv", "samsungtv", "androidtv", "androidtv_remote",
                   "braviatv", "philips_js", "roku", "kodi", "plex", "jellyfin", "squeezebox", "heos", "yamaha_musiccast", "denonavr",
                   "bluesound", "linkplay", "snapcast", "airplay", "homekit_controller"}


def _no_room(d):
    """Pro plnou zalohu neni misto (podle obsazeni disku) – nenabizet ji, skoncila by No space left."""
    try:
        need, free = float(d.get("potreba_gb") or 0), float((d.get("disk") or {}).get("free_gb"))
        return bool(need) and free < need * 1.1
    except (TypeError, ValueError):
        return False


def diagnose_incident(inc, g=None, extra=None):
    key, ev = inc["key"], inc.get("evidence") or {}
    extra = extra or {}
    out = []
    if key.startswith("ma:airplay_drops:"):
        pl = ev.get("player")
        tok = extra.get("ma_token")
        out.append(H(f"AirPlay přehrávač {pl} opakovaně přestává odpovídat na řídicí kanál AirPlay 2 ({len(ev.get('events') or [])}× za 7 dní); Music Assistant pak stream ukončí.",
                     "vysoká", [f"výpadky: {', '.join((ev.get('events') or [])[-6:])}"] +
                     ([f"souběžně výpadky DNS: {extra['dns_24h']}× za 24 h"] if extra.get("dns_24h") else []),
                     [P("ma_streaming_mode", {"player": pl, "mode": "ap2_ntp"},
                        "Připne AirPlay 2 s časováním NTP místo automatiky (doporučení MA při opakovaných výpadcích). Lze vrátit; když nepomůže, zkus jiný režim.")] if tok else [],
                     ([] if tok else ["Pro automatickou změnu režimu zadej v nastavení HADS music_assistant_token (token uživatele z Music Assistant)."]) +
                     ["Ručně: Music Assistant → Nastavení → Přehrávače → " + str(pl) + " → Pokročilé → režim streamování.",
                      "Router: rezervuj přehrávači IP adresu, zkontroluj odpojování Wi-Fi klientů v čase výpadků."],
                     "výpadky AirPlay v protokolu Music Assistant ustanou"))
        return out
    if key.startswith("log:"):
        kind, arg = key.split(":")[1], ev.get("arg") or ""
        if kind == "zha_quirk":
            dev = None
            if g is not None:
                tok = arg.lower().split("_", 1)[-1]
                dev = next((d for d in g.devices.values() if any(t and t in tok for t in
                            [str(d.get("model") or "").lower(), str(d.get("name") or "").lower().split(" ")[0].strip("_")])), None)
            if dev and dev.get("disabled_by"):
                out.append(H(f"ZHA při startu nenačetl vlastní quirk {arg}, ale zařízení {g.dev_name(dev)} máš zakázané – na funkci to teď nemá vliv.",
                             "vysoká", [str(ev.get("message"))[:200], "zařízení je zakázané"], [],
                             ["Pokud zařízení nepoužíváš, smaž quirk ze složky custom_zha_quirks (zmizí chyba při startu) nebo nález označ jako očekávaný.",
                              "Pokud ho chceš znovu používat, nejdřív aktualizuj quirk (zigpy/zha-device-handlers)."], "chyba při startu zmizí"))
                return out
            out.append(H(f"ZHA při startu nenačetl vlastní quirk {arg}"
                         + (f" pro zařízení {g.dev_name(dev)}" if dev else "") + " – zařízení teď běží bez něj.", "vysoká",
                         [str(ev.get("message"))[:200], str(ev.get("exc") or "")[-200:]], [],
                         ["Quirk je ve složce custom_zha_quirks (nastavení ZHA custom_quirks_path). Po aktualizaci HA/zigpy se změnilo API – "
                          "stáhni novou verzi quirku (zdroj, odkud jsi ho vzal, nebo zigpy/zha-device-handlers), případně ho dočasně odeber.",
                          "Po úpravě restartuj Home Assistant a zkontroluj entity zařízení."],
                         "při startu ZHA už chyba quirku není"))
        elif kind == "dup_unique_id":
            out.append(H(f"V konfiguraci jsou dvě entity se stejným unique_id {arg}; druhá se nenačetla.", "vysoká",
                         [str(ev.get("message"))[:200]], [],
                         [f"Najdi v YAML (template:, packages/) výskyty unique_id: {arg} a jeden přejmenuj nebo smaž; pak „Znovu načíst YAML → Šablony“."],
                         "chyba po znovunačtení zmizí"))
        elif kind == "auth401":
            todo = []
            if g is not None:
                todo = sorted(e for e, x in g.entities.items() if x.get("platform") == arg and e.startswith("todo.")
                              and (g.states.get(e) or {}).get("state") == "unavailable")
            out.append(H(f"Integrace {arg} se přihlásí, ale služba jí odmítá část dat (401 Unauthorized)"
                         + (f" – proto jsou nedostupné seznamy úkolů ({len(todo)})." if todo else "."), "vysoká",
                         [str(ev.get("message"))[:200]] + ([", ".join(todo[:5])] if todo else []),
                         [P("entity_disable", {"entity_id": e}, "Pokud seznamy úkolů z této služby nepotřebuješ, vypni je (lze znovu zapnout).")
                          for e in todo[:6]],
                         [f"Nastavení → Zařízení a služby → {arg} → Přenastavit (znovu přihlásit). U iCloudu ověř, že účet povoluje přístup k Připomínkám."],
                         "chyba 401 v logu zmizí"))
        elif kind == "hamcp_policy_tool":
            out.append(H("V HA-MCP je zapnutý nástroj ha_manage_security_policy – AI klient jím může sám zrušit schvalování zápisů.", "vysoká",
                         [str(ev.get("message"))[:200]], [],
                         ["HA-MCP (aplikace) → Configuration → enable_security_policy_tool vypnout → Restart aplikace. HADS ho nepotřebuje."],
                         "varování v logu po restartu HA-MCP zmizí"))
        elif kind == "http_client" and ev.get("tailscale"):
            out.append(H(f"Chyby požadavků přicházejí z {arg}, tj. z tvého zařízení připojeného přes Tailscale – přerušená spojení aplikace "
                         "(uspání telefonu, přepnutí Wi-Fi/LTE). Pro funkci HA neškodné.", "vysoká",
                         [str(ev.get("message"))[:160], f"výskytů {ev.get('count')}", "adresa z rozsahu Tailscale 100.64.0.0/10"], [],
                         ["V aplikaci Tailscale zjistíš, které zařízení má tuto adresu. Pokud je to tvoje, nález označ jako očekávaný."],
                         "chyby z této adresy ustanou"))
        elif kind == "http_client":
            out.append(H(f"Home Assistant hlásí chyby požadavků z adresy {arg}. Obvykle jde o klienta, který přerušil spojení "
                         "(prohlížeč, aplikace, panel) – pro funkci HA to nevadí.", "střední",
                         [str(ev.get("message"))[:160], f"výskytů {ev.get('count')}"], [],
                         [f"Zjisti, co je na {arg} (router → seznam klientů). Pokud je to tvůj počítač/telefon, označ nález jako očekávaný."],
                         "chyby z této adresy ustanou"))
        return out
    if key.startswith("device_unavail:"):
        ents = ev.get("entities") or []
        plat = ev.get("platform") or ""
        name = inc["title"].replace("Nedostupné zařízení ", "")
        media = any(e.startswith(("media_player.", "remote.")) for e in ents) or plat in MEDIA_PLATFORMS
        if media:
            out.append(H(f"{name}: všechny entity jsou nedostupné, protože přehrávač/televize je vypnutý nebo odpojený od sítě. "
                         "U TV a reproduktorů je to běžné, závada to není, pokud se po zapnutí vrátí.", "vysoká",
                         [f"nedostupné entity: {', '.join(ents[:6])}", f"integrace {plat}"], [],
                         ["Pokud je zařízení vypnuté záměrně (TV), označ nález jako očekávaný – HADS ho pak u tohoto zařízení neukazuje.",
                          "Pokud je zapnuté a přesto nedostupné: zkontroluj jeho síťové připojení a integraci " + plat + "."],
                         "entity se po zapnutí zařízení vrátí"))
        else:
            out.append(H(f"{name}: všechny entity jsou nedostupné – zařízení s Home Assistantem nekomunikuje (vypnuté, vybitá baterie, mimo dosah, "
                         "nebo problém integrace " + plat + ").", "střední", [f"nedostupné entity: {', '.join(ents[:6])}"], [],
                         ["Zkontroluj napájení / baterii zařízení a jeho spojení (Wi-Fi, Zigbee).",
                          "Pokud zařízení už nepoužíváš, odeber ho v Nastavení → Zařízení."], "entity zařízení mají platný stav"))
        return out
    if key.startswith("dratek:"):
        err = str(ev.get("error") or "")
        if key.startswith("dratek:last_job"):
            ble = _re.search(r"timeout|not found|disconnect|connect|bluetooth|ble|gatt", err, _re.I)
            out.append(H("Přenos obrázku na DRATEK eInk displej selhal" + (f": {err}" if err and err != "None" else "") + ".", "střední" if err else "nízká",
                         [f"{ev.get('entity_id')}: {ev.get('state')}"], [],
                         (["Chyba je v Bluetooth spojení: displej je daleko od adaptéru/proxy, má slabou baterii, nebo ho právě blokuje jiný přenos."] if ble else []) +
                         ["DRATEK eInk panel → Fronta: podívej se na log přenosu a pošli znovu.",
                          "Pomůže Bluetooth proxy (ESP32 s ESPHome bluetooth_proxy) blíž k displeji."], "další přenos skončí úspěšně"))
        elif key.startswith("dratek:offline"):
            out.append(H(f"Displej {ev.get('device')} Bluetooth delší dobu nevidí.", "střední", [f"{ev.get('entity_id')}: off"], [],
                         ["Zkontroluj baterii displeje.", "Přidej/přibliž Bluetooth proxy (ESP32 s ESPHome) k displeji."], "displej je znovu vidět"))
        else:
            out.append(H(f"Slabá baterie displeje {ev.get('device')} ({ev.get('battery')} %).", "vysoká", [str(ev.get("entity_id"))], [],
                         ["Vyměň baterii (typ podle displeje)."], "baterie nad 20 %"))
        return out
    if key.startswith("conn:"):
        comp, ip = ev.get("integration"), ev.get("ip")
        sig = [s for s in ev.get("signal") or [] if s[1] not in (None, "unknown", "unavailable")]
        weak = []
        for e, v in sig:
            try:
                fv = float(v)
                if (fv < 0 and fv < -75) or (0 <= fv < 50):
                    weak.append(f"{e} = {v}")
            except (TypeError, ValueError):
                pass
        man = []
        if weak:
            man.append(f"Signál Wi-Fi zařízení je slabý ({', '.join(weak)}): přibliž router/AP nebo zařízení, případně přidej Wi-Fi bod.")
        if ip:
            man.append(f"Rezervuj zařízení IP {ip} v DHCP routeru, aby se adresa neměnila.")
        if comp == "meross_lan":
            man.append("meross_lan: ověř, že je v integraci nastavený klíč zařízení (device key); bez něj je lokální spojení nespolehlivé (zkušenost z fóra).")
            man.append("Pomáhá i aktuální firmware lampičky v aplikaci Meross.")
        man.append("Pokud zařízení mezi výpadky funguje (na tlačítko ano), jde o přechodné ztráty spojení, ne o závadu zařízení.")
        out.append(H(f"Integrace {comp} se opakovaně nemůže spojit se zařízením" + (f" {ip}" if ip else "") + f" ({ev.get('count')}× za 48 h).",
                     "vysoká" if weak else "střední", (ev.get("last") or [])[-2:] + [f"časy: {', '.join((ev.get('times') or [])[-6:])}"] +
                     ([f"signál: {', '.join(weak)}"] if weak else []), [], man, "chyby spojení v protokolu ustanou"))
        return out
    if key.startswith("custom_unused"):
        rows = ev.get("items") or ([{"integration": ev.get("integration"), "folder_seen": ev.get("folder_seen")}] if ev.get("integration") else [])
        out.append(H(f"{len(rows)} vlastních integrací je nainstalovaných, ale Home Assistant je nenačetl (nejsou nastavené).", "střední",
                     ["ověřeno: žádný config entry, žádné entity této platformy, žádná zmínka v YAML konfiguraci"] +
                     [f"{r['integration']}: složka {'existuje' if r.get('folder_seen') else 'neověřena'}" for r in rows[:20]], [],
                     ["Projdi seznam – co nepoužíváš, odinstaluj v Nastavení → Marketplace → Nainstalované (lze označit víc najednou → Odinstalovat). Položky, které tam nejsou, smaž ze složky /config/custom_components/<název> a restartuj HA.",
                      "Některé integrace se nastavují až ručně (Přidat integraci) – ty, které chceš začít používat, nemaž.",
                      "HADS soubory nemaže – má do /config jen čtecí přístup."]))
        return out
    if key.startswith("heds:"):
        if key.startswith("heds:diag:"):
            code = key.split(":", 2)[2]
            stale = str(ev.get("freshness_vykonu")) in ("stale", "very_stale")
            slow = (ev.get("prumerny_interval_s") or 0) > (ev.get("max_fresh_gap") or 1e9)
            man = []
            if slow:
                man.append(f"Výkonový senzor {ev.get('power_entity')} hlásí v průměru jednou za {ev.get('prumerny_interval_s')} s, ale HEDS bere jen mezery do {ev.get('max_fresh_gap')} s – "
                           "delší mezery zahodí a integrace výkonu pak vychází nízko. Buď v HEDS zvyš max_fresh_gap_seconds, nebo v ZHA nastav častější reporting výkonu (ZHA Toolkit conf_report).")
            elif stale:
                man.append(f"Výkonový senzor {ev.get('power_entity')} teď nehlásí – zkontroluj zařízení/integraci, která ho dodává.")
            man.append("Udělej nový fyzický odečet v HEDS – víc intervalů zpřesní obě metody.")
            out.append(H(f"HEDS: {code} – koeficient z elektroměru {ev.get('rolling_raw') or ev.get('kalibracni_koeficient')} vs. z výkonu {ev.get('integracni_koeficient')} "
                         f"(důvěra výkonu {ev.get('duvera_vykonu')}).", "střední",
                         [f"zdroj: {ev.get('zdroj')}", f"čerstvost výkonu: {ev.get('freshness_vykonu')} ({ev.get('stari_vykonoveho_reportu')} s)",
                          f"odmítnuté mezery: {ev.get('odmitnute_mezery')}", f"nový koeficient schválen: {ev.get('koeficient_schvalen')}"], [], man,
                         "diagnostika HEDS = no_clear_fault"))
        elif key == "heds:power_stale":
            slow = (ev.get("prumerny_interval_s") or 0) > (ev.get("max_fresh_gap") or 1e9)
            out.append(H(("Výkonový senzor hlásí méně často, než HEDS čeká" if slow else "Výkonový senzor právě nehlásí") +
                         f" (průměr {ev.get('prumerny_interval_s')} s, limit {ev.get('max_fresh_gap')} s).", "vysoká" if slow else "střední",
                         [f"poslední report před {ev.get('stari_vykonoveho_reportu')} s", f"odmítnuté mezery: {ev.get('odmitnute_mezery')}"], [],
                         (["Zvyš v HEDS max_fresh_gap_seconds nad běžný interval reportů, nebo nastav v ZHA častější reporting výkonu."] if slow else
                          [f"Zkontroluj {ev.get('power_entity')} a zařízení, které ho dodává."]), "freshness výkonu = fresh"))
        elif key == "heds:cost_unavailable":
            out.append(H("Cenový senzor k srovnané energii zůstal po starém nastavení panelu Energie.", "střední", [], [],
                         ["Nastavení → Panely → Energie: zkontroluj, kterou entitu a cenu používá spotřeba ze sítě.",
                          "Pokud se používá sensor.elektromer_kwh_kalibrovany, starý sensor.elektromer_kwh_srovnane_cost můžeš odebrat."]))
        else:
            out.append(H(inc["title"] + ".", "nízká", [inc.get("what") or ""], [], ["Otevři HEDS a zkontroluj diagnostiku."]))
        return out
    if key.startswith("esphome:offline:"):
        out.append(H(f"ESPHome zařízení {ev.get('name')} nekomunikuje (všechny entity nedostupné od {str(ev.get('since'))[:16]}).", "střední",
                     [f"firmware {ev.get('sw')}", f"config entry {ev.get('entry')}"],
                     [P("integration_reload", {"entry_id": ev["entry"], "title": ev.get("name")}, "Znovu naváže API spojení se zařízením.")] if ev.get("entry") else [],
                     ["Pokud zařízení používá deep sleep (bateriové senzory), je nedostupnost mezi probuzeními očekávaná – označ nález jako očekávaný.",
                      "Jinak zkontroluj napájení a Wi-Fi (sílu signálu, IP adresu), případně ho restartuj odpojením napájení.",
                      "Logy zařízení jsou v ESPHome Device Builder (teď zastavený) → zařízení → Logs."], "entity zařízení mají stav"))
        return out
    if key == "esphome:updates":
        out.append(H("Pro ESPHome zařízení je k dispozici novější firmware.", "vysoká",
                     [f"{u['device']}: {u['from']} → {u['to']}" for u in (ev.get("updates") or [])[:6]], [],
                     ["Spusť ESPHome Device Builder a nahraj aktualizaci (bezdrátově). Na Pi to chvíli trvá – ideálně postupně po jednom.",
                      "Po aktualizaci Builder zase zastav, šetří paměť."]))
        return out
    if key == "net:dns_failures":
        out.append(H(f"DNS server, který Home Assistant používá (router), občas neodpovídá ({ev.get('count')}× za 24 h).", "střední",
                     (ev.get("examples") or [])[:2],
                     [P("dns_fallback", {"servers": ["dns://1.1.1.1", "dns://9.9.9.9"]},
                        "HA bude mít záložní DNS servery, když router neodpoví. Lze vrátit.")],
                     ["Zkontroluj router (vytížení, firmware, DNS proxy).", "IP adresy a router řešíš ty, HADS mění jen DNS v HA."],
                     "chyby DNS v protokolech ustanou"))
        return out
    if key.startswith("entry:"):
        reason = str(ev.get("reason") or "")
        if _re.search(r"limit of subscriptions", reason, _re.I):
            out.append(H("SmartThings odmítl vytvořit odběr událostí (limit 2 odběrů na straně SmartThings); integrace se zkouší načíst znovu.", "vysoká",
                         [f"důvod: {reason}"], [],
                         ["Podle zkušeností z fóra HA se to po čase vyřeší samo (odběry na straně SmartThings vyprší) – nerestartuj HA opakovaně, každý start zkouší nový odběr.",
                          "Smazání a nové přidání integrace podle fóra nepomohlo."], "integrace ve stavu loaded"))
            return out
        auth = _re.search(r"auth|login|password|credential|token|401|403", reason, _re.I)
        mh = _re.search(r"connect to (core-[a-z0-9-]+|[a-z0-9]{8}-[a-z0-9-]+):\d+", reason)
        if mh and mh.group(1).replace("-", "_") not in (extra.get("addon_slugs") or set()):
            out.append(H(f"Integrace {ev.get('title') or ev.get('domain')} se připojuje k aplikaci {mh.group(1)}, která už není nainstalovaná – zůstala po ní jen integrace.",
                         "vysoká", [f"důvod: {reason}", "aplikace není mezi nainstalovanými"],
                         [P("integration_remove", {"entry_id": ev["entry_id"], "title": ev.get("title")}, "Odebere osiřelou integraci (před tím záloha HABS).")],
                         ["Nebo aplikaci znovu nainstaluj, pokud ji chceš používat."], "integrace zmizí z nenačtených"))
            return out
        if ev.get("domain") == "wyoming" and _re.search(r"\d+\.\d+\.\d+\.\d+:10700", reason):
            out.append(H(f"Hlasový satelit Wyoming „{ev.get('title')}“ ({_re.search(r'[0-9.]+:10700', reason).group(0)}) není v síti dostupný.", "střední",
                         [f"důvod: {reason}", "port 10700 = Wyoming satelit (zařízení / aplikace v telefonu)"],
                         [P("integration_reload", {"entry_id": ev["entry_id"], "title": ev.get("title")}, "Pomůže jen, když satelit mezitím znovu běží.")],
                         ["Pokud je satelit v telefonu: je offline, kdykoli aplikace na telefonu neběží – to je očekávané, nález můžeš skrýt.",
                          "Pokud ho nepoužíváš, odeber integraci v Nastavení → Zařízení a služby → Wyoming."], "integrace ve stavu loaded"))
            return out
        out.append(H(f"Integrace {ev.get('title') or ev.get('domain')} se nenačetla (stav {ev.get('state')})" +
                     (f": {reason}" if reason else "") + ".", "vysoká",
                     [f"config entry {ev.get('entry_id')}: {ev.get('state')}"] + [x["message"][:160] for x in extra.get("system_log", [])[:2]],
                     [] if auth else [P("integration_reload", {"entry_id": ev["entry_id"], "title": ev.get("title")},
                                        "Znovu načtení obnoví spojení, pokud šlo o přechodný výpadek (síť, start zařízení).")],
                     (["Integrace hlásí problém s přihlášením: Nastavení → Zařízení a služby → " + str(ev.get("title") or ev.get("domain")) +
                       " → Znovu nastavit / Znovu ověřit."] if auth else
                      ["Pokud reload nepomůže: zkontroluj, že zařízení/služba je zapnutá a dostupná v síti (IP adresa, port).",
                       "Podrobnosti chyby jsou v protokolu Home Assistantu (Nastavení → Systém → Protokoly), filtr na " + str(ev.get("domain")) + "."]),
                     "integrace je ve stavu loaded"))
    elif key.startswith("repair:"):
        ph = ev.get("placeholders") or {}
        txt = " ".join(str(v) for v in ph.values())
        ids = [e for e in EID_RX.findall(txt) if e.split(".")[0] in ENTITY_DOMAINS]
        if ev.get("key") == "config_entry_reauth" or "reauth" in str(ev.get("issue_id")):
            who = ph.get("name") or ph.get("title") or ev.get("issue_domain") or ev.get("domain")
            out.append(H(f"Integrace {who} potřebuje znovu přihlásit (vypršelo ověření).", "vysoká",
                         [f"Repairs: {ev.get('key')} ({ev.get('domain')})"] + ([f"údaje: {txt[:160]}"] if txt else []),
                         [P("integration_reauth", {"entry_id": ev["entry_id"], "title": who},
                            "Odešle rozpracované ověření stejně jako tlačítko „Přenastavit“ – jen když formulář nechce heslo ani kód; jinak nic neodešle.")]
                         if ev.get("entry_id") else [],
                         ["Nastavení → Opravy → klikni na hlášení → Přenastavit (u iCloudu často stačí potvrdit, jindy chce heslo nebo kód).",
                          "Do té doby entity této integrace nefungují. HADS hesla ani kódy nezadává."], "hlášení v Opravách zmizí"))
        elif "restart_required" in str(ev.get("key")) + str(ev.get("issue_id")):
            what = str(ev.get("issue_id") or "").split("restart_required_")[-1]
            out.append(H("Home Assistant čeká na restart, aby se projevila instalace nebo aktualizace" + (f" ({what})" if what else "") + ".", "vysoká",
                         [f"Repairs: {ev.get('domain')} / restart_required"],
                         [P("core_restart", {"reason": f"restart_required {what}"[:100]}, "Restart po kontrole konfigurace; HA bude asi minutu nedostupný.")],
                         ["Nastavení → Systém → ⋮ → Restartovat Home Assistant (ideálně, až nic důležitého neběží).",
                          "Hlášení nemaskuj skrytím – po restartu zmizí samo."], "hlášení po restartu zmizí"))
        elif ids and _re.search(r"statist", str(ev.get("key")) + str(ev.get("issue_id")) + txt, _re.I):
            orphan = [i for i in ids if not g or i not in g.states]
            out.append(H(f"V rekordéru zůstaly dlouhodobé statistiky {len(ids)} entit, které už neexistují (hlásí Spook).", "vysoká",
                         [f"entity: {', '.join(ids[:6])}", f"z toho bez entity: {len(orphan)}"],
                         [P("statistics_clear", {"statistic_ids": orphan}, "Smaže jen statistiky neexistujících entit; před tím záloha HABS.")] if orphan else [],
                         ["Alternativa: Nastavení → Opravy → hlášení Spooku → „Vymazat tyto statistiky“.",
                          "Pokud chceš historii zachovat, zvol „Nechat je“."], "hlášení zmizí z Oprav"))
        elif "unknown_entity_references" in str(ev.get("key")) + str(ev.get("issue_id")) and _re.search(r"did you mean", txt):
            pairs = _re.findall(r"`([a-z_]+\.[a-z0-9_]+)`\s*\(did you mean `([a-z_]+\.[a-z0-9_]+)`", txt)
            oid = (_re.search(r"/config/(?:automation|script)/edit/([A-Za-z0-9_]+)", txt) or [None, None])[1]
            kind = "script" if "/config/script/" in txt else "automation"
            props = [P("automation_replace_entity", {"id": oid, "old": o, "new": n},
                       f"Spook navrhuje {n} místo neexistující {o}. Původní konfigurace se uloží, lze vrátit.")
                     for o, n in pairs if oid and kind == "automation" and (not g or n in g.states)][:2]
            out.append(H(f"Automatizace odkazuje na neexistující entitu: " + ", ".join(f"{o} (nejspíš {n})" for o, n in pairs[:3]) + ".", "vysoká",
                         [f"Spook: {ev.get('key')}", f"údaje: {txt[:200]}"], props,
                         ["Skrytí hlášení problém neřeší – oprav odkaz v automatizaci (návrh výše nebo ručně v editoru)."],
                         "hlášení Spooku zmizí"))
        elif "public_www_files" in str(ev.get("key")) + str(ev.get("issue_id")):
            files = _re.findall(r"`(/local/[^`]+)`", txt)
            out.append(H("Ve složce /config/www jsou soubory, které jsou přes /local/ dostupné BEZ přihlášení každému, kdo zná adresu (i přes vzdálený přístup).",
                         "vysoká", [f"soubory: {', '.join(files[:5]) or txt[:160]}"],
                         [P("file_delete", {"paths": files[:20], "why": "veřejně dostupné soubory"},
                            "Smaže je přes HA-MCP; obsah si HADS předtím uloží, takže jde vrátit.")] if files else [],
                         ["Pokud soubory obsahují diagnostiku, logy nebo konfiguraci, přesuň je mimo /config/www (nebo je smaž) – HADS má do /config jen čtecí přístup.",
                          "Zjisti, co je tam zapisuje (tady nejspíš starší nástroj „gpt_audit“), a vypni to nebo mu změň cílovou složku.",
                          "Skrytí hlášení nedoporučuji, dokud nevíš, co v souborech je.",
                          "Smazání přes HADS vyžaduje v HA-MCP zapnuté beta + souborové nástroje (Server Settings)."], "hlášení Spooku zmizí"))
        else:
            out.append(H(f"Home Assistant hlásí: {ev.get('domain')} / {ev.get('key') or ev.get('issue_id')}.", "střední",
                         [f"závažnost {ev.get('severity')}"] + ([f"údaje: {txt[:200]}"] if txt else []) + ([ev["url"]] if ev.get("url") else []),
                         [P("repair_ignore", {"domain": ev.get("domain"), "issue_id": ev.get("issue_id")},
                            "Jen pokud je hlášení očekávané; hlášení skryje, problém neřeší. Lze vrátit.")],
                         ["Nastavení → Opravy → hlášení: pokud HA nabízí „Opravit“, postupuj podle průvodce."] +
                         ([f"Více informací: {ev['url']}"] if ev.get("url") else [])))
    elif key.startswith("sup:deprecated_tcp_api_request"):
        ref = key.split(":", 2)[-1]
        from . import suptransport
        t = suptransport.info()
        own = ref.endswith("hads_new") or ref.endswith("_hads")
        out.append(H((f"Aplikace {ref} volá Supervisor starým způsobem (token přes síť TCP). Supervisor to od 2026.12 hlásí; "
                      "od Home Assistantu 2027.6 to přestane fungovat.") + (
                      f" Je to sám HADS – od verze 1.6.3 používá Unix socket. Teď: {t['why']}." if own else
                      " Oprava je na autorovi té aplikace (přechod na Unix socket)."),
                     "vysoká", [f"Supervisor /resolution: deprecated_tcp_api_request, aplikace {ref}"], [],
                     (["Nic nedělej – pokud HADS jede přes socket, Supervisor hlášení při některé z dalších kontrol zdraví sám odstraní "
                       "(nejpozději po restartu HADS)."] if own and t["mode"] == "socket" else
                      ["Aktualizuj aplikaci, až autor vydá verzi se socketem; do 2027.6 funguje beze změny."]),
                     "Supervisor hlášení odstraní"))
        return out
    elif key.startswith("sup:no_current_backup"):
        d = (extra or {}).get("zalohy") or {}
        if d:
            from .generic import backup_verdict
            kind, why = backup_verdict(d)
            if kind in ("chyba", "smazána", "místo", "běží"):
                fix = {"chyba": ["Oprav příčinu z logu (často: aplikace, kterou nejde zálohovat – zastav ji nebo ji vynech; málo místa) a zálohu spusť znovu."],
                       "smazána": ["Zkontroluj retenci HABS / jiného nástroje: nesmí mazat plné zálohy Supervisoru (nebo ať jednu nejnovější nechá)."],
                       "místo": ([("Ve složce /share nejvíc zabírá: " + ", ".join(f"{p} {gb} GB" for p, gb in (d.get("share") or {}).get("folders", [])[:6])
                                  + ((" – uvnitř: " + ", ".join(f"{p} {gb} GB" for p, gb in (d.get("share") or {}).get("inside", [])[:4]))
                                     if (d.get("share") or {}).get("inside") else "")
                                  + ("" if (d.get("share") or {}).get("complete", True) else " (procházení nedoběhlo celé – skutečnost může být víc)")
                                  + ". Rozhodni, co z toho je potřeba; HADS do /share nezapisuje.")]
                                 if (d.get("share") or {}).get("folders") else []) +
                                ["Podívej se, co zabírá disk (Nastavení → Systém → Úložiště) – plná záloha balí všechno kromě starých záloh, "
                                 "takže potřebuje volné místo zhruba jako data HA + aplikací + share + media.",
                                 "Velké složky media/share přesuň mimo Pi (síťové úložiště) nebo smaž; HADS je sám nemaže.",
                                 "Pak spusť plnou zálohu znovu (varianta bez databáze je menší)."],
                       "běží": ["Počkej na dokončení; HADS pak hlášení znovu zkontroluje."]}[kind]
                out.append(H((f"Plná záloha Supervisoru nevznikne: {why}" if kind == "místo" else f"Plná záloha Supervisoru nevznikla: {why}"), "vysoká",
                             (d.get("log_chyby") or [])[-4:] + [f"plných záloh: {d.get('plnych')}, volné místo: {(d.get('disk') or {}).get('free_gb')} GB"]
                             + [f"/share: {p} {gb} GB" for p, gb in ((d.get("share") or {}).get("folders") or [])[:5]],
                             [], fix, "v seznamu záloh je nová plná záloha a Supervisor hlášení odstraní"))
        out.append(H("Supervisor nemá žádnou aktuální PLNOU zálohu. Archivy HABS ani částečné zálohy Supervisor nezapočítává, "
                     "proto hlášení vzniká i když HABS zálohuje.", "vysoká",
                     ["Supervisor /resolution: no_current_backup (počítá jen plné zálohy Supervisoru)"]
                     + ([f"plných záloh: {d.get('plnych')}, poslední zálohy: " + ", ".join(f"{b['date'][:16]} {b['type']}" for b in (d.get('zalohy') or [])[-3:])] if d else []),
                     ([] if _no_room(d) else
                      [P("backup_full", {"exclude_database": False}, "Plná záloha na pozadí; HADS průběh sleduje a ověří, že záloha vznikla."),
                       P("backup_full", {"exclude_database": True}, "Menší a rychlejší varianta bez databáze historie.")]),
                     ["Pokud chceš hlášení trvale odstranit: Nastavení → Systém → Zálohy → automatické zálohy (zahrň HA i aplikace), "
                      "nebo nech HADS plnou zálohu vytvořit vždy, když se hlášení objeví.",
                      "Plná záloha zatíží Pi na několik minut – spouštěj mimo dobu, kdy hraje hudba."],
                     "Supervisor hlášení odstraní"))
        return out
    elif key.startswith("sup:"):
        sugs = ev.get("suggestions") or []
        SUG = {"execute_repair": "opravit", "execute_reset": "resetovat", "execute_reload": "znovu načíst", "execute_remove": "odebrat",
               "create_full_backup": "vytvořit plnou zálohu", "execute_integrity": "zkontrolovat integritu", "execute_reboot": "restartovat hostitele",
               "execute_stop": "zastavit", "execute_rebuild": "znovu sestavit", "adopt_data_disk": "převzít datový disk", "rename_data_disk": "přejmenovat datový disk"}
        props = [P("supervisor_suggestion", {"uuid": x["uuid"], "type": SUG.get(x.get("type"), x.get("type")), "context": ev.get("reference") or ev.get("context")},
                   "Oficiální oprava Supervisoru pro toto hlášení.") for x in sugs if x.get("uuid")][:3]
        what = ev.get("type") or ev.get("unhealthy") or ev.get("unsupported")
        out.append(H(f"Supervisor sám hlásí problém: {what}" + (f" ({ev.get('reference')})" if ev.get("reference") else "") +
                     (" a nabízí opravu." if props else "."), "vysoká", [f"Supervisor /resolution: {json.dumps(ev, ensure_ascii=False)[:200]}"], props,
                     [] if props else ["Supervisor k tomu automatickou opravu nenabízí – podrobnosti v Nastavení → Systém → Opravy."],
                     "Supervisor hlášení odstraní"))
        return out
    elif key.startswith("stats:"):
        t = ev.get("type")
        items = ev.get("items") or []
        props = []
        if t == "units_changed":
            for r in items[:4]:
                if r.get("state_unit") is not None:
                    props.append(P("ws_admin", {"type": "recorder/update_statistics_metadata",
                                                "payload": {"statistic_id": r["statistic_id"], "unit_of_measurement": r["state_unit"]}},
                                   f"Přepíše jednotku statistiky z {r.get('metadata_unit')} na {r.get('state_unit')} (stará data se nepřepočítají)."))
        if t in ("entity_no_longer_recorded", "no_state"):
            ids = [r["statistic_id"] for r in items[:20]]
            if ids:
                props.append(P("statistics_clear", {"statistic_ids": ids}, "Smaže dlouhodobé statistiky, které už nejsou potřeba (před tím záloha)."))
        out.append(H(f"Kontrola statistik hlásí: {t} u {len(items)} statistik.", "vysoká",
                     [", ".join(r["statistic_id"] for r in items[:8])], props,
                     ["Totéž najdeš v Nástroje pro vývojáře → Statistiky; tam lze opravu udělat i ručně."]
                     + (["entity_not_recorded = entita je vyřazená v nastavení recorderu (exclude); pokud ji chceš, odeber ji z výjimek."] if t == "entity_not_recorded" else []),
                     "kontrola statistik typ nehlásí"))
        return out
    elif key == "entities:many_unavailable" and g is not None:
        bad = [e for e, st in g.states.items() if (st or {}).get("state") == "unavailable"]
        by = {}
        for e in bad:
            en = g.entry_of(e)
            k = (en or {}).get("entry_id") or "?"
            by.setdefault(k, {"entry": en, "ents": []})["ents"].append(e)
        groups = sorted(by.values(), key=lambda x: -len(x["ents"]))
        reauth = {str(i.get("entry_id") or (i.get("data") or {}).get("entry_id") or "") for i in g.repairs if "reauth" in str(i.get("translation_key") or i.get("issue_id"))}
        for grp in groups[:3]:
            en = grp["entry"] or {}
            n = len(grp["ents"])
            if n < max(3, len(bad) // 4) or not en:
                continue
            title = f"{en.get('title') or en.get('domain')} ({en.get('domain')})"
            if en.get("entry_id") in reauth or str(en.get("state")) in ("setup_error", "setup_retry", "not_loaded", "failed_unload"):
                why = "čeká na nové přihlášení (Opravy HA)" if en.get("entry_id") in reauth else f"je ve stavu {en.get('state')}"
                out.append(H(f"{n} z {len(bad)} nedostupných entit patří integraci {title}, která {why}. To je společná příčina – ne {n} samostatných závad.",
                             "vysoká", [f"integrace: {title}, stav {en.get('state')}", "entity: " + ", ".join(grp["ents"][:6]) + ("…" if n > 6 else "")],
                             [], ["Vyřeš nejdřív tu integraci (viz případ s hlášením z Oprav). Entity se pak vrátí samy."] +
                             (["U iCloudu: Nastavení → Opravy → Přenastavit; pokud chce kód 2FA, opiš ho z telefonu, kterému účet patří."] if en.get("domain") == "icloud" else []),
                             "entity integrace mají stav"))
            else:
                out.append(H(f"{n} z {len(bad)} nedostupných entit patří integraci {title} (je načtená); nejspíš jsou offline její zařízení.", "střední",
                             ["entity: " + ", ".join(grp["ents"][:6]) + ("…" if n > 6 else "")], [],
                             ["Zkontroluj, zda zařízení této integrace mají napájení a síť."], "entity integrace mají stav"))
        return out
    elif key.startswith("inspector_unavail:"):
        eid = key.split(":", 1)[1]
        now = (g.states.get(eid) or {}).get("state") if g else None
        dev = g.device_of(eid) if g else None
        ent = g.entry_of(eid) if g else None
        why = [f"nyní: {now or 'bez stavu'}", f"používá ji {len(ev.get('used_by') or [])} automatizací/skriptů"]
        if dev:
            why.append(f"zařízení: {g.dev_name(dev)}")
        if ent:
            why.append(f"integrace: {ent.get('title') or ent.get('domain')} ({ent.get('state')})")
        if now and now not in ("unavailable", "unknown"):
            out.append(H(f"{eid} byl nedostupný jen krátce (Inspector měl starší snímek); teď má stav {now}.", "střední", why, [],
                         ["Pokud se to opakuje, otevři případ samotného přehrávače/zařízení – automatizace jsou v pořádku."],
                         "Inspector přestane entitu hlásit"))
        else:
            out.append(H(f"Automatizace a skripty selhávají kvůli jedné entitě: {eid} je nedostupná. Příčina je v zařízení nebo integraci, ne v automatizacích.",
                         "vysoká", why, [], ["Zjisti, proč je zařízení offline (napájení, síť, integrace); automatizace neupravuj."],
                         "entita má platný stav"))
    elif key.startswith("inspector:"):
        sig = ev.get("signals") or []
        name = ev.get("name")
        pr = ev.get("problems") or {}
        missing = [e["id"] for e in pr.get("entities") or [] if e.get("id")]
        if not missing:
            for s in sig:
                if _re.search(r"missing|unavailable|unknown|disabled", s, _re.I):
                    missing += [e for e in EID_RX.findall(s) if e.split(".")[0] in ENTITY_DOMAINS]
        if ev.get("enabled") is False:
            sig = sig + ["automatizace je vypnutá – problém se projeví až po zapnutí"]
        for m in list(dict.fromkeys(missing))[:3]:
            sim = similar_entities(g, m)
            exists = bool(g and m in g.states)
            props = [P("automation_replace_entity", {"id": ev["id"], "old": m, "new": sim[0]},
                       f"Nahradí {m} za {sim[0]} (přejmenované zařízení). Původní konfigurace se uloží, lze vrátit.")] \
                if sim and not exists and ev.get("id") and ev.get("kind") == "automations" else []
            out.append(H(f"„{name}“ odkazuje na entitu {m}, která " + ("je nedostupná." if exists else "neexistuje.") +
                         (f" Podobná entita: {', '.join(sim)}." if sim and not exists else ""), "vysoká" if not exists else "střední",
                         [s for s in sig if m in s][:2], props,
                         ([f"Uprav „{name}“: nahraď {m} za {sim[0]} (pokud jde o totéž zařízení)."] if sim and not exists else
                          [f"Uprav nebo odstraň „{name}“, pokud zařízení {m} už nepoužíváš."] if not exists else
                          [f"Nejdřív zjisti, proč je {m} nedostupná (nahlas ji jako problém)."]) +
                         (["Opravu automatizace může navrhnout Claude (tlačítko Vyšetřit s Claudem)."]), "Inspector u ní přestane hlásit problém"))
        terr0 = str(pr.get("trace_error") or "")
        ti = (extra or {}).get("trace") or {}
        if terr0 and ti.get("last_error") and (ti.get("later_ok") or (ti.get("age_h") or 0) > 48):
            out.append(H(f"Chyba „{name}“ je stará ({ti['last_error'][:10]}, před {round((ti.get('age_h') or 0) / 24, 1)} dny)"
                         + ("; novější běhy prošly bez chyby." if ti.get("later_ok") else "; od té doby automatizace neběžela.")
                         + " Inspector ukazuje poslední chybový běh, ne aktuální stav.", "vysoká",
                         [f"trace: {ti.get('runs')} běhů, z toho s chybou {ti.get('error_runs')}"], [],
                         ["Nic není potřeba dělat. Pokud se chyba objeví znovu, HADS ji uvidí v novém trace."], "další běh proběhne bez chyby"))
            return out
        if terr0 and ti.get("failed") and ev.get("id") and ev.get("kind") == "automations":
            f0 = ti["failed"][-1]
            out.append(H(f"„{name}“ při posledním běhu ({ti['last_error'][:16].replace('T', ' ')} UTC) spadla na kroku {f0['path']} ({f0['call']}): "
                         "jedno zařízení nepotvrdilo příkaz a celý zbytek automatizace se proto přeskočil.", "vysoká",
                         [f"trace: {ti.get('error_runs')} z {ti.get('runs')} uložených běhů s chybou", f"cíl: {json.dumps(f0.get('target'), ensure_ascii=False)[:200]}"],
                         [P("automation_continue_on_error", {"id": ev["id"], "path": f0["path"]},
                            "Při chybě jednoho zařízení automatizace pokračuje dalšími kroky. Původní konfigurace se uloží, lze vrátit.")],
                         ["Samotné nespolehlivé zařízení tím neopravíš – při cílení na celé místnosti trace neřekne které; slabé LQI viz níže."],
                         "automatizace doběhne do konce i při výpadku jednoho zařízení"))
        if g is not None and _re.search(r"did not respond|not respond|timed? ?out|unavailable|no response|delivery failed", terr0, _re.I):
            bad, weak = [], []
            for ref in pr.get("refs") or []:
                dev = g.device_of(ref)
                z = g.zha_of_device(dev) if dev else None
                if not z:
                    continue
                nm = dev.get("name_by_user") or dev.get("name")
                if z.get("available") is False:
                    bad.append(f"{nm} ({ref})")
                elif isinstance(z.get("lqi"), int) and z["lqi"] < 80:
                    weak.append(f"{nm} LQI {z['lqi']}")
            bad, weak = list(dict.fromkeys(bad)), list(dict.fromkeys(weak))
            if bad:
                out.append(H(f"„{name}“ selhala, protože Zigbee zařízení neodpovídá: {', '.join(bad[:3])}.", "vysoká",
                             [f"poslední běh: {terr0}"] + [f"ZHA: {b} nedostupné" for b in bad[:3]], [],
                             ["Oprav nejdřív nedostupné zařízení (viz případ Nedostupná zařízení Zigbee).",
                              "Pokud zařízení už nemáš, odeber ho z této automatizace."], "automatizace doběhne bez chyby"))
            elif weak:
                out.append(H(f"„{name}“ selhala na neodpovídajícím Zigbee zařízení; nyní jsou dostupná, ale se slabým signálem: {', '.join(weak[:3])}.",
                             "střední", [f"poslední běh: {terr0}"], [],
                             ["Pravděpodobně přechodná ztráta spojení. Přidej Zigbee router (zásuvku) blíž k těmto zařízením.",
                              "V automatizaci můžeš u akcí nastavit continue_on_error: true, aby jedno zařízení nezastavilo ostatní."]))
        mal = extra.get("ma_log") or []
        terr = str(pr.get("trace_error") or "")
        if (_re.search(r"nothing to play|play_media|media", terr, _re.I) or any(_re.search(r"nothing to play", s, _re.I) for s in sig)) and mal:
            dead = [l for l in mal if _re.search(r"404|not found", l, _re.I)]
            if dead:
                url = (_re.search(r"(https?://\S+?)[\s'\")]", dead[-1]) or [None, None])[1]
                out.append(H(f"„{name}“ selhává, protože Music Assistant nemůže přehrát rádio: stream vrací 404 (stanice změnila adresu).",
                             "vysoká", [s for s in sig if _re.search(r"play", s, _re.I)][:1] + [dead[-1][:200]], [],
                             ["Music Assistant → Rádio → najdi stanici znovu přes vyhledávání (nová adresa streamu) a ulož ji do oblíbených.",
                              f"V automatizaci pak vyber tuto novou položku (stará adresa: {url})." if url else
                              "V automatizaci pak vyber tuto novou položku."], "automatizace doběhne bez chyby a rádio hraje"))
        if not out:
            out.append(H(f"Automation Inspector hlásí u „{name}“: {sig[0] if sig else 'problém'}.", "střední", sig[:3], [],
                         ["Otevři Automation Inspector → položka → podrobnosti.", "Příčinu z chybové hlášky dohledá Claude (Vyšetřit s Claudem)."]))
    elif key.startswith("watchman_missing:"):
        eid = ev.get("entity_id")
        sim = similar_entities(g, eid)
        out.append(H(f"Konfigurace odkazuje na {eid}, která neexistuje" + (f" (podobná: {', '.join(sim)})" if sim else "") + ".", "střední",
                     [f"umístění: {ev.get('location')}"], [],
                     [f"Otevři {str(ev.get('location')).split(':')[0]} a oprav odkaz" + (f" na {sim[0]}." if sim else " nebo ho odstraň."),
                      "Pokud jde o automatizaci spravovanou z UI, úpravu může navrhnout Claude."], "Watchman entitu už nehlásí"))
    elif key == "watchman:false_positives":
        out.append(H("Watchman počítá jako chybějící entity i věci, které entitami nejsou (služby, ESPHome, Lovelace).", "vysoká",
                     [f"{r['entity_id']}: {r['false_positive']}" for r in (ev.get("rows") or [])[:6]], [],
                     ["Ve Watchmanu (Nastavení → Integrace → Watchman → Konfigurovat) přidej tyto položky do ignorovaných.",
                      "Nebo nález označ v HADS jako očekávaný."]))
    elif key == "zha:stale":
        out.append(H("Zařízení Zigbee se neozvala déle než 30 dní – nejspíš už neexistují nebo jsou trvale bez napájení/baterie.", "vysoká",
                     [f"{s['name']}: {s['days']} dní" for s in (ev.get("stale") or [])[:8]],
                     [P("zha_remove", {"ieee": s["ieee"], "name": s["name"]}, f"Neozvalo se {s['days']} dní. Jen pokud ho už nemáš.")
                      for s in (ev.get("stale") or [])[:5] if s.get("ieee")],
                     ["Pokud zařízení už nemáš: Nastavení → Zařízení → zařízení → ⋮ → Odebrat.",
                      "Pokud ho máš: vyměň baterii / zapoj ho a znovu spáruj (ZHA → Přidat zařízení).",
                      "Ping ani rekonfigurace u tak dlouho neozvaných zařízení nepomůžou."]))
    elif key.startswith("habs:changing_file"):
        f = ev.get("file") or ""
        out.append(H(f"HABS zálohuje soubor, do kterého se průběžně zapisuje ({f}); při kompresi se změní a záloha selže.", "vysoká",
                     [ev.get("error", "")[:200]], [],
                     ["V HABS rozšířit vyloučení o průběžné logy: ve funkci excluded() v habs3.py přidat např. "
                      "`n.endswith('.jsonl')` nebo `'/.ha_mcp/logs/' in s` (to je úprava HABS, ne HA).",
                      "Pak HABS přebuildit a ověřit, že další záloha proběhne bez chyby."], "další záloha HABS doběhne bez této chyby"))
    elif key.startswith("habs:"):
        out.append(H(inc["title"] + ".", "vysoká", [inc.get("what") or ""], [], [inc.get("hint") or "Otevři HABS a zkontroluj stav."]))
    elif key == "hadocs:scan_failed" and _re.search(r"ModuleNotFoundError|ImportError", " ".join(ev.get("log_tail") or []) + " ".join(ev.get("traceback") or [])):
        tb = ev.get("traceback") or ev.get("log_tail") or []
        files = [l.strip() for l in tb if l.strip().startswith("File ")][-3:]
        missing = (_re.search(r"No module named '([^']+)'", " ".join(tb)) or [None, "?"])[1]
        out.append(H(f"Sken HADocs padá hned při startu: v obrazu aplikace chybí modul „{missing}“. Je to chyba balíčku HADocs, ne tvého nastavení.",
                     "vysoká", (files or tb[-3:]) + ["aplikace staví na pohyblivém obrazu sirblondiedk/hadocs:dev – obsah se mění bez změny čísla verze"],
                     [P("addon_rebuild", {"slug": ev["slug"], "name": "HADocs"},
                        "Znovu sestaví aplikaci; pokud autor mezitím obraz :dev opravil, stáhne se oprava. Nemusí pomoct.")] if ev.get("slug") else [],
                     ["Pokud rebuild nepomůže: nahlas chybu autorovi (GitHub SirBlondieDK/HADocs, Issues) i s tracebackem z HADocs → Logs.",
                      "Novější vydání než 0.17.0-rc5 v repozitáři zatím není."], "další sken skončí kódem 0"))
    elif key == "hadocs:scan_failed":
        tail = " ".join(ev.get("log_tail") or []) + " " + str(ev.get("error") or "")
        perm = _re.search(r"permission|denied|read-only|no such file|not found", tail, _re.I)
        out.append(H("Sken HADocs selhal" + (f": {ev.get('error')}" if ev.get("error") else "") + ".", "střední" if tail.strip() else "nízká",
                     (ev.get("log_tail") or [])[:3] or [f"exit code {ev.get('exit_code')}"], [],
                     (["Chyba ukazuje na cestu nebo oprávnění: zkontroluj v nastavení HADocs output_directory (/share/hadocs) a hask_database_path (/config/hadocs.db)."]
                      if perm else []) +
                     ["HADocs → Overview → Retry scan; podrobnosti v HADocs → Logs.",
                      "Pokud selhává opakovaně, je to chyba HADocs (rc verze) – nahlas ji autorovi na GitHubu s logem skenu."],
                     "další sken skončí kódem 0"))
    elif key.startswith("hadocs:") and g is not None and _re.search(r"missing an area|missing_area|bez oblasti", inc["title"] + str(ev.get("category") or ""), _re.I):
        from .generic import infer_areas
        rows, unclear, personal = infer_areas(g)
        out.append(H(f"{len(rows) + len(unclear) + len(personal)} zařízení nemá oblast. U {len(rows)} z nich HADS oblast odvodil "
                     "z nadřazeného zařízení (např. kanály vypínačů Zigbee) nebo z názvu jejich entit.", "vysoká",
                     [f"{r['name']} → {r['area']} ({r['why']})" for r in rows[:8]]
                     + ([f"bez jasné oblasti: {', '.join(unclear[:6])}"] if unclear else [])
                     + ([f"osobní zařízení (oblast nepotřebují): {', '.join(personal[:5])}"] if personal else []),
                     [P("devices_area_bulk", {"assign": rows},
                        f"Nastaví oblast {len(rows)} zařízením najednou (náhled ukáže celý seznam). Vratné – oblast se dá vrátit na prázdnou.")]
                     if rows else [],
                     ([f"Zbývající ({', '.join(unclear[:6])}) přiřaď ručně: Nastavení → Zařízení → zařízení → tužka → Oblast."] if unclear else [])
                     + (["Telefony a hodinky oblast nepotřebují; v HADocs je můžeš ignorovat."] if personal else []),
                     "HADocs při dalším skenu hlásí méně zařízení bez oblasti"))
    elif key.startswith("hadocs:"):
        ents = ev.get("affected_entities") or []
        out.append(H(inc["title"].replace("HADocs: ", "") + (f" – příčina podle HADocs: {ev['root_cause']}" if ev.get("root_cause") else "") + ".",
                     "střední", ([f"zasažené entity: {', '.join(ents[:5])}"] if ents else []) +
                     ([f"integrace: {', '.join(ev.get('affected_integrations') or [])}"] if ev.get("affected_integrations") else []), [],
                     [ev.get("recommendation") or inc.get("hint") or "Otevři HADocs → Analysis."]))
    elif key == "sys:low_memory":
        top = ev.get("top_apps") or []
        out.append(H(f"Volná paměť je jen {ev.get('mem_available_mib')} MiB. Nejvíc spotřebovávají: " +
                     ", ".join(f"{a['name']} {a['mem_mib']} MiB" for a in top[:4]) + ".", "střední",
                     [f"{a['name']}: {a['mem_mib']} MiB" for a in top],
                     [P("addon_stop", {"slug": a["slug"], "name": a["name"]}, f"{a['name']} bere {a['mem_mib']} MiB; zapneš ho, až ho budeš potřebovat.")
                      for a in top if a.get("slug") and _re.search(r"vscode|sqlite|esphome|jupyter|grafana", a["slug"])][:3],
                     ["Zastav aplikace, které nepoužíváš trvale (např. Studio Code Server, SQLite Web, ESPHome Builder) a spouštěj je jen při práci.",
                      "U Music Assistant omez poskytovatele a skenování knihovny.",
                      "Dlouhodobě: plánovaná migrace na mini PC s víc RAM."], "volná paměť trvale nad 380 MiB (nález se zavře až nad 380 MiB, aby nekmital kolem hranice)"))
    return out



# ---- casova osa: co se stalo v nahlasenem case -----------------------------------------------

AIRPLAY_DEAD = _re.compile(r"stopped answering native AirPlay|RTSP channel failed|control channel failed|cliairplay process stopped"
                           r"|detached from player|Protocol \S+ .{0,40}detached|player .{0,60}(went offline|is unavailable|disconnected)"
                           r"|lost connection to|Connection (reset|lost|refused)|mDNS .{0,40}(removed|gone)", _re.I)


def ma_focus(tl, pad=90, cap=70):
    """Radky protokolu MA (vsechny urovne) kolem okamziku, kdy prehravac prestal hrat. Bez zastaveni: poslednich 40."""
    stops = []
    for eid, seq in (tl.get("history") or {}).items():
        if isinstance(seq, list) and eid.startswith("media_player."):
            stops += [_secs(b["t"]) for a, b in zip(seq, seq[1:]) if a.get("s") == "playing" and b.get("s") != "playing"]
    win = tl.get("ma_window") or []
    if not stops:
        return win[-40:]
    out = [l for l in win if any(abs(_secs(l[11:19]) - t) <= pad for t in stops)]
    return out[:cap]


def _after(seq, i, limit_s=600):
    """Co se s prehravacem delo po zastaveni: (sekundy nedostupnosti, stav po navratu, zda znovu hral)."""
    t0 = _secs(seq[i]["t"])
    gap, back, replay = 0, None, False
    for r in seq[i + 1:]:
        dt = _secs(r["t"]) - t0
        if dt > limit_s:
            break
        if back is None and r.get("s") != "unavailable":
            gap, back = dt, r.get("s")
        if r.get("s") == "playing":
            replay = True
            break
    return gap, back, replay
DNS_ERR = _re.compile(r"contacting DNS|Temporary failure in name resolution|Name or service not known", _re.I)
STREAM_ERR = _re.compile(r"ICY radio stream|stream.*(404|not found|ended|error)|Cannot connect to host", _re.I)


def diagnose_timeline(tl):
    """tl = {"window": [..], "history": {eid: [..]}, "logbook": [..], "ma_window": [..], "ma_all": [..]}"""
    out = []
    for eid, seq in (tl.get("history") or {}).items():
        if not isinstance(seq, list) or not eid.startswith("media_player."):
            continue
        for i, (a, b) in enumerate(zip(seq, seq[1:])):
            if a["s"] == "playing" and b["s"] in ("idle", "off", "paused", "unavailable"):
                t = b["t"]
                near = [x for x in tl.get("logbook") or [] if isinstance(x, dict) and abs(_secs(x["t"]) - _secs(t)) <= 8 and x.get("by")
                        and x.get("entity") != eid]
                tg = tl.get("targets") or {}
                causes = [x for x in tl.get("logbook") or [] if isinstance(x, dict) and abs(_secs(x["t"]) - _secs(t)) <= 8
                          and (x.get("entity") or "").startswith(("script.", "automation."))
                          and not (x["entity"].startswith("script.") and (x.get("state") or x.get("msg")) == "off")  # skript jen doběhl
                          and (not tg or tg.get(x["entity"]) is None or eid in (tg.get(x["entity"]) or []))]
                unrelated = [x for x in tl.get("logbook") or [] if isinstance(x, dict) and abs(_secs(x["t"]) - _secs(t)) <= 8
                             and tg.get(x.get("entity")) == []]
                near = [x for x in near if x not in unrelated]
                maw = [l for l in tl.get("ma_window") or [] if abs(_secs(l[11:19]) - _secs(t)) <= 20]
                dead = [l for l in maw if AIRPLAY_DEAD.search(l)]
                dns = [l for l in tl.get("ma_window") or [] if DNS_ERR.search(l)]
                stream = [l for l in maw if STREAM_ERR.search(l)]
                because = [f"{eid}: {a['s']} ({a.get('title') or ''}) → {b['s']} v {t}"]
                if not causes and not near:
                    because.append("v logbooku v tu chvíli žádná automatizace, skript ani uživatel přehrávání nezastavil")
                    if unrelated:
                        because.append("ve stejné chvíli běželo, ale přehrávač neovládá: " + ", ".join(sorted({x["entity"] for x in unrelated}))[:160])
                else:
                    because += [f"v {x['t']}: {x['entity']} {x.get('msg') or x.get('state')} (spustil {x.get('by_name') or x.get('by')})" for x in (causes or near)[:3]]
                gap, back, replay = _after(seq, i + 1) if b["s"] == "unavailable" else (0, None, False)
                drop = b["s"] == "unavailable" and back is not None
                if drop:
                    because.append(f"{eid} byl {gap} s nedostupný a pak se vrátil jako „{back}“"
                                   + ("" if replay else " – přehrávání už nikdo neobnovil"))
                if dead or drop:
                    rec = sorted({l[:10] for l in tl.get("ma_all") or [] if AIRPLAY_DEAD.search(l)})
                    if dead:
                        because.append("Music Assistant: " + dead[0][24:200])
                    if dns:
                        because.append("ve stejné chvíli selhal DNS dotaz Home Assistantu: " + dns[0][24:160])
                    props = []
                    if drop and not replay and (tl.get("platforms") or {}).get(eid, "music_assistant") == "music_assistant":
                        props.append({"action": "automation_create", "params": {"template": "resume_after_drop", "entity_id": eid},
                                      "why": "Po krátkém výpadku spojení se přehrávání samo neobnoví. Tato automatizace ho do 3 minut "
                                             "po návratu přehrávače znovu spustí (jen když hrál a vypadl, ne když ho vypneš ty)."})
                    out.append(H(f"Přehrávání na {eid} ukončil krátký výpadek spojení mezi Music Assistantem a reproduktorem "
                                 f"({'AirPlay/HomePod' if dead else 'přehrávač byl nedostupný'}); žádná automatizace ani uživatel ho nevypnuli."
                                 + ("" if replay or not drop else " Po návratu spojení se přehrávání samo neobnovilo."),
                                 "vysoká" if dead else "střední",
                                 because + ([f"podobné odpojení v protokolu MA {len(rec)} dní: {', '.join(rec[-8:])}"] if rec else []), props,
                                 ["Proč se reproduktor odpojil, Home Assistant nevidí: podívej se v routeru do protokolu Wi-Fi na odpojení HomePodu "
                                  "v tu dobu (roaming mezi AP, restart, rušení); HomePod ideálně na rezervaci DHCP.",
                                  "V aplikaci Domácnost zkontroluj, zda HomePod v tu dobu neinstaloval aktualizaci / nerestartoval.",
                                  "Music Assistant → Přehrávače → Homepod → Pokročilé: režim streamování nech na tom, který byl stabilní."],
                                 "přehrávání se po výpadku samo obnoví a odpojení v protokolu MA ustanou"))
                elif causes or near:
                    x = (causes or near)[0]
                    out.append(H(f"Přehrávání na {eid} zastavil Home Assistant: {x['entity']} (spustil {x.get('by_name') or x.get('by')}).", "vysoká",
                                 because, [], [f"Zkontroluj {x['entity']} – proč v {x['t']} běžel(a)."], "přehrávání se samo nezastavuje"))
                elif stream:
                    out.append(H(f"Přehrávání na {eid} skončilo kvůli chybě streamu rádia.", "střední", because + [stream[0][24:200]], [],
                                 ["Ověř adresu stanice v Music Assistant (Rádio → stanice), případně ji vyhledej znovu."]))
                else:
                    out.append(H(f"Přehrávání na {eid} se v {t} zastavilo bez příkazu z Home Assistantu a bez chyby v protokolu Music Assistant.", "nízká",
                                 because, [], ["Mohlo jít o zásah na samotném zařízení (HomePod, Siri, aplikace Domácnost) – ten Home Assistant nevidí."]))
    return out


def _secs(hms):
    try:
        h, m, s = (str(hms) + ":0:0").split(":")[:3]
        return int(h) * 3600 + int(m) * 60 + int(float(s))
    except ValueError:
        return -99999


# ---- obecna casova osa pro jakoukoli entitu (svetlo, zasuvka, senzor, topeni…) -------------------------------------
BAD = ("unavailable", "unknown")


def diagnose_state_timeline(tl, subjects, names=None):
    """Co se v nahlasenem case stalo s predmety hlaseni a kdo to zpusobil. Bez znalosti typu zarizeni:
    vypadek komunikace (a jak dlouho), zmena od automatizace/skriptu/uzivatele, zmena bez prikazu z HA, nebo zadna zmena."""
    names = names or {}
    hist = tl.get("history") if isinstance(tl.get("history"), dict) else {}
    lb = [x for x in tl.get("logbook") or [] if isinstance(x, dict)]
    rep = _secs((tl.get("reported") or ["00:00:00"])[0])
    rep_end = _secs((tl.get("reported") or ["00:00:00", "00:00:00"])[-1])
    tg = tl.get("targets") or {}
    restart = [x for x in lb if (x.get("entity") or "") == "" and _re.search(r"start|stop|spušt|zastav", str(x.get("msg") or ""), _re.I)]
    out, quiet = [], []
    subj = [e for e in subjects if not e.startswith("media_player.")][:6]
    drops = {}
    STATELESS = {"button", "input_button", "event", "scene", "notify", "update", "image"}
    subj = [e for e in subj if e.split(".")[0] not in STATELESS] or subj[:0]
    for eid in subj:
        seq = hist.get(eid)
        if not isinstance(seq, list) or not seq:
            continue
        ch = [(i, a, b) for i, (a, b) in enumerate(zip(seq, seq[1:])) if a.get("s") != b.get("s")]
        if not ch:
            quiet.append(eid)
            continue
        i, a, b = min(ch, key=lambda x: min(abs(_secs(x[2]["t"]) - rep), abs(_secs(x[2]["t"]) - rep_end)))
        t, nm = b["t"], names.get(eid) or eid
        because = [f"{eid}: {a['s']} → {b['s']} v {t} (nahlášeno {tl['reported'][0][:5]})" if tl.get("reported") else f"{eid}: {a['s']} → {b['s']} v {t}"]
        if b["s"] in BAD:
            back = next((r for r in seq[i + 2:] if r.get("s") not in BAD), None)
            gap = (_secs(back["t"]) - _secs(t)) if back else None
            drops.setdefault(t[:5], []).append(eid)
            because.append(f"vrátilo se za {gap} s jako „{back['s']}“" if back else "zatím se nevrátilo")
            if restart and any(abs(_secs(x["t"]) - _secs(t)) <= 120 for x in restart):
                out.append(H(f"{nm}: v {t} byl nedostupný kvůli restartu Home Assistantu, ne kvůli závadě zařízení.", "vysoká",
                             because + ["logbook: " + str(restart[0].get("msg"))]))
            else:
                out.append(H(f"{nm} v {t} přestal komunikovat s Home Assistantem" + (f" na {gap} s." if gap is not None else " a zatím se nevrátil."),
                             "vysoká" if gap is None or gap > 30 else "střední", because, [],
                             ["Výpadek přišel od zařízení nebo jeho spojení (napájení, Wi-Fi/Zigbee signál, brána). Podrobnosti integrace jsou v důkazech níže."]))
            continue
        own = next((x for x in lb if x.get("entity") == eid and abs(_secs(x["t"]) - _secs(t)) <= 3 and x.get("by")), None)
        near = [x for x in lb if abs(_secs(x["t"]) - _secs(t)) <= 8 and (x.get("entity") or "").startswith(("automation.", "script."))
                and (tg.get(x["entity"]) is None or eid in (tg.get(x["entity"]) or []))]
        if own or near:
            x = own or near[0]
            who = x.get("by_name") or x.get("by") or x.get("entity")
            src = x.get("by") if own else x.get("entity")
            out.append(H(f"{nm} změnil v {t} stav na „{b['s']}“ na pokyn z Home Assistantu: {who}.", "vysoká",
                         because + [f"logbook {x['t']}: {x.get('entity')} {x.get('msg') or x.get('state') or ''} (původ {src})"], [],
                         [f"Zkontroluj {src}, proč v {x['t']} běžel(a)." if str(src).startswith(("automation.", "script.")) else
                          "Změnu provedl uživatel (aplikace, dashboard, hlasový asistent)."]))
        else:
            after_bad = a.get("s") in BAD
            out.append(H(f"{nm} změnil v {t} stav na „{b['s']}“ bez příkazu z Home Assistantu"
                         + (" – hned po návratu z výpadku (typicky obnovení napájení nebo znovupřipojení)." if after_bad else
                            " – změna přišla ze zařízení samotného nebo odjinud (fyzické tlačítko, aplikace výrobce, Apple Domácnost, výpadek napájení)."),
                         "střední", because + ["v logbooku žádná automatizace, skript ani uživatel"], [],
                         ["Pokud to nebyl nikdo doma: zkontroluj napájení zařízení a jeho aplikaci / druhý ovladač (HomeKit, aplikace výrobce)."]))
    for t, lst in drops.items():
        if len(lst) > 1:
            out.insert(0, H(f"V {t} vypadlo najednou {len(lst)} entit předmětu hlášení – problém je v zařízení nebo jeho spojení, ne v jedné entitě.",
                            "vysoká", [", ".join(lst)]))
    if quiet and not out:
        out.append(H("V nahlášeném čase se stav " + ", ".join(names.get(e) or e for e in quiet[:3]) +
                     " v Home Assistantu nezměnil. Home Assistant o problému neví: buď zařízení změnu nenahlásilo "
                     "(zastaralý stav / ztracené spojení bez označení nedostupnosti), nebo jde o jiné zařízení.", "nízká",
                     [f"okno {tl.get('window')}"], [],
                     ["Pokud HADS vybral špatné zařízení, vyber správné v případu (Vybrat jiné zařízení)."]))
    return out[:4]
