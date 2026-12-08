# HADS (nový základ) – aktuální řada

**Poslední verze: 1.7.1** · aplikace (add-on) pro Home Assistant OS, slug `hads_new` · čistý Python 3.12 bez závislostí · UI česky.

Diagnostický „první důstojník“: zjistí nebo převezme hlášení závady, sebere důkazy ze všech nainstalovaných nástrojů (Supervisor, Core,
WebSocket, HA-MCP, nativní MCP, Spook, Watchman, ZHA/ZHA Toolkit, Automation Inspector, HADocs, HAGHS, Music Assistant, HEDS, HABS),
určí příčinu, navrhne opravu z katalogu a **po schválení** ji provede se zálohou, snímkem a ověřením.

## Instalace
1. Stáhni [instalátor 1.7.1](KE_STAZENI/HADS_install_1.7.1.sh) a nahraj ho do `/config`.
2. V terminálu HAOS: `bash /config/HADS_install_1.7.1.sh --install`
3. Nastavení → Aplikace → Obchod → ⋮ → Zkontrolovat aktualizace → HADS → Instalovat / Aktualizovat.

## Obsah složky
| Cesta | Co obsahuje |
|---|---|
| [hads_new/](hads_new/) | Zdrojový kód aplikace (`app/hads/`), testy (`tests/`), `config.yaml`, `Dockerfile`, [uživatelská dokumentace](hads_new/README_CS.md) |
| [KE_STAZENI/](KE_STAZENI/) | Všechny instalátory 0.1.0 – 1.7.1 a [SHA256SUMS](KE_STAZENI/SHA256SUMS) |
| [nastroje/build.sh](nastroje/build.sh) | Sestavení instalátoru z `hads_new/` (verze z `config.yaml`) včetně zkušební instalace |
| [nastroje/replay/](nastroje/replay/) | Spuštění HADS proti snímku skutečného HA (bez soukromých dat v repozitáři) |
| [HISTORIE.md](HISTORIE.md) | Přehled verzí |
| [CLAUDE.md](CLAUDE.md) | Pokyny pro vývoj v Claude Code (architektura, pravidla, testy) |

## Vývoj
```sh
cd HADS/hads_new/app && python3 -m pytest -q ../tests   # testy
sh HADS/nastroje/build.sh                               # instalátor do KE_STAZENI/
```

[Hlavní přehled repozitáře](../README.md)
