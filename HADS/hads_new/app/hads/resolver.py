"""Univerzalni rozpoznani, ktereho zarizeni / entity se hlaseni tyka.

Nic neni napevno pro konkretni zarizeni: vse se cte z registru HA v okamziku hlaseni, takze zarizeni pridane zitra
funguje stejne jako stare. Signaly (kazdy s vahou a s vysvetlenim, proc):
  - jmeno entity, jeji aliasy (hlasovy asistent), jmeno zarizeni, oblast a jeji aliasy, patro, stitky, nazev integrace,
    vyrobce a model, id entity
  - typ zarizeni z ceskeho popisu (svetlo, zasuvka, teplomer, rolety, radio…) -> domena a device_class
  - priznak (nedostupne, nemeni se, samo se vyplo…) proti skutecnemu stavu
  - zmena stavu v nahlasenem case (kdyz je v hlaseni cas)
  - nove pridane zarizeni (registr created_at), kdyz hlaseni rika „nove“
Vysledek se seskupi po zarizenich. Kdyz je vitez jasny, pouzije se; kdyz ne, vrati se kandidati s duvody
(uzivatel vybere jednim kliknutim, pripadne rozhodne Claude)."""
import re, time

from .context import fold

# typ z popisu -> (domeny, device_class). Kmen slova staci (cesky pad).
TYPES = [
    (r"svetl|lamp|lustr|zarov|ledk|led pas|pasek|osvetl|svitid|bodov|stmiv", {"light"}, set(), "světlo"),
    (r"zasuv|vypinac|spinac|rele\b|relatk", {"switch", "light"}, {"outlet", "switch"}, "zásuvka/spínač"),
    (r"teplot|teplom|stupn", {"sensor", "climate", "weather"}, {"temperature"}, "teplota"),
    (r"vlhk", {"sensor", "humidifier"}, {"humidity", "moisture"}, "vlhkost"),
    (r"topen|termost|hlavic|radiator|klimatiz|tepeln|kotel", {"climate", "water_heater"}, set(), "topení/klima"),
    (r"zaluz|rolet|stinic|marki|garaz|vrat|bran", {"cover"}, {"blind", "shutter", "garage", "gate", "awning", "curtain", "shade"}, "rolety/vrata"),
    (r"dver|okn", {"binary_sensor", "cover", "lock"}, {"door", "window", "opening", "garage_door"}, "dveře/okno"),
    (r"pohyb|pir\b|pritomn|obsazen", {"binary_sensor"}, {"motion", "occupancy", "presence"}, "pohyb/přítomnost"),
    (r"kour|pozar", {"binary_sensor"}, {"smoke"}, "kouř"),
    (r"zatop|zaplav|unik vod|voda", {"binary_sensor", "valve"}, {"moisture"}, "voda"),
    (r"radi|repro|hudb|homepod|sonos|televiz|\btv\b|prehrav|airplay|spotify|podcast", {"media_player", "remote"}, {"speaker", "tv", "receiver"}, "přehrávač"),
    (r"vysav|seka", {"vacuum", "lawn_mower"}, set(), "robot"),
    (r"zamek|zamk", {"lock"}, set(), "zámek"),
    (r"kamer", {"camera"}, set(), "kamera"),
    (r"bateri|akumul|nabij", {"sensor", "binary_sensor"}, {"battery", "battery_charging"}, "baterie"),
    (r"spotreb|elektrom|energi|prikon|vykon|kwh|proud|napet|watt", {"sensor"}, {"energy", "power", "current", "voltage"}, "energie"),
    (r"telefon|iphon|mobil|poloh|pritomn|doma\b", {"device_tracker", "person", "sensor", "binary_sensor"}, {"presence"}, "telefon/poloha"),
    (r"tlacit|ovladac|dalkov|nfc|vypinac na zed", {"event", "button", "remote", "sensor", "binary_sensor", "device_automation"}, set(), "tlačítko/ovladač"),
    (r"displej|eink|e ink|epaper|e paper", {"image", "sensor", "text", "camera"}, set(), "displej"),
    (r"ventil", {"fan", "valve", "switch"}, set(), "ventilátor/ventil"),
    (r"zvonek", {"event", "binary_sensor", "button"}, set(), "zvonek"),
    (r"automatiz", {"automation"}, set(), "automatizace"),
    (r"skript", {"script"}, set(), "skript"),
    (r"scen", {"scene"}, set(), "scéna"),
    (r"cidl|senzor|snimac|detektor", {"sensor", "binary_sensor"}, set(), "senzor"),
]
SYMPTOMS = [
    ("unavailable", r"nedostup|offline|nereaguj|nekomunik|odpoj|vypadav|vypadl|ztrat|spojeni|unavailable|neznam"),
    ("stale", r"neaktualiz|zamrz|porad stejn|stale stejn|nemeni|neukazuj|stara hodnot|nepocit"),
    ("wrong_value", r"spatn|nesmysl|nepresn|ukazuje|skace|divn"),
    ("unexpected", r"samo|samovol|sama\b|nahodn|bez duvod|zhasl|rozsvit|vyplo|zaplo|vypnul|zapnul|prestal|vypina|zapina|spina se"),
    ("no_command", r"nejde|nefunguj|nesviti|nehraj|nespin|nereaguje na|neovlad"),
]
STATELESS = {"button", "input_button", "event", "scene", "notify", "image", "update"}
NEW_RX = r"\bnov|pridal|pridan|zaregistr|sparoval|naparoval"
STOP = {"v", "ve", "na", "se", "je", "to", "a", "ne", "mi", "uz", "zase", "porad", "proc", "co", "the", "ani", "jak", "u", "do",
        "z", "ze", "by", "pri", "po", "od", "jsem", "neni", "dnes", "vcera", "predevcirem", "rano", "vecer", "odpoledne", "cca",
        "kolem", "asi", "kde", "jako", "kdyz", "bylo", "byl", "byla", "bylo", "nekdy", "obcas", "hodin", "minut", "uz", "jeste",
        "taky", "take", "moje", "muj", "nase", "nas", "ktery", "ktera", "ktere", "tam", "tady", "home", "ha",
        "hass", "nefunguje", "nejde", "zarizeni", "porad", "stale", "pak", "potom", "ted", "nyni", "proste", "nejak"}
