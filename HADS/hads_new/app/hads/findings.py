"""Deterministicke nalezy z vysledku cteni (bez AI). Zavaznost podle dopadu, ne podle slova ERROR.
Kazdy nalez ma stabilni klic (otisk), aby opakovane cteni nezvysovalo pocet vyskytu."""

import hashlib, time


def h8(text):
    return hashlib.sha1(str(text).encode()).hexdigest()[:8]


SEV = {"high": "Vysoká", "medium": "Střední", "low": "Nízká", "info": "Informativní"}


def F(key, title, sev, what, evidence, hint):
    return {"key": key, "title": title, "severity": sev, "what": what, "evidence": evidence, "hint": hint}


import re as _re0
HA_RESTART_502 = _re0.compile(r"\b502\b.{0,80}(supervisor/core|/api/websocket|core/websocket)|(WSServerHandshakeError|SetupFailedError): 502", _re0.I)
TAILSCALE = _re0.compile(r"^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.")  # 100.64.0.0/10 (CGNAT, Tailscale)


def _short_err(ex):
    """Kratky rozlisujici popis chyby do nadpisu (aby dve ruzne chyby stejne aplikace nevypadaly stejne)."""
    import re as _r
    t = _r.sub(r"^\S+ \S+ (ERROR|WARNING)\s*(\([^)]*\))?\s*(\[[^\]]*\])?\s*", "", str(ex or ""))
    m = _r.search(r"([A-Za-z_][\w.]*(Error|Exception))[:\s]*(.{0,50})", t)
    return (m.group(1).split(".")[-1] + (": " + m.group(3).strip() if m.group(3).strip() else ""))[:70] if m else t[:60]


# Jednorazove, ale vyznamne hlasky (typicky pri startu / po aktualizaci): staci jeden vyskyt.
SIGNALS = [
    (r"Unexpected exception importing custom quirk '([^']+)'", "zha_quirk", "medium",
     "Vlastní ZHA quirk {0} se nepodařilo načíst",
     "Zařízení, pro které quirk je, teď běží bez něj (chybí nebo špatně fungují jeho entity). Typicky po aktualizaci HA/zigpy – quirk je potřeba aktualizovat."),
    (r"does not generate unique IDs\. ID (\S+) already exists", "dup_unique_id", "medium",
     "Duplicitní unique_id {0} – entita se nenačetla",
     "V YAML (template/packages) jsou dvě položky se stejným unique_id; druhá se ignoruje."),
    (r"Error fetching (\w+) data: (.{0,60}Unauthorized \(401\))", "auth401", "medium",
     "Integrace {0}: přístup odmítnut (401)",
     "Integrace se přihlásí, ale část dat jí služba odmítá – obvykle je potřeba znovu přihlásit nebo povolit přístup (např. Připomínky u iCloudu)."),
    (r"(ha_manage_security_policy) is registered", "hamcp_policy_tool", "medium",
     "HA-MCP: zapnutý nástroj pro přepis bezpečnostních pravidel",
     "Připojený AI klient může sám odebrat schvalování zápisů. V HA-MCP → Configuration vypni enable_security_policy_tool."),
    (r"Error handling request from ([\d.]+)", "http_client", "low",
     "Chyby HTTP požadavků z adresy {0}",
     "Klient na této adrese (prohlížeč, aplikace, jiný server) posílá požadavky, které HA nedokáže obsloužit – obvykle přerušené spojení. "
     "Pokud adresu znáš (tvůj počítač/telefon), jde o šum; neznámá adresa s neplatným přihlášením je důvod ke kontrole."),
]


