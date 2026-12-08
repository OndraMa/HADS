# HEDS 1.4.2

## Jak to funguje
1. Zapíšeš fyzický stav elektroměru (`input_number.elektromer_fyzicky_odecet`)
   a stiskneš `input_button.elektromer_kalibrovat`, nebo ho uložíš v UI.
2. HEDS uloží bod: fyzický stav, raw stav cívek a integraci výkonu.
3. Koeficient = součet fyzických Δ / součet raw Δ za posledních `rolling_intervals`
   intervalů (každý aspoň `min_interval_kwh`).
4. Při důvěře medium/high, rozsahu `factor_min`–`factor_max` a bez rozporu s výkonem
   zapíše koeficient a kotvu do `input_number.elektromer_aktivni_koeficient`,
   `..._kalibrace_fyzicky` a `..._kalibrace_raw`.

## Výkon jako kontrola
- Integruje `power_entity` mezi reporty, mezery do `max_fresh_gap_seconds` lichoběžníkem,
  mezery do `hold_max_gap_seconds` posledním výkonem.
- Kvalita intervalu: běh HEDS ≥ `power_runtime_min_pct`, pokrytí ≥ `power_quality_good_pct`.
- Důvěra výkonu: medium ≥ 3 intervaly a 50 kWh, high ≥ 5 intervalů a 100 kWh.
- Rozpor = |raw − výkon| > `power_consistency_tolerance` na stejných intervalech.
  Pokud `power_conflict_blocks_approval`, nový koeficient se neschválí.
- `device_measurement_or_common_scaling`: obě metody se shodují a obě se liší od 1,
  tedy odchylka měření cívek/zařízení. To je přesně případ, který koeficient opravuje.
