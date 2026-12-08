#!/usr/bin/env bash
# HEDS 1.4.2 installer (Home Energy Diagnostic Suite)
# SPUSTENI: bash /config/HEDS_update_1.4.2.sh
# NESPOUSTEJTE: python /config/HEDS_update_1.4.2.sh
set -Eeuo pipefail

APP_DIR="/addons/heds"
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="/config/heds_source_backup_${STAMP}"
BRIDGE="/config/packages/heds_bridge.yaml"

die() { echo "[HEDS][ERROR] $*" >&2; exit 1; }

echo "======================================================"
echo " HEDS 1.4.2 - drzene mezery, srovnani na stejnych intervalech"
echo "======================================================"
echo
echo "Zachova /data, kalibracni body, entity, HA bridge a aktivni kalibraci."
echo "Aktivni koeficient se zmeni az pri dalsim fyzickem odectu."
echo
read -r -p "Pro aktualizaci napis: HEDS142 " ACK
[ "$ACK" = "HEDS142" ] || die "Zruseno."

mkdir -p "$BACKUP_DIR"
[ -d "$APP_DIR" ] && cp -a "$APP_DIR"/. "$BACKUP_DIR"/
[ -f "$BRIDGE" ] && cp -a "$BRIDGE" "$BACKUP_DIR/heds_bridge.yaml.bak"
echo "Zaloha: $BACKUP_DIR"

restore() {
  echo "[HEDS] Obnovuji zalohu..." >&2
  [ -f "$BACKUP_DIR/heds.py" ] && cp -a "$BACKUP_DIR"/heds.py "$BACKUP_DIR"/config.yaml "$BACKUP_DIR"/Dockerfile "$APP_DIR"/ 2>/dev/null || true
  [ -f "$BACKUP_DIR/heds_bridge.yaml.bak" ] && cp -a "$BACKUP_DIR/heds_bridge.yaml.bak" "$BRIDGE" || true
}

mkdir -p "$APP_DIR" /config/packages
cat > "$APP_DIR/config.yaml" <<'HEDS_EOF_CONFIG_YAML'
name: "HEDS - Home Energy Diagnostic Suite"
description: "Diagnostika a kalibrační workflow elektroměru s confidence a synchronizací HA helperů."
version: "1.4.2"
slug: "heds"
init: false
arch:
  - aarch64
  - amd64
startup: application
boot: auto
ingress: true
ingress_port: 8100
panel_icon: "mdi:meter-electric-outline"
panel_title: "HEDS"
homeassistant_api: true
hassio_api: true
options:
  raw_energy_entity: "sensor.elektromer_souhrn_dodavky"
  corrected_energy_entity: "sensor.elektromer_kwh_srovnane"
  power_entity: "sensor.vykon_celkem"
  physical_input_entity: "input_number.elektromer_fyzicky_odecet"
  calibrate_button_entity: "input_button.elektromer_kalibrovat"
  active_factor_entity: "input_number.elektromer_aktivni_koeficient"
  calibration_physical_entity: "input_number.elektromer_kalibrace_fyzicky"
  calibration_raw_entity: "input_number.elektromer_kalibrace_raw"
  sample_seconds: 10
  event_poll_seconds: 5
  max_fresh_gap_seconds: 120
  min_interval_kwh: 10.0
  rolling_intervals: 5
  factor_min: 0.97
  factor_max: 1.07
  quirk_energy_divisor: 100
  publish_ha_sensors: true
  auto_apply_to_helpers: true
  power_quality_good_pct: 95.0
  power_quality_high_pct: 98.0
  power_runtime_min_pct: 95.0
  power_rolling_intervals: 5
  power_consistency_tolerance: 0.01
  hold_max_gap_seconds: 1800
  legacy_coverage_correction: true
  power_blend_enabled: false
  power_conflict_blocks_approval: true
  publish_seconds: 60
schema:
  raw_energy_entity: str
  corrected_energy_entity: str
  power_entity: str
  physical_input_entity: str
  calibrate_button_entity: str
  active_factor_entity: str
  calibration_physical_entity: str
  calibration_raw_entity: str
  sample_seconds: int(5,300)
  event_poll_seconds: int(2,60)
  max_fresh_gap_seconds: int(20,1800)
  min_interval_kwh: float(0.1,10000)
  rolling_intervals: int(1,20)
  factor_min: float(0.5,1.5)
  factor_max: float(0.5,1.5)
  quirk_energy_divisor: int(1,100000)
  publish_ha_sensors: bool
  auto_apply_to_helpers: bool
  power_quality_good_pct: float(80,100)
  power_quality_high_pct: float(80,100)
  power_runtime_min_pct: float(80,100)
  power_rolling_intervals: int(1,20)
  power_consistency_tolerance: float(0.001,0.1)
  hold_max_gap_seconds: int(60,86400)
  legacy_coverage_correction: bool
  power_blend_enabled: bool
  power_conflict_blocks_approval: bool
  publish_seconds: int(15,3600)
HEDS_EOF_CONFIG_YAML

cat > "$APP_DIR/Dockerfile" <<'HEDS_EOF_DOCKERFILE'
FROM python:3.13-alpine
ARG BUILD_VERSION
ARG BUILD_ARCH
RUN apk add --no-cache tzdata
WORKDIR /app
COPY heds.py /app/heds.py
LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="app" io.hass.arch="${BUILD_ARCH}"
EXPOSE 8100
CMD ["python3", "-u", "/app/heds.py"]
HEDS_EOF_DOCKERFILE

cat > "$APP_DIR/heds.py" <<'HEDS_EOF_HEDS_PY'
#!/usr/bin/env python3
from __future__ import annotations
import datetime as dt, json, math, os, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION="1.4.2"; PORT=8100; SUPERVISOR="http://supervisor"
TOKEN=os.environ.get("SUPERVISOR_TOKEN","")
DATA=Path("/data"); DATA.mkdir(parents=True,exist_ok=True)
OPTIONS_FILE=DATA/"options.json"; CAL_FILE=DATA/"calibrations.json"; INT_FILE=DATA/"power_integration.json"; SYNC_FILE=DATA/"ha_sync_state.json"
LOCK=threading.RLock()
DEFAULTS={"raw_energy_entity":"sensor.elektromer_souhrn_dodavky","corrected_energy_entity":"sensor.elektromer_kwh_srovnane","power_entity":"sensor.vykon_celkem","physical_input_entity":"input_number.elektromer_fyzicky_odecet","calibrate_button_entity":"input_button.elektromer_kalibrovat","active_factor_entity":"input_number.elektromer_aktivni_koeficient","calibration_physical_entity":"input_number.elektromer_kalibrace_fyzicky","calibration_raw_entity":"input_number.elektromer_kalibrace_raw","sample_seconds":10,"event_poll_seconds":5,"max_fresh_gap_seconds":120,"min_interval_kwh":10.0,"rolling_intervals":5,"factor_min":0.97,"factor_max":1.07,"quirk_energy_divisor":100,"publish_ha_sensors":True,"auto_apply_to_helpers":True,"hold_max_gap_seconds":1800,"legacy_coverage_correction":True,"power_blend_enabled":False,"power_conflict_blocks_approval":True,"publish_seconds":60}