def _syslog_signals(top):
    import re as _r
    out = []
    for t in top or []:
        txt = f"{t.get('message')} {t.get('exc') or ''}"
        for rx, kind, sev, title, what in SIGNALS:
            m = _r.search(rx, txt)
            if not m:
                continue
            arg = m.group(1)
            if kind == "http_client" and (t.get("count") or 0) < 3:
                continue
            if kind == "http_client" and TAILSCALE.match(arg):
                out.append(F(f"log:{kind}:{h8(arg)}", f"Chyby HTTP požadavků ze zařízení v Tailscale ({arg})", "info",
                             "Adresa 100.64–100.127.x.x patří do sítě Tailscale – je to některé tvoje zařízení připojené přes Tailscale "
                             "(telefon, počítač). Chyby jsou obvykle přerušená spojení aplikace při přepnutí sítě nebo uspání; pro HA neškodné.",
                             {"logger": t.get("name"), "message": t.get("message"), "count": t.get("count"), "last": t.get("last"), "arg": arg,
                              "tailscale": True}, "Které zařízení to je, ukáže aplikace Tailscale (seznam zařízení a jejich adres)."))
                break
            out.append(F(f"log:{kind}:{h8(arg)}", title.format(arg), sev, what,
                         {"logger": t.get("name"), "message": t.get("message"), "count": t.get("count"), "last": t.get("last"), "arg": arg,
                          "exc": t.get("exc")}, ""))
            break
    return out


def _fold_failing_entries(out):
    """Jedna nefunkcni integrace = jeden nalez. Nedostupna zarizeni teto integrace, hlaseni HADocs o integraci a chyby 401
    se pripoji k nalezu integrace (nebo k hlaseni „vyzaduje nove prihlaseni“, pokud ho HA ma), misto aby byly samostatne."""
    import re as _r
    entries = {f["evidence"].get("entry_id"): f for f in out if f["key"].startswith("entry:") and isinstance(f.get("evidence"), dict)}
    if not entries:
        return out
    doms = {}
    for eid, f in entries.items():
        doms.setdefault(f["evidence"].get("domain"), []).append(eid)
    primary = dict(entries)
    for f in out:  # hlaseni o novem prihlaseni je akcni (tlacitko Prenastavit) – ma prednost
        if f["key"].startswith("repair:"):
            for eid in entries:
                if eid and eid in f["key"]:
                    primary[eid] = f
    related, drop = {}, set()
    for f in out:
        k, ev = f["key"], f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        target = None
        if k.startswith("device_unavail:") and ev.get("entry") in entries:
            target = ev["entry"]
        elif k.startswith("hadocs:"):
            d = next((d for d in doms if d and _r.search(rf"\b{_r.escape(d)}\b", f["title"], _r.I)), None)
            target = doms[d][0] if d and len(doms[d]) == 1 else None
        elif k.startswith("log:auth401:") and ev.get("arg") in doms and len(doms[ev["arg"]]) == 1:
            target = doms[ev["arg"]][0]
        elif k.startswith("entry:") and primary.get(ev.get("entry_id")) is not f:
            target = ev.get("entry_id")
        if target:
            related.setdefault(target, []).append(f["title"])
            drop.add(id(f))
    for eid, titles in related.items():
        p = primary[eid]
        p["what"] = (p["what"] + " Stejná příčina má i tyto projevy: " + "; ".join(titles[:6]) + ".")[:900]
        p["evidence"] = dict(p.get("evidence") or {}, related=titles)
        if entries[eid] is not p:
            p["evidence"]["entry_state"] = entries[eid]["evidence"].get("state")
            p["evidence"]["entry_reason"] = entries[eid]["evidence"].get("reason")
    return [f for f in out if id(f) not in drop]


