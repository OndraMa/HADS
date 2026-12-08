# HEDS 1.4.2

HEDS = Home Energy Diagnostic Suite. Porovnává fyzický elektroměr s měřením
proudových cívek v Home Assistantu a počítá korekční koeficient
(fyzický Δ / raw Δ), který se převezme do HA helperů.

## Změny 1.4.2
- Mezery mezi Zigbee reporty do `hold_max_gap_seconds` (výchozí 1800 s) se integrují
  s posledním hlášeným výkonem. Delší mezery (výpadky) se dál vynechají.
- Intervaly zapsané před 1.4.2 se pro koeficient z výkonu přepočítají podle pokrytí
  (`legacy_coverage_correction`), protože energie z odmítnutých mezer v nich chybí.
- RAW a výkon se porovnávají na stejných intervalech.
- Aktivní koeficient se počítá jen z RAW (`power_blend_enabled: false`). Výkon slouží
  jako nezávislá kontrola. Blend 2/3 RAW + 1/3 výkon jde zapnout.
- `approval_reason` uvádí i blokaci kvůli rozporu s výkonem.
- HA helpery obnovuje vlákno každých `publish_seconds` (výchozí 60 s) a zapisuje jen změny.
  `GET /api/status` už do HA nic nezapisuje.
- Hodnoty se omezí na min/max helperů; UI escapuje poznámky.
- `sensor.heds_integrace_vykonu`: `state_class: total_increasing`.

Entity, `/data`, kalibrační body i HA bridge jsou beze změny.