def log(m): print(f"[HEDS] {m}",flush=True)
def now_iso(): return dt.datetime.now().astimezone().isoformat(timespec="seconds")
def load_json(p,d):
    try: return json.loads(p.read_text(encoding="utf-8")) if p.exists() else d
    except Exception as e: log(f"WARN read {p.name}: {e}"); return d
def save_json(p,v):
    t=p.with_suffix(p.suffix+".tmp"); t.write_text(json.dumps(v,indent=2,ensure_ascii=False),encoding="utf-8"); t.replace(p)
def options():
    d=dict(DEFAULTS); x=load_json(OPTIONS_FILE,{})
    if isinstance(x,dict): d.update(x)
    return d
def api(path,method="GET",body=None):
    h={"Authorization":f"Bearer {TOKEN}"}; data=None
    if body is not None: data=json.dumps(body).encode(); h["Content-Type"]="application/json"
    q=urllib.request.Request(SUPERVISOR+"/core/api"+path,data=data,headers=h,method=method)
    with urllib.request.urlopen(q,timeout=15) as r: b=r.read()
    return json.loads(b.decode()) if b else {}
def call_service(domain,service,data):
    return api(f"/services/{domain}/{service}","POST",data)
def get_state(eid):
    try: return api("/states/"+urllib.parse.quote(eid,safe="._"))
    except Exception as e: return {"state":"unavailable","error":str(e)}
def num(v,d=None):
    try:
        x=float(v); return x if math.isfinite(x) else d
    except: return d

def parse_ts(v):
    if not v: return None
    try: return dt.datetime.fromisoformat(str(v).replace("Z","+00:00")).timestamp()
    except Exception: return None

def source_timestamp(obj):
    return obj.get("last_reported") or obj.get("last_updated") or obj.get("last_changed")

def integration_state():
    x=load_json(INT_FILE,{})
    return {
        "integrated_kwh":float(x.get("integrated_kwh",0.0)),
        "covered_seconds":float(x.get("covered_seconds",0.0)),
        "runtime_seconds":float(x.get("runtime_seconds",0.0)),
        "last_poll_ts":num(x.get("last_poll_ts")),
        "last_source_ts":x.get("last_source_ts"),
        "last_source_epoch":num(x.get("last_source_epoch")),
        "last_source_power_w":num(x.get("last_source_power_w",x.get("last_power_w"))),
        "samples":int(x.get("samples",0)),
        "fresh_reports":int(x.get("fresh_reports",0)),
        "stale_polls":int(x.get("stale_polls",0)),
        "invalid_samples":int(x.get("invalid_samples",0)),
        "report_gap_count":int(x.get("report_gap_count",0)),
        "report_gap_sum_s":float(x.get("report_gap_sum_s",0.0)),
        "max_report_gap_s":float(x.get("max_report_gap_s",0.0)),
        "rejected_gap_count":int(x.get("rejected_gap_count",0)),
        "held_gap_count":int(x.get("held_gap_count",0)),
        "held_seconds":float(x.get("held_seconds",0.0)),
        "held_kwh":float(x.get("held_kwh",0.0)),
    }

def sample_power():
    o=options(); obj=get_state(o["power_entity"]); p=num(obj.get("state")); src_text=source_timestamp(obj); src_epoch=parse_ts(src_text)
    st=integration_state(); now_epoch=time.time(); prev_poll=num(st.get("last_poll_ts"))
    if prev_poll is not None:
        gap=now_epoch-prev_poll
        if 0<gap<=max(60,int(o["sample_seconds"])*4): st["runtime_seconds"]+=gap
    st["last_poll_ts"]=now_epoch; st["samples"]+=1
    if p is None or p<0 or src_epoch is None:
        st["invalid_samples"]+=1; save_json(INT_FILE,st); return
    if st.get("last_source_ts")==src_text:
        st["stale_polls"]+=1; save_json(INT_FILE,st); return
    st["fresh_reports"]+=1
    prev_epoch=num(st.get("last_source_epoch")); prev_power=num(st.get("last_source_power_w"))
    if prev_epoch is not None and prev_power is not None:
        gap=src_epoch-prev_epoch
        if gap>0:
            st["report_gap_count"]+=1; st["report_gap_sum_s"]+=gap; st["max_report_gap_s"]=max(st["max_report_gap_s"],gap)
            if gap<=int(o["max_fresh_gap_seconds"]):
                st["integrated_kwh"]+=((prev_power+p)/2.0)*gap/3600000.0; st["covered_seconds"]+=gap
            elif gap<=max(int(o["max_fresh_gap_seconds"]),int(o.get("hold_max_gap_seconds",1800))):
                # 1.4.2: Zigbee reports on change -> a silent gap means the power stayed
                # at the last reported value. Integrate it as held power (zero-order hold).
                e=prev_power*gap/3600000.0
                st["integrated_kwh"]+=e; st["held_kwh"]+=e; st["held_seconds"]+=gap; st["held_gap_count"]+=1
            else: st["rejected_gap_count"]+=1
    st["last_source_ts"]=src_text; st["last_source_epoch"]=src_epoch; st["last_source_power_w"]=p
    save_json(INT_FILE,st)

def sampler():
    while True:
        try: sample_power()
        except Exception as e: log(f"WARN sampler: {e}")
        time.sleep(max(5,int(options()["sample_seconds"])))

def calibrations():
    x=load_json(CAL_FILE,[]); return x if isinstance(x,list) else []
def save_calibrations(x): save_json(CAL_FILE,x)

def freshness_live(st):
    age=(time.time()-st["last_source_epoch"]) if st.get("last_source_epoch") is not None else None
    avg=(st["report_gap_sum_s"]/st["report_gap_count"]) if st["report_gap_count"]>0 else None
    lim=int(options()["max_fresh_gap_seconds"])
    state="unknown" if age is None else "fresh" if age<=lim else "stale" if age<=lim*3 else "very_stale"
    return {"state":state,"age_seconds":age,"average_report_gap_s":avg,"max_report_gap_s":st["max_report_gap_s"],"fresh_reports":st["fresh_reports"],"stale_polls":st["stale_polls"],"rejected_gap_count":st["rejected_gap_count"],"held_gap_count":st["held_gap_count"],"held_seconds":st["held_seconds"]}

def live():
    o=options(); pobj=get_state(o["power_entity"]); st=integration_state()
    return {"timestamp":now_iso(),"raw_kwh":num(get_state(o["raw_energy_entity"]).get("state")),"corrected_kwh":num(get_state(o["corrected_energy_entity"]).get("state")),"power_w":num(pobj.get("state")),"power_source_timestamp":source_timestamp(pobj),"integration":st,"freshness":freshness_live(st)}

def _legacy_correction():
    return bool(options().get("legacy_coverage_correction",True))

