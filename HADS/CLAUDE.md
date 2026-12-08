# HADS – pokyny pro vývoj (Claude Code)

Aplikace (add-on) pro Home Assistant OS. Vlastník: Ondřej. Komunikace i UI **česky**; přesné technické názvy, entity a příkazy anglicky.
Cílový hardware: Raspberry Pi 4, 2 GB RAM, HAOS (aarch64). Kód: čistý Python 3.12 (stdlib, žádné závislosti), Alpine image.

## Cíl produktu (zadání vlastníka)
1. Uživatel nahlásí příznak nebo HADS sám najde nález → HADS pozná, o které zařízení/entitu jde (i nově přidané).
2. Sebere důkazy ze všech nástrojů (orchestr) → určí kořenovou příčinu (vzorce bez AI, volitelně Claude s webem).
3. Navrhne opravu z katalogu → uživatel **Schválí / Zamítne / Udělá ručně** → HADS provede se zálohou (HABS u rizikových) a snímkem
   → ověří opravu i funkčně → zpráva → sleduje návrat (24 h, u občasných závad 7 dní).
4. Odliší důležité od šumu; žádné zaplavování hláškami z logu; falešné „vyřešeno/nevyřešeno/vrátilo se“ je chyba.
5. Univerzální: nový typ problému nemá vyžadovat novou verzi (obecné akce, resolver, Claude, chat u případu).
6. Šetrný k Pi: vše sekvenčně, Claude jen na pokyn nebo u vážných nálezů, jedna oprava naráz.

## Neporušitelná pravidla
- **Bez schválení uživatele se nic nemění.** Jediná zapisovací cesta je `writer.py` (allowlisty `SUP_ALLOW`, `CORE_ALLOW`,
  `DELETE_ALLOW`, služby přes `service_generic`) + audit. Nové zápisy = nový záznam v allowlistu, nikdy obejití.
- Čtecí klienti (`wsclient.READ_ONLY`, `mcp.py` jen nástroje označené jako čtecí) zápis odmítnou – tak to musí zůstat.
- HADS nikdy nezadává hesla ani 2FA kódy; tokeny a tajné cesty se maskují (`logsum.mask`) v logu, auditu, exportu i v datech pro Claude.
- Zakázané domény služeb (`generic.SERVICE_DENY_DOMAINS`: zámky, alarmy, sirény, kryty, shell, notify…) se nevolají nikdy.
- Router, IP rezervace, Wi-Fi a zařízení mimo HA řeší uživatel sám – HADS dává diagnózu a ruční kroky.
- Snímky skutečného HA (`nastroje/replay/ha_snapshot.json`) obsahují soukromá data → nikdy necommitovat (repozitář je veřejný).

## Architektura (`hads_new/app/hads/`)
| Modul | Účel |
|---|---|
| `main.py` | HTTP server (ingress 8099), API `/api/*`, plánovač kontrol, migrace po změně verze |
| `collector.py` → `probes.py`, `core.py`, `addons.py`, `providers.py` | Jeden sběh dat (Supervisor, Core, WS, aplikace, nástroje) |
| `findings.py`, `sources.py` | Deterministické nálezy (bez AI); `store.py` je eviduje jako incidenty (otevřený / neprojevuje se, návraty) |
| `engine.py` | Případy: založení (hlášení / nález), důkazy, příčiny, návrhy, provedení, ověření, auto-zavírání, sledování návratu |
| `resolver.py` | Univerzální rozpoznání zařízení z hlášení (jména, aliasy, oblasti, patra, štítky, typ, příznak, čas) |
| `context.py` | Graf domácnosti (`Graph`), sběr důkazů, historie/logbook v okně, log Core a aplikací v čase |
| `patterns.py` | Katalog známých příčin → hypotézy `H(cause, confidence, because, proposals, manual, verify)` |
| `actions.py`, `generic.py` | Katalog oprav (`CATALOG`): validate → preview → snapshot → execute → verify → rollback |
| `writer.py` | Jediný zápis (allowlist + audit); `suptransport.py` = Supervisor přes Unix socket s návratem na TCP |
| `ai.py` | Claude (Messages API, web search, cache), chat u případu, výběr zařízení při nejistotě; měsíční limit |
| `selftest.py`, `recommend.py` | Skutečné testy nástrojů (volají funkce, ukazují odezvu), doporučená nastavení |
| `ui.py` | Celé UI (jeden HTML/JS řetězec), `export.py` TXT export (jen čtení) |

## Konvence
- Nová akce: třída v `generic.py`/`actions.py` s `id`, `label`, `risk`, `tool`, `doc` (jde do katalogu pro Claude), `validate` s kontrolou
  parametrů, `preview`, `snapshot`, `execute` (jen přes `writer`), `verify` (znovu přečíst skutečný stav), `rollback`.
- Akce, po kterých entita záměrně zmizí/nehlásí stav, patří do `engine.NO_STATE_CHECK`.
- Domény se stavem `unknown` jako normálním (tlačítka, události, scény) – `STATELESS` v `engine.py`, `sources.py`, `resolver.py`.
- Nový nález: klíč `prefix:…`, mapování zdroje v `findings.SOURCE_OF`, rychlé zavírání u autoritativních zdrojů v `engine.FAST_PREFIX`.
- Texty pro uživatele česky, věcně, bez surových hlášek z logu bez vysvětlení.
- Verze je na dvou místech: `hads_new/config.yaml` a `hads_new/app/hads/__init__.py`; poznámky do `hads_new/README_CS.md` a `HISTORIE.md`.

## Testy a ověření
```sh
cd HADS/hads_new/app && python3 -m pytest -q ../tests        # unit + integrační (falešný Supervisor/Core/WS v test_f1.py, test_v1.py)
cd HADS/nastroje/replay && HADS_SNAPSHOT=… python3 replay.py   # celá kontrola proti snímku skutečného HA
python3 reports.py                                             # rozpoznání zařízení na reálném registru
sh HADS/nastroje/build.sh                                      # instalátor + zkušební instalace
```
Před vydáním: všechny testy zelené, replay bez „VALIDACE SELHALA“ a bez výjimek, UI bez JS chyb (`node --check` na skript z `ui.PAGE`).
Lekce z vývoje: testy proti vlastnoručně psaným falešným datům nestačí – skutečné chování HA (stavy `unknown`, úklid úloh Supervisoru,
restart HA, Supervisor 2026.12) se ukázalo až na replay snímku. Nové vzorce vždy ověř i na replay.

## Prostředí uživatele (pro kontext, ověřuj aktuální stav)
HAOS na RPi 4 / 2 GB, Core 2026.12, Supervisor 2026.12, OS 18.5; ZHA (~37 zařízení), Music Assistant beta (HomePod přes AirPlay),
ha-mcp 9.4 (režim vyhledávání nástrojů, proxy `ha_call_read_tool`…), nativní MCP server, Spook, Watchman, ZHA Toolkit,
Automation Inspector, HADocs, HAGHS, HEDS a HABS (vlastní aplikace vlastníka), Tailscale. Marketplace místo HACS.
Claude model v HADS: `claude-sonnet-5-5`, limit 5 USD/měsíc.
