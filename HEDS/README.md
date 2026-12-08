# HEDS — Home Energy Diagnostic Suite

Aplikace pro Home Assistant OS, která porovnává fyzický elektroměr s měřením proudových cívek
(3 fáze, Zemismart) v Home Assistantu. Z ručně zapsaných fyzických odečtů spočítá korekční
koeficient (fyzický Δ / raw Δ) a po schválení ho zapíše do HA helperů, takže korigovaná energie
v HA odpovídá elektroměru. Integrace výkonu (`sensor.vykon_celkem`) slouží jako nezávislá kontrola.

> Názvy: **HEDS** = energie (elektroměr) · **HABS** = záloha · **HADS** = diagnostika · **HAOS** = systém.

## Verze

| Verze | Stav | Obsah |
|---|---|---|
| **[1.4.2](VERZE/1.4.2/)** | **aktuální**, nainstalováno 2. 12. 2026 | Revize: držené mezery, srovnání na stejných intervalech, koeficient jen z raw, pravidelný publish, opravy UI. [Instalátor](VERZE/1.4.2/HEDS_update_1.4.2.sh) · [zdroj](VERZE/1.4.2/zdroj/heds/) · [SHA-256](VERZE/1.4.2/SHA256SUMS) |
| [1.4.1](VERZE/1.4.1/) | předchozí | Power confidence. Původní kód od jiného AI asistenta. [Instalátor](VERZE/1.4.1/HEDS_update_1.4.1.sh) · [zdroj](VERZE/1.4.1/zdroj/heds/) |

Starší verze (1.1.1 ze srpna 2026 až 1.4.0) nebyly při přesunu k dispozici. Jejich zdroje se doplní do `VERZE/`, pokud se najdou.

## Instalace

1. Nahraj `HEDS_update_<verze>.sh` do `/config`.
2. V terminálu HAOS spusť `bash /config/HEDS_update_<verze>.sh` a potvrď kódem (`HEDS142`).
3. Nastavení → Aplikace → HEDS → Zkontrolovat aktualizace → Aktualizovat. Pak restartuj Home Assistant (načte `/config/packages/heds_bridge.yaml`).

Instalátor zálohuje `/addons/heds` i `heds_bridge.yaml` do `/config/heds_source_backup_<čas>` a při chybě kontroly je vrátí. Data v `/data` (kalibrační body, integrace výkonu) zůstávají.

## Entity (neměnit)

| Účel | Entita |
|---|---|
| Raw energie z cívek | `sensor.elektromer_souhrn_dodavky` |
| Výkon | `sensor.vykon_celkem` |
| Fyzický odečet / tlačítko | `input_number.elektromer_fyzicky_odecet` · `input_button.elektromer_kalibrovat` |
| Aktivní koeficient a kotva | `input_number.elektromer_aktivni_koeficient` · `input_number.elektromer_kalibrace_fyzicky` · `input_number.elektromer_kalibrace_raw` |
| Most do HA | `input_number.heds_*_data`, `input_text.heds_*_data` → template `sensor.heds_*` |
| API pro HADS | `GET /api/status` na `local-heds:8100` (jen čtení), `POST/DELETE /api/calibrations` |

Otevřený bod: volba `corrected_energy_entity` je z původní instalace `sensor.elektromer_kwh_srovnane` (raw + pevný posun, bez koeficientu). Správně má být `sensor.elektromer_kwh_kalibrovany`, po ověření v HA.

## Testy

```
python3 -m unittest discover -s HEDS/testy -v
```

Testy běží bez Home Assistantu na reálných kalibračních intervalech ([data](testy/data_kalibrace.py)). Ověřují, že 1.4.1 dává falešný rozpor a 1.4.2 shodu (koeficient 1.033949, výkon 1.024263), dále schválení a zápis helperů, držené mezery, read-only `GET` a escapování UI.

[Dokumentace](DOKUMENTACE.md) · [původ souborů](PUVOD.json) · [hlavní přehled](../README.md)