def derive(results, sysinfo, held=()):
    by = {r["key"]: r for r in results}
    out = []
    mem = (sysinfo or {}).get("mem_available_mib")
    if mem is not None and (mem < 300 or ("sys:low_memory" in held and mem < 380)):
        out.append(F("sys:low_memory", "Dochází volná paměť", "high",
                     f"Volná paměť je {mem} MiB z {sysinfo.get('mem_total_mib')} MiB.",
                     {"mem_available_mib": mem, "top_apps": sorted(
                         [{"slug": r["detail"].get("slug"), "name": r["label"], "mem_mib": round(r["detail"].get("mem_mib") or 0)}
                          for r in results if r["key"].startswith("addon:") and r["state"] == "ok" and (r.get("detail") or {}).get("mem_mib")],
                         key=lambda x: -x["mem_mib"])[:6]},
                     "Aplikace se mohou ukončovat (exit 137). Podívej se na spotřebu paměti u aplikací níže."))
    # aplikace
    apps = [r for r in results if r["key"].startswith("addon:") and r["state"] == "ok"]
    for r in apps:
        d = r["detail"] or {}
        if d.get("boot") == "auto" and d.get("state") != "started":
            out.append(F(f"addon_stopped:{d['slug']}", f"Aplikace {r['label']} neběží", "medium",
                         "Aplikace je nastavená na automatický start, ale je zastavená.",
                         {"slug": d["slug"], "state": d.get("state")},
                         "Zjisti, kdy se zastavila: příčinu může ukázat paměť (OOM) nebo restart Supervisoru."))
        log = d.get("log") or {}
        restart_noise = False
        for g in log.get("top", [])[:3]:
            if g["level"] == "ERROR" and g["count"] >= 3 and HA_RESTART_502.search(str(g["example"])):
                # aplikace se pripojuje k HA pres Supervisor a HA se zrovna restartoval (502) – jeden informativni nalez za aplikaci
                if not restart_noise and d.get("state") == "started":
                    out.append(F(f"addon_restart502:{d['slug']}", f"{r['label']}: odmítnuté spojení s HA během jeho restartu", "info",
                                 "Aplikace se připojovala k Home Assistantu přes Supervisor ve chvíli, kdy se HA restartoval nebo aktualizoval "
                                 f"(HTTP 502). Aplikace běží – po startu HA se připojila znovu. Řádky zmizí, až je v logu přepíšou novější.",
                                 {"slug": d["slug"], "example": g["example"], "count": g["count"]}, "Závada to není, pokud aplikace funguje."))
                restart_noise = True
                continue
            if g["level"] == "ERROR" and g["count"] >= 3:
                out.append(F(f"addon_log:{d['slug']}:{h8(g['fp'])}",
                             f"Opakovaná chyba v aplikaci {r['label']}: {_short_err(g['example'])}", "low",
                             f"Stejná chyba se v posledních 200 řádcích logu opakuje {g['count']}×: {str(g['example'])[:220]}",
                             {"slug": d["slug"], "example": g["example"], "count": g["count"]},
                             "Samotný řádek v logu nestačí. Posoudí se, zda aplikace zároveň funguje."))
    for r in apps:
        d = r["detail"] or {}
        lim, use = d.get("mem_limit_mib") or 0, d.get("mem_mib") or 0
        if lim and use / lim > 0.9:
            out.append(F(f"addon_mem:{d['slug']}", f"Aplikace {r['label']} je blízko limitu paměti", "medium",
                         f"Používá {use:.0f} z {lim:.0f} MiB.", {"slug": d["slug"], "mem_mib": use, "limit": lim},
                         "Hrozí ukončení procesu."))
    # nedostupne entity
    st = by.get("states")
    if st and st["state"] == "ok":
        d = st["detail"]
        n = d.get("unavailable_total", 0)
        groups = d.get("devices_unavailable") or []
        n_eff = n - sum(len(g["entities"]) for g in groups) + len(groups)  # vypnute zarizeni = jedna pricina
        if n_eff >= 15:
            out.append(F("entities:many_unavailable", "Hromadně nedostupné entity", "high",
                         f"{n} entit je nedostupných najednou. Většinou jde o jednu společnou příčinu (síť, integrace, restart), ne o {n} závad.",
                         {"count": n, "sample": [x["entity_id"] for x in d["unavailable"][:15]]},
                         "Nejdřív se hledá společná příčina, entity se neřeší po jedné."))
        elif n:
            grouped = set()
            for g in d.get("devices_unavailable") or []:
                grouped |= set(g["entities"])
                media = any(e.startswith(("media_player.", "remote.")) for e in g["entities"])
                out.append(F(f"device_unavail:{g['device_id']}", f"Nedostupné zařízení {g['name'] or g['device_id']} ({len(g['entities'])} entit)", "low",
                             "Všechny entity zařízení jsou nedostupné – jde o jedno zařízení (vypnuté, odpojené nebo mimo dosah), ne o několik závad."
                             + (" U televize nebo reproduktoru je to běžné, když je vypnutý." if media else ""),
                             {"device_id": g["device_id"], "entities": g["entities"], "platform": g.get("platform"), "model": g.get("model"),
                              "entry": g.get("entry")},
                             "Pokud je zařízení vypnuté záměrně, označ nález jako očekávaný – platí pro celé zařízení."))
            for x in d["unavailable"][:20]:
                if x["entity_id"] in grouped:
                    continue
                out.append(F(f"entity:{x['entity_id']}", f"Nedostupná entita {x['entity_id']}", "low",
                             "Entita je ve stavu unavailable.", {"since": x.get("since")}, ""))
    ce = by.get("config_entries")
    if ce and ce["state"] == "ok":
        for e in ce["detail"].get("bad") or []:
            out.append(F(f"entry:{e['entry_id']}", f"Integrace {e['title'] or e['domain']} se nenačetla", "high" if e["state"] == "setup_error" else "medium",
                         f"Stav {e['state']}" + (f", důvod: {e['reason']}" if e.get("reason") else "") + ".", e,
                         "Entity této integrace nefungují. HADS navrhne znovu načtení nebo ruční postup."))
    z = by.get("zha_devices")
    if z and z["state"] == "ok" and z["detail"].get("stale"):
        out.append(F("zha:stale", "Zařízení Zigbee, která se dlouho neozvala", "low",
                     f"{len(z['detail']['stale'])} zařízení se neozvalo déle než 30 dní: " +
                     ", ".join(f"{s['name']} ({s['days']} dní)" for s in z["detail"]["stale"][:6]),
                     {"devices": [s["name"] for s in z["detail"]["stale"]], "stale": z["detail"]["stale"]},
                     "Nejspíš už fyzicky neexistují nebo jsou trvale odpojená. Odeber je ze ZHA, nebo je znovu spáruj."))
    if z and z["state"] == "ok" and z["detail"]["unavailable"]:
        out.append(F("zha:unavailable", "Nedostupná zařízení Zigbee", "medium",
                     f"{len(z['detail']['unavailable'])} zařízení ZHA je nedostupných: " + ", ".join(map(str, z["detail"]["unavailable"][:5])) + ".",
                     {"devices": z["detail"]["unavailable"], "ids": z["detail"].get("unavailable_ids") or []},
                     "Baterie, dosah routeru nebo problém koordinátora. Doloží se z ZHA a historie."))
    rp = by.get("repairs")
    if rp and rp["state"] == "ok":
        for i in rp["detail"]["issues"]:
            if not i["ignored"]:
                ph = i.get("placeholders") or {}
                nm = ph.get("name") or ph.get("title") or ph.get("integration") or ""
                dom = i.get("issue_domain")
                title = (f"Integrace {dom or i['domain']}" + (f" ({nm})" if nm else "") + " vyžaduje nové přihlášení"
                         if i.get("key") == "config_entry_reauth" or "reauth" in str(i.get("issue_id"))
                         else f"Oprava v HA: {i['domain']} ({i['key'] or i['issue_id']})")
                out.append(F(f"repair:{i['domain']}:{i['issue_id']}", title,
                             "high" if i["severity"] in ("critical", "error") else "medium",
                             "Home Assistant sám hlásí problém.", i, ""))
    sl = by.get("system_log")
    if sl and sl["state"] == "ok":
        for t in sl["detail"]["top"][:10]:
            recent = not t.get("last") or time.time() - float(t["last"]) < 24 * 3600
            import re as _r
            if any(_r.search(rx, f"{t.get('message')} {t.get('exc') or ''}") for rx, *_ in SIGNALS):
                continue  # ma vlastni srozumitelny nalez (log:*)
            if t["level"] == "ERROR" and (t["count"] or 0) >= 3 and recent:
                out.append(F(f"syslog:{t['name']}:{h8(t['message'][:80])}", f"Opakovaná chyba komponenty {t['name']}", "low",
                             f"Chyba se v systémovém logu opakuje {t['count']}×.", t, "Důležitost se posoudí podle funkčního dopadu."))
    if sl and sl["state"] == "ok":
        out += _syslog_signals(sl["detail"]["top"])
    w = (by.get("tool:watchman") or {}).get("detail", {}).get("sensors", {})
    for k in ("sensor.watchman_missing_entities", "sensor.watchman_missing_actions"):
        if k in w:
            a = w[k]["attributes"].get("missing_entities" if "entities" in k else "missing_actions")
            n = len(a) if isinstance(a, list) else 0
            if n:
                out.append(F(f"watchman:{k}", "Watchman: " + ("chybějící entity" if "entities" in k else "chybějící akce"), "medium",
                             f"{n} odkazů v konfiguraci míří na neexistující věc.", {"sample": a[:15]},
                             "Automatizace, které je používají, nemusí fungovat."))
    return out


