"""Zaloha pred rizikovou opravou pres HTTP rozhrani HABS (POST /api/backup, GET /api/status), nahradne castecna zaloha HA.
HABS dela jeden archiv denne: pokud dnesni uz existuje, HADS ho prijme a rekne, z kdy je."""
import time

from . import addons as addons_mod, logsum, probes, sources, writer

WAIT = {"poll": 10}


def habs_backup(opts, progress=lambda m: None):
    try:
        addons_list = addons_mod.list_addons()
        st, a, base = sources.habs_status(addons_list)
    except Exception as e:
        return {"ok": False, "method": "HABS", "detail": f"rozhraní HABS neodpovídá: {probes.classify(e)[2]}"}
    if not a:
        return {"ok": False, "method": "HABS", "detail": "HABS není nainstalovaný"}
    if not st:
        return {"ok": False, "method": "HABS", "detail": "HABS neběží nebo jeho rozhraní není dostupné"}
    if st.get("safety_paused"):
        return {"ok": False, "method": "HABS", "detail": f"HABS je pozastavený: {logsum.mask(st.get('safety_message') or '')[:160]}"}
    today = time.strftime("%Y-%m-%d")
    if st.get("last_backup_date") == today and st.get("last_result") == "ok":
        return {"ok": True, "method": f"HABS {st.get('version', '')}".strip(),
                "detail": f"dnešní záloha už existuje ({st.get('last_archive')}, dokončena {st.get('last_finished')}); "
                          "HABS dělá jeden archiv denně, změny po tomto čase v ní nejsou"}
    progress("spouštím zálohu HABS")
    writer.post_url(base + "/api/backup")
    end = time.time() + 60 * float(opts.get("habs_timeout_min") or 15)
    while time.time() < end:
        time.sleep(WAIT["poll"])
        try:
            st, _, _ = sources.habs_status(addons_list)
        except Exception:
            continue
        act, ok = str(st.get("last_action") or ""), st.get("last_action_ok")
        if act.startswith("backup:") and ok is not None:
            return {"ok": bool(ok), "method": f"HABS {st.get('version', '')}".strip(), "detail": logsum.mask(act)[:300]}
    return {"ok": False, "method": "HABS", "detail": "HABS v časovém limitu nepotvrdil dokončení zálohy"}


def ha_backup(label):
    r = writer.post("/backups/new/partial", {"name": f"HADS před opravou: {label}"[:60], "homeassistant": True}, timeout=900)
    slug = (r.get("data") or {}).get("slug") or r.get("slug")
    return {"ok": bool(slug) or r.get("result") == "ok", "method": "částečná záloha HA (Supervisor)", "detail": f"záloha {slug or r}"}
