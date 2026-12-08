# Index dokumentace HEDS

## 1.4.2 (aktuální)
- [README – změny 1.4.2](VERZE/1.4.2/zdroj/heds/README.md)
- [DOCS – jak HEDS počítá koeficient a kontrolu výkonem](VERZE/1.4.2/zdroj/heds/DOCS.md)
- [config.yaml – volby a schéma](VERZE/1.4.2/zdroj/heds/config.yaml)
- [heds_bridge.yaml – helpery a template senzory](VERZE/1.4.2/zdroj/heds/heds_bridge.yaml)

## 1.4.1
- [README](VERZE/1.4.1/zdroj/heds/README.md) · [DOCS](VERZE/1.4.1/zdroj/heds/DOCS.md)

## Revize 1.4.1 → 1.4.2 (2. 12. 2026)

| # | Nález v 1.4.1 | Oprava v 1.4.2 |
|---|---|---|
| 1 | Mezery > `max_fresh_gap_seconds` (120 s) se do výkonu nepočítaly vůbec, proto výkon vycházel o 1–2 % níž a hlásil se falešný rozpor | Mezery do `hold_max_gap_seconds` (1800 s) se počítají s posledním výkonem; staré intervaly se přepočítají podle pokrytí (`legacy_coverage_correction`) |
| 2 | Raw a výkon se srovnávaly na různých intervalech | Srovnání na stejných intervalech (`raw_factor_same_intervals`) |
| 3 | Do koeficientu se přimíchávala 1/3 z výkonu | Koeficient jen z raw; blend volitelně (`power_blend_enabled`) |
| 4 | Blokace kvůli rozporu se ukládala jako `approval_reason = "approved"` | Důvod `power_conflict …` |
| 5 | Helpery se zapisovaly jen při `GET /api/status` | Vlákno `publisher` každých `publish_seconds`, zapisuje jen změny; `GET` je read-only |
| 6 | Poznámka v UI přes `innerHTML` bez escapování (ingress = stejný origin jako HA) | Escapování |
| 7 | Hodnoty mimo min/max helperů shodily zápis | Omezení na rozsah helperů |
| 8 | `sensor.heds_integrace_vykonu` `state_class: total` klesal po resetu | `total_increasing` |

Výsledek na živých datech: diagnóza `device_measurement_or_common_scaling` (cívky měří zhruba o 3 % méně), koeficient 1.0339 schválen.
