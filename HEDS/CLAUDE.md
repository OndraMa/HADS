# HEDS – pokyny pro práci v Claude Code

- Komunikace a UI česky; názvy entit, příkazy a termíny přesně, anglicky.
- Názvy nezaměňovat: HEDS = energie/elektroměr, HABS = záloha, HADS = diagnostika, HAOS = systém.
- Aktivní zdroj je v `VERZE/<nejnovější>/zdroj/heds/`. Novou verzi zakládej jako novou složku `VERZE/<x.y.z>/` (kopie předchozí + změny), starší verze neměň.
- Všechny entity a ID helperů musí zůstat beze změny (viz README, tabulka Entity). Data v `/data` (calibrations.json, power_integration.json) musí zůstat kompatibilní.
- `GET /api/status` čte HADS – rozhraní měnit jen zpětně kompatibilně.
- Dodávka uživateli: jeden `.sh` instalátor (heredocy všech souborů, záloha, `py_compile`, `ha core check`, obnova zálohy při chybě) + zdrojový ZIP + `SHA256SUMS`.
- Před dodáním spusť `python3 -m unittest discover -s HEDS/testy -v` a ověř, že se vygenerovaný instalátor rozbalí na stejné soubory jako zdroj.
- Nic na živém HAOS neměnit bez výslovného schválení uživatele.