W_NAME, W_ALIAS, W_DEV, W_AREA, W_FLOOR, W_LABEL, W_INTEG, W_MODEL, W_EID = 3.0, 3.0, 3.0, 2.0, 1.0, 1.5, 1.5, 2.0, 2.0


# bezne ceske vyrazy pro misto, ktere se v nazvech pisou jinak (venku ~ Venkovni, zachod ~ WC)
SYN = {"venku": ["venkovni", "venek", "zahrada", "outdoor"], "venkovni": ["venku", "outdoor"], "zachod": ["wc"], "zachode": ["wc"],
       "wc": ["zachod"], "obyvaku": ["obyvak"], "obyvacka": ["obyvak"], "spajz": ["spiz"], "garazi": ["garaz"],
       "sklepe": ["sklep"], "pude": ["puda"], "chodbe": ["chodba"], "predsini": ["predsin"], "detskem": ["detsky"]}


SUFFIX = ("ich", "ach", "ech", "ami", "emi", "ovi", "ych", "ymi")


def _strip(w):
    """Cesky 6./7. pad mnozneho cisla: dverich -> dver, oknech -> okn (jen u delsich slov)."""
    return w[:-3] if len(w) >= 7 and w.endswith(SUFFIX) else w


def words_of(text):
    ws = [_strip(w) for w in fold(text).split() if len(w) > 1 and w not in STOP and not re.match(r"^\d", w)]
    return ws + [x for w in ws for x in SYN.get(w, []) if x not in ws]


def _hit(word, tokens):
    """Shoda slova s tokeny: cele slovo, nebo cesky pad (kmen, rozdil delky nejvys 3, slovo aspon 4 znaky)."""
    if word in tokens:
        return True
    if len(word) < 4:
        return False
    return any(_same(word, t) for t in tokens)


def _same(a, b):
    """Cesky tvar tehoz slova: kuchyni~kuchyne, Alcin~Karla, akvaria~akvarium; ale home≠homepod (rozdil delky max 2)."""
    if len(a) < 4 or len(b) < 4 or abs(len(a) - len(b)) > 2:
        return False
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= max(3, min(len(a), len(b)) - 2)


def _full(words, toks):
    """Vsechna vyznamna slova jmena jsou v hlaseni (cele jmeno zarizeni/entity)."""
    sig = [t for t in toks if len(t) > 2 and not t.isdigit()]
    return bool(sig) and all(any(w == t or _same(w, t) for w in words) for t in sig)


def _toks(*xs):
    return set(" ".join(fold(x) for x in xs if x).split())


