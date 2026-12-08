"""Realisticky vypadajici domacnost pro testy rozpoznani (jmena a typy jako u bezne HAOS instalace)."""
import time
from hads import context

NOW = time.time()


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ts))


class Home:
    name = context.Graph.name
    device_of = context.Graph.device_of
    entry_of = context.Graph.entry_of
    area = context.Graph.area
    dev_name = context.Graph.dev_name
    device_entities = context.Graph.device_entities

    def __init__(self):
        self.area_full = {"kuchyn": {"area_id": "kuchyn", "name": "Kuchyně", "floor_id": "prizemi", "aliases": []},
                          "loznice": {"area_id": "loznice", "name": "Ložnice", "floor_id": "patro", "aliases": ["spaci pokoj"]},
                          "wc": {"area_id": "wc", "name": "WC", "floor_id": "prizemi", "aliases": ["záchod"]},
                          "koupelna": {"area_id": "koupelna", "name": "Koupelna", "floor_id": "patro"},
                          "obyvak": {"area_id": "obyvak", "name": "Obývák", "floor_id": "prizemi"},
                          "zahrada": {"area_id": "zahrada", "name": "Zahrada"}}
        self.areas = {k: a["name"] for k, a in self.area_full.items()}
        self.floors = {"prizemi": {"floor_id": "prizemi", "name": "Přízemí"}, "patro": {"floor_id": "patro", "name": "Patro"}}
        self.labels = {"venku": {"label_id": "venku", "name": "Venkovní"}}
        self.entries = {"zha1": {"entry_id": "zha1", "domain": "zha", "title": "ZHA"},
                        "ma1": {"entry_id": "ma1", "domain": "music_assistant", "title": "Music Assistant"},
                        "atv1": {"entry_id": "atv1", "domain": "apple_tv", "title": "Kuchyně"},
                        "mob1": {"entry_id": "mob1", "domain": "mobile_app", "title": "Karla iPhone"},
                        "mob2": {"entry_id": "mob2", "domain": "mobile_app", "title": "iPhone Petr"},
                        "esp1": {"entry_id": "esp1", "domain": "esphome", "title": "eink-pocasi"},
                        "esp2": {"entry_id": "esp2", "domain": "esphome", "title": "wc-obsazenost"},
                        "spook": {"entry_id": "spook", "domain": "spook", "title": "Spook"},
                        "sm": {"entry_id": "sm", "domain": "systemmonitor", "title": "System Monitor"},
                        "met": {"entry_id": "met", "domain": "met", "title": "Domov"}}
        D = {}

        def dev(i, name, area=None, man=None, model=None, entry_type=None, created=NOW - 200 * 86400, disabled=None, by_user=None, labels=()):
            D[i] = {"id": i, "name": name, "name_by_user": by_user, "area_id": area, "manufacturer": man, "model": model,
                    "entry_type": entry_type, "created_at": created, "disabled_by": disabled, "labels": list(labels)}
        dev("d_kstrop", "TS0505B", "kuchyn", "_TZ3210", "TS0505B", by_user="Kuchyň strop")
        dev("d_kled", "Paulmann LED pásek", "kuchyn", "Paulmann", "500.45")
        dev("d_lamp", "Lampa ložnice", "loznice", "IKEA", "TRADFRI bulb")
        dev("d_homepod", "Homepod", "kuchyn", "Apple", "HomePod mini")
        dev("d_atv", "Kuchyně", "kuchyn", "Apple", "HomePod mini")
        dev("d_karla", "Karla iPhone", None, "Apple", "iPhone 15")
        dev("d_petr", "iPhone Petr", None, "Apple", "iPhone 16 Pro")
        dev("d_eink", "eink-pocasi", "obyvak", "Espressif", "ESP32-S3")
        dev("d_wc", "wc-obsazenost", "wc", "Espressif", "ESP32-S3")
        dev("d_tloz", "Teploměr ložnice", "loznice", "SONOFF", "SNZB-02")
        dev("d_tkoup", "Teploměr koupelna", "koupelna", "SONOFF", "SNZB-02")
        dev("d_pracka", "Zásuvka pračka", "koupelna", "SONOFF", "S60ZBTPF")
        dev("d_zvonek", "SONOFF S60ZBTPF", None, "SONOFF", "S60ZBTPF", disabled="user", by_user="Zvonek zásuvka")
        dev("d_ha", "Home Assistant", None, None, None, entry_type="service")
        dev("d_ma", "Music Assistant", None, None, None, entry_type="service")
        dev("d_sm", "System Monitor", None, None, None, entry_type="service")
        dev("d_new", "Aqara FP2", "obyvak", "Aqara", "PS-S02D", created=NOW - 86400)
        dev("d_venku", "Venkovní teploměr", "zahrada", "SONOFF", "SNZB-02", labels=["venku"])
        self.devices = D
        E, S = {}, {}

        def ent(eid, name, d, entry, state="on", dc=None, cat=None, plat=None, attrs=None):
            E[eid] = {"entity_id": eid, "device_id": d, "config_entry_id": entry, "platform": plat or (self.entries.get(entry) or {}).get("domain"),
                      "entity_category": cat, "original_device_class": dc, "created_at": D.get(d, {}).get("created_at") if d else NOW - 300 * 86400}
            a = {"friendly_name": name}
            if dc:
                a["device_class"] = dc
            a.update(attrs or {})
            S[eid] = {"entity_id": eid, "state": state, "attributes": a}
        ent("light.kuchyn_strop", "Kuchyň strop", "d_kstrop", "zha1")
        ent("sensor.kuchyn_strop_lqi", "Kuchyň strop LQI", "d_kstrop", "zha1", "120", cat="diagnostic")
        ent("light.paulmann_led_pasek", "Paulmann LED pásek", "d_kled", "zha1", "off")
        ent("light.lampa_loznice", "Lampa ložnice", "d_lamp", "zha1", "off")
        ent("media_player.homepod", "Homepod", "d_homepod", "ma1", "paused")
        ent("media_player.kuchyne", "Kuchyně", "d_atv", "atv1", "idle")
        ent("remote.kuchyne", "Kuchyně", "d_atv", "atv1", "on")
        ent("device_tracker.karla_iphone", "Karla iPhone", "d_karla", "mob1", "not_home")
        ent("sensor.karla_iphone_battery_level", "Karla iPhone Battery Level", "d_karla", "mob1", "54", dc="battery")
        ent("device_tracker.iphone_petr", "iPhone Petr", "d_petr", "mob2", "home")
        ent("image.eink_pocasi_obrazovka", "eink-pocasi Obrazovka", "d_eink", "esp1", "2026-12-02")
        ent("sensor.eink_pocasi_wifi_signal", "eink-pocasi WiFi Signal", "d_eink", "esp1", "-61", dc="signal_strength", cat="diagnostic")
        ent("binary_sensor.wc_obsazenost_obsazeno", "wc-obsazenost Obsazeno", "d_wc", "esp2", "on", dc="occupancy")
        ent("sensor.wc_obsazenost_vzdalenost", "wc-obsazenost Vzdálenost", "d_wc", "esp2", "312", dc="distance")
        ent("sensor.wc_obsazenost_baterie", "wc-obsazenost Baterie", "d_wc", "esp2", "78", dc="battery")
        ent("sensor.teplomer_loznice_temperature", "Teploměr ložnice Temperature", "d_tloz", "zha1", "20.1", dc="temperature")
        ent("sensor.teplomer_loznice_humidity", "Teploměr ložnice Humidity", "d_tloz", "zha1", "48", dc="humidity")
        ent("sensor.teplomer_koupelna_temperature", "Teploměr koupelna Temperature", "d_tkoup", "zha1", "23.4", dc="temperature")
        ent("switch.zasuvka_pracka", "Zásuvka pračka", "d_pracka", "zha1", "on", dc="outlet")
        ent("sensor.zasuvka_pracka_power", "Zásuvka pračka Power", "d_pracka", "zha1", "3", dc="power")
        for x in ("air_quality", "alarm_control_panels", "areas", "automations", "binary_sensors", "buttons"):
            ent(f"sensor.{x}", x.replace("_", " ").title(), "d_ha", "spook", "5")
        ent("sensor.music_assistant_version", "Music Assistant Version", "d_ma", "ma1", "2.11.0")
        ent("sensor.system_monitor_memory_free", "System Monitor Memory free", "d_sm", "sm", "253")
        ent("binary_sensor.aqara_fp2_presence", "Aqara FP2 Presence", "d_new", "zha1", "unavailable", dc="presence")
        ent("sensor.venkovni_teplomer_temperature", "Venkovní teploměr Temperature", "d_venku", "zha1", "3.2", dc="temperature")
        ent("weather.domov", "Domov", None, "met", "cloudy")
        self.entities, self.states = E, S
