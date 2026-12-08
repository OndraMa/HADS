# HEDS 1.4.1

HEDS 1.4.1 opravuje interpretaci výkonového koeficientu.

## Power confidence
- `none`: 0 validních výkonových intervalů
- `low`: výkonová data existují, ale nesplňují MEDIUM
- `medium`: >= 3 validní výkonové intervaly a >= 50 kWh fyzické spotřeby
- `high`: >= 5 validních výkonových intervalů a >= 100 kWh fyzické spotřeby

## Kalibrace
- Power confidence `none/low` nesmí ovlivnit aktivní kalibrační koeficient.
- Při `medium/high` se power může zapojit jen pokud souhlasí s rolling RAW koeficientem
  v toleranci `power_consistency_tolerance` (výchozí 0.01).
- Při shodě se použije konzervativní blend: 2/3 RAW + 1/3 power.
- Při důvěryhodném rozporu se nový koeficient automaticky neschválí.
- Power trend používá posledních 5 validních výkonových intervalů.

HEDS 1.4 power-quality validace a reset detection zůstávají zachovány.
`/data`, kalibrační body a Home Assistant bridge jsou kompatibilní.
