"""Klient WebSocket API Music Assistant (ws://<aplikace>:8095/ws). Vyzaduje token z MA (uzivatel s pravem upravit prehravace).
Cteni: config/players, config/players/get_entries. Zapis (jen pres akci po schvaleni): config/players/save."""
import itertools, re

from . import addons as addons_mod, logsum, probes
from .wsclient import WS, WSError

READ = {"config/players", "config/players/get", "config/players/get_entries", "players/all", "info"}
WRITE = {"config/players/save"}
MODE_KEY = "streaming_mode"
MODE_CS = {"auto": "automaticky", "ap2_ptp": "AirPlay 2 (PTP)", "ap2_ntp": "AirPlay 2 (NTP)",
           "ap2_compat": "AirPlay 2 kompatibilní", "raop": "AirPlay 1 (RAOP)"}


class MAError(Exception):
    pass


def ma_url(opts):
    if (opts or {}).get("music_assistant_url"):
        return opts["music_assistant_url"].rstrip("/")
    a = next((x for x in addons_mod.list_addons() if re.search(r"music[-_ ]?assistant", x.get("slug", "") + x.get("name", ""), re.I)), None)
    if not a:
        raise MAError("Music Assistant není nainstalovaný")
    i = addons_mod._data(probes.get(f"/addons/{a['slug']}/info")[1])
    return f"ws://{i.get('hostname')}:8095/ws"


class MA:
    def __init__(self, opts, timeout=20):
        tok = (opts.get("music_assistant_token") or "").strip()
        if not tok:
            raise MAError("token Music Assistant není zadaný v nastavení HADS (music_assistant_token)")
        self.ws = WS(ma_url(opts), timeout)
        self.ids = itertools.count(1)
        try:
            self.ws.recv_json()  # uvitaci zprava se server info
            self._call("auth", {"token": tok})
        except Exception:
            self.ws.close()
            raise

    def _call(self, cmd, args=None):
        mid = str(next(self.ids))
        self.ws.send_json({"message_id": mid, "command": cmd, "args": args or {}})
        for _ in range(500):
            m = self.ws.recv_json()
            if str(m.get("message_id")) != mid:
                continue  # udalosti
            if m.get("error_code") is not None or m.get("error"):
                raise MAError(f"{cmd}: {logsum.mask(m.get('details') or m.get('error') or m.get('error_code'))[:160]}")
            if m.get("partial"):
                continue
            return m.get("result")
        raise MAError("bez odpovědi")

    def read(self, cmd, args=None):
        if cmd not in READ:
            raise MAError("příkaz není čtecí")
        return self._call(cmd, args)

    def write(self, cmd, args):
        if cmd not in WRITE:
            raise MAError("zápis není povolený")
        return self._call(cmd, args)

    def close(self):
        self.ws.close()


def find_player(m, name_or_id):
    want = str(name_or_id).lower()
    for p in m.read("config/players") or []:
        if want in (str(p.get("player_id")).lower(), str(p.get("name") or "").lower(), str(p.get("default_name") or "").lower()):
            return p
    return None


def mode_entry(m, player_id):
    for e in m.read("config/players/get_entries", {"player_id": player_id}) or []:
        if str(e.get("key", "")).endswith(MODE_KEY):
            return e
    return None


def current_value(m, player_id, key, entry=None):
    """Ulozena hodnota volby. get_entries vraci definice (vychozi hodnoty); skutecna hodnota je v config/players/get."""
    try:
        cfg = m.read("config/players/get", {"player_id": player_id}) or {}
        v = (cfg.get("values") or {}).get(key)
        if isinstance(v, dict):
            v = v.get("value")
        if v not in (None, ""):
            return v
    except MAError:
        pass
    e = entry or {}
    return e.get("value") if e.get("value") not in (None, "") else (e.get("default_value") or "auto")
