# HEDS 1.4.1 – Power confidence

Cíl: dva výkonové intervaly nesmí stačit k diagnóze „raw energie a výkon si odporují“.

Power confidence:
- NONE: 0 intervalů
- LOW: >0, ale méně než podmínky MEDIUM
- MEDIUM: >=3 intervaly a >=50 kWh
- HIGH: >=5 intervalů a >=100 kWh

Rolling power factor se počítá z posledních `power_rolling_intervals` (výchozí 5)
validních power intervalů.

Dokud je power confidence NONE nebo LOW, `suggested_factor` vychází pouze
z rolling RAW koeficientu. Power se může přidat až při MEDIUM/HIGH a shodě
s RAW v toleranci `power_consistency_tolerance`.

Při MEDIUM/HIGH rozporu je `factor_approved=false`, aby HEDS automaticky
nepřepsal aktivní faktor při potvrzeném konfliktu dvou nezávislých metod.
