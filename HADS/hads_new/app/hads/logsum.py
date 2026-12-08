"""Shrnuti textovych protokolu: pocty urovni a otisky opakovanych chyb. Surovy log se neuklada."""
import re
from collections import Counter

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LEVEL = re.compile(r"\b(CRITICAL|FATAL|ERROR|WARN(?:ING)?|Traceback)\b")
TS = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?")
NUM = re.compile(r"\b0x[0-9a-fA-F]+\b|\b[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}\b|\b\d+(?:\.\d+)*\b")
SECRET = re.compile(r"(?i)(bearer\s+|token[=:]\s*|password[=:]\s*|api[_-]?key[=:]\s*)\S+|[A-Za-z0-9_\-]{40,}")
URLCRED = re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@")


SECRETPATH = re.compile(r"(:9583/)\S+")


def mask(text):
    text = SECRETPATH.sub(r"\1***", str(text))
    text = URLCRED.sub(r"\1***@", str(text))
    return SECRET.sub(lambda m: (m.group(1) or "") + "***", text)


def fingerprint(line):
    line = TS.sub("", line)
    line = NUM.sub("#", line)
    return re.sub(r"\s+", " ", line).strip()[:160]


EXC = re.compile(r"^([\w.]+(?:Error|Exception|Exit|Interrupt|Timeout|Refused|Failure)[\w.]*)(:.*)?$")


def summarize(text, top=5):
    """Pocty a otisky. Traceback se nepocita jako dalsi chyba: jeho posledni radek (vyjimka) se pripoji k chybe nad nim."""
    levels, groups = Counter(), {}
    last, in_tb = None, False
    for raw in text.splitlines():
        line = ANSI.sub("", raw).rstrip()
        s = line.strip()
        if not s:
            continue
        if s.startswith("Traceback (most recent call last)"):
            in_tb = True
            continue
        if in_tb:
            if line[:1] in (" ", "\t") or s.startswith(("File ", "During handling", "The above exception")):
                continue
            m = EXC.match(s)
            if m:
                in_tb = False
                exc = mask(s)[:160]
                if last is not None:
                    if "exception" not in last:
                        last["exception"] = exc
                        last["example"] = (last["example"][:150] + " → " + exc)[:300]
                else:
                    g = groups.setdefault(fingerprint(s), {"fp": fingerprint(s), "level": "ERROR", "count": 0, "example": exc})
                    g["count"] += 1
                    levels["ERROR"] += 1
                continue
            in_tb = False
        m = LEVEL.search(s)
        if not m:
            continue
        lvl = m.group(1)
        lvl = "ERROR" if lvl in ("CRITICAL", "FATAL") else "WARNING" if lvl.startswith("WARN") else lvl
        levels[lvl] += 1
        fp = fingerprint(s)
        g = groups.setdefault(fp, {"fp": fp, "level": lvl, "count": 0, "example": mask(s)[:220]})
        g["count"] += 1
        last = g if lvl == "ERROR" else None
    ranked = sorted(groups.values(), key=lambda g: (g["level"] != "ERROR", -g["count"]))[:top]
    return {"errors": levels["ERROR"], "warnings": levels["WARNING"], "top": ranked}
