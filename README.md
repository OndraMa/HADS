# HADS – Home Assistant diagnostika a opravy

Vlastní nástroje pro Home Assistant OS (Raspberry Pi 4). Všechno je přímo tady v hlavní větvi – nic se nemusí hledat v pull requestech.

## Aktuální projekty

| Složka | Poslední verze | Co to je | Instalátor |
|---|---|---|---|
| **[HADS](HADS/)** | **1.7.3** | Diagnostický „první důstojník“: nálezy, případy, příčiny, opravy po schválení, Claude | [HADS_install_1.7.3.sh](HADS/KE_STAZENI/HADS_install_1.7.3.sh) |
| **[HEDS](HEDS/)** | **1.4.2** | Home Energy Diagnostic Suite – kalibrace a diagnostika elektroměru | [HEDS_update_1.4.2.sh](HEDS/VERZE/1.4.2/HEDS_update_1.4.2.sh) |

Instalace: soubor nahraj do `/config`, v terminálu HAOS spusť `bash /config/<soubor>.sh --install`, pak v obchodě s aplikacemi
zkontroluj aktualizace a nainstaluj/aktualizuj. Podrobnosti v README každé složky.

### HADS – rychlá navigace
- [Zdrojový kód](HADS/hads_new/app/hads/) · [testy](HADS/hads_new/tests/) · [uživatelská dokumentace](HADS/hads_new/README_CS.md)
- [Všechny instalátory 0.1.0 – 1.7.3](HADS/KE_STAZENI/) · [historie verzí](HADS/HISTORIE.md)
- [Pokyny pro vývoj v Claude Code](HADS/CLAUDE.md) · [sestavení instalátoru](HADS/nastroje/build.sh) · [replay na skutečných datech](HADS/nastroje/replay/)

### HEDS – rychlá navigace
- [Přehled](HEDS/README.md) · [dokumentace a revize](HEDS/DOKUMENTACE.md) · [verze 1.4.2](HEDS/VERZE/1.4.2/) · [verze 1.4.1](HEDS/VERZE/1.4.1/) · [testy](HEDS/testy/)

## Archiv starších řad (už se nevyvíjí)

| Složka | Poslední verze | Obsah |
|---|---|---|
| [Hads Next](Hads%20Next/) | 1.0.0-rc10 (kandidát) | Balíky, zdroje, návody, historie větví a [PR #4–19](Hads%20Next/PR/README.md) |
| [Hads Hermess](Hads%20Hermess/) | 2.0.0-rc3 | Instalátor, zdroje, český manuál |
| [Hads 2](Hads%202/) | 4.x archiv | Starší HADS 4.x a [PR #1–3](Hads%202/PR/README.md) |

Obsah všech starých pull requestů a větví je zachovaný v těchto složkách (adresáře `PR/` a `HISTORIE/`), proto jsou staré PR uzavřené.