def intervals(rows):
    out=[]
    for a,b in zip(rows,rows[1:]):
        pd=b["physical_kwh"]-a["physical_kwh"]; rd=b["raw_kwh"]-a["raw_kwh"]; idel=b["integrated_kwh"]-a["integrated_kwh"]
        covered=float(b.get("covered_seconds",0))-float(a.get("covered_seconds",0)); runtime=float(b.get("runtime_seconds",0))-float(a.get("runtime_seconds",0))
        fresh=int(b.get("fresh_reports",0))-int(a.get("fresh_reports",0)); rejected=int(b.get("rejected_gap_count",0))-int(a.get("rejected_gap_count",0))
        legacy="held_seconds" not in a
        held=float(b.get("held_seconds",0))-float(a.get("held_seconds",0)) if not legacy else 0.0
        if legacy and "held_seconds" in b:
            # interval spanning the 1.4.2 upgrade: held counters started from zero after the upgrade
            held=float(b.get("held_seconds",0))
        try: elapsed=(dt.datetime.fromisoformat(b["timestamp"])-dt.datetime.fromisoformat(a["timestamp"])).total_seconds()
        except: elapsed=0
        reset=(runtime<0 or covered<0 or fresh<0 or rejected<0 or idel<0 or held<0)
        ha=(runtime/elapsed*100) if elapsed>0 and not reset else None; zf=(covered/elapsed*100) if elapsed>0 and not reset else None
        cov=(min(100.0,(covered+held)/elapsed*100)) if elapsed>0 and not reset else None
        # 1.4.2: energy estimate used for the power factor.
        # New intervals already contain held-gap energy. Legacy intervals (recorded before 1.4.2)
        # lost the energy of rejected gaps, so optionally scale them by their coverage.
        est=None; method="reset" if reset else "measured"
        if not reset and idel>0:
            est=idel
            if legacy and _legacy_correction() and cov and 50.0<=cov<100.0:
                est=idel/(cov/100.0); method="legacy_scaled"
            elif legacy: method="legacy_unscaled"
        out.append({"from_id":a["id"],"to_id":b["id"],"physical_delta_kwh":pd,"raw_delta_kwh":rd,"integrated_delta_kwh":idel,"raw_error_pct":((pd-rd)/pd*100) if pd>0 else None,"integrated_error_pct":((pd-idel)/pd*100) if pd>0 and not reset else None,"raw_factor":pd/rd if rd>0 else None,"integrated_factor":pd/est if est else None,"integrated_est_delta_kwh":est,"integrated_est_error_pct":((pd-est)/pd*100) if pd>0 and est else None,"power_method":method,"heds_availability_pct":ha,"zigbee_freshness_pct":zf,"coverage_pct":cov,"held_seconds":held,"fresh_reports":fresh,"rejected_gaps":rejected,"counter_reset":reset})
    return out

def diagnostic(rows):
    o=options()
    ints=intervals(rows)

    # RAW: only sufficiently long physical intervals, same as before.
    valid=[
        x for x in ints
        if x["physical_delta_kwh"]>=float(o["min_interval_kwh"])
        and x["raw_delta_kwh"]>0
    ]
    recent=valid[-max(1,int(o["rolling_intervals"])):]

    def fac(items,key):
        den=sum(
            x[key] for x in items
            if x.get(key) is not None and x[key]>0
        )
        phys=sum(
            x["physical_delta_kwh"] for x in items
            if x.get(key) is not None and x[key]>0
        )
        return phys/den if den>0 else None

    rf=fac(valid,"raw_delta_kwh")
    rrf=fac(recent,"raw_delta_kwh")

    runtime_min=float(o.get("power_runtime_min_pct",95.0))
    freshness_good=float(o.get("power_quality_good_pct",95.0))
    freshness_high=float(o.get("power_quality_high_pct",98.0))
    power_roll_n=max(1,int(o.get("power_rolling_intervals",5)))
    consistency_tol=float(o.get("power_consistency_tolerance",0.01))

    for x in ints:
        if x.get("counter_reset"):
            x["power_quality"]="reset"
        elif (x["heds_availability_pct"] or 0)<runtime_min:
            x["power_quality"]="poor"
        elif (x["coverage_pct"] or 0)>=freshness_high:
            x["power_quality"]="high"
        elif (x["coverage_pct"] or 0)>=freshness_good:
            x["power_quality"]="good"
        else:
            x["power_quality"]="poor"

    # Power interval is usable only if it already passed RAW minimum interval
    # and has good enough runtime/freshness, with no cumulative-counter reset.
    iv=[
        x for x in valid
        if not x.get("counter_reset")
        and x["integrated_delta_kwh"]>0
        and x.get("integrated_est_delta_kwh")
        and (x["heds_availability_pct"] or 0)>=runtime_min
        and (x["coverage_pct"] or 0)>=freshness_good
    ]

    # Rolling power trend: last N valid power intervals (default 5).
    power_recent=iv[-power_roll_n:]
    power_factor_all=fac(iv,"integrated_est_delta_kwh")
    inf=fac(power_recent,"integrated_est_delta_kwh")
    # 1.4.2: compare RAW and power on the SAME intervals (1.4.1 compared different periods).
    raw_same=fac(power_recent,"raw_delta_kwh")

    power_phys=sum(x["physical_delta_kwh"] for x in iv)
    if len(iv)>=5 and power_phys>=100:
        power_conf="high"
    elif len(iv)>=3 and power_phys>=50:
        power_conf="medium"
    elif len(iv)>0:
        power_conf="low"
    else:
        power_conf="none"

    ps=sum(x["physical_delta_kwh"] for x in valid)
    rs=sum(x["raw_delta_kwh"] for x in valid)
    ep=(ps-rs)/ps*100 if ps>0 else None

    conf=(
        "high" if len(valid)>=5 and ps>=200
        else "medium" if len(valid)>=3 and ps>=50
        else "low" if valid
        else "insufficient"
    )

    raw_for_compare=raw_same if raw_same is not None else (rrf or rf)
    power_consistent=(
        raw_for_compare is not None
        and inf is not None
        and abs(raw_for_compare-inf)<=consistency_tol
    )
    power_conflict=(
        power_conf in ("medium","high")
        and raw_for_compare is not None
        and inf is not None
        and not power_consistent
    )

    # Diagnose only from power once its evidence is at least MEDIUM.
    # LOW power confidence is informative, but cannot accuse RAW of disagreement.
    diagnosis="insufficient"
    if rf is not None and power_conf=="none":
        diagnosis="raw_only_waiting_for_quality_power"
    elif rf is not None and power_conf=="low":
        diagnosis="raw_power_trend_building"
    elif rf is not None and inf is not None and power_conf in ("medium","high"):
        rb=abs(raw_for_compare-1)
        ib=abs(inf-1)
        between=abs(raw_for_compare-inf)
        if between>consistency_tol:
            diagnosis="energy_and_power_disagree"
        elif rb>0.005 and ib<0.005:
            diagnosis="energy_counter_or_quirk"
        elif rb>0.005 and ib>0.005:
            # both methods agree within tolerance and both deviate from 1 -> the CT coils/device scale
            diagnosis="device_measurement_or_common_scaling"
        else:
            diagnosis="no_clear_fault"

    # Calibration policy:
    # - while power confidence is NONE/LOW, power MUST NOT affect active factor;
    # - once power is MEDIUM/HIGH AND agrees with RAW, use a conservative blend
    #   with RAW dominant (2/3 RAW, 1/3 power);
    # - if trustworthy power disagrees, do not auto-approve a new active factor.
    # 1.4.2: the active factor maps the HA raw counter onto the physical meter,
    # so by default it comes from RAW only (physical delta / raw delta).
    # Power integration stays a diagnostic cross-check; blending is optional.
    blend=bool(o.get("power_blend_enabled",False))
    if rrf is not None:
        if blend and power_conf in ("medium","high") and power_consistent and inf is not None:
            suggested=((2.0*rrf)+inf)/3.0
            factor_source="raw_plus_power"
        else:
            suggested=rrf
            factor_source="raw_only"
    else:
        suggested=rf
        factor_source="raw_only"

    factor_in_range=(
        suggested is not None
        and float(o["factor_min"])<=suggested<=float(o["factor_max"])
    )
    blocks=bool(o.get("power_conflict_blocks_approval",True))
    factor_approved=(
        conf in ("medium","high")
        and factor_in_range
        and not (power_conflict and blocks)
    )

    return {
        "valid_raw_intervals":len(valid),
        "valid_integrated_intervals":len(iv),
        "overall_physical_kwh":ps,
        "raw_error_pct":ep,
        "raw_factor":rf,
        "rolling_raw_factor":rrf,
        "integrated_factor":inf,
        "raw_factor_same_intervals":raw_same,
        "power_blend_enabled":blend,
        "power_conflict_blocks_approval":blocks,
        "legacy_coverage_correction":_legacy_correction(),
        "integrated_factor_all":power_factor_all,
        "power_confidence":power_conf,
        "power_physical_kwh":power_phys,
        "power_consistent":power_consistent,
        "power_conflict":power_conflict,
        "power_consistency_tolerance":consistency_tol,
        "factor_source":factor_source,
        "suggested_factor":suggested,
        "factor_in_range":factor_in_range,
        "factor_approved":factor_approved,
        "confidence":conf,
        "diagnosis":diagnosis,
        "interval_rows":ints,
        "quirk_energy_divisor":int(o["quirk_energy_divisor"]),
        "power_runtime_min_pct":runtime_min,
        "power_quality_good_pct":freshness_good,
        "power_quality_high_pct":freshness_high,
        "power_rolling_intervals":power_roll_n,
    }


