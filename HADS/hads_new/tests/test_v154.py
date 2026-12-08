"""1.5.4: hlaseni o hudbe – spravny prehravac, odpojeni protokolu MA, neobnovene prehravani, pojistna automatizace."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))
import test_v1 as v1
from test_v1 import R, POSTS
from hads import actions, context, generic, patterns, writer


class Base(unittest.TestCase):
    setUpClass = classmethod(v1.V1.setUpClass.__func__)
    setUp = v1.V1.setUp


class G:
    """Minimalni graf pro match()/match_devices()."""
    def __init__(self):
        self.devices = {"d1": {"id": "d1", "name": "Home Assistant", "entry_type": "service"},
                        "d2": {"id": "d2", "name": "Homepod"}, "d3": {"id": "d3", "name": "Kuchyně"}}
        self.entities = {"sensor.automations": {"device_id": "d1", "platform": "spook"},
                         "sensor.areas": {"device_id": "d1", "platform": "spook"},
                         "media_player.homepod": {"device_id": "d2", "platform": "music_assistant"},
                         "remote.kuchyne": {"device_id": "d3", "platform": "apple_tv"}}
        self.states = {k: {"state": "idle", "attributes": {}} for k in self.entities}
        self.areas = {}

    name = context.Graph.name
    device_of = context.Graph.device_of
    area = context.Graph.area
    dev_name = context.Graph.dev_name
    match_devices = context.Graph.match_devices
    match = context.Graph.match


TEXT = "Dnes cca 19:57 se samovolně vyplo rádio jako HomePod kde běžel Music Assistant"


class V154Match(unittest.TestCase):
    def test_service_device_and_home_vs_homepod(self):
        g = G()
        self.assertEqual([d["id"] for d in g.match_devices(TEXT)], ["d2"])
        m = g.match(TEXT)
        self.assertEqual(m[0], "media_player.homepod")
        self.assertNotIn("sensor.automations", m)
        self.assertEqual([d["id"] for d in g.match_devices("nefunguje kuchyni světlo")], ["d3"])  # cesky pad dal funguje


TL = {"history": {"media_player.homepod": [{"t": "19:40:00", "s": "playing", "title": "Express FM"},
                                           {"t": "19:57:03", "s": "unavailable"},
                                           {"t": "19:57:07", "s": "idle"}, {"t": "19:57:09", "s": "paused"}]},
      "logbook": [], "platforms": {"media_player.homepod": "music_assistant"},
      "ma_window": ["2026-12-01 19:30:00.000 INFO (MainThread) [music_assistant] nic",
                    "2026-12-01 19:57:03.101 INFO (MainThread) [music_assistant.players] Protocol airplay detached from player Homepod",
                    "2026-12-01 19:57:03.120 INFO (MainThread) [music_assistant.players] Protocol sendspin detached from player Homepod"],
      "ma_all": []}


class V154Timeline(unittest.TestCase):
    def test_detach_gap_no_resume(self):
        h = patterns.diagnose_timeline(dict(TL))
        self.assertIn("výpadek spojení", h[0]["cause"])
        self.assertIn("neobnovilo", h[0]["cause"])
        self.assertTrue(any("4 s nedostupný" in b for b in h[0]["because"]))
        self.assertTrue(any("detached" in b for b in h[0]["because"]))
        self.assertEqual(h[0]["proposals"][0]["action"], "automation_create")

    def test_gap_without_log_still_found(self):
        tl = dict(TL, ma_window=[])
        h = patterns.diagnose_timeline(tl)
        self.assertEqual(h[0]["confidence"], "střední")
        self.assertEqual(h[0]["proposals"][0]["params"]["template"], "resume_after_drop")

    def test_resumed_no_proposal(self):
        tl = dict(TL)
        tl["history"] = {"media_player.homepod": TL["history"]["media_player.homepod"] + [{"t": "19:58:00", "s": "playing"}]}
        h = patterns.diagnose_timeline(tl)
        self.assertEqual(h[0]["proposals"], [])

    def test_ma_focus_keeps_lines_near_stop(self):
        f = patterns.ma_focus(TL)
        self.assertEqual(len(f), 2)
        self.assertTrue(all("detached" in l for l in f))


class V154Create(Base):
    def test_template_validate_execute_rollback(self):
        a = actions.CATALOG["automation_create"]

        class GG:
            states = {"media_player.homepod": {}}
            def name(self, e): return "Homepod"
        R.pop("/core/api/config/automation/config/hads_resume_after_drop_homepod", None)
        p = a.validate({"template": "resume_after_drop", "entity_id": "media_player.homepod"}, GG())
        self.assertEqual(p["id"], "hads_resume_after_drop_homepod")
        self.assertIn("media_player.media_play", generic._calls(p["config"]))
        a.execute(p)
        self.assertEqual(POSTS[-2][0], "/core/api/config/automation/config/hads_resume_after_drop_homepod")
        self.assertIn("unavailable", a.preview(p))

    def test_denied_domains_and_prefix(self):
        a = actions.CATALOG["automation_create"]
        with self.assertRaises(ValueError):
            a.validate({"id": "hads_x_unlock", "config": {"triggers": [{"trigger": "time", "at": "01:00"}],
                                                           "actions": [{"action": "lock.unlock", "target": {"entity_id": "lock.dvere"}}]}})
        with self.assertRaises(ValueError):
            a.validate({"id": "moje", "config": {"triggers": [], "actions": []}})
        self.assertTrue(writer._allowed("/core/api/config/automation/config/hads_resume_after_drop_homepod", writer.DELETE_ALLOW))
        self.assertFalse(writer._allowed("/core/api/config/automation/config/1700000000", writer.DELETE_ALLOW))


if __name__ == "__main__":
    unittest.main()
