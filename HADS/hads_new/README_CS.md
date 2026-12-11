# HADS 1.7.3

Diagnostický první důstojník pro Home Assistant OS (Raspberry Pi 4, 2 GB). Čistý Python bez závislostí.

## Jak to funguje
1. **Kontrola** (každých `interval_min` minut a tlačítkem) čte Supervisor (včetně jeho vlastních hlášení a návrhů oprav), Core,
   WebSocket, MCP, aplikace a nástroje a vytváří **Nálezy**. Kontrola statistik recorderu běží nejvýš jednou za 6 h.
2. **Případ** vzniká z tvého hlášení, tlačítkem „Vyšetřit“ u nálezu, nebo automaticky u vážných nálezů.
3. HADS **rozpozná, o které zařízení jde** (viz níže), dohledá entitu → zařízení → integraci → aplikaci a sebere důkazy (stavy, historie, logbook, systémový log, trace automatizací,
   ZHA, diagnostika integrace, nástroje, protokoly aplikací).
4. **Příčina**: známé vzorce (bez AI) + volitelně **Claude** s vyhledáváním na webu.
5. **Chat s Claudem u každého případu**: napiš, co víš („senzor nepotřebuju“, „zařízení je vypnuté záměrně“) nebo se zeptej proč a co dál.
   Claude odpoví, zapamatuje si tvou informaci k případu a může navrhnout opravu. Max. 12 zpráv na případ, cena u každé odpovědi,
   důkazy případu se ukládají do cache (další zprávy jsou levnější).
6. **Návrhy oprav**: jen z katalogu HADS – konkrétní akce + **obecné akce** (viz níže), takže nový typ problému nepotřebuje novou verzi.
7. Ty rozhodneš: **Schválit / Zamítnout / Udělám ručně** (omyl jde vrátit). Tlačítko **Náhled změny** ukáže předem, co přesně se změní
   (u automatizací a skriptů rozdíl konfigurace, u registru staré a nové hodnoty). Bez schválení HADS nic nemění.
8. **Provedení**: záloha (u rizikových), snímek původního stavu, provedení, ověření opravy znovu přečtením stavu, funkční ověření, zpráva, vrácení.
9. **Sledování** návratu (24 h, u občasných závad 7 dní) a oznámení v HA. Vše je v auditu (Historie).

## Rozpoznání zařízení z hlášení (univerzální)
Nic není napevno pro konkrétní zařízení – HADS čte registry HA v okamžiku hlášení, takže zařízení přidané zítra funguje stejně jako staré.
Hledá podle: názvu entity, **aliasů** (hlasový asistent), názvu zařízení, místnosti a jejích aliasů, patra, štítků, integrace, výrobce a modelu;
z popisu pozná **typ** (světlo, zásuvka, teploměr, rolety, rádio, telefon, displej…) a **příznak** (nedostupné, nemění se, samo se vyplo…)
a porovná ho se skutečným stavem; když je v hlášení čas, upřednostní zařízení, které tehdy změnilo stav; „nové“ zařízení podle data přidání.
Rozumí českým tvarům (v kuchyni, Karlin iPhone, u akvária) a pozná i zakázaná zařízení.
- Jistý výsledek → vyšetří rovnou. Nejistý → Claude vybere z kandidátů (levné volání bez webu, jen když je Claude zapnutý),
  jinak ukáže **kandidáty s důvody** a pole pro hledání. Jedním kliknutím vybereš správné zařízení a HADS vyšetří znovu jen to.
- U každého zařízení navíc: všechny jeho entity (baterie, signál…), související automatizace/skripty/scény, log Core jeho integrace
  a log aplikace, která integraci obsluhuje (Zigbee2MQTT, Matter Server, ESPHome, Music Assistant…).
- **Časová osa pro jakékoli zařízení**: co se v nahlášenou dobu stalo a kdo to způsobil – výpadek komunikace (jak dlouho), restart HA,
  automatizace/skript/uživatel, změna bez příkazu z HA (zařízení samo, aplikace výrobce, Apple Domácnost), nebo že se v HA nic nezměnilo.