class Resolver:
    def __init__(self, g, aliases=None):
        self.g = g
        self.aliases = aliases or {}

    def types_and_symptoms(self, text):
        t = fold(text)
        types = [(d, c, lab) for rx, d, c, lab in TYPES if re.search(rx, t)]
        sym = [k for k, rx in SYMPTOMS if re.search(rx, t)]
        return types, sym, bool(re.search(NEW_RX, t))

    def _area_tokens(self, aid):
        a = (getattr(self.g, "area_full", {}) or {}).get(aid) or {}
        fl = (getattr(self.g, "floors", {}) or {}).get(a.get("floor_id")) or {}
        return (_toks(a.get("name") or self.g.areas.get(aid), *(a.get("aliases") or [])),
                _toks(fl.get("name"), *(fl.get("aliases") or [])))

    def score_entities(self, text, when_changed=None):
        """when_changed: mnozina entit, ktere zmenily stav v nahlasenem case."""
        g, words = self.g, words_of(text)
        types, sym, new = self.types_and_symptoms(text)
        explicit = set(re.findall(r"\b[a-z_]+\.[a-z0-9_]+\b", text.lower())) & set(g.states)
        now = time.time()
        out = {}
        for eid, st in g.states.items():
            e = g.entities.get(eid) or {}
            if e.get("disabled_by"):
                continue
            dev = g.device_of(eid) or {}
            dom = eid.split(".")[0]
            attrs = st.get("attributes") or {}
            sc, why = 0.0, []
            if eid in explicit:
                sc += 50; why.append("přesné id entity v hlášení")
            if words:
                aid = e.get("area_id") or dev.get("area_id")
                area_t, floor_t = self._area_tokens(aid) if aid else (set(), set())
                ent = (g.entries.get(e.get("config_entry_id")) or {}) if hasattr(g, "entries") else {}
                # slovo z mistnosti ve jmenu („Dita ovladač“ v oblasti Dita) se pocita jako mistnost, ne jako jmeno
                name_full = _toks(g.name(eid), e.get("name"), e.get("original_name"))
                devn_all = _toks(dev.get("name_by_user"), dev.get("name"))
                devn_full = _toks(dev.get("name_by_user") or dev.get("name"))  # zobrazovane jmeno (pro „cele jmeno“)
                name_t, devn_t = name_full - area_t, devn_all - area_t
                fields = [
                    (W_NAME, name_t, "název"),
                    (W_ALIAS, _toks(*(self.aliases.get(eid) or [])), "alias"),
                    (W_DEV, devn_t, "zařízení"),
                    (W_AREA, area_t, "místnost"),
                    (W_FLOOR, floor_t, "patro"),
                    (W_LABEL, _toks(*[((getattr(g, "labels", {}) or {}).get(l) or {}).get("name") for l in
                                     (e.get("labels") or []) + (dev.get("labels") or [])]), "štítek"),
                    (W_INTEG, _toks(ent.get("title"), e.get("platform"), ent.get("domain")), "integrace"),
                    (W_MODEL, _toks(dev.get("manufacturer"), dev.get("model"), dev.get("model_id")), "výrobce/model"),
                    (W_EID, _toks(eid.split(".", 1)[1].replace("_", " ")), "id entity"),
                ]
                matched = set()
                for w in words:
                    best = None
                    for wt, toks, lab in fields:
                        if toks and _hit(w, toks) and (best is None or wt > best[0]):
                            best = (wt, lab)
                    if best:
                        sc += best[0]; matched.add(best[1])
                if matched:
                    why.append("shoda: " + ", ".join(sorted(matched)))
                    full = [t for t in (devn_full, name_full) if t and (t - area_t) and _full(words, t)]
                    if full:  # cele jmeno v hlaseni; delsi shodne jmeno vaha vic („Homepod ovladač“ > „Homepod“)
                        sc += 1 + max(len([x for x in t if len(x) > 2]) for t in full); why.append("celé jméno v hlášení")
            dc = attrs.get("device_class") or e.get("device_class") or e.get("original_device_class")
            for doms, classes, lab in types:
                if dom in doms and (not classes or dc in classes or dom in ("light", "media_player", "climate", "cover", "lock",
                                                                           "vacuum", "camera", "automation", "script", "scene")):
                    sc += 2.5; why.append(f"typ: {lab}"); break
                if dc and dc in classes:
                    sc += 2.0; why.append(f"typ: {lab}"); break
            if sc <= 0:
                continue
            if e.get("platform") == "music_assistant" and re.search(r"radi|hudb|stanic|playlist|pisn|skladb", fold(text)):
                sc += 1; why.append("hudba přes Music Assistant")
            s = st.get("state")
            if "unavailable" in sym and (s == "unavailable" or (s == "unknown" and dom not in STATELESS)):
                sc += 2; why.append(f"stav je {s}")
            elif s == "unavailable":
                sc += 0.5
            if when_changed and eid in when_changed:
                sc += 2.5; why.append("v nahlášeném čase změnila stav")
            created = _ts(e.get("created_at")) or _ts(dev.get("created_at"))
            if created and now - created < 7 * 86400:
                sc += 2.0 if new else 0.5
                if new:
                    why.append("nově přidané")
            if dom in ("automation", "script", "scene") and not any(dom in d for d, _, _ in types):
                sc -= 3.0  # hlaseni o zarizeni: automatizace/skript jen kdyz je v textu zminena
            if e.get("entity_category"):
                sc -= 1.0
            if e.get("hidden_by"):
                sc -= 0.5
            if dev.get("entry_type") == "service":
                sc -= 2.0
            if sc > 0:
                out[eid] = (round(sc, 2), why)
        return out

    def resolve(self, text, when_changed=None, limit=6):
        g = self.g
        types, sym, new = self.types_and_symptoms(text)
        ents = self.score_entities(text, when_changed)
        groups = {}
        for eid, (sc, why) in ents.items():
            did = (g.entities.get(eid) or {}).get("device_id")
            key = did or "entity:" + eid
            gr = groups.setdefault(key, {"score": 0.0, "entities": [], "why": set()})
            gr["entities"].append((sc, eid))
            gr["why"] |= set(why)
        cands = []
        for key, gr in groups.items():
            gr["entities"].sort(key=lambda x: (-x[0], x[1]))
            top = gr["entities"][0][0]
            score = top + 0.25 * min(len(gr["entities"]) - 1, 4)
            if key.startswith("entity:"):
                eid = key[7:]
                cands.append({"kind": "entity", "id": eid, "name": g.name(eid), "area": g.area(eid), "score": round(score, 2),
                              "integration": (g.entities.get(eid) or {}).get("platform"), "entities": [eid],
                              "why": sorted(gr["why"])})
            else:
                d = g.devices.get(key) or {}
                cands.append({"kind": "device", "id": key, "name": g.dev_name(d), "area": g.areas.get(d.get("area_id")) or
                              g.area(gr["entities"][0][1]), "score": round(score, 2),
                              "integration": (g.entities.get(gr["entities"][0][1]) or {}).get("platform"),
                              "model": " ".join(x for x in (d.get("manufacturer"), d.get("model")) if x) or None,
                              "entities": [e for _, e in gr["entities"]][:8], "why": sorted(gr["why"])})
        # zarizeni bez povolenych entit (zakazana, nebo zatim bez entit) – hledana jen podle jmena, mistnosti a modelu
        words = words_of(text)
        for did, d in g.devices.items():
            if did in groups or not words or d.get("entry_type") == "service":
                continue
            area_t, floor_t = self._area_tokens(d.get("area_id")) if d.get("area_id") else (set(), set())
            fields = [(W_DEV, _toks(d.get("name_by_user"), d.get("name")), "zařízení"), (W_AREA, area_t, "místnost"),
                      (W_MODEL, _toks(d.get("manufacturer"), d.get("model")), "výrobce/model")]
            sc, matched = 0.0, set()
            for w in words:
                best = max(((wt, lab) for wt, toks, lab in fields if toks and _hit(w, toks)), default=None)
                if best:
                    sc += best[0]; matched.add(best[1])
            if "zařízení" not in matched:
                continue
            if _full(words, _toks(d.get("name_by_user") or d.get("name"))):
                sc += 2; matched.add("celé jméno")
            why = ["shoda: " + ", ".join(sorted(matched))] + (["zařízení je zakázané"] if d.get("disabled_by") else ["zařízení nemá povolené entity"])
            cands.append({"kind": "device", "id": did, "name": g.dev_name(d), "area": g.areas.get(d.get("area_id")), "score": round(sc, 2),
                          "integration": None, "model": " ".join(x for x in (d.get("manufacturer"), d.get("model")) if x) or None,
                          "entities": [], "why": why, "disabled": bool(d.get("disabled_by"))})
        cands.sort(key=lambda c: (-c["score"], c["name"] or ""))
        cands = cands[:limit]
        conf = "žádná"
        if cands:
            a = cands[0]["score"]
            b = cands[1]["score"] if len(cands) > 1 else 0
            if a >= 6 and (a - b >= 2 or a >= 1.6 * b):
                conf = "vysoká"
            elif (a >= 4 and (a - b >= 1 or a >= 1.3 * b)) or (a >= 3 and a >= 2 * b):
                conf = "střední"
            else:
                conf = "nízká"
        return {"confidence": conf, "candidates": cands, "types": [t[2] for t in types], "symptoms": sym, "new": new}

    def subject_entities(self, cand, text=""):
        """Entity zvoleneho kandidata pro sber dukazu: nejdrive ty, ktere sedi na popis, pak hlavni (ne diagnosticke)."""
        g = self.g
        if cand["kind"] == "entity":
            return [cand["id"]]
        scored = self.score_entities(text) if text else {}
        allx = g.device_entities(cand["id"])
        prim = [x for x in allx if not (g.entities.get(x) or {}).get("entity_category") and x in g.states]
        rest = [x for x in allx if x not in prim and x in g.states]
        prim.sort(key=lambda x: (-(scored.get(x) or (0,))[0], x))
        return (prim + rest)[:6]


