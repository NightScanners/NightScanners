"""Private media transport. Only enabled by explicit local operator consent."""
import datetime, hashlib, http.client, json, os, re, ssl, time
from common import *
MAX_PREVIEW=200*1024
MAX_CLIP=8*1024*1024
def send_media(path,token,local,kind,captured=None):
    if kind=="preview":
        if path!="device/media/preview":raise ValueError("invalid path")
        limit=MAX_PREVIEW;ctype="image/jpeg"
    elif kind=="clip":
        if not re.fullmatch(r"device/media/event/[A-Za-z0-9_-]{8,100}",path):raise ValueError("invalid event path")
        limit=MAX_CLIP;ctype="video/x-msvideo"
    else:raise ValueError("invalid media kind")
    conn=None
    try:
        with local.open("rb") as f:
            size=os.fstat(f.fileno()).st_size
            if not (16 if kind=="preview" else 1024)<=size<=limit:return {"error":"local_size_limit"}
            ctx=ssl.create_default_context(cafile=str(DEVICE_CA))
            ctx.minimum_version=ssl.TLSVersion.TLSv1_2
            conn=DeviceConnection(DEVICE_HOST,timeout=20,context=ctx)
            headers={"Authorization":"Bearer "+token,"Content-Type":ctype,"Content-Length":str(size),
                     "X-NS-Consent":"sky-only","User-Agent":"NightScanners/"+VERSION,"Accept":"application/json"}
            if captured:headers["X-NS-Captured-At"]=captured
            conn.request("POST","/api/v1/"+path,body=f,headers=headers)
            r=conn.getresponse();raw=r.read(32769)
            try:result=json.loads(raw) if len(raw)<=32768 else {}
            except ValueError:result={}
            if not isinstance(result,dict):result={}
            if r.status>=400:result.setdefault("error","HTTP "+str(r.status))
            return result
    except (OSError,ValueError,http.client.HTTPException):return {"error":"secure media connection unavailable"}
    finally:
        if conn:conn.close()

def active_consent(c,kind):
    now=config()
    return bool(now.get("enabled") and now.get("share") and now.get(kind+"_share") and
                now.get("media_epoch") and now["media_epoch"]==c.get("media_epoch") and now.get("token")==c.get("token"))
def report_preview(c):
    if not active_consent(c,"preview"):return "disabled"
    f=ROOT/"preview.jpg"
    try:
        status=read_json(STATUS,{}) or {}
        if status.get("state")!="scanning" or time.time()-STATUS.stat().st_mtime>12:return "waiting for camera"
        mtime=f.stat().st_mtime
        if not -5<=time.time()-mtime<=12:return "waiting for current frame"
        if mtime<float(c.get("media_started",0)):return "waiting for new frame after consent"
        captured=datetime.datetime.fromtimestamp(mtime,datetime.timezone.utc).isoformat()
        r=send_media("device/media/preview",c["token"],f,"preview",captured)
        return "uploaded" if r.get("ok") else str(r.get("error","not accepted"))
    except OSError:return "waiting for camera"
def finish_marker(marker,state):
    meta=read_json(marker.parent/"event.json",{}) or {}
    try:
        meta["media_delivery"]=state
        atomic_json(marker.parent/"event.json",meta)
        marker.unlink(missing_ok=True)
    except OSError:pass
def report_clip(c):
    # Preserve recordings and respect quotas. Delay attempts, not consent or deletion.
    if not active_consent(c,"clip"):return "disabled"
    backoff=ROOT/"clip-backoff.json"
    key=hashlib.sha256((c["token"]+c["media_epoch"]).encode()).hexdigest()
    b=read_json(backoff,{}) or {}
    if b.get("key")==key and float(b.get("until",0))>time.time():
        return "clip delivery deferred: "+str(b.get("reason","retry delay"))
    return _report_clip(c,backoff,key)

def _report_clip(c,backoff,key):
    if not active_consent(c,"clip"):return "disabled"
    if not EVENTS.exists():return "waiting for event"
    digest=hashlib.sha256(c["token"].encode()).hexdigest()
    # Event directory names begin with the UTC capture time. Give three
    # minutes of each four to fresh clips and one minute to clearing backlog.
    newest_first = int(time.time() // 60) % 4 != 0
    for p in sorted(EVENTS.glob("*/media.json"), reverse=newest_first):
        m=read_json(p,{}) or {}
        if m.get("token_hash")!=digest or m.get("media_epoch")!=c.get("media_epoch"):
            finish_marker(p,"local only; sharing settings changed");continue
        try:
            if time.time()-p.stat().st_mtime>7*86400:
                finish_marker(p,"local only; upload expired");continue
        except OSError:continue
        if (p.parent/"report.json").exists():continue
        if float(m.get("retry_after",0)) > time.time():continue
        event=m.get("event_id","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,100}",event) or event!=p.parent.name:
            finish_marker(p,"local only; invalid event metadata");continue
        if not active_consent(c,"clip"):return "disabled"
        r=send_media("device/media/event/"+event,c["token"],p.parent/"clip.avi","clip")
        if r.get("ok"):
            finish_marker(p,"private video uploaded")
            backoff.unlink(missing_ok=True)
            return "uploaded"
        reason=str(r.get("error","not accepted"))
        if reason in ("local_size_limit","invalid_clip","clip_size_limit","invalid_event","media_before_resume","HTTP 413"):
            finish_marker(p,"local only; "+reason);continue
        if reason=="motion_report_required":
            m["retry_after"]=time.time()+900
            atomic_json(p,m)
            continue
        previous=read_json(backoff,{}) or {}
        attempt=min(8,int(previous.get("attempt",0))+1) if previous.get("key")==key else 1
        delay=3600 if reason in ("station_storage_limit","network_storage_limit") else min(900,30*2**attempt)
        if reason in ("HTTP 429","preview_rate_limit"):delay=max(delay,120)
        try:delay=max(delay,min(86400,max(0,int(r.get("retry_after_seconds",0)))))
        except (ValueError,TypeError):pass
        atomic_json(backoff,{"key":key,"until":time.time()+delay,"attempt":attempt,"reason":reason[:120]})
        return "clip delivery deferred: "+reason
    return "waiting for event"