## Obecné akce (univerzální katalog)
| Akce | Co umí | Pojistky |
|---|---|---|
| `ha_service` | služby HA z povoleného seznamu (reload, update_entity, světla/spínače, pomocníci, logger, ZHA Toolkit jen čtení) | zámky, alarmy, sirény, kryty, shell, notify… nikdy; dvojí kontrola (akce + zápisová vrstva) |
| `ws_admin` | zapnout/vypnout integraci, upravit entitu/zařízení v registru (název, oblast, skrytí, přejmenování), jednotky statistik, ignorovat objevené zařízení | jen vyjmenovaná pole, snímek a vrácení |
| `options_flow` | změna nastavení integrace (jednoduchý formulář) | nikdy hesla/tokeny, vrácení na původní hodnoty |
| `repair_fix_flow` | tlačítko „Opravit“ z Oprav HA | jen potvrzovací kroky, nic nezadává |
| `supervisor_suggestion` | oficiální oprava navržená Supervisorem | jen návrhy, které Supervisor sám nabízí |
| `logger_debug` | dočasné podrobné logování integrace | samo se vrátí po 5–120 min |
| `recorder_purge_entities` | smazání historie vybraných entit | záloha předem |
| `automation_create` | nová pojistná automatizace (např. obnovit přehrávání po výpadku reproduktoru) | id vždy `hads_…`, zakázané služby jako u `ha_service`, vrácení = smazání |
| `backup_full` | úplná záloha Supervisoru na pozadí | kontrola volného místa a běžící zálohy |

## Doporučená nastavení
Záložka **Nástroje → Zkontrolovat doporučená nastavení** ukáže, co je zapnuté a co chybí, s návodem:
- **HA-MCP**: Open Web UI → Server Settings → *Enable beta features* + *Filesystem tools* + *YAML config editing* (potvrzování nech zapnuté),
  integrace *HA-MCP File & YAML Tools*; v *Tool Security Policies* nech čtení souborů bez schvalování a zápisy se schvalováním;
  Configuration: `redact_secrets: true`, `backup_hint: strong`, `enable_security_policy_tool` vypnuté.
- **Nativní MCP server** (Nastavení → Systém → AI): sada **Home Assistant** (od HA 2026.11) – logy Supervisoru, systémový log, nástroje Spooku.
- **Spook** a **System Monitor** (bez další aplikace, bez nároku na RAM).
- Neinstalovat: Node-RED, InfluxDB/Grafana, Glances, Portainer, Puppet; SSH s vypnutým ochranným režimem; kompilace ESPHome na Pi.

## Testy nástrojů
„Otestovat“ volá skutečné čtecí funkce. U ZHA Toolkitu tlačítko navíc pošle `ieee_ping` jednomu dostupnému routeru a ověří, že ZHA zaznamená odpověď
(jen při testu samotného ZHA Toolkitu, ne při „Otestovat všechny“).

## Zátěž Raspberry Pi
Claude se volá vždy jen jednou naráz a jen na tvůj pokyn (nebo u vážných nálezů, pokud to zapneš). Opravy běží po jedné.
Kontrola statistik nejvýš 1× za 6 h, doporučená nastavení a export jen na tlačítko.

## Nastavení
- `ai_api_key`, `ai_model` (výchozí `claude-sonnet-5-5`), `ai_monthly_limit_usd`, ceny `ai_price_*` – ověř podle aktuálního ceníku.
- `ai_on_report`, `ai_auto_high`, `notify`, `ha_mcp_url`, `music_assistant_token`, `interval_min`.

## Novinky 1.5.4
- Hlášení o hudbě/rádiu: HADS prohledá **všechny přehrávače, které v nahlášenou dobu hrály**, ne jen ty podle jména (HomePod bývá v HA pod víc entitami).
- Pozná krátký výpadek přehrávače (nedostupný pár sekund) a nové hlášky Music Assistantu „Protocol … detached“; řekne, zda se přehrávání samo obnovilo.
- Claude dostane celé řádky protokolu MA kolem okamžiku zastavení (ne jen varování).
- Opraveno přiřazení hlášení k entitám (už ne „Home Assistant“ senzory jen kvůli slovu „Assistant“).
- Po aktualizaci se nevyřešené případy s otevřeným nálezem samy přepočítají (nové návrhy, rozbor Clauda zůstane).

## Novinky 1.6.1
- Zálohy: HADS u hlášení „Chybí aktuální záloha“ přečte seznam záloh Supervisoru, volné místo, běžící úlohy a log Supervisoru o zálohách
  a řekne, **proč** plná záloha nevznikla (chyba aplikace, málo místa, smazaná retencí jiného nástroje, stále běží).
  Ověření zálohy už nečeká mlčky 45 minut, když Supervisor úlohu uklidí – rozhodne podle seznamu záloh a logu.
- Doporučená nastavení: chybějící integraci HA-MCP File & YAML Tools hlásí srozumitelně i s postupem instalace.
- Opakované chyby aplikací mají v nadpisu krátký popis chyby (dvě různé chyby už nevypadají jako duplikát).

## Novinky 1.6.2
- Home Assistant 2026.12: konfigurační API vrací všechny chyby najednou – HADS je u neúspěšné opravy ukáže všechny (dřív jen „HTTP 400“).