def _ts(v):
    if not v:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        import datetime as dt
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def load_aliases(g):
    """Aliasy entit (nastavene pro hlasoveho asistenta) – jen pri hlaseni, jednim dotazem."""
    try:
        from . import core, probes
        from .wsclient import HAWS
        ws = HAWS(core.ws_url(), probes.cfg()["token"], 40)
        try:
            ids = [e for e in g.entities if e in g.states][:3000]
            res = ws.call("config/entity_registry/get_entries", {"entity_ids": ids}) or {}
        finally:
            ws.close()
        return {k: v.get("aliases") for k, v in res.items() if isinstance(v, dict) and v.get("aliases")}
    except Exception:
        return {}


def changed_in_window(eids, when):
    """Ktere z kandidatnich entit zmenily stav v nahlasenem okne (jeden dotaz do historie)."""
    if not when or not eids:
        return set()
    import datetime as dt
    from . import context
    s, e = when[0] - dt.timedelta(minutes=10), when[1] + dt.timedelta(minutes=5)
    h = context.history_window(list(eids)[:80], s, e)
    out = set()
    for k, seq in (h.items() if isinstance(h, dict) else []):
        if isinstance(seq, list) and len(seq) > 1:
            out.add(k)
    return out


def resolve_report(g, text, when=None, pinned=None):
    """Hlavni vstup: vrati (entity pro dukazy, vysledek rozpoznani)."""
    r = Resolver(g, load_aliases(g))
    if pinned:
        kind, pid = pinned.get("kind"), pinned.get("id")
        if kind == "entity" and pid in g.states:
            c = {"kind": "entity", "id": pid, "name": g.name(pid), "entities": [pid]}
        elif kind == "device" and pid in g.devices:
            c = {"kind": "device", "id": pid, "name": g.dev_name(g.devices[pid])}
        else:
            c = None
        if c:
            return r.subject_entities(c, text), {"confidence": "potvrzeno", "chosen": c, "candidates": [], "pinned": True}
    first = r.resolve(text)
    if when and first["candidates"]:
        pool = [e for c in first["candidates"] for e in c["entities"]]
        pool += [eid for eid, _ in sorted(r.score_entities(text).items(), key=lambda x: -x[1][0])[:40]]
        ch = changed_in_window(dict.fromkeys(pool), when)
        res = r.resolve(text, ch) if ch else first
    else:
        res = first
    if res["confidence"] in ("vysoká", "střední") and res["candidates"]:
        res["chosen"] = res["candidates"][0]
        return r.subject_entities(res["chosen"], text), res
    return [], res


def match_addon(g, text):
    """Aplikace (doplnek), jejiz cele jmeno je v hlaseni („Music Assistant spadl“, „Zigbee2MQTT nejde“)."""
    words = [w for w in fold(text).split() if len(w) > 1]
    best = None
    for a in getattr(g, "addons", []) or []:
        toks = _toks(a.get("name")) - {"server", "beta", "addon", "add", "on", "broker", "app", "dev", "edge", "for", "home", "assistant"}
        if toks and _full(words, toks) and (best is None or len(toks) > best[0]):
            best = (len(toks), a.get("slug"))
    return best[1] if best else None
