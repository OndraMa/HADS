"""Oznameni v Home Assistantu (trvala oznameni). Schvaluje se v HADS."""
from . import addons as addons_mod, probes, writer

_LINK = {}


def link():
    if "v" not in _LINK:
        try:
            _LINK["v"] = "/hassio/ingress/" + addons_mod._data(probes.get("/addons/self/info")[1]).get("slug", "local_hads_new")
        except Exception:
            _LINK["v"] = "/hassio/ingress/local_hads_new"
    return _LINK["v"]


def send(nid, title, message, enabled=True):
    if not enabled:
        return False
    try:
        writer.service("persistent_notification", "create",
                       {"notification_id": f"hads_{nid}", "title": title[:120],
                        "message": message[:1500] + f"\n\n[Otevřít HADS]({link()})"})
        return True
    except Exception:
        return False


def dismiss(nid):
    try:
        writer.service("persistent_notification", "dismiss", {"notification_id": f"hads_{nid}"})
    except Exception:
        pass