## Novinky 1.6.3
- Spojení se Supervisorem přes Unix socket aplikace (Supervisor 2026.12 hlásil u HADS deprecated_tcp_api_request; od HA 2027.6 by TCP s tokenem
  přestalo fungovat). Když socket nejde, HADS se sám vrátí na původní spojení. Jaké spojení běží, je v exportu a v protokolu aplikace.
- Zálohy: HADS čte obsazení disku (jako stránka Úložiště), před plnou zálohou spočítá potřebné místo a odmítne ji spustit, když by skončila
  „No space left“; u hlášení ukáže, co nejvíc zabírá.
- Funkční ověření: tlačítka, události a scény mají stav „unknown“ normálně – už nezpůsobí „neověřeno“; odstranění/skrytí entity, pojistná
  automatizace, záloha apod. se ověřují jen samy (ne stavem entit).
- Claude: odpověď s textem kolem JSON nebo v ```json bloku se přečte; useknutá odpověď se srozumitelně ohlásí; delší limit odpovědi.
- Mazání osiřelých statistik: když je rekordér zaneprázdněný („timeout“), HADS počká a ověří, že statistiky opravdu zmizely.

## 1.7.0 – stabilizace na skutečných datech
Prošlo proti snímku skutečného HA (840 entit, 157 zařízení, 61 integrací, 12 aplikací) – celá kontrola, všechny nálezy → případy → návrhy
→ validace akcí, plus 24 skutečně formulovaných hlášení.
- Vypnuté zařízení = jeden nález „Nedostupné zařízení X (N entit)“, ne nález za každou entitu; u TV/reproduktorů vysvětlí, že je to běžné.
- Nové srozumitelné nálezy z logu i z jednoho výskytu: rozbitý vlastní ZHA quirk (pozná i zakázané zařízení), duplicitní unique_id v YAML,
  integrace s odmítnutým přístupem (401), zapnutý nebezpečný nástroj HA-MCP, chyby HTTP z konkrétní adresy.
- Osiřelé entity: pozná duplikát s funkční náhradou; čerstvě po restartu nic nehlásí.
- Inspector: tlačítka/události s „unknown“ a zakázané entity ve vypnutých automatizacích už nejsou problém. HADocs: staré incidenty,
  jejichž entity už fungují, se nehlásí.
- Rozpoznání zařízení: slovo místnosti ve jméně zařízení, české tvary („na dveřích“), delší shodné jméno vyhrává, automatizace nesoupeří
  se zařízeními, rádio → přehrávač Music Assistantu.
- Po aktualizaci se přepočítají všechny otevřené případy (rozhodnuté návrhy a rozbor Clauda zůstávají). Vrácenou opravu lze provést znovu.
- Karta nálezu ukazuje příčinu z případu. Pro plnou zálohu bez dost místa HADS zálohu nenabízí a řekne proč.

## 1.7.1
- Souhrnné nálezy (hromadně nedostupné entity po restartu HA, Inspector, HADocs) už po opravě jedné entity nehlásí „závada se vrátila“.
- Když na disku není místo pro plnou zálohu, staré pokusy o zálohu se označí jako zastaralé (bez „Zkusit znovu“).

## 1.7.2
- Jedna nefunkční integrace = jeden nález: nedostupná zařízení té integrace, hlášení HADocs o ní a chyby 401 se připojí k nálezu
  integrace (nebo k hlášení „vyžaduje nové přihlášení“). Příklad: iCloud dřív dělal 5 nálezů, teď jeden.
- Music Assistant (a jiné aplikace): chyby 502 při připojení k HA během jeho restartu jsou jeden informativní nález, ne dvě „opakované chyby“.
- Chyby HTTP z adres Tailscale (100.64–100.127.x.x) HADS pozná a vysvětlí jako tvoje zařízení přes Tailscale.
- Test Automation Inspectoru počítá i položky, které HADS záměrně vynechal (tlačítka, vypnuté automatizace) – už nehlásí falešnou neshodu.

## 1.7.3
- **Oblasti zařízení:** u hlášení „zařízení bez oblasti“ (HADocs) HADS sám odvodí oblast – kanály vypínačů Zigbee („Kanál 1/2/3“) podle
  nadřazeného vypínače, ostatní podle názvu jejich entit (u kanálu, který ovládá jinou místnost, podle té místnosti) – a navrhne jednu
  akci `devices_area_bulk` pro všechna zařízení najednou (náhled celého seznamu, vratné). Telefony a hodinky vynechá, nejasná vypíše.
- **Záloha:** důvod „nevznikne – málo místa“ HADS pozná i bez chyby v logu (podle potřebného a volného místa). Nově vidí do `/share`
  (připojeno jen pro čtení) a ukáže, které složky zabírají nejvíc. Do `/share` nic nezapisuje.
