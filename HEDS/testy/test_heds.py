"""Regresní testy HEDS na reálných kalibračních intervalech.

Spuštění z kořene repozitáře:  python3 -m unittest discover -s HEDS/testy -v
Bez Home Assistantu: HA API se nahrazuje falešnou funkcí, /data míří do dočasné složky.
"""
import importlib.util, json, sys, tempfile, threading, unittest, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from data_kalibrace import rows  # noqa: E402


def load(version):
    src = (HERE.parent / "VERZE" / version / "zdroj" / "heds" / "heds.py").read_text(encoding="utf-8")
    tmp = tempfile.mkdtemp(prefix=f"heds_{version}_")
    src = src.replace('DATA=Path("/data")', f'DATA=Path({tmp!r})')
    spec = importlib.util.spec_from_loader(f"heds_{version.replace('.', '_')}", loader=None)
    mod = importlib.util.module_from_spec(spec)
    exec(compile(src, f"heds_{version}.py", "exec"), mod.__dict__)
    return mod


class FakeHA:
    def __init__(self, states):
        self.states, self.posts = states, []

    def __call__(self, path, method="GET", body=None):
        if method == "POST":
            self.posts.append((path, body)); return {}
        return self.states.get(path[len("/states/"):], {"state": "1"})


class Diagnostika(unittest.TestCase):
    def test_141_reprodukuje_falesny_rozpor(self):
        d = load("1.4.1").diagnostic(rows())
        self.assertEqual(d["diagnosis"], "energy_and_power_disagree")
        self.assertAlmostEqual(d["integrated_factor"], 1.045685, places=5)
        self.assertFalse(d["factor_approved"])

    def test_142_shoda_metod_a_schvaleni(self):
        d = load("1.4.2").diagnostic(rows())
        self.assertEqual((d["valid_raw_intervals"], d["valid_integrated_intervals"]), (17, 7))
        self.assertAlmostEqual(d["rolling_raw_factor"], 1.033949, places=5)
        self.assertAlmostEqual(d["raw_factor_same_intervals"], 1.030737, places=5)
        self.assertAlmostEqual(d["integrated_factor"], 1.024263, places=5)
        self.assertEqual(d["diagnosis"], "device_measurement_or_common_scaling")
        self.assertEqual(d["factor_source"], "raw_only")
        self.assertTrue(d["factor_approved"])

    def test_142_bez_legacy_korekce_blokuje_s_duvodem(self):
        m = load("1.4.2"); R = rows(); last = R[-1]
        ha = FakeHA({"sensor.vykon_celkem": {"state": "300", "last_reported": "2026-12-02T10:00:00+00:00"},
                     "sensor.elektromer_souhrn_dodavky": {"state": str(last["raw_kwh"] + 20)}})
        m.api = ha
        m.OPTIONS_FILE.write_text(json.dumps({"legacy_coverage_correction": False}))
        m.save_calibrations(R)
        out = m.add_cal(last["physical_kwh"] + 20.8)
        self.assertFalse(out["applied_to_helpers"])
        self.assertTrue(out["row"]["approval_reason"].startswith("power_conflict"))

    def test_142_schvaleni_zapise_helpery(self):
        m = load("1.4.2"); R = rows(); last = R[-1]
        ha = FakeHA({"sensor.vykon_celkem": {"state": "300", "last_reported": "2026-12-02T10:00:00+00:00"},
                     "sensor.elektromer_souhrn_dodavky": {"state": str(last["raw_kwh"] + 20)}})
        m.api = ha
        m.save_calibrations(R)
        out = m.add_cal(last["physical_kwh"] + 20.8, "<img src=x onerror=alert(1)>")
        self.assertTrue(out["applied_to_helpers"])
        written = {b["entity_id"] for _, b in ha.posts}
        for eid in ("input_number.elektromer_kalibrace_fyzicky", "input_number.elektromer_kalibrace_raw",
                    "input_number.elektromer_aktivni_koeficient"):
            self.assertIn(eid, written)


class Vzorkovani(unittest.TestCase):
    def test_drzene_a_odmitnute_mezery(self):
        m = load("1.4.2"); st = {}
        m.api = lambda path, method="GET", body=None: st.get(path[len("/states/"):], {"state": "1"})
        for ts, w in (("2026-12-01T10:00:00+00:00", 1000), ("2026-12-01T10:01:00+00:00", 1000),
                      ("2026-12-01T10:11:00+00:00", 500), ("2026-12-01T13:11:00+00:00", 500)):
            st["sensor.vykon_celkem"] = {"state": str(w), "last_reported": ts}; m.sample_power()
        s = m.integration_state()
        self.assertAlmostEqual(s["integrated_kwh"], (1000 * 60 + 1000 * 600) / 3.6e6, places=6)
        self.assertEqual((s["held_gap_count"], s["held_seconds"], s["rejected_gap_count"]), (1, 600.0, 1))


class Publikace(unittest.TestCase):
    def test_get_status_nezapisuje_a_publish_jen_zmeny(self):
        m = load("1.4.2"); ha = FakeHA({}); m.api = ha
        m.status(); self.assertEqual(len(ha.posts), 0)
        m.status(do_publish=True); first = len(ha.posts)
        m.status(do_publish=True); self.assertEqual(len(ha.posts), first)

    def test_hodnoty_v_rozsahu_helperu(self):
        m = load("1.4.2"); ha = FakeHA({}); m.api = ha
        m.publish({"suggested_factor": 3.0, "raw_error_pct": -80, "integrated_factor": None, "confidence": "x",
                   "power_confidence": "x", "diagnosis": "x"},
                  {"freshness": {"age_seconds": 999999, "state": "stale"}, "integration": {"integrated_kwh": 1}}, force=True)
        v = {b["entity_id"]: b["value"] for p, b in ha.posts if "input_number" in p}
        self.assertEqual(v["input_number.heds_kalibracni_koeficient_data"], 1.5)
        self.assertEqual(v["input_number.heds_odchylka_raw_procent_data"], -50)
        self.assertEqual(v["input_number.heds_stari_vykonoveho_reportu_data"], 86400)

    def test_ui_escapuje_poznamku(self):
        m = load("1.4.2"); m.api = FakeHA({})
        srv = m.ThreadingHTTPServer(("127.0.0.1", 0), m.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            html = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/").read().decode()
            self.assertIn("${esc(x.note)}", html)
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
