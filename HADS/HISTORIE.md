# HADS – historie verzí

Řada „HADS (nový základ)“, slug aplikace `hads_new`. Vývoj 25. 11. – 8. 12. 2026. Všechny instalátory jsou v [KE_STAZENI](KE_STAZENI/)
(kontrolní součty v `SHA256SUMS`). U nejstarších verzí nejsou podrobné poznámky k vydání uložené – je uveden jen milník.

| Verze | Datum | Hlavní změny |
|---|---|---|
| 0.1.0 (F0) | 25. 11. | Kontrola připravenosti prostředí (ZIP) |
| 0.2.0 (F1) | 25. 11. | Nový základ: čistý Python bez závislostí, Supervisor + Core API, sběr ze zdrojů (ZIP) |
| 0.2.1 – 0.4.1 | 25. 11. | První instalátory `.sh`, testy nástrojů s výpisem skutečné odezvy |
| 1.0.0 | 25. 11. | Nálezy → případy → návrhy → schválení → provedení se zálohou HABS → ověření; Claude API s měsíčním limitem |
| 1.1.0 – 1.2.4 | 26.–27. 11. | Katalog oprav (ZHA, registr, integrace, aplikace), MCP klienti (HA-MCP, nativní MCP), Music Assistant |
| 1.3.0 – 1.4.9 | 27.–28. 11. | Evidence návratu závad podle skutečných událostí, automatické zavírání vyřešených případů, Automation Inspector, HADocs, HEDS, HABS, export TXT |
| 1.5.0 | 28. 11. | Obecné akce (`ha_service`, `ws_admin`, `options_flow`, `repair_fix_flow`, `supervisor_suggestion`, `logger_debug`, `recorder_purge_entities`) |
| 1.5.1 | 28. 11. | Chat s Claudem u každého případu, doporučená nastavení (HA-MCP, nativní MCP, Spook, System Monitor) |
| 1.5.2 – 1.5.3 | 28.–30. 11. | Plná záloha Supervisoru na pozadí (`backup_full`), znovuotevření případů, náhled změn |
| 1.5.4 | 2. 12. | Hlášení o hudbě: všechny hrající přehrávače, výpadek přehrávače, `automation_create` (pojistná automatizace) |
| 1.6.0 | 2. 12. | **Univerzální rozpoznání zařízení z hlášení** (`resolver.py`), výběr zařízení v UI, Claude jako rozhodčí, časová osa pro jakékoli zařízení |
| 1.6.1 | 3. 12. | Proč plná záloha nevznikla (log Supervisoru, místo, úlohy), srozumitelné hlášení chybějící integrace HA-MCP File & YAML Tools |
| 1.6.2 | 3. 12. | HA 2026.12: více chyb z konfiguračního API najednou |
| 1.6.3 | 3. 12. | Spojení se Supervisorem přes Unix socket (`deprecated_tcp_api_request`), obsazení disku před zálohou, opravy ověřování |
| 1.7.0 | 3. 12. | **Stabilizace na skutečných datech** (replay snímku HA): vypnuté zařízení = jeden nález, jednorázové důležité chyby z logu, osiřelé entity, filtry Inspectoru a HADocs, přepočet otevřených případů po aktualizaci |
| 1.7.1 | 8. 12. | Souhrnné nálezy už nehlásí falešný „návrat“, zastaralé pokusy o zálohu bez „Zkusit znovu“ |
| 1.7.2 | 11. 12. | Jedna nefunkční integrace = jeden nález (iCloud 5 → 1), MA 502 při restartu HA jako informativní, Tailscale adresy, test Inspectoru bez falešné neshody |
| 1.7.3 | 11. 12. | Hromadné přiřazení oblastí zařízením s odvozením (ZHA kanály, názvy entit), záloha: důvod podle místa i bez logu, sken `/share` jen pro čtení |

Podrobné poznámky od 1.5.4 jsou v [hads_new/README_CS.md](hads_new/README_CS.md).