BRIDGE_NUMBERS = {
    "input_number.heds_kalibracni_koeficient_data": ("suggested_factor", 6),
    "input_number.heds_odchylka_raw_procent_data": ("raw_error_pct", 4),
    "input_number.heds_integracni_koeficient_data": ("integrated_factor", 6),
    "input_number.heds_integrace_vykonu_data": ("integrated_kwh", 5),
    "input_number.heds_stari_vykonoveho_reportu_data": ("age_seconds", 1),
    "input_number.heds_posledni_fyzicky_odecet_data": ("last_physical_kwh", 3),
}
# min/max of the helpers in heds_bridge.yaml; values outside would make set_value fail
BRIDGE_LIMITS = {
    "input_number.heds_kalibracni_koeficient_data": (0.5, 1.5),
    "input_number.heds_odchylka_raw_procent_data": (-50, 50),
    "input_number.heds_integracni_koeficient_data": (0.5, 1.5),
    "input_number.heds_integrace_vykonu_data": (0, 9999999),
    "input_number.heds_stari_vykonoveho_reportu_data": (0, 86400),
    "input_number.heds_posledni_fyzicky_odecet_data": (0, 9999999),
}
_PUBLISHED={}; _PUBLISHED_AT=[0.0]; FULL_REFRESH_S=900
BRIDGE_TEXTS = {
    "input_text.heds_duvera_data": "confidence",
    "input_text.heds_duvera_vykonu_data": "power_confidence",
    "input_text.heds_freshness_vykonu_data": "freshness_state",
    "input_text.heds_diagnostika_data": "diagnosis",
    "input_text.heds_posledni_kalibrace_schvalena_data": "last_approved",
}

def entity_exists(eid):
    obj=get_state(eid)
    return obj.get("state") not in ("unavailable", None) and "error" not in obj

def set_input_text(eid,value):
    return call_service("input_text","set_value",{"entity_id":eid,"value":str(value)})

def pub(eid,state,attrs):
    # Fallback only. HEDS 1.4.1.1 primarily uses persistent HA helpers + YAML template sensors.
    try:
        api("/states/"+urllib.parse.quote(eid,safe="._"),"POST",{"state":str(state),"attributes":attrs})
    except Exception as e:
        log(f"WARN publish fallback {eid}: {e}")

