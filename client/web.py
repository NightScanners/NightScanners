#!/usr/bin/python3
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit
from html import escape
from pathlib import Path
import secrets,sys,time
from common import *
from common import MODULES,selections
CSRF=secrets.token_urlsafe(32)
def esc(x):return escape(str(x),quote=True)
def page(msg=""):
    c=config();s=read_json(STATUS,{}) or {}
    ready=(ROOT/"deps.ready").exists()
    if not ready:s={"state":"installing camera dependencies on first boot; internet required"}
    elif not s:s={"state":"starting scanner"}
    elif STATUS.exists() and time.time()-STATUS.stat().st_mtime>15:s={"state":"scanner is not reporting; check systemctl status nightscanners-scanner"}
    link=read_json(LINK,{}) or {}
    safe_link={k:v for k,v in link.items() if k not in ("token_hash","profile_hash")}
    s=dict(s,website=safe_link)
    if (c.get("sensors_enabled") or c.get("air_quality_enabled")) and c.get("enabled"):
        sensor_data=read_json(ROOT/"sensors.json",{}) or {}
        s["optional_sensors"]=sensor_data if time.time()-sensor_data.get("utc_unix",0)<10 else {"state":"waiting for sensor hardware"}
    if c.get("enabled") and selections(c):
        ultimate=read_json(ROOT/"ultimate-sensors.json",{}) or {}
        s["ultimate_sensors"]=ultimate if time.time()-ultimate.get("utc_unix",0)<15 else {"state":"waiting for instrumentation"}
    module_html="".join('<label><input type="checkbox" name="ultimate_'+esc(k)+'"'+(" checked" if selections(c).get(k) else "")+'> '+esc(v)+'</label>' for k,v in MODULES.items())
    claim_html=('<p>Private station claim code: <code>'+esc(c["claim"])+'</code><br>Use it to claim your station on NightScanners after public HTTPS is available.</p>') if c.get("enroll") and c.get("claim") else ""
    def check(k):return " checked" if c[k] else ""
    def inp(k,typ="number",step="any"):return '<input type="'+typ+'" step="'+step+'" name="'+k+'" value="'+esc("" if c[k] is None else c[k])+'">'
    recs=[]
    if EVENTS.exists():
        for p in sorted(EVENTS.iterdir(),reverse=True)[:20]:
            if p.is_dir() and re.fullmatch(r"\d{8}T\d{6}_[a-f0-9]{12}",p.name):
                meta=read_json(p/"event.json",{}) or {}
                recs.append('<li><a href="/event/'+p.name+'/clip.avi">'+esc(p.name)+'</a> · '+esc(str(meta.get("classification","motion candidate")))+' · <a href="/event/'+p.name+'/event.json">metadata</a></li>')
    preview='<img src="/preview.jpg?'+str(int(time.time()))+'" alt="Last camera frame; verify only sky is visible">' if (ROOT/"preview.jpg").exists() else '<p>No camera preview yet. Enable scanning after pointing the camera at clear sky.</p>'
    return '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NightScanners station</title><style>body{max-width:850px;margin:30px auto;padding:0 18px;background:#080e1b;color:#eaf4fa;font:16px/1.55 system-ui}h1,h2{color:#70e6d6}a{color:#70e6d6}section{padding:20px;margin:18px 0;border:1px solid #345065;border-radius:12px;background:#101b2b}label{display:block;margin:12px 0}input:not([type=checkbox]){display:block;padding:9px;margin-top:4px;width:95%;background:#091322;color:white;border:1px solid #456075;border-radius:5px}button{padding:13px;background:#70e6d6;border:0;border-radius:7px;color:#062b28;font-weight:bold;cursor:pointer}img{width:100%;max-width:640px;border-radius:6px}pre{white-space:pre-wrap;overflow-wrap:anywhere}small,p{color:#b1c6d5}</style><h1>NightScanners · Station setup</h1><p>One sky. Millions of eyes. · Prototype '''+VERSION+''' · Raspberry Pi 3B+</p><p>'''+esc(msg)+'''</p><section><h2>Station status</h2><pre>'''+esc(json.dumps(s,indent=2))+'''</pre><a href="/">Refresh status</a><h2>Camera preview</h2>'''+preview+'''</section><section><h2>Configure your camera</h2><p>Point the webcam at clear sky, approximately 60° above the horizon. Avoid windows, neighboring property and lights. Mount the camera securely. Do not use an unprotected camera outdoors.</p><form action="/save" method="post"><input type="hidden" name="csrf" value="'''+CSRF+'''"><label>Camera device (see ls /dev/video*)'''+inp("device","text")+'''</label><label>Requested minimum scan rate (3–15 FPS)'''+inp("fps")+'''</label><label><input type="checkbox" name="fast_capture"'''+check("fast_capture")+'''> Automatically target at least 12 FPS (camera and exposure permitting)</label><label>Motion threshold (12–60; lower is more sensitive)'''+inp("sensitivity")+'''</label><label>True compass bearing (0–359.999°)'''+inp("azimuth")+'''</label><label>Camera elevation above horizon (20–90°)'''+inp("elevation")+'''</label><label>Horizontal field of view (25–120°, rectilinear lens only)'''+inp("hfov")+'''</label><label>Camera roll (degrees)'''+inp("roll")+'''</label><label>Local recording quota (128–4096 MB)'''+inp("quota_mb")+'''</label><label><input type="checkbox" name="enabled"'''+check("enabled")+'''> I have confirmed the camera is sky-only. Enable local scanning.</label><h2>Optional station sensors</h2><label><input type="checkbox" name="sensor_only"'+check("sensor_only")+' > Sensor-only mode (no camera)</label><label><input type="checkbox" name="sensor_upload"'+check("sensor_upload")+' > Privately report enabled numeric sensors once per minute (separate website owner consent required)</label><label><input type="checkbox" name="sensors_enabled"'+check("sensors_enabled")+' > Enable Waveshare Sense HAT (B) local experimental measurements</label><label><input type="checkbox" name="air_quality_enabled"'+check("air_quality_enabled")+' > Enable PMSA003I particulate sensor (PM1, PM2.5, PM10)</label><p>Particle measurements require a dedicated protected outdoor air inlet and outlet; do not seal the sensor inside the camera box. Readings are experimental concentrations, not official AQI.</p><p>Requires optional sensor drivers and enabled I2C. No sensor values are uploaded. Temperature is enclosure temperature; vibration is not a confirmed earthquake.</p><h2>Ultimate instrumentation (optional, experimental)</h2><p>Each instrument is independently optional, off by default. External adapters require separate installation and calibration. These readings are local and not official warnings.</p>'''+module_html+'''<h2>Connect to NightScanners (optional)</h2><p>Automatically enroll this Pi without a website account. Metadata is sent by default; private media is optional. A synchronized clock is required. You can claim the station on the website later.</p>'''+claim_html+'''<label><input type="checkbox" name="enroll"'''+check("enroll")+'''> Automatically enroll this device</label><label>Station name'''+inp("name","text")+'''</label><label>Country'''+inp("country","text")+'''</label><label>Private latitude (optional)'''+inp("latitude")+'''</label><label>Private longitude (optional)'''+inp("longitude")+'''</label><label><input type="checkbox" name="public_map"'''+check("public_map")+'''> Allow approximate public map location after approval</label><label>Station token (leave blank to retain stored token)<input type="password" name="token" autocomplete="new-password" placeholder="'''+("Token stored" if c["token"] else "ns_…")+'''"></label><label><input type="checkbox" name="clear_token"> Remove stored token</label><label><input type="checkbox" name="share"'''+check("share")+'''> Opt in to encrypted website status, motion metadata and calibrated observations</label><label><input type="checkbox" name="auto_calibrate"'''+check("auto_calibrate")+'''> Automatically solve star patterns using NightScanners. Only star centroid positions and brightness values are sent; no images. Requires private station coordinates, a synchronized clock and visible stars. Uncalibrated motion is reported without an angle, never as an identified object.</label><label><input type="checkbox" name="calibrated"'''+check("calibrated")+'''> Manual fallback (only when automatic calibration is off): I verified bearing, elevation, roll and field of view against known sky references.</label><h2>Private remote media (optional)</h2><p>Claim this station on NightScanners first. Images are owner-only, with limited retention and storage. They are not publicly streamed. Turn both options off before moving your camera.</p><label><input type="checkbox" name="preview_share"'''+check("preview_share")+'''> Send private camera snapshots</label><label><input type="checkbox" name="clip_share"'''+check("clip_share")+'''> Send private motion video clips</label><label><input type="checkbox" name="media_confirm"> I confirm the camera is aimed only at the sky and authorize the selected private media uploads.</label><button>Save station settings</button></form></section><section><h2>Local motion recordings</h2><p>These are motion candidates, not identified UFOs. Video is uploaded only if you enable private clip sharing and have claimed the station. Review and delete sensitive material locally.</p><ul>'''+("".join(recs) or "<li>No recordings yet.</li>")+'''</ul></section></html>'''
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def valid_host(self):
        return self.headers.get("Host","") in ("localhost:8765","127.0.0.1:8765","localhost","127.0.0.1")
    def response_headers(self,ctype,length):
        self.send_response(200);self.send_header("Content-Type",ctype);self.send_header("Content-Length",str(length));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("X-Frame-Options","DENY");self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");self.end_headers()
    def html(self,msg=""):
        data=page(msg).encode();self.response_headers("text/html; charset=utf-8",len(data));self.wfile.write(data)
    def do_GET(self):
        if not self.valid_host():self.send_error(403);return
        p=urlsplit(self.path).path
        if p=="/":self.html();return
        if p=="/preview.jpg":path=ROOT/"preview.jpg";typ="image/jpeg"
        else:
            m=re.fullmatch(r"/event/(\d{8}T\d{6}_[a-f0-9]{12})/(clip\.avi|event\.json)",p)
            if not m:self.send_error(404);return
            path=EVENTS/m[1]/m[2];typ="video/x-msvideo" if m[2].endswith(".avi") else "application/json"
        if not path.is_file():self.send_error(404);return
        try:
            with path.open("rb") as f:
                self.response_headers(typ,os.fstat(f.fileno()).st_size)
                while (buf:=f.read(65536)):self.wfile.write(buf)
        except (OSError,BrokenPipeError):pass
    def do_POST(self):
        if not self.valid_host() or self.path!="/save":self.send_error(403);return
        if self.headers.get("Origin") and self.headers["Origin"] not in ("http://127.0.0.1:8765","http://localhost:8765"):self.send_error(403);return
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=8192:raise ValueError("Invalid form")
            f=parse_qs(self.rfile.read(n).decode(),keep_blank_values=True)
            def get(k,d=""):return f.get(k,[d])[0]
            if not secrets.compare_digest(get("csrf"),CSRF):self.send_error(403);return
            c=config()
            for k in ("device","fps","sensitivity","azimuth","elevation","hfov","roll","quota_mb"):c[k]=get(k)
            for k in ("enabled","share","calibrated","auto_calibrate","enroll","public_map","fast_capture","sensors_enabled","air_quality_enabled","sensor_only","sensor_upload"):c[k]=get(k)=="on"
            c["ultimate_modules"]={k:get("ultimate_"+k)=="on" for k in MODULES}
            for k in ("name","country"):c[k]=get(k).strip()
            for k in ("latitude","longitude"):
                v=get(k).strip();c[k]=float(v) if v else None
            if get("clear_token")=="on":c["token"]="";c["claim"]="";c["share"]=False;c["enroll"]=False;c["sensor_upload"]=False
            elif get("token").strip():c["token"]=get("token").strip();c["enroll"]=False;c["claim"]=""
            c=prepare_link(c)
            preview=get("preview_share")=="on";clips=get("clip_share")=="on"
            if (preview or clips) and get("media_confirm")!="on":raise ValueError("Confirm sky-only media sharing to enable snapshots or clips.")
            set_media_flags(c,preview,clips,renew=True)
            atomic_json(CONFIG,validate(c))
            self.send_response(303);self.send_header("Location","/");self.send_header("Cache-Control","no-store");self.end_headers()
        except (ValueError,KeyError,UnicodeError) as e:self.html("Settings not saved: "+str(e))
if __name__=="__main__":
    ThreadingHTTPServer(("127.0.0.1",8765),Handler).serve_forever()

