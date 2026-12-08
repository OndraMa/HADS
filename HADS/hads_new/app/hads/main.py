import json
import os
import secrets
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, collector, engine, export, findings, recommend, selftest, sysinfo, ui, writer
from .store import Store

MIN_INTERVAL = 10  # s mezi dvema rucnimi kontrolami (setri pomale Pi)
RUN_LOCK = threading.Lock()
CASE_ROUTES = ("/api/report", "/api/incidents/investigate", "/api/cases/ai", "/api/cases/chat", "/api/proposals/decide",
               "/api/executions/rollback", "/api/cases/close", "/api/cases/reopen", "/api/cases/rebuild", "/api/cases/subject")


class App:
    def __init__(self):
        self.csrf = secrets.token_urlsafe(24)
        self.store = Store(os.path.join(os.environ.get("HADS_DATA", "/data"), "hads.db"))
        self.allowed = set(os.environ.get("HADS_ALLOWED_IPS", "172.30.32.2,127.0.0.1").split(","))
        self.last_run = 0.0
        self.progress = ""
        writer.AUDIT = self.store.audit
        writer.META_GET, writer.META_SET = self.store.meta_get, self.store.meta_set
        self.interval = int(os.environ.get("HADS_INTERVAL_MIN", str(collector.options().get("interval_min", 30) or 30)))


POSIX_TZ = {"Europe/Prague": "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/Bratislava": "CET-1CEST,M3.5.0,M10.5.0/3",
            "Europe/Vienna": "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/Berlin": "CET-1CEST,M3.5.0,M10.5.0/3"}


def set_timezone():
    """Casove zony podle Home Assistantu (hlaseni typu 'vcera v 19:11' se pocitaji v mistnim case)."""
    try:
        from . import probes
        tz = json.loads(probes.get("/core/api/config", timeout=15)[1]).get("time_zone")
        if not tz:
            return
        os.environ["TZ"] = tz if os.path.exists(f"/usr/share/zoneinfo/{tz}") else POSIX_TZ.get(tz, tz)
        time.tzset()
        log(f"časové pásmo: {tz} ({os.environ['TZ']})")
    except Exception as e:
        log(f"časové pásmo nešlo nastavit: {type(e).__name__}")


def do_run(who):
    """Jeden sbeh pod zamkem; vrati id behu."""
    def prog(m):
        APP.progress = m
    started, results, finds = collector.run(APP.store, who, prog)
    rid = APP.store.save_run(started, results, who)
    APP.store.sync_incidents(rid, finds, covered=findings.coverage(results))
    APP.last_run = time.time()
    try:
        from . import generic
        for lg, cid in generic.revert_loggers():
            APP.store.audit("ladicí logování vráceno", lg)
            if cid and APP.store.case(cid):
                try:
                    lines = generic.collect_debug_log(lg)
                except Exception as e:
                    lines = [f"log nešel přečíst: {type(e).__name__}"]
                c = APP.store.case(cid)
                ev = c["evidence"] if isinstance(c["evidence"], dict) else {"dukazy": c["evidence"]}
                ev["ladici_log"] = {"logger": lg, "radku": len(lines), "radky": lines[-150:]}
                APP.store.case_set(cid, evidence=ev, status="nevyřešeno",
                                   report=f"Ladicí log {lg} je připravený ({len(lines)} řádků) a je v důkazech. "
                                          "Dej „Vyšetřit s Claudem znovu“ nebo se zeptej v chatu.")
    except Exception as e:
        log(f"vrácení logování selhalo: {type(e).__name__}")
    try:
        prog("případy a sledování oprav")
        engine.after_run(APP.store, collector.options())
    except Exception as e:
        log(f"případy po kontrole selhaly: {type(e).__name__}: {e}")
    APP.progress = ""
    return rid