def publish(d,l,force=False):
    if not options().get("publish_ha_sensors",True):
        return
    if time.time()-_PUBLISHED_AT[0]>FULL_REFRESH_S:
        force=True

    fr=l["freshness"]; rows=calibrations(); last=rows[-1] if rows else None
    last_physical=last.get("physical_kwh") if last else None
    last_approved="yes" if last and last.get("approved_for_active_factor") else "no"

    values = {
        "suggested_factor": d.get("suggested_factor"),
        "raw_error_pct": d.get("raw_error_pct"),
        "integrated_factor": d.get("integrated_factor"),
        "integrated_kwh": l["integration"].get("integrated_kwh"),
        "age_seconds": fr.get("age_seconds"),
        "last_physical_kwh": last_physical,
        "confidence": d.get("confidence","insufficient"),
        "power_confidence": d.get("power_confidence","none"),
        "freshness_state": fr.get("state","unknown"),
        "diagnosis": d.get("diagnosis","insufficient"),
        "last_approved": last_approved,
    }

    bridge_ok=True
    for eid,(key,digits) in BRIDGE_NUMBERS.items():
        value=values.get(key)
        if value is None:
            continue
        lo,hi=BRIDGE_LIMITS.get(eid,(-1e12,1e12))
        v=round(min(hi,max(lo,float(value))),digits)
        if not force and _PUBLISHED.get(eid)==v:
            continue
        try:
            set_input_number(eid,v); _PUBLISHED[eid]=v
        except Exception as e:
            bridge_ok=False
            log(f"WARN bridge number {eid}: {e}")

    for eid,key in BRIDGE_TEXTS.items():
        v=str(values.get(key,"unknown"))
        if not force and _PUBLISHED.get(eid)==v:
            continue
        try:
            set_input_text(eid,v); _PUBLISHED[eid]=v
        except Exception as e:
            bridge_ok=False
            log(f"WARN bridge text {eid}: {e}")

    # During first boot before Core restart/packages load, keep old REST states as fallback.
    # Once bridge helpers exist, registered template entities in heds_bridge.yaml own these IDs.
    if bridge_ok and force:
        _PUBLISHED_AT[0]=time.time()
    if not bridge_ok:
        _PUBLISHED.clear()
        pub("sensor.heds_duvera",d["confidence"],{"friendly_name":"HEDS důvěra","diagnosis":d["diagnosis"],"suggested_factor":d.get("suggested_factor"),"factor_approved":d.get("factor_approved"),"valid_raw_intervals":d["valid_raw_intervals"],"overall_physical_kwh":d["overall_physical_kwh"]})
        pub("sensor.heds_duvera_vykonu",d.get("power_confidence","none"),{"friendly_name":"HEDS důvěra výkonu","valid_power_intervals":d.get("valid_integrated_intervals",0),"power_physical_kwh":d.get("power_physical_kwh",0),"rolling_power_factor":d.get("integrated_factor")})
        pub("sensor.heds_posledni_fyzicky_odecet",last_physical if last_physical is not None else "unknown",{"friendly_name":"HEDS poslední fyzický odečet","unit_of_measurement":"kWh"})
        pub("sensor.heds_posledni_kalibrace_schvalena",last_approved,{"friendly_name":"HEDS poslední kalibrace schválena"})
        pub("sensor.heds_odchylka_raw_procent",round(d["raw_error_pct"],4) if d["raw_error_pct"] is not None else "unknown",{"friendly_name":"HEDS raw odchylka","unit_of_measurement":"%"})
        pub("sensor.heds_kalibracni_koeficient",round(d["suggested_factor"],6) if d["suggested_factor"] is not None else "unknown",{"friendly_name":"HEDS kalibrační koeficient"})
        pub("sensor.heds_integracni_koeficient",round(d["integrated_factor"],6) if d["integrated_factor"] is not None else "unknown",{"friendly_name":"HEDS koeficient z výkonu"})
        pub("sensor.heds_integrace_vykonu",round(l["integration"]["integrated_kwh"],5),{"friendly_name":"HEDS integrace výkonu","unit_of_measurement":"kWh"})
        pub("sensor.heds_stari_vykonoveho_reportu",round(fr["age_seconds"],1) if fr["age_seconds"] is not None else "unknown",{"friendly_name":"HEDS stáří výkonového reportu","unit_of_measurement":"s"})
        pub("sensor.heds_freshness_vykonu",fr["state"],{"friendly_name":"HEDS čerstvost výkonu"})
        pub("sensor.heds_diagnostika",d["diagnosis"],{"friendly_name":"HEDS diagnostika"})

def status(do_publish=False):
    # 1.4.2: GET /api/status is read-only; HA helpers are refreshed by publisher().
    rows=calibrations(); l=live(); d=diagnostic(rows)
    if do_publish: publish(d,l)
    return {"version":VERSION,"options":options(),"live":l,"calibrations":rows,"diagnostics":d}

def publisher():
    while True:
        try: status(do_publish=True)
        except Exception as e: log(f"WARN publisher: {e}")
        time.sleep(max(15,int(options().get("publish_seconds",60))))
def set_input_number(eid,value):
    return call_service("input_number","set_value",{"entity_id":eid,"value":float(value)})

def add_cal(physical,note="",source="web"):
    l=live()
    if l["raw_kwh"] is None: raise ValueError("Raw energetická entita nemá číselnou hodnotu.")
    if physical<=0: raise ValueError("Fyzický odečet musí být větší než 0.")
    st=l["integration"]
    with LOCK:
        rows=calibrations()
        if rows and physical<=rows[-1]["physical_kwh"]: raise ValueError("Nový fyzický odečet musí být vyšší než poslední.")
        if rows and l["raw_kwh"]<=rows[-1]["raw_kwh"]: raise ValueError("Raw energetický čítač od posledního bodu nevzrostl.")
        rid=max([int(x.get("id",0)) for x in rows] or [0])+1
        row={"id":rid,"timestamp":now_iso(),"physical_kwh":round(float(physical),4),"raw_kwh":round(l["raw_kwh"],4),"corrected_kwh":round(l["corrected_kwh"],4) if l["corrected_kwh"] is not None else None,"integrated_kwh":round(st["integrated_kwh"],6),"covered_seconds":round(st["covered_seconds"],1),"runtime_seconds":round(st["runtime_seconds"],1),"fresh_reports":int(st["fresh_reports"]),"rejected_gap_count":int(st["rejected_gap_count"]),"held_seconds":round(st["held_seconds"],1),"held_kwh":round(st["held_kwh"],6),"held_gap_count":int(st["held_gap_count"]),"power_w":round(l["power_w"],2) if l["power_w"] is not None else None,"note":str(note or "")[:200],"source":source}
        prospective=rows+[row]; d=diagnostic(prospective)
        approved=bool(d["factor_approved"])
        if d["confidence"] not in ("medium","high"): reason=f"confidence={d['confidence']}"
        elif not d["factor_in_range"]: reason=f"factor {d['suggested_factor']} outside range"
        elif d["power_conflict"] and d["power_conflict_blocks_approval"]: reason=f"power_conflict raw={d['raw_factor_same_intervals']} power={d['integrated_factor']}"
        else: reason="approved"
        row["approved_for_active_factor"]=approved; row["approval_reason"]=reason; row["suggested_factor_at_save"]=d["suggested_factor"]; row["confidence_at_save"]=d["confidence"]
        rows.append(row); save_calibrations(rows)
    applied=False
    if approved and options().get("auto_apply_to_helpers",True):
        o=options()
        try:
            set_input_number(o["calibration_physical_entity"],physical)
            set_input_number(o["calibration_raw_entity"],l["raw_kwh"])
            set_input_number(o["active_factor_entity"],d["suggested_factor"])
            applied=True; log(f"Approved calibration #{rid}: physical={physical}, raw={l['raw_kwh']}, factor={d['suggested_factor']}")
        except Exception as e:
            row["approved_for_active_factor"]=False; row["approval_reason"]=f"HA helper apply failed: {e}"
            with LOCK:
                rows=calibrations()
                for x in rows:
                    if x.get("id")==rid: x.update(row)
                save_calibrations(rows)
            log(f"WARN helper apply failed: {e}")
    else:
        log(f"Diagnostic calibration #{rid} saved but not applied: {reason}")
    try: publish(d,live(),force=True)
    except Exception as e: log(f"WARN publish after calibration: {e}")
    return {"ok":True,"row":row,"diagnostics":d,"applied_to_helpers":applied}

def del_cal(rid):
    with LOCK:
        rows=calibrations(); nr=[x for x in rows if int(x["id"])!=rid]
        if len(nr)==len(rows): raise ValueError("Bod nenalezen.")
        save_calibrations(nr)
    return {"ok":True}

