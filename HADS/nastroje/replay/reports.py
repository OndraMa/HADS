"""Test rozpoznani zarizeni z hlaseni na skutecnem snimku HA.
Hlaseni a ocekavana zarizeni jsou v reports.json (soukrome, v .gitignore); vzor: reports.example.json.
Spusteni: HADS_SNAPSHOT=ha_snapshot.json python3 reports.py"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import replay
replay.setup()
from hads import context, resolver

path = os.path.join(HERE, "reports.json")
if not os.path.exists(path):
    path = os.path.join(HERE, "reports.example.json")
R = json.load(open(path))
g = context.Graph()
bad = 0
for t, want in R:
    eids, res = resolver.resolve_report(g, t)
    ch = (res.get("chosen") or {}).get("name")
    top = [(c["name"], c["score"]) for c in res["candidates"][:3]]
    ok = (ch or "").strip() == want.strip()
    bad += not ok
    print(("OK " if ok else "XX ") + f"{t!r:50} -> {ch} [{res['confidence']}] chci={want} | {top}")
print("chyb:", bad, "z", len(R))
