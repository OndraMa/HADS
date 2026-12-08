"""Zkusebni TXT export pro rozbor mimo HADS. JEN CTE: nic nezapisuje, nevola Clauda, nemeni pripady ani nalezy.
Vsechno, co jde ven, prochazi logsum.mask (tokeny, hesla, tajne cesty). Selhani jedne sekce nezastavi ostatni."""
import json, time

from . import VERSION, logsum, sysinfo

MAX_EV = 1200


def _t(x):
    return time.strftime("%d.%m. %H:%M", time.localtime(x)) if x else "-"


def _j(v, n=MAX_EV):
    s = json.dumps(v, ensure_ascii=False, default=str)
    return logsum.mask(s if len(s) <= n else s[:n] + " …(zkráceno)")


def _sec(out, title, fn):
    out.append("")
    out.append("=" * 78)
    out.append(title)
    out.append("=" * 78)
    try:
        fn(out)
    except Exception as e:  # export nesmi nic shodit
        out.append(f"[sekci nešlo sestavit: {type(e).__name__}: {logsum.mask(e)[:200]}]")


def _transport():
    try:
        from . import suptransport
        return suptransport.info()["why"]
    except Exception as e:
        return f"? ({e})"


def build(store, options=None):
    o = options or {}
    out = [f"HADS – export pro rozbor (zkušební)",
           f"Verze HADS: {VERSION} · vytvořeno {time.strftime('%d. %m. %Y %H:%M:%S')}",
           "Obsah je jen ke čtení; tajné údaje jsou maskované (***).",
           f"Spojení se Supervisorem: {_transport()}",
           f"Claude: {'nastaven' if (o.get('ai_api_key') or '').strip() else 'nenastaven'}, model {o.get('ai_model') or '-'}, "
           f"limit {o.get('ai_monthly_limit_usd')} USD/měsíc"]

    def system(out):
        s = sysinfo.snapshot(store.size())
        out.append(f"Paměť volná {s.get('mem_available_mib')} / {s.get('mem_total_mib')} MiB, load {s.get('load1')}, "
                   f"uptime HADS {round((s.get('uptime_s') or 0) / 60)} min, DB {s.get('db_kib')} KiB")
        spent, n = store.ai_spent_month()
        out.append(f"Claude tento měsíc: {spent:.3f} USD, {n} vyšetření")

    def run(out):
        lt = store.latest() or {}
        out.append(f"Poslední kontrola: {_t(lt.get('started'))}, kdo: {lt.get('who') or '-'}")
        for r in lt.get("results") or []:
            if r["key"] == "tool_data":
                continue
            out.append(f"[{r.get('state')}] {r.get('group')} / {r.get('label')}: {logsum.mask(r.get('summary') or '')[:160]}")

    def tests(out):
        from . import selftest
        for k, v in (store.tests() or {}).items():
            if k not in selftest.TESTS:
                continue
            c = v.get("counts") or {}
            out.append(f"- {k}: {v.get('verdict')} ({_t(v.get('ts'))}; ✓{c.get('pass', 0)} ✕{c.get('fail', 0)} !{c.get('warn', 0)} ○{c.get('skip', 0)})")
            for ch in v.get("checks") or []:
                if ch.get("state") != "pass":
                    out.append(f"    {ch.get('state')}: {ch.get('label')} – {logsum.mask(ch.get('got') or '')[:180]}")

    def cases(out):
        incs = {i["key"]: i for i in store.incidents()}
        for c in store.cases(limit=60):
            i = incs.get(c["incident_key"]) if c["incident_key"] else None
            out.append("")
            out.append(f"#{c['id']} [{c['status']}] {c['title']}")
            out.append(f"  zdroj: {c['source']} · založeno {_t(c['created'])} · aktualizováno {_t(c['updated'])}"
                       + (f" · nález {i['status']} (naposledy {_t(i['last_seen'])}"
                          + (f", neprojevuje se od {_t(i['recovered_at'])}" if i.get('recovered_at') else "") + ")" if i else ""))
            if c.get("text"):
                out.append(f"  hlášení: „{logsum.mask(c['text'])[:300]}“")
            res = (c["subjects"] or {}).get("resolution") or {}
            if res:
                ch = res.get("chosen") or {}
                out.append(f"  rozpoznání zařízení: {ch.get('name') or '-'} ({res.get('confidence')}"
                           + (", vybral Claude" if ch.get("by") == "Claude" else ", vybral uživatel" if res.get("pinned") else "") + ")"
                           + ("; kandidáti: " + ", ".join(f"{x.get('name')} {x.get('score')}" for x in (res.get("candidates") or [])[:4]) if res.get("candidates") else ""))
            ents = (c["subjects"] or {}).get("entities") or []
            if ents:
                out.append("  týká se: " + ", ".join(ents[:12]))
            for h in c["hypotheses"] or []:
                out.append(f"  příčina (HADS, {h.get('confidence')}): {logsum.mask(h.get('cause'))[:400]}")
                for b in (h.get("because") or [])[:5]:
                    out.append(f"     · {logsum.mask(b)[:220]}")
            ai = c.get("ai")
            if ai:
                if ai.get("error"):
                    out.append(f"  Claude: chyba – {logsum.mask(ai['error'])[:200]}")
                elif ai.get("cause"):
                    m = ai.get("_meta") or {}
                    out.append(f"  příčina (Claude, {ai.get('confidence')}, {float(m.get('usd') or 0):.3f} USD): {logsum.mask(ai['cause'])[:600]}")
                    for s in (ai.get("sources") or [])[:6]:
                        out.append(f"     zdroj: {s}")
            for p in c.get("proposals") or []:
                out.append(f"  návrh #{p['id']} [{p['status']}] ({p.get('origin')}, riziko {p.get('risk')}): {p['label']}"
                           + (f" – pozn.: {logsum.mask(p['note'])[:160]}" if p.get("note") else ""))
            for x in c.get("executions") or []:
                out.append(f"  provedení #{x['id']}: {x['state']}")
                for s in x.get("steps") or []:
                    mark = "✓" if s.get("ok") is True else "✕" if s.get("ok") is False else "○"
                    out.append(f"     {mark} {s.get('step')}: {logsum.mask(s.get('detail'))[:200]}")
            for m in c.get("chat") or []:
                who = {"user": "Ty", "claude": "Claude", "system": "HADS"}.get(m["role"], m["role"])
                out.append(f"  chat {_t(m['ts'])} {who}: {logsum.mask(m['text']).replace(chr(10), ' ')[:400]}")
            if c.get("report"):
                out.append("  zpráva: " + logsum.mask(c["report"]).replace("\n", " | ")[:500])

    def incidents(out):
        rows = store.incidents()
        op = [i for i in rows if i["status"] == "open"]
        out.append(f"Otevřené: {len(op)}, obnovené/neprojevující se: {len(rows) - len(op)}")
        for i in sorted(op, key=lambda x: ("high", "medium", "low", "info").index(x["severity"]) if x["severity"] in ("high", "medium", "low", "info") else 9):
            out.append("")
            out.append(f"[{i['severity']}] {i['key']}{' (skryto jako očekávané)' if i.get('ignored') else ''}")
            out.append(f"  {i['title']}")
            out.append(f"  poprvé {_t(i['first_seen'])}, naposledy {_t(i['last_seen'])}, výskytů {i['occurrences']}, vrátilo se {i['reopened']}×")
            out.append(f"  co: {logsum.mask(i.get('what') or '')[:300]}")
            out.append(f"  důkazy: {_j(i.get('evidence'))}")
        rec = [i for i in rows if i["status"] != "open"][:40]
        if rec:
            out.append("")
            out.append("Neprojevující se (posledních 40):")
            for i in rec:
                out.append(f"  - {i['key']} · {i['title'][:80]} · naposledy {_t(i['last_seen'])}, od {_t(i.get('recovered_at'))}")

    def audit(out):
        for a in store.audit_list(80):
            out.append(f"{_t(a['ts'])} {a['what']}: {logsum.mask(a['detail'] or '')[:220]}")

    _sec(out, "SYSTÉM", system)
    _sec(out, "POSLEDNÍ KONTROLA (zdroje)", run)
    _sec(out, "TESTY NÁSTROJŮ (jen odchylky)", tests)
    _sec(out, "PŘÍPADY", cases)
    _sec(out, "NÁLEZY", incidents)
    _sec(out, "AUDIT (posledních 80 záznamů)", audit)
    out.append("")
    out.append("— konec exportu —")
    return "\n".join(out)
