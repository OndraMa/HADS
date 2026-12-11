"""1.7.3: oblasti zarizenim (odvozeni + hromadna akce), zaloha bez mista i bez logu, sken /share."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hads import context, generic, patterns


class G:
    name = context.Graph.name
    device_of = context.Graph.device_of
    area = context.Graph.area
    dev_name = context.Graph.dev_name

    def __init__(self):
        self.area_full = {"obyvak": {"area_id": "obyvak", "name": "Obývák"}, "chodba": {"area_id": "chodba", "name": "Chodba"},
                          "kuchyn": {"area_id": "kuchyn", "name": "Kuchyně"}}
        self.areas = {k: v["name"] for k, v in self.area_full.items()}
        self.devices = {
            "p1": {"id": "p1", "name": "TS0013", "name_by_user": "Obývák vypínač", "area_id": "obyvak", "identifiers": [["zha", "aa:bb"]]},
            "c1": {"id": "c1", "name": "Kanál 1", "identifiers": [["zha", "aa:bb-1"]]},
            "c3": {"id": "c3", "name": "Kanál 3", "identifiers": [["zha", "aa:bb-3"]]},
            "k1": {"id": "k1", "name": "Kanál 1", "identifiers": [["zha", "cc:dd-1"]]},
            "ph": {"id": "ph", "name": "Petrův iPhone", "model": "iPhone17,1"},
            "x": {"id": "x", "name": "Neznámé", "identifiers": [["foo", "1"]]},
            "svc": {"id": "svc", "name": "Home Assistant", "entry_type": "service"}}
        self.entities = {"light.obyvak_vypinac_svetlo": {"device_id": "c1"}, "light.chodba_svetlo": {"device_id": "c3"},
                         "light.kuchyne_led": {"device_id": "k1"}, "sensor.x": {"device_id": "x"}}
        self.states = {k: {"state": "on", "attributes": {}} for k in self.entities}


class V173Areas(unittest.TestCase):
    def test_infer(self):
        rows, unclear, personal = generic.infer_areas(G())
        m = {r["device_id"]: r["area_id"] for r in rows}
        self.assertEqual(m, {"c1": "obyvak", "c3": "chodba", "k1": "kuchyn"})
        self.assertIn("ovládá místnost Chodba", next(r for r in rows if r["device_id"] == "c3")["why"])
        self.assertEqual(personal, ["Petrův iPhone"])
        self.assertTrue(unclear and unclear[0].startswith("Neznámé"))

    def test_pattern_and_validate(self):
        g = G()
        inc = {"key": "hadocs:1", "title": "HADocs: 16 physical devices are missing an area", "evidence": {}}
        h = patterns.diagnose_incident(inc, g)
        p = h[0]["proposals"][0]
        self.assertEqual(p["action"], "devices_area_bulk")
        a = generic.DevicesAreaBulk()
        v = a.validate(p["params"], g)
        self.assertIn("Kanál 3", a.preview(v))
        g.devices["c1"]["area_id"] = "kuchyn"
        with self.assertRaises(ValueError):
            a.validate(p["params"], g)  # nikdy neprepisuje existujici oblast


class V173Backup(unittest.TestCase):
    def test_no_room_without_log(self):
        d = {"log_chyby": [], "ulohy": [], "disk": {"free_gb": 23.8}, "potreba_gb": 67.1,
             "obsazeni_disku": [{"co": "share", "gb": 59.3}], "share": {"folders": [["/share/velka", 55.0]], "complete": True}}
        kind, why = generic.backup_verdict(d)
        self.assertEqual(kind, "místo")
        h = patterns.diagnose_incident({"key": "sup:no_current_backup:system", "evidence": {}, "title": "x"}, None, {"zalohy": d})
        self.assertIn("nevznikne", h[0]["cause"])
        self.assertIn("/share/velka", " ".join(h[0]["manual"]))
        self.assertFalse(any(p["action"] == "backup_full" for x in h for p in x["proposals"]))

    def test_share_scan(self):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "big", "sub"))
        with open(os.path.join(root, "big", "sub", "f.bin"), "wb") as f:
            f.write(os.urandom(60 * 1024 * 1024))
        generic._share_cache.clear()
        r = generic.share_scan(root)
        self.assertTrue(r["complete"])
        self.assertEqual(r["folders"][0][0], os.path.join(root, "big"))
        self.assertGreater(r["folders"][0][1], 0.05)


if __name__ == "__main__":
    unittest.main()