SOURCE_OF = (("entity:", "states"), ("device_unavail:", "states"), ("entities:", "states"), ("zha:", "zha_devices"), ("repair:", "repairs"),
             ("syslog:", "system_log"), ("log:", "system_log"), ("entry:", "config_entries"), ("inspector:", "tool_data:inspector"), ("inspector_unavail:", "tool_data:inspector"),
             ("hadocs:", "tool_data:hadocs"), ("watchman", "tool_data:watchman"), ("habs:", "tool_data:habs"), ("ma:", "tool_data:ma_log"), ("net:", "tool_data:ma_log"),
             ("dratek:", "tool_data:dratek"), ("esphome:", "tool_data:esphome"), ("heds:", "tool_data:heds"), ("conn:", "tool_data:core_log"), ("custom_unused", "tool_data:core_log"),
             ("sup:", "tool_data:supervisor"), ("stats:", "tool_data:stats"))


def coverage(results):
    """Vrati funkci key -> zda byl zdroj nalezu v tomto behu skutecne precten.
    Nalez, jehoz zdroj se neprecetl (vypadek, malo pameti), se nesmi oznacit jako obnoveny."""
    ok = {r["key"] for r in results if r.get("state") == "ok"}
    td = next((r.get("detail") or {} for r in results if r["key"] == "tool_data"), None)
    addons_read = {r["key"][6:] for r in results if r["key"].startswith("addon:") and r.get("state") == "ok"}

    def covered(key):
        if key.startswith(("addon_stopped:", "addon_log:", "addon_mem:", "addon_restart502:")):
            slug = key.split(":")[1]
            return "addons" in ok and (key.startswith("addon_stopped:") or slug in addons_read)
        for pre, src in SOURCE_OF:
            if key.startswith(pre):
                if src.startswith("tool_data:"):
                    tool = src.split(":")[1]
                    return td is not None and f"{tool}_error" not in td and (tool != "watchman" or "watchman_rows" in td) \
                        and (tool != "habs" or "habs" in td) and (tool != "ma_log" or "ma_log" in td) \
                        and (tool not in ("dratek", "esphome", "heds", "core_log", "supervisor", "stats") or tool in td)
                return src in ok
        return True
    return covered
