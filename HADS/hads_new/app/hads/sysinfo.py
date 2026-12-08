"""Zatez HADS a hostitele (cteni /proc, zadne zavislosti)."""
import os
import time

START = time.time()


def _kb(name):
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith(name + ":"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def snapshot(db_size=0):
    rss = None
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) // 1024
    except OSError:
        pass
    avail, total = _kb("MemAvailable"), _kb("MemTotal")
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = None
    return {
        "hads_rss_mib": rss,
        "mem_available_mib": avail // 1024 if avail else None,
        "mem_total_mib": total // 1024 if total else None,
        "load1": load,
        "uptime_s": int(time.time() - START),
        "db_kib": db_size // 1024,
    }