APP = None


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "HADS"

    def log_message(self, *a):  # ticho; vlastni log jen pro udalosti
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _guard(self):
        if self.client_address[0] not in APP.allowed:
            self._send(403, json.dumps({"error": "pouze přes Home Assistant Ingress"}))
            return False
        return True

    def _body(self, maxn=20000):
        n = min(int(self.headers.get("Content-Length", 0) or 0), maxn)
        return json.loads(self.rfile.read(n) or b"{}")

    def _who(self):
        return self.headers.get("X-Remote-User-Display-Name") or self.headers.get("X-Remote-User-Name") or "uživatel"

    def _case_route(self, path):
        if not secrets.compare_digest(self.headers.get("X-HADS-CSRF", ""), APP.csrf):
            return self._send(403, json.dumps({"error": "neplatný CSRF token"}))
        try:
            b = self._body()
        except (ValueError, TypeError):
            return self._send(400, json.dumps({"error": "neplatný požadavek"}))
        o, who, st = collector.options(), self._who(), APP.store
        try:
            if path == "/api/report":
                text = str(b.get("text") or "").strip()
                if len(text) < 3:
                    return self._send(400, json.dumps({"error": "popiš problém aspoň pár slovy"}))
                return self._send(202, json.dumps({"case_id": engine.case_from_report(st, text, who, o)}))
            if path == "/api/incidents/investigate":
                inc = next((i for i in st.incidents() if i["key"] == str(b.get("key"))), None)
                if not inc:
                    return self._send(404, json.dumps({"error": "nález neexistuje"}))
                return self._send(202, json.dumps({"case_id": engine.case_from_incident(st, inc, o, use_ai=bool(b.get("ai")))}))
            if path == "/api/cases/chat":
                cid = int(b.get("case_id"))
                msg = str(b.get("text") or "").strip()
                if not st.case(cid) or not msg:
                    return self._send(400, json.dumps({"error": "chybí případ nebo text"}))
                err = engine.chat_precheck(st, cid, o)
                if err:
                    return self._send(409, json.dumps({"error": err}))
                st.chat_add(cid, "user", msg[:2000], {"who": who})
                threading.Thread(target=engine.case_chat, args=(st, cid, msg[:2000], o), daemon=True).start()
                return self._send(202, json.dumps({"started": True}))
            if path == "/api/cases/ai":
                cid = int(b.get("case_id"))
                if not st.case(cid):
                    return self._send(404, json.dumps({"error": "případ neexistuje"}))
                threading.Thread(target=engine.run_ai, args=(st, cid, o), daemon=True).start()
                return self._send(202, json.dumps({"started": True}))
            if path == "/api/proposals/decide":
                r = engine.decide(st, int(b.get("id")), str(b.get("decision")), who, o, bool(b.get("ha_backup")))
                return self._send(200, json.dumps({"result": r}, ensure_ascii=False))
            if path == "/api/executions/rollback":
                engine.rollback(st, int(b.get("id")), who)
                return self._send(200, json.dumps({"ok": True}))
            if path == "/api/cases/rebuild":
                engine.rebuild_case(st, int(b.get("id")), o)
                return self._send(202, json.dumps({"started": True}))
            if path == "/api/cases/subject":  # uzivatel vybral zarizeni k hlaseni -> prepocet jen s nim
                cid, kind, sid = int(b.get("id")), str(b.get("kind")), str(b.get("subject") or "")
                c = st.case(cid)
                if not c or kind not in ("device", "entity") or not sid:
                    raise ValueError("chybí případ nebo zařízení")
                subj = dict(c.get("subjects") or {})
                subj["pinned"] = {"kind": kind, "id": sid}
                st.case_set(cid, subjects=subj)
                st.audit("zařízení k hlášení vybráno", f"případ {cid}: {kind} {sid} ({who})")
                engine.rebuild_case(st, cid, o)
                return self._send(202, json.dumps({"started": True}))
            if path == "/api/cases/reopen":
                cid = int(b.get("id"))
                if not st.case(cid):
                    raise KeyError("případ neexistuje")
                st.case_set(cid, status=engine._status_after(st, cid), watch_until=None)
                st.audit("případ znovu otevřen", f"případ {cid} ({who})")
                return self._send(200, json.dumps({"ok": True}))
            if path == "/api/cases/close":
                cid = int(b.get("id"))
                st.case_set(cid, status="zavřeno")
                st.audit("případ zavřen", f"případ {cid} ({who})")
                return self._send(200, json.dumps({"ok": True}))
        except KeyError as e:
            return self._send(404, json.dumps({"error": str(e)}, ensure_ascii=False))
        except (ValueError, TypeError) as e:
            return self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
        except RuntimeError as e:
            return self._send(409, json.dumps({"error": str(e)}, ensure_ascii=False))
        except Exception as e:
            log(f"chyba {path}: {type(e).__name__}")
            return self._send(500, json.dumps({"error": f"{type(e).__name__}"}))
        return self._send(404, json.dumps({"error": "nenalezeno"}))

    def do_GET(self):
        if not self._guard():
            return
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, ui.PAGE.replace("__CSRF__", APP.csrf), "text/html; charset=utf-8")
        elif path == "/api/health":
            self._send(200, json.dumps({"ok": True, "version": VERSION}))
        elif path == "/api/cases":
            spent, n = APP.store.ai_spent_month()
            o = collector.options()
            incs = {i["key"]: i for i in APP.store.incidents()}
            cs = APP.store.cases()
            for c in cs:
                i = incs.get(c["incident_key"]) if c["incident_key"] else None
                c["incident"] = {"status": i["status"], "last_seen": i["last_seen"], "recovered_at": i["recovered_at"]} if i else None
                c["auto_close_at"] = engine.auto_close_at(c, i)
            self._send(200, json.dumps({"cases": cs, "exec_running": engine.EXEC_LOCK.locked(),
                                        "chat_busy": sorted(engine.CHAT_BUSY), "chat_max": engine.CHAT_MAX_USER,
                                        "ai": {"configured": bool((o.get("ai_api_key") or "").strip()), "spent": round(spent, 3),
                                               "calls": n, "limit": float(o.get("ai_monthly_limit_usd") or 5),
                                               "model": o.get("ai_model") or "claude-sonnet-5-5"}},
                                       ensure_ascii=False, default=str))
        elif path.startswith("/api/proposals/preview"):  # nahled zmeny pred schvalenim – jen cte
            from urllib.parse import urlparse, parse_qs
            from . import actions, logsum
            try:
                pid = int(parse_qs(urlparse(self.path).query).get("id", ["0"])[0])
                p = APP.store.proposal(pid)
                txt = actions.CATALOG[p["action"]].preview(p["params"]) if p else "návrh neexistuje"
            except Exception as e:
                txt = f"Náhled se nepodařilo připravit: {type(e).__name__}: {str(e)[:200]}"
            self._send(200, json.dumps({"text": logsum.mask(str(txt))[:30000]}, ensure_ascii=False))
        elif path.startswith("/api/subject_search"):  # hledani zarizeni pro vyber k hlaseni – jen cte
            from urllib.parse import urlparse, parse_qs
            from . import context, resolver
            q = (parse_qs(urlparse(self.path).query).get("q", [""])[0] or "")[:200]
            try:
                g = context.Graph()
                res = resolver.Resolver(g).resolve(q, limit=10) if q.strip() else {"candidates": []}
                self._send(200, json.dumps({"candidates": res["candidates"]}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": f"{type(e).__name__}"}))
        elif path == "/api/audit":
            self._send(200, json.dumps({"audit": APP.store.audit_list()}, ensure_ascii=False))
        elif path == "/api/recommendations":  # jen na tlacitko, jen cte
            try:
                self._send(200, json.dumps({"groups": recommend.check(collector.options())}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": f"{type(e).__name__}"}))
        elif path == "/api/export.txt":  # zkusebni export pro rozbor – jen cte
            try:
                txt = export.build(APP.store, collector.options())
            except Exception as e:
                txt = f"Export se nepodařil: {type(e).__name__}"
            raw = txt.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="hads_export_{time.strftime("%Y%m%d_%H%M")}.txt"')
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)
        elif path == "/api/readiness":
            self._send(200, json.dumps({
                "latest": APP.store.latest(),
                "incidents": _with_cause(APP.store),
                "tests": {k: v for k, v in APP.store.tests().items() if k in selftest.TESTS},
                "running": RUN_LOCK.locked(), "progress": APP.progress,
                "system": sysinfo.snapshot(APP.store.size()),
                "version": VERSION}, ensure_ascii=False))
        else:
            self._send(404, json.dumps({"error": "nenalezeno"}))

    def do_POST(self):
        if not self._guard():
            return
        path = self.path.split("?")[0]
        if path in CASE_ROUTES:
            return self._case_route(path)
        if path not in ("/api/readiness/run", "/api/incidents/ignore", "/api/tools/test"):
            return self._send(404, json.dumps({"error": "nenalezeno"}))
        if not secrets.compare_digest(self.headers.get("X-HADS-CSRF", ""), APP.csrf):
            return self._send(403, json.dumps({"error": "neplatný CSRF token"}))
        if path == "/api/incidents/ignore":
            try:
                n = min(int(self.headers.get("Content-Length", 0)), 2000)
                body = json.loads(self.rfile.read(n))
                key, ign = str(body["key"])[:300], bool(body["ignore"])
            except (ValueError, KeyError, TypeError):
                return self._send(400, json.dumps({"error": "neplatný požadavek"}))
            if not any(i["key"] == key for i in APP.store.incidents()):
                return self._send(404, json.dumps({"error": "případ neexistuje"}))
            APP.store.set_ignored(key, ign)
            return self._send(200, json.dumps({"ok": True}))
        if path == "/api/tools/test":
            try:
                n = min(int(self.headers.get("Content-Length", 0)), 500)
                tool = str(json.loads(self.rfile.read(n))["tool"])
            except (ValueError, KeyError, TypeError):
                return self._send(400, json.dumps({"error": "neplatný požadavek"}))
            if tool != "all" and selftest.ALIAS.get(tool, tool) not in selftest.TESTS:
                return self._send(404, json.dumps({"error": "neznámý nástroj"}))
            if not RUN_LOCK.acquire(blocking=False):
                return self._send(409, json.dumps({"error": "kontrola už běží"}))

            def twork():
                try:
                    opts = collector.options()
                    for k in (list(selftest.TESTS) if tool == "all" else [tool]):
                        APP.progress = f"test: {k}"
                        APP.store.save_test(selftest.run_tool(k, opts, single=(tool != "all")))
                except Exception as e:
                    log(f"test selhal: {type(e).__name__}")
                finally:
                    APP.progress = ""
                    RUN_LOCK.release()
            threading.Thread(target=twork, daemon=True).start()
            return self._send(202, json.dumps({"started": True}))
        if not RUN_LOCK.acquire(blocking=False):
            return self._send(409, json.dumps({"error": "kontrola už běží"}))
        if time.time() - APP.last_run < MIN_INTERVAL:
            RUN_LOCK.release()
            return self._send(429, json.dumps({"error": "příliš brzy po předchozí kontrole"}))
        who = self.headers.get("X-Remote-User-Display-Name") or self.headers.get("X-Remote-User-Name") or ""

        def work():
            try:
                do_run(who)
            except Exception as e:
                APP.progress = ""
                log(f"kontrola selhala: {type(e).__name__}")
            finally:
                RUN_LOCK.release()
        threading.Thread(target=work, daemon=True).start()
        self._send(202, json.dumps({"started": True}))


def _with_cause(store):
    """K nalezu pripoji hlavni pricinu z jeho pripadu (karta nalezu pak rekne proc, ne jen „entita je unavailable“)."""
    out = []
    for i in store.incidents():
        try:
            cid = store.case_for_incident(i["key"])
            c = store.case(cid) if cid else None
            if c and c["hypotheses"]:
                h = max(c["hypotheses"], key=lambda h: {"vysoká": 3, "střední": 2, "nízká": 1}.get(h.get("confidence"), 0))
                i = dict(i, case_id=cid, case_status=c["status"], cause=h["cause"][:300])
        except Exception:
            pass
        out.append(i)
    return out


def run():
    global APP
    set_timezone()
    from . import suptransport
    suptransport.install()
    log(f"spojení se Supervisorem: {suptransport.info()['why']}")
    APP = App()
    port = int(os.environ.get("HADS_PORT", "8099"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.daemon_threads = True

    def stop(*_):
        log("zastavuji")
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log(f"HADS {VERSION} běží na portu {port}")
    def loop():
        time.sleep(3)
        while True:
            try:
                with RUN_LOCK:
                    do_run("automaticky")
                log("kontrola hotová")
            except Exception as e:  # smycka nesmi skoncit
                APP.progress = ""
                log(f"kontrola selhala: {type(e).__name__}")
            time.sleep(max(5, APP.interval) * 60)
    threading.Thread(target=loop, daemon=True).start()
    srv.serve_forever()
    sys.exit(0)