def dashboard_watcher():
    log("HA dashboard calibration watcher started")
    initialized=False
    while True:
        try:
            o=options()
            btn=get_state(o["calibrate_button_entity"])
            button_state=btn.get("state")
            sync=load_json(SYNC_FILE,{})
            prev=sync.get("last_button_state")

            # input_button state itself is the timestamp of the last real press.
            # On app/Core start we only memorize it; never calibrate from last_updated.
            if not initialized or prev is None:
                save_json(SYNC_FILE,{
                    "last_button_state":button_state,
                    "last_result":"initialized"
                })
                initialized=True
            elif button_state and button_state not in ("unknown","unavailable") and button_state!=prev:
                physical=num(get_state(o["physical_input_entity"]).get("state"))
                if physical is None or physical<=0:
                    result="ignored_invalid_physical_input"
                    log("Dashboard calibration press ignored: physical input is empty or <= 0.")
                else:
                    try:
                        out=add_cal(physical,"Kalibrace z HA dashboardu","ha_dashboard")
                        result="applied" if out.get("applied_to_helpers") else "saved_diagnostic_only"
                    except Exception as e:
                        result=f"error: {e}"
                        log(f"WARN dashboard calibration: {e}")
                save_json(SYNC_FILE,{
                    "last_button_state":button_state,
                    "last_result":result
                })
        except Exception as e:
            log(f"WARN dashboard watcher: {e}")
        time.sleep(max(2,int(options()["event_poll_seconds"])))

