"""Replay: HADS proti skutecnym datum z HA (snimek ha_snapshot.json). Nic se neposila ven.
Spusti plnou kontrolu (collector + findings + incidenty), z kazdeho otevreneho nalezu postavi pripad, u kazdeho navrhu
zkusi validaci a nahled, a pro sadu realistickych hlaseni overi rozpoznani zarizeni. Vypise vse podezrele."""
import json, os, re, sys, tempfile, threading, time, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "hads_new", "app")
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(HERE, "..", "..", "hads_new", "tests"))
SNAP = json.load(open(os.environ.get("HADS_SNAPSHOT", os.path.join(HERE, "ha_snapshot.json"))))
TOKEN = "replaytoken"
CALLS, POSTS = [], []


def ok(d):
    return 200, {"result": "ok", "data": d}


def sup_routes():
    r = {"/info": ok(SNAP["info"]), "/supervisor/info": ok(SNAP["supervisor"]), "/core/info": ok(SNAP["core"]),
         "/os/info": ok(SNAP["os"]), "/host/info": ok(SNAP["host"]), "/addons": ok(SNAP["addons"]),
         "/resolution/info": ok(SNAP["resolution"]), "/backups": ok(SNAP["backups"]), "/dns/info": ok(SNAP["dns"]),
         "/jobs/info": ok(SNAP["jobs"]), "/network/info": ok(SNAP["network"]), "/supervisor/ping": ok({}),
         "/core/api/": (200, {"message": "API running."}), "/core/api/config": (200, SNAP["config"]),
         "/core/api/states": (200, SNAP["states"]), "/core/api/services": (200, services()),
         "/core/api/error_log": (200, ""), "/core/logs": (200, core_log_text()), "/supervisor/logs": (200, ""),
         "/host/logs": (200, "")}
    for slug, i in SNAP["addon_info"].items():
        r[f"/addons/{slug}/info"] = ok(i)
        r[f"/addons/{slug}/stats"] = ok({"cpu_percent": 0.5, "memory_usage": 50 * 2**20, "memory_limit": 1800 * 2**20})
        r[f"/addons/{slug}/logs"] = (200, "")
    for s in SNAP["states"]:
        r[f"/core/api/states/{s['entity_id']}"] = (200, s)
    return r


def services():
    doms = sorted({s["entity_id"].split(".")[0] for s in SNAP["states"]} | {"homeassistant", "recorder", "logger", "zha_toolkit", "spook",
                                                                            "watchman", "music_assistant", "dratek_eink"})
    return [{"domain": d, "services": {"reload": {}, "turn_on": {}, "turn_off": {}}} for d in doms]


def core_log_text():
    out = []
    for e in SNAP["syslog"]:
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.get("timestamp") or time.time()))
        for m in e.get("message") or []:
            out.append(f"{ts}.000 {e.get('level')} (MainThread) [{e.get('name')}] {m}")
    return "\n".join(out)


R = sup_routes()


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _out(self, code, body, ctype="application/json"):
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        if isinstance(body, str):
            ctype = "text/plain"
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_GET(self):
        p = self.path.split("?")[0]
        CALLS.append(p)
        if p in R:
            return self._out(*R[p])
        if p.startswith(("/core/api/history", "/core/api/logbook")):
            return self._out(200, [])
        if p.startswith("/core/api/config/automation/config/") or p.startswith("/core/api/config/script/config/"):
            return self._out(404, {"message": "Resource not found"})
        if p.startswith("/core/api/diagnostics"):
            return self._out(404, {"message": "no"})
        return self._out(404, {"message": "not found " + p})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        POSTS.append((self.path, body[:200]))
        return self._out(200, {"result": "ok", "data": {}})

    do_DELETE = do_POST


def ws_results():
    return {"get_states": SNAP["states"], "config/entity_registry/list": SNAP["entities"],
            "config/device_registry/list": SNAP["devices"], "config/area_registry/list": SNAP["areas"],
            "config/floor_registry/list": SNAP["floors"], "config/label_registry/list": SNAP["labels"],
            "config_entries/get": SNAP["entries"], "repairs/list_issues": SNAP["repairs"], "system_log/list": SNAP["syslog"],
            "get_config": SNAP["config"], "zha/devices": [], "search/related": {}, "config/entity_registry/get_entries": {},
            "recorder/validate_statistics": {}, "recorder/get_statistics_metadata": [], "trace/list": [],
            "config_entries/flow/progress": [], "system_health/info": {}, "config/entity_registry/list_for_display": {"entities": []}}


def setup():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    import test_f1 as f1
    f1.TOKEN = TOKEN
    port = []
    f1.ws_server(port, ws_results())
    data = tempfile.mkdtemp()
    opts = os.path.join(data, "options.json")
    json.dump({"interval_min": 30, "notify": False, "ai_api_key": "", "ai_on_report": False}, open(opts, "w"))
    os.environ.update(HADS_SUPERVISOR_URL=f"http://127.0.0.1:{srv.server_address[1]}", SUPERVISOR_TOKEN=TOKEN, HADS_TIMEOUT="5",
                      HADS_WS_URL=f"ws://127.0.0.1:{port[0]}/core/websocket", HADS_DATA=data, HADS_OPTIONS=opts, TZ="Europe/Prague")
    time.tzset()
    from hads import main as hm
    hm.APP = hm.App()
    return hm


def main():
    hm = setup()
    from hads import engine, actions, context, resolver, collector
    st = hm.APP.store
    t0 = time.time()
    hm.do_run("replay")
    print(f"== kontrola {time.time() - t0:.1f} s")
    lt = st.latest()
    for r in lt["results"]:
        if r["state"] not in ("ok",):
            print(f"  zdroj {r['state']:8} {r['key']}: {r['summary'][:120]}")
    incs = st.incidents()
    print(f"== nalezy: {len(incs)}")
    for i in incs:
        print(f"  [{i['severity']}] {i['key']} | {i['title'][:100]}")
    # pripad z kazdeho nalezu
    print("== pripady z nalezu")
    issues = []
    for i in incs:
        try:
            cid = engine.case_from_incident(st, i, {}, use_ai=False, background=False)
            c = st.case(cid)
            hy = [h["cause"][:140] for h in c["hypotheses"]]
            print(f"  #{cid} {i['key']} -> {c['status']} | ents={c['subjects'].get('entities')[:4]}")
            for h in hy:
                print(f"       příčina: {h}")
            for p in c["proposals"]:
                a = actions.CATALOG.get(p["action"])
                try:
                    g = context.Graph()
                    a.validate(p["params"], g)
                    pv = a.preview(p["params"])
                    print(f"       návrh {p['action']}: {p['label'][:90]} | validace OK")
                except Exception as e:
                    print(f"       návrh {p['action']}: {p['label'][:90]} | VALIDACE SELHALA: {e}")
                    issues.append((i["key"], p["action"], str(e)))
        except Exception:
            print(f"  !! {i['key']}: " + traceback.format_exc()[-400:])
            issues.append((i["key"], "case", traceback.format_exc()[-200:]))
    print("== problémy:", json.dumps(issues, ensure_ascii=False, indent=1))
    return st


if __name__ == "__main__":
    main()
