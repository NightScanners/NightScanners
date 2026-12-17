#!/usr/bin/python3
import time, hashlib, signal, threading
from datetime import datetime,timezone
from common import *
from media_client import report_preview,report_clip
stop=threading.Event()
signal.signal(signal.SIGTERM,lambda *args:stop.set())
signal.signal(signal.SIGINT,lambda *args:stop.set())
def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def camera_state():
    if not (ROOT/"deps.ready").exists():return "installing dependencies"
    s=read_json(STATUS,{}) or {}
    try:
        if time.time()-STATUS.stat().st_mtime>20:return "starting"
    except OSError:return "starting"
    return s.get("state","starting") if s.get("state") in ("waiting for setup","scanning","camera/setup error","camera ready") else "starting"
def token_digest(c):return hashlib.sha256(c["token"].encode()).hexdigest()
def link_state(**kw):
    atomic_json(LINK,dict(version=VERSION,updated_at=utc(),**kw))
def report_events(c,station_state):
    delivered=0
    if not clock_ok() or not EVENTS.exists():return delivered
    for p in sorted(EVENTS.glob("*/report.json"))[:15]:
        if stop.is_set() or not config().get("share"):break
        data=read_json(p,{}) or {}
        if data.get("token_hash")!=token_digest(c):
            p.unlink(missing_ok=True);continue
        try:
            if time.time()-p.stat().st_mtime>7*86400:
                p.unlink(missing_ok=True);continue
        except OSError:continue
        body=data.get("motion")
        if not isinstance(body,dict):p.unlink(missing_ok=True);continue
        if not data.get("motion_sent"):
            r=send("device/motion",c["token"],body)
            if r.get("ok"):data["motion_sent"]=True
            elif r.get("error") in ("invalid_motion_candidate","daily_motion_limit","Unauthorized","Forbidden"):
                if r.get("error")=="invalid_motion_candidate":p.unlink(missing_ok=True)
                continue
            else:return delivered
            try:atomic_json(p,data)
            except OSError:continue
        obs=data.get("observation")
        if isinstance(obs,dict) and not data.get("observation_sent"):
            r=send("observations",c["token"],obs)
            if r.get("ok"):data["observation_sent"]=True
            elif r.get("error")=="invalid_observation":
                data["observation_sent"]=True
                data["observation_rejected"]=True
            else:continue
        if data.get("motion_sent") and (not isinstance(obs,dict) or data.get("observation_sent")):
            try:
                meta=read_json(p.parent/"event.json",{}) or {}
                meta["metadata_delivery"]="motion reported; angular report rejected" if data.get("observation_rejected") else ("motion and angular report accepted for review" if obs else "motion candidate reported")
                atomic_json(p.parent/"event.json",meta)
                p.unlink(missing_ok=True);delivered+=1
            except OSError:pass
    return delivered
def cycle():
    c=config()
    try:c=validate(c)
    except ValueError as e:
        link_state(state="setup incomplete",detail=str(e));return 15
    if not c["share"]:
        link_state(state="local only");return 10
    if not clock_ok():
        link_state(state="waiting for synchronized UTC clock");return 15
    previous=read_json(LINK,{}) or {}
    fingerprint=hashlib.sha256(json.dumps(enrollment_profile(c),sort_keys=True).encode()).hexdigest()
    th=token_digest(c)
    if c.get("enroll") and (previous.get("token_hash")!=th or previous.get("profile_hash")!=fingerprint or not previous.get("station_id")):
        body=dict(enrollment_profile(c),claim=c["claim"],consent=True)
        r=send("device/enroll",c["token"],body)
        if not r.get("ok"):
            link_state(state="enrollment retry",detail=str(r.get("error","no response")));return 30
        previous=dict(station_id=r["station_id"],token_hash=th,profile_hash=fingerprint,claimed=r.get("claimed",False))
    cs=camera_state()
    body={"camera_state":cs,"version":VERSION,"clock_synchronized":True}
    if cs=="scanning":
        st=read_json(STATUS,{}) or {}
        if isinstance(st.get("camera_profile"),dict):body["camera_diagnostics"]=st["camera_profile"]
        cal=st.get("calibration") or {}
        diagnostics=body.setdefault("camera_diagnostics",{})
        diagnostics["calibration_state"]=cal.get("state")
        if isinstance(cal.get("burst"),dict):
            diagnostics["calibration_burst"]=cal["burst"]
    pending=[]
    for receipt in sorted((ROOT/"storm-recordings").glob("storm-*.receipt")):
        if time.time()-receipt.stat().st_mtime>2*86400:
            receipt.unlink(missing_ok=True);continue
        row=read_json(receipt,None)
        if isinstance(row,list) and len(row)==3:pending.append((receipt,row))
        if len(pending)>=64:break
    if pending:body["storm_receipts"]=[r for _,r in pending]
    r=send("device/telemetry",c["token"],body)
    if r.get("ok") and r.get("storm_receipts_ack"):
        for path,_ in pending:path.unlink(missing_ok=True)
    if not r.get("ok"):
        link_state(state="connection retry",detail=str(r.get("error","no response")),station_id=previous.get("station_id"),token_hash=previous.get("token_hash"),profile_hash=previous.get("profile_hash"),claimed=previous.get("claimed",False));return 30
    now=time.monotonic()
    armed=bool(r.get("native_storm_armed") and r.get("claimed") and not r.get("media_paused"))
    atomic_json(ROOT/"storm-command.json",dict(token_hash=th,boot=open("/proc/sys/kernel/random/boot_id").read().strip(),lease=now+95 if armed else 0,
        end=now+max(0,min(7200,int(r.get("native_storm_seconds",0))))))
    media={"preview":"off","clips":"off"}
    if c.get("preview_share") or c.get("clip_share"):
        if not r.get("claimed"):
            media={"preview":"claim station first","clips":"claim station first"}
        elif r.get("media_paused"):
            media={"preview":"paused by owner on website","clips":"paused by owner on website"}
        else:
            if c.get("preview_share"):media["preview"]=report_preview(c)
    count=report_events(c,r["state"])
    if c.get("clip_share") and r.get("claimed") and not r.get("media_paused"):
        media["clips"]=report_clip(c)
    link_state(state="connected",station_id=r["station_id"],review_state=r["state"],camera_state=camera_state(),token_hash=th,profile_hash=fingerprint,claimed=r.get("claimed",previous.get("claimed",False)),reports_sent_this_cycle=count,media=media)
    return 30
if __name__=="__main__":
    while not stop.is_set():
        try:delay=cycle()
        except Exception as e:
            link_state(state="connection retry",detail=str(e)[:120]);delay=30
        stop.wait(delay)