HTML="""<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HEDS</title>
<style>:root{color-scheme:dark}*{box-sizing:border-box}body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:0;background:#0f172a;color:#e5e7eb}.wrap{max-width:1240px;margin:auto;padding:18px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:12px}.card{background:#182235;border:1px solid #334155;border-radius:14px;padding:15px}h1{margin:0;font-size:25px}.sub,.small{color:#94a3b8}.sub{margin:5px 0 18px}.label{font-size:12px;color:#94a3b8;text-transform:uppercase}.value{font-size:21px;font-weight:700;margin-top:5px}input{width:100%;padding:10px;background:#0f172a;color:#fff;border:1px solid #475569;border-radius:9px}button{padding:10px 14px;border:0;border-radius:9px;background:#2563eb;color:#fff;font-weight:700}.red{background:#991b1b}.form{display:grid;grid-template-columns:1fr 1fr auto;gap:10px;align-items:end}.scroll{overflow:auto}table{width:100%;border-collapse:collapse}th,td{padding:8px 6px;border-bottom:1px solid #334155;text-align:left;font-size:13px;white-space:nowrap}@media(max-width:720px){.form{grid-template-columns:1fr}}</style>
</head><body><div class="wrap"><h1>HEDS 1.4.2 · diagnostika + kalibrace</h1><div class="sub">Fyzický elektroměr → HEDS confidence → bezpečné převzetí koeficientu do HA helperů.</div>
<div class="grid"><div class="card"><div class="label">Důvěra</div><div id="trust" class="value">…</div></div><div class="card"><div class="label">Koeficient schválen</div><div id="factorApproved" class="value">…</div></div><div class="card"><div class="label">Raw energie HA</div><div id="raw" class="value">…</div></div><div class="card"><div class="label">Korigovaný HA</div><div id="corr" class="value">…</div></div><div class="card"><div class="label">Aktuální výkon</div><div id="power" class="value">…</div></div><div class="card"><div class="label">Integrace výkonu</div><div id="integ" class="value">…</div></div><div class="card"><div class="label">Raw odchylka</div><div id="pct" class="value">…</div></div><div class="card"><div class="label">Raw koeficient</div><div id="rf" class="value">…</div><div id="rfsame" class="small"></div></div><div class="card"><div class="label">Koeficient z výkonu</div><div id="ifac" class="value">…</div></div><div class="card"><div class="label">Důvěra výkonu</div><div id="pconf" class="value">…</div></div><div class="card"><div class="label">Diagnóza</div><div id="diag" class="value">…</div><div id="conf" class="small"></div></div></div>
<div class="grid" style="margin-top:12px"><div class="card"><div class="label">Čerstvost reportu</div><div id="freshState" class="value">…</div></div><div class="card"><div class="label">Stáří reportu</div><div id="age" class="value">…</div></div><div class="card"><div class="label">Průměrný interval</div><div id="avgGap" class="value">…</div></div><div class="card"><div class="label">Nejdelší mezera</div><div id="maxGap" class="value">…</div></div><div class="card"><div class="label">Čerstvé reporty</div><div id="freshCount" class="value">…</div></div><div class="card"><div class="label">Odmítnuté mezery</div><div id="rejectCount" class="value">…</div></div><div class="card"><div class="label">Držené mezery</div><div id="heldCount" class="value">…</div><div id="heldSec" class="small"></div></div></div>
<div class="card" style="margin-top:12px"><div class="label">Quirk audit</div><div class="small" style="margin-top:7px">Zemismart total energy atribut 0x0201, Metering divisor <b id="divisor">100</b>. HEDS 1.4.2 integruje výkon mezi skutečnými HA reporty; mezery do <b id="holdMax">1800</b> s počítá s posledním hlášeným výkonem, delší (výpadky) vynechá. Koeficient pro HA = fyzický Δ / raw Δ; výkon slouží jako kontrola. Entity: raw <b id="eRaw"></b>, korigovaná <b id="eCorr"></b>, výkon <b id="ePow"></b>.</div></div>
<div class="card" style="margin-top:12px"><div class="label">Nový fyzický odečet</div><div class="form" style="margin-top:8px"><div><div class="small">Fyzický stav [kWh]</div><input id="reading" placeholder="např. 8010,8"></div><div><div class="small">Poznámka</div><input id="note" placeholder="roční odečet"></div><button onclick="add()">Uložit</button></div><div id="msg" class="small"></div></div>
<div class="card" style="margin-top:12px"><div class="label">Intervaly</div><div class="scroll"><table><thead><tr><th>Interval</th><th>Fyzický Δ</th><th>Raw Δ</th><th>Integrace Δ</th><th>Raw chyba</th><th>Integr. chyba</th><th>HEDS běh</th><th>Zigbee freshness</th><th>Pokrytí</th><th>Metoda</th><th>Reporty</th><th>Mezery</th><th>Kvalita výkonu</th></tr></thead><tbody id="rows"></tbody></table></div></div>
<div class="card" style="margin-top:12px"><div class="label">Kalibrační body</div><div class="scroll"><table><thead><tr><th>Čas</th><th>Fyzický</th><th>Raw</th><th>Integrace</th><th>Poznámka</th><th></th></tr></thead><tbody id="points"></tbody></table></div></div>
<script>const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const f=(v,n=3)=>v==null?'—':Number(v).toFixed(n);const labels={insufficient:'zatím málo dat',raw_only_waiting_for_quality_power:'raw trend známý · čekám na první validní výkonový interval',raw_power_trend_building:'raw trend známý · výkonový trend se potvrzuje',energy_counter_or_quirk:'podezření: energy counter / quirk',device_measurement_or_common_scaling:'podezření: měření zařízení / společný scale',energy_and_power_disagree:'raw energie a výkon si odporují',no_clear_fault:'bez jednoznačné chyby'};const freshLabels={fresh:'čerstvý',stale:'zastaralý',very_stale:'velmi starý',unknown:'neznámý'};async function load(){let d=await(await fetch('api/status',{cache:'no-store'})).json(),l=d.live,g=d.diagnostics,p=d.calibrations,fr=l.freshness;trust.textContent=g.confidence;factorApproved.textContent=g.factor_approved?'ANO':'NE';raw.textContent=f(l.raw_kwh)+' kWh';corr.textContent=f(l.corrected_kwh)+' kWh';power.textContent=f(l.power_w,0)+' W';integ.textContent=f(l.integration.integrated_kwh,5)+' kWh';pct.textContent=g.raw_error_pct==null?'—':f(g.raw_error_pct)+' %';rf.textContent=f(g.rolling_raw_factor,6);rfsame.textContent='na výkonových intervalech: '+f(g.raw_factor_same_intervals,6);heldCount.textContent=fr.held_gap_count??0;heldSec.textContent=f(fr.held_seconds,0)+' s';holdMax.textContent=d.options.hold_max_gap_seconds;eRaw.textContent=d.options.raw_energy_entity;eCorr.textContent=d.options.corrected_energy_entity;ePow.textContent=d.options.power_entity;ifac.textContent=f(g.integrated_factor,6);pconf.textContent=g.power_confidence||'none';diag.textContent=labels[g.diagnosis]||g.diagnosis;conf.textContent='důvěra: '+g.confidence+' · raw '+g.valid_raw_intervals+' · výkon '+g.valid_integrated_intervals+' ('+(g.power_confidence||'none')+')';divisor.textContent=g.quirk_energy_divisor;freshState.textContent=freshLabels[fr.state]||fr.state;age.textContent=f(fr.age_seconds,1)+' s';avgGap.textContent=f(fr.average_report_gap_s,1)+' s';maxGap.textContent=f(fr.max_report_gap_s,1)+' s';freshCount.textContent=fr.fresh_reports;rejectCount.textContent=fr.rejected_gap_count;rows.innerHTML=[...g.interval_rows].reverse().map(x=>`<tr><td>#${x.from_id}→#${x.to_id}</td><td>${f(x.physical_delta_kwh)}</td><td>${f(x.raw_delta_kwh)}</td><td>${f(x.integrated_delta_kwh)}</td><td>${f(x.raw_error_pct)} %</td><td>${f(x.integrated_est_error_pct)} %</td><td>${f(x.heds_availability_pct,1)} %</td><td>${f(x.zigbee_freshness_pct,1)} %</td><td>${f(x.coverage_pct,1)} %</td><td>${esc(x.power_method)}</td><td>${x.fresh_reports}</td><td>${x.rejected_gaps}</td><td>${esc(x.power_quality||'—')}</td></tr>`).join('');points.innerHTML=[...p].reverse().map(x=>`<tr><td>${esc(x.timestamp)}</td><td>${f(x.physical_kwh)}</td><td>${f(x.raw_kwh)}</td><td>${f(x.integrated_kwh,5)}</td><td>${esc(x.note)}</td><td><button class="red" onclick="delp(${Number(x.id)})">Smazat</button></td></tr>`).join('')}async function add(){let n=Number(reading.value.replace(',','.'));if(!Number.isFinite(n)){msg.textContent='Neplatné číslo';return}let r=await fetch('api/calibrations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({physical_kwh:n,note:note.value})}),d=await r.json();msg.textContent=r.ok?('Odečet uložen'+(d.applied_to_helpers?' a koeficient převzat do HA.':' (koeficient nepřevzat: '+d.row.approval_reason+').')):'Chyba: '+d.error;if(r.ok){reading.value='';note.value='';load()}}async function delp(id){if(!confirm('Smazat bod #'+id+'?'))return;await fetch('api/calibrations/'+id,{method:'DELETE'});load()}load();setInterval(load,30000);</script>
</div></body></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self,fmt,*a): log("WEB "+fmt%a)
    def sendb(self,b,ct,code=200):
        self.send_response(code); self.send_header("Content-Type",ct); self.send_header("Content-Length",str(len(b))); self.send_header("Cache-Control","no-store"); self.end_headers(); self.wfile.write(b)
    def js(self,o,c=200): self.sendb(json.dumps(o,ensure_ascii=False).encode(),"application/json; charset=utf-8",c)
    def route(self): return urllib.parse.unquote(self.path.split("?",1)[0]).lstrip("/")
    def body(self):
        n=int(self.headers.get("Content-Length","0") or 0); return json.loads((self.rfile.read(n) if n else b"{}").decode())
    def do_GET(self):
        if self.route()=="": return self.sendb(HTML.encode(),"text/html; charset=utf-8")
        if self.route()=="api/status":
            try: return self.js(status())
            except Exception as e: return self.js({"error":str(e)},500)
        self.send_error(404)
    def do_POST(self):
        if self.route()=="api/calibrations":
            try:
                b=self.body(); v=b.get("physical_kwh"); v=v.replace(",",".") if isinstance(v,str) else v
                return self.js(add_cal(float(v),b.get("note",""),"web"),201)
            except Exception as e: return self.js({"error":str(e)},400)
        self.send_error(404)
    def do_DELETE(self):
        p=self.route()
        if p.startswith("api/calibrations/"):
            try: return self.js(del_cal(int(p.rsplit("/",1)[1])))
            except Exception as e: return self.js({"error":str(e)},400)
        self.send_error(404)

def main():
    log(f"HEDS {VERSION} started"); threading.Thread(target=sampler,daemon=True).start(); threading.Thread(target=dashboard_watcher,daemon=True).start(); threading.Thread(target=publisher,daemon=True).start()
    s=ThreadingHTTPServer(("0.0.0.0",PORT),H); s.daemon_threads=True; log(f"Web UI :{PORT}"); s.serve_forever()
if __name__=="__main__": main()
HEDS_EOF_HEDS_PY

cat > "$APP_DIR/README.md" <<'HEDS_EOF_README_MD'
# HEDS 1.4.2

HEDS = Home Energy Diagnostic Suite. Porovnává fyzický elektroměr s měřením
proudových cívek v Home Assistantu a počítá korekční koeficient
(fyzický Δ / raw Δ), který se převezme do HA helperů.

## Změny 1.4.2
- Mezery mezi Zigbee reporty do `hold_max_gap_seconds` (výchozí 1800 s) se integrují
  s posledním hlášeným výkonem. Delší mezery (výpadky) se dál vynechají.
- Intervaly zapsané před 1.4.2 se pro koeficient z výkonu přepočítají podle pokrytí
  (`legacy_coverage_correction`), protože energie z odmítnutých mezer v nich chybí.
- RAW a výkon se porovnávají na stejných intervalech.
- Aktivní koeficient se počítá jen z RAW (`power_blend_enabled: false`). Výkon slouží
  jako nezávislá kontrola. Blend 2/3 RAW + 1/3 výkon jde zapnout.
- `approval_reason` uvádí i blokaci kvůli rozporu s výkonem.
- HA helpery obnovuje vlákno každých `publish_seconds` (výchozí 60 s) a zapisuje jen změny.
  `GET /api/status` už do HA nic nezapisuje.
- Hodnoty se omezí na min/max helperů; UI escapuje poznámky.
- `sensor.heds_integrace_vykonu`: `state_class: total_increasing`.

Entity, `/data`, kalibrační body i HA bridge jsou beze změny.
HEDS_EOF_README_MD

cat > "$APP_DIR/DOCS.md" <<'HEDS_EOF_DOCS_MD'
# HEDS 1.4.2

## Jak to funguje
1. Zapíšeš fyzický stav elektroměru (`input_number.elektromer_fyzicky_odecet`)
   a stiskneš `input_button.elektromer_kalibrovat`, nebo ho uložíš v UI.
2. HEDS uloží bod: fyzický stav, raw stav cívek a integraci výkonu.
3. Koeficient = součet fyzických Δ / součet raw Δ za posledních `rolling_intervals`
   intervalů (každý aspoň `min_interval_kwh`).
4. Při důvěře medium/high, rozsahu `factor_min`–`factor_max` a bez rozporu s výkonem
   zapíše koeficient a kotvu do `input_number.elektromer_aktivni_koeficient`,
   `..._kalibrace_fyzicky` a `..._kalibrace_raw`.

## Výkon jako kontrola
- Integruje `power_entity` mezi reporty, mezery do `max_fresh_gap_seconds` lichoběžníkem,
  mezery do `hold_max_gap_seconds` posledním výkonem.
- Kvalita intervalu: běh HEDS ≥ `power_runtime_min_pct`, pokrytí ≥ `power_quality_good_pct`.
- Důvěra výkonu: medium ≥ 3 intervaly a 50 kWh, high ≥ 5 intervalů a 100 kWh.
- Rozpor = |raw − výkon| > `power_consistency_tolerance` na stejných intervalech.
  Pokud `power_conflict_blocks_approval`, nový koeficient se neschválí.
- `device_measurement_or_common_scaling`: obě metody se shodují a obě se liší od 1,
  tedy odchylka měření cívek/zařízení. To je přesně případ, který koeficient opravuje.
HEDS_EOF_DOCS_MD

cat > "$BRIDGE" <<'HEDS_EOF_BRIDGE'
# HEDS 1.4.2 persistent Home Assistant bridge (entity IDs unchanged since 1.3.1)
# Helper entities store values written by the HEDS App.
# Template sensors have unique_id, so they are real registered HA entities.

input_number:
  heds_kalibracni_koeficient_data:
    name: HEDS kalibrační koeficient data
    min: 0.5
    max: 1.5
    step: 0.000001
    mode: box

  heds_odchylka_raw_procent_data:
    name: HEDS odchylka raw procent data
    min: -50
    max: 50
    step: 0.0001
    mode: box

  heds_integracni_koeficient_data:
    name: HEDS integrační koeficient data
    min: 0.5
    max: 1.5
    step: 0.000001
    mode: box

  heds_integrace_vykonu_data:
    name: HEDS integrace výkonu data
    min: 0
    max: 9999999
    step: 0.00001
    unit_of_measurement: kWh
    mode: box

  heds_stari_vykonoveho_reportu_data:
    name: HEDS stáří výkonového reportu data
    min: 0
    max: 86400
    step: 0.1
    unit_of_measurement: s
    mode: box

  heds_posledni_fyzicky_odecet_data:
    name: HEDS poslední fyzický odečet data
    min: 0
    max: 9999999
    step: 0.001
    unit_of_measurement: kWh
    mode: box

input_text:
  heds_duvera_data:
    name: HEDS důvěra data
    max: 32

  heds_duvera_vykonu_data:
    name: HEDS důvěra výkonu data
    max: 32

  heds_freshness_vykonu_data:
    name: HEDS freshness výkonu data
    max: 32

  heds_diagnostika_data:
    name: HEDS diagnostika data
    max: 128

  heds_posledni_kalibrace_schvalena_data:
    name: HEDS poslední kalibrace schválena data
    max: 16

template:
  - sensor:
      - name: "HEDS kalibrační koeficient"
        unique_id: heds_kalibracni_koeficient
        state: "{{ states('input_number.heds_kalibracni_koeficient_data') | float(0) | round(6) }}"

      - name: "HEDS odchylka raw procent"
        unique_id: heds_odchylka_raw_procent
        unit_of_measurement: "%"
        state: "{{ states('input_number.heds_odchylka_raw_procent_data') | float(0) | round(4) }}"

      - name: "HEDS integrační koeficient"
        unique_id: heds_integracni_koeficient
        state: "{{ states('input_number.heds_integracni_koeficient_data') | float(0) | round(6) }}"

      - name: "HEDS integrace výkonu"
        unique_id: heds_integrace_vykonu
        unit_of_measurement: "kWh"
        device_class: energy
        state_class: total_increasing
        state: "{{ states('input_number.heds_integrace_vykonu_data') | float(0) | round(5) }}"

      - name: "HEDS stáří výkonového reportu"
        unique_id: heds_stari_vykonoveho_reportu
        unit_of_measurement: "s"
        device_class: duration
        state_class: measurement
        state: "{{ states('input_number.heds_stari_vykonoveho_reportu_data') | float(0) | round(1) }}"

      - name: "HEDS poslední fyzický odečet"
        unique_id: heds_posledni_fyzicky_odecet
        unit_of_measurement: "kWh"
        device_class: energy
        state: "{{ states('input_number.heds_posledni_fyzicky_odecet_data') | float(0) | round(3) }}"

      - name: "HEDS důvěra"
        unique_id: heds_duvera
        state: "{{ states('input_text.heds_duvera_data') }}"

      - name: "HEDS důvěra výkonu"
        unique_id: heds_duvera_vykonu
        state: "{{ states('input_text.heds_duvera_vykonu_data') }}"

      - name: "HEDS freshness výkonu"
        unique_id: heds_freshness_vykonu
        state: "{{ states('input_text.heds_freshness_vykonu_data') }}"

      - name: "HEDS diagnostika"
        unique_id: heds_diagnostika
        state: "{{ states('input_text.heds_diagnostika_data') }}"

      - name: "HEDS poslední kalibrace schválena"
        unique_id: heds_posledni_kalibrace_schvalena
        state: "{{ states('input_text.heds_posledni_kalibrace_schvalena_data') }}"
HEDS_EOF_BRIDGE

python3 -m py_compile "$APP_DIR/heds.py" || { restore; die "heds.py neprosel py_compile, zaloha obnovena."; }
ha core check || { restore; die "Home Assistant config check selhal, zaloha obnovena."; }

ha apps reload >/dev/null 2>&1 || ha addons reload >/dev/null 2>&1 || true

echo
echo "HEDS 1.4.2 zdroj byl nainstalovan."
echo "1) Nastaveni -> Aplikace -> HEDS -> Zkontrolovat aktualizace -> Aktualizovat."
echo "2) Nastaveni -> System -> Restartovat Home Assistant (nacte zmenu heds_bridge.yaml)."
