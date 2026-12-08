# Replay – HADS proti skutečným datům HA

Falešný Supervisor + Core REST + WebSocket naplněný **snímkem skutečného HA**. Spustí celou kontrolu HADS, z každého nálezu postaví případ,
zvaliduje každý návrh a vypíše podezřelé výsledky. Tím se chyby najdou dřív, než se dostanou do instalace.

1. Snímek: v prohlížeči na HA spusť [`snapshot.js`](snapshot.js) (doplň cestu ingress HADS) a výsledek ulož jako `ha_snapshot.json` sem.
   **Snímek obsahuje soukromá data (jména, adresy, účty) – je v `.gitignore`, nikdy ho necommituj.**
2. `python3 replay.py` – kontrola, nálezy, případy, validace návrhů.
3. `python3 reports.py` – rozpoznání zařízení z hlášení (`reports.json`, vzor `reports.example.json`).

Jiné umístění snímku: `HADS_SNAPSHOT=/cesta/snapshot.json python3 replay.py`.
