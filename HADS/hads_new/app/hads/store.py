"""SQLite: vysledky kontrol a spisy pripadu. Zadne logy ani tokeny."""
import json, os, sqlite3, threading, time

KEEP_RUNS = 50


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with self._conn() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, started REAL NOT NULL, finished REAL, who TEXT);
            CREATE TABLE IF NOT EXISTS results(run_id INTEGER NOT NULL, key TEXT NOT NULL, grp TEXT, label TEXT,
              state TEXT, http_status INTEGER, ms INTEGER, summary TEXT, detail TEXT, PRIMARY KEY(run_id, key));
            CREATE TABLE IF NOT EXISTS incidents(key TEXT PRIMARY KEY, title TEXT, severity TEXT, status TEXT,
              first_seen REAL, last_seen REAL, occurrences INTEGER, reopened INTEGER DEFAULT 0, recovered_at REAL,
              what TEXT, evidence TEXT, hint TEXT, last_run INTEGER);
            CREATE TABLE IF NOT EXISTS ignored(key TEXT PRIMARY KEY, ts REAL);
            CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, updated REAL, source TEXT,
              title TEXT, text TEXT, subjects TEXT, incident_key TEXT, status TEXT, evidence TEXT, sources_used TEXT,
              hypotheses TEXT, ai TEXT, report TEXT, resolved_at REAL, watch_until REAL, who TEXT);
            CREATE TABLE IF NOT EXISTS proposals(id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, origin TEXT, action TEXT,
              params TEXT, label TEXT, risk TEXT, reversible INTEGER, backup INTEGER, why TEXT, tool TEXT, status TEXT,
              decided_at REAL, decided_by TEXT, note TEXT);
            CREATE TABLE IF NOT EXISTS executions(id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id INTEGER, case_id INTEGER,
              started REAL, finished REAL, state TEXT, steps TEXT, snapshot TEXT);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, what TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, case_id INTEGER, model TEXT, usd REAL, detail TEXT);
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS selftests(tool TEXT PRIMARY KEY, ts REAL, verdict TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS incident_log(id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, ts REAL, event TEXT);
            CREATE TABLE IF NOT EXISTS case_chat(id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, ts REAL, role TEXT, text TEXT, meta TEXT);
            """)

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def save_run(self, started, results, who=""):
        with self.lock, self._conn() as c:
            rid = c.execute("INSERT INTO runs(started, finished, who) VALUES(?,?,?)", (started, time.time(), who)).lastrowid
            for r in results:
                c.execute("INSERT OR REPLACE INTO results VALUES(?,?,?,?,?,?,?,?,?)",
                          (rid, r["key"], r.get("group", "zaklad"), r["label"], r["state"], r.get("http_status"),
                           r.get("ms"), r.get("summary", ""), json.dumps(r.get("detail"), ensure_ascii=False)))
            c.execute("DELETE FROM results WHERE run_id <= ?", (rid - KEEP_RUNS,))
            c.execute("DELETE FROM runs WHERE id <= ?", (rid - KEEP_RUNS,))
            return rid

    def latest(self, with_detail=True):
        with self._conn() as c:
            row = c.execute("SELECT id, started, finished, who FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            if not row:
                return None
            res = c.execute("SELECT key,grp,label,state,http_status,ms,summary,detail FROM results WHERE run_id=? ORDER BY rowid", (row[0],)).fetchall()
        return {"run_id": row[0], "started": row[1], "finished": row[2], "who": row[3],
                "results": [{"key": k, "group": g, "label": l, "state": s, "http_status": h, "ms": m, "summary": sm,
                             "detail": (json.loads(d) if d and with_detail else None)} for k, g, l, s, h, m, sm, d in res]}

    # ---- pripady, navrhy, provedeni, audit -----------------------------
    J = staticmethod(lambda x: json.dumps(x, ensure_ascii=False, default=str))

    def audit(self, what, detail=""):
        with self.lock, self._conn() as c:
            c.execute("INSERT INTO audit(ts,what,detail) VALUES(?,?,?)", (time.time(), what, str(detail)[:4000]))
            c.execute("DELETE FROM audit WHERE id < (SELECT MAX(id) FROM audit) - 2000")

    def audit_list(self, n=200):
        with self._conn() as c:
            return [{"ts": t, "what": w, "detail": d} for t, w, d in
                    c.execute("SELECT ts,what,detail FROM audit ORDER BY id DESC LIMIT ?", (n,))]

    def case_new(self, source, title, text, subjects, incident_key, who=""):
        now = time.time()
        with self.lock, self._conn() as c:
            return c.execute("INSERT INTO cases(created,updated,source,title,text,subjects,incident_key,status,who) VALUES(?,?,?,?,?,?,?,?,?)",
                             (now, now, source, title, text, self.J(subjects), incident_key, "vyšetřuje se", who)).lastrowid

    def case_set(self, cid, **kw):
        kw["updated"] = time.time()
        cols = ",".join(f"{k}=?" for k in kw)
        vals = [self.J(v) if k in ("subjects", "evidence", "sources_used", "hypotheses", "ai") else v for k, v in kw.items()]
        with self.lock, self._conn() as c:
            c.execute(f"UPDATE cases SET {cols} WHERE id=?", vals + [cid])

    def case_for_incident(self, key):
        with self._conn() as c:
            r = c.execute("SELECT id FROM cases WHERE incident_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
            return r[0] if r else None

    def case(self, cid):
        return next(iter(self.cases(cid=cid)), None)

    def cases(self, cid=None, limit=60):
        q = ("SELECT id,created,updated,source,title,text,subjects,incident_key,status,evidence,sources_used,hypotheses,ai,report,"
             "resolved_at,watch_until,who FROM cases " + ("WHERE id=? " if cid else "") + "ORDER BY updated DESC LIMIT ?")
        with self._conn() as c:
            rows = c.execute(q, ((cid, limit) if cid else (limit,))).fetchall()
            out = []
            for r in rows:
                d = dict(zip(("id", "created", "updated", "source", "title", "text", "subjects", "incident_key", "status", "evidence",
                              "sources_used", "hypotheses", "ai", "report", "resolved_at", "watch_until", "who"), r))
                for k in ("subjects", "evidence", "sources_used", "hypotheses", "ai"):
                    d[k] = json.loads(d[k]) if d[k] else None
                d["proposals"] = self.proposals(d["id"], c)
                d["chat"] = self.chat(d["id"], c)
                d["executions"] = [dict(zip(("id", "proposal_id", "started", "finished", "state", "steps"), (x[0], x[1], x[2], x[3], x[4], json.loads(x[5] or "[]"))))
                                   for x in c.execute("SELECT id,proposal_id,started,finished,state,steps FROM executions WHERE case_id=? ORDER BY id", (d["id"],))]
                out.append(d)
            return out

    def proposal_add(self, cid, origin, action, params, label, risk, reversible, backup, why, tool):
        with self.lock, self._conn() as c:
            return c.execute("INSERT INTO proposals(case_id,origin,action,params,label,risk,reversible,backup,why,tool,status) "
                             "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (cid, origin, action, self.J(params), label, risk, int(reversible),
                                                               int(backup), why, tool, "navrženo")).lastrowid

    def proposals(self, cid, c=None):
        own = c is None
        c = c or self._conn()
        try:
            return [dict(zip(("id", "case_id", "origin", "action", "params", "label", "risk", "reversible", "backup", "why", "tool",
                              "status", "decided_at", "decided_by", "note"), (*r[:4], json.loads(r[4] or "{}"), *r[5:])))
                    for r in c.execute("SELECT id,case_id,origin,action,params,label,risk,reversible,backup,why,tool,status,decided_at,"
                                       "decided_by,note FROM proposals WHERE case_id=? ORDER BY id", (cid,))]
        finally:
            if own:
                c.close()

    def proposal(self, pid):
        with self._conn() as c:
            r = c.execute("SELECT case_id FROM proposals WHERE id=?", (pid,)).fetchone()
            return next((p for p in self.proposals(r[0], c) if p["id"] == pid), None) if r else None

    def proposals_drop_pending(self, cid):
        with self.lock, self._conn() as c:
            c.execute("DELETE FROM proposals WHERE case_id=? AND status='navrženo'", (cid,))

    def proposal_set(self, pid, **kw):
        cols = ",".join(f"{k}=?" for k in kw)
        with self.lock, self._conn() as c:
            c.execute(f"UPDATE proposals SET {cols} WHERE id=?", list(kw.values()) + [pid])

    def exec_new(self, pid, cid):
        with self.lock, self._conn() as c:
            return c.execute("INSERT INTO executions(proposal_id,case_id,started,state,steps) VALUES(?,?,?,?,?)",
                             (pid, cid, time.time(), "probíhá", "[]")).lastrowid

    def exec_set(self, xid, state=None, steps=None, snapshot=None, finished=None):
        sets, vals = [], []
        for k, v in (("state", state), ("steps", self.J(steps) if steps is not None else None),
                     ("snapshot", self.J(snapshot) if snapshot is not None else None), ("finished", finished)):
            if v is not None:
                sets.append(f"{k}=?"); vals.append(v)
        with self.lock, self._conn() as c:
            c.execute(f"UPDATE executions SET {','.join(sets)} WHERE id=?", vals + [xid])

    def exec_snapshot(self, xid):
        with self._conn() as c:
            r = c.execute("SELECT snapshot FROM executions WHERE id=?", (xid,)).fetchone()
            return json.loads(r[0]) if r and r[0] else None

    def chat_add(self, cid, role, text, meta=None):
        with self.lock, self._conn() as c:
            return c.execute("INSERT INTO case_chat(case_id,ts,role,text,meta) VALUES(?,?,?,?,?)",
                             (cid, time.time(), role, text, self.J(meta) if meta is not None else None)).lastrowid

    def chat(self, cid, c=None):
        own = c is None
        c = c or self._conn()
        try:
            return [{"id": r[0], "ts": r[1], "role": r[2], "text": r[3], "meta": json.loads(r[4]) if r[4] else None}
                    for r in c.execute("SELECT id,ts,role,text,meta FROM case_chat WHERE case_id=? ORDER BY id", (cid,))]
        finally:
            if own:
                c.close()

    def ai_add(self, cid, model, usd, detail):
        with self.lock, self._conn() as c:
            c.execute("INSERT INTO ai_usage(ts,case_id,model,usd,detail) VALUES(?,?,?,?,?)", (time.time(), cid, model, usd, self.J(detail)))

    def ai_spent_month(self):
        start = time.mktime(time.strptime(time.strftime("%Y-%m-01"), "%Y-%m-%d"))
        with self._conn() as c:
            r = c.execute("SELECT COALESCE(SUM(usd),0), COUNT(*) FROM ai_usage WHERE ts>=?", (start,)).fetchone()
            return float(r[0]), int(r[1])

    def meta_get(self, k, default=None):
        with self._conn() as c:
            r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
            return r[0] if r else default

    def meta_set(self, k, v):
        with self.lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))

    # ---- testy nastroju ----------------------------------------------
    def save_test(self, t):
        with self.lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO selftests VALUES(?,?,?,?)",
                      (t["tool"], t["ts"], t["verdict"], json.dumps(t, ensure_ascii=False)))

    def tests(self):
        with self._conn() as c:
            return {k: json.loads(b) for k, b in c.execute("SELECT tool, body FROM selftests")}

    # ---- pripady -------------------------------------------------
    def sync_incidents(self, run_id, findings, now=None, covered=None):
        """findings: seznam {key,title,severity,what,evidence,hint}. Kazdy beh = max. 1 vyskyt.
        Pripad, ktery se nevidi, se oznaci jako obnoveny (historie zustava); navrat ho znovu otevre."""
        now = now or time.time()
        with self.lock, self._conn() as c:
            seen = set()
            for f in findings:
                seen.add(f["key"])
                row = c.execute("SELECT status,last_run FROM incidents WHERE key=?", (f["key"],)).fetchone()
                ev = json.dumps(f.get("evidence"), ensure_ascii=False)
                if row is None:
                    c.execute("INSERT INTO incidents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (f["key"], f["title"], f["severity"], "open", now, now, 1, 0, None, f["what"], ev, f.get("hint"), run_id))
                    c.execute("INSERT INTO incident_log(key,ts,event) VALUES(?,?,?)", (f["key"], now, "otevřen"))
                elif row[1] == run_id:
                    continue
                else:
                    reopen = row[0] == "recovered"
                    c.execute("UPDATE incidents SET title=?,severity=?,status='open',last_seen=?,occurrences=occurrences+1,"
                              "reopened=reopened+?,recovered_at=NULL,what=?,evidence=?,hint=?,last_run=? WHERE key=?",
                              (f["title"], f["severity"], now, 1 if reopen else 0, f["what"], ev, f.get("hint"), run_id, f["key"]))
                    if reopen:
                        c.execute("INSERT INTO incident_log(key,ts,event) VALUES(?,?,?)", (f["key"], now, "závada se vrátila, případ znovu otevřen"))
            for (k,) in c.execute("SELECT key FROM incidents WHERE status='open'").fetchall():
                if k not in seen and (covered is None or covered(k)):
                    c.execute("UPDATE incidents SET status='recovered', recovered_at=? WHERE key=?", (now, k))
                    c.execute("INSERT INTO incident_log(key,ts,event) VALUES(?,?,?)", (k, now, "aktuálně se neprojevuje (obnoveno, neověřeno jako oprava)"))

    def incidents(self):
        with self._conn() as c:
            rows = c.execute("SELECT key,title,severity,status,first_seen,last_seen,occurrences,reopened,recovered_at,what,evidence,hint "
                             "FROM incidents ORDER BY (status='open') DESC, last_seen DESC LIMIT 200").fetchall()
            out = []
            ign = {k for (k,) in c.execute("SELECT key FROM ignored").fetchall()}
            for r in rows:
                log = c.execute("SELECT ts,event FROM incident_log WHERE key=? ORDER BY id DESC LIMIT 10", (r[0],)).fetchall()
                out.append({"ignored": r[0] in ign, "key": r[0], "title": r[1], "severity": r[2], "status": r[3], "first_seen": r[4],
                            "last_seen": r[5], "occurrences": r[6], "reopened": r[7], "recovered_at": r[8], "what": r[9],
                            "evidence": json.loads(r[10] or "null"), "hint": r[11], "timeline": [{"ts": t, "event": e} for t, e in log]})
            return out

    def set_ignored(self, key, ignore):
        with self.lock, self._conn() as c:
            if ignore:
                c.execute("INSERT OR REPLACE INTO ignored VALUES(?,?)", (key, time.time()))
                c.execute("INSERT INTO incident_log(key,ts,event) VALUES(?,?,?)", (key, time.time(), "označeno jako očekávané"))
            else:
                c.execute("DELETE FROM ignored WHERE key=?", (key,))
                c.execute("INSERT INTO incident_log(key,ts,event) VALUES(?,?,?)", (key, time.time(), "znovu sledováno"))

    def size(self):
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0
