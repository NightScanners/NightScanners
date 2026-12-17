#!/usr/bin/env python3
"""NightScanners desktop developer preview: local sky-camera screening and opt-in metadata."""
import datetime as dt
import email.utils
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import ssl
import threading
import time
import urllib.request
import urllib.error
import uuid
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
import numpy as np

VERSION = '0.1.2-desktop-alpha'
BASE = 'https://nightscanners.com'
ROOT = (Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'NightScanners' if os.name == 'nt'
        else Path(os.environ.get('XDG_DATA_HOME', str(Path.home()/'.local/share'))) / 'nightscanners')
IDENTITY = ROOT / 'identity.json'
UTC = dt.timezone.utc

def utcnow():
    return dt.datetime.now(UTC)

def identity():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if IDENTITY.exists():
        obj = json.loads(IDENTITY.read_text(encoding='utf-8'))
        if not re.fullmatch(r'ns_[A-Za-z0-9_-]{48}', obj.get('token','')) or not re.fullmatch(r'nsc_[A-Za-z0-9_-]{32}',obj.get('claim','')):
            raise ValueError('Invalid saved station identity; contact support before replacing it.')
        return obj
    obj = {'token':'ns_'+secrets.token_urlsafe(36), 'claim':'nsc_'+secrets.token_urlsafe(24)}
    fd = os.open(IDENTITY, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(obj,f)
    return obj

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class API:
    def __init__(self):
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self.opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ctx))
    def request(self, path, token=None, data=None):
        if path not in ('health','device/enroll','device/telemetry','device/motion','calibrations') and not re.fullmatch(r'calibrations/[1-9][0-9]*',path):
            raise ValueError('Unknown endpoint')
        headers = {'Accept':'application/json','User-Agent':'NightScanners/'+VERSION}
        if token: headers['Authorization']='Bearer '+token
        if data is not None: headers['Content-Type']='application/json'
        req = urllib.request.Request(BASE+'/api/v1/'+path, headers=headers,
              data=None if data is None else json.dumps(data,allow_nan=False).encode('utf-8'))
        with self.opener.open(req,timeout=8) as res:
            raw = res.read(32769)
            if len(raw)>32768: raise ValueError('Oversized response')
            return json.loads(raw), res.headers
    def clock_ok(self):
        obj, hdr = self.request('health')
        stamp = email.utils.parsedate_to_datetime(hdr['Date'])
        return obj.get('status') == 'ok' and obj.get('service') == 'nightscanners' and abs((utcnow()-stamp).total_seconds())<30

class Screen:
    """Conservative candidate-only detection; no scientific classification or uploads."""
    def __init__(self):
        self.bg = None
        self.warm = 0
        self.track = []
        self.last = 0.0
        self.last_event = -1e9
        self.start_utc = None
    def reset(self):
        self.track=[]
        self.start_utc=None
    def step(self, frame, now, stamp):
        g = cv2.cvtColor(cv2.resize(frame,(320,240),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32)
        if self.bg is None:
            self.bg=g.copy(); return None
        delta=g-self.bg
        med=float(np.median(delta))
        noise=max(1.0,float(np.median(np.abs(delta-med)))*1.4826)
        mask=(delta-med>max(12,6*noise)).astype(np.uint8)*255
        cv2.accumulateWeighted(g,self.bg,0.035)
        self.warm+=1
        # Reject warm-up, camera shake, exposure change, and broad foreground motion.
        if self.warm<30 or abs(med)>8 or float((np.abs(delta-med)>max(12,5*noise)).mean())>.035:
            self.reset(); return None
        n, _, stats, centers=cv2.connectedComponentsWithStats(mask,8)
        points=[]
        for i in range(1,n):
            _,_,w,h,area=stats[i]
            if 3<=area<=100 and w<=20 and h<=20 and max(w,h)/max(1,min(w,h))<=4:
                points.append((float(centers[i][0]),float(centers[i][1])))
        if len(points)!=1:
            if now-self.last>.7: self.reset()
            return None
        x,y=points[0]
        if self.track:
            gap=now-self.last
            distance=math.hypot(x-self.track[-1][1],y-self.track[-1][2])
            if gap>.7 or gap<=0 or distance>35:
                self.reset()
        if not self.track: self.start_utc=stamp
        self.track.append((now,x,y)); self.last=now
        if len(self.track)>24:
            self.reset(); return None
        if len(self.track)<6 or now-self.track[0][0]<.7 or now-self.last_event<10: return None
        a=np.array(self.track,dtype=float)
        d=np.linalg.norm(np.diff(a[:,1:],axis=0),axis=1)
        move=float(np.linalg.norm(a[-1,1:]-a[0,1:]))
        length=float(d.sum()); linearity=move/max(.01,length)
        if move<10 or linearity<.82 or np.count_nonzero(d>=.75)<4: return None
        result={'event_id':uuid.uuid4().hex,'observed_at':self.start_utc.isoformat(),
                'duration_seconds':round(float(a[-1,0]-a[0,0]),3),
                'image_metrics':{'kind':'compact_moving_source','sample_count':len(a),
                    'displacement_px':round(move,2),'path_length_px':round(length,2),
                    'linearity':round(linearity,3),'median_px_per_second':round(float(np.median(d/np.diff(a[:,0]))),2),
                    'screening':'compact_moving_source','analyzed_frames':len(a)}}
        self.last_event=now; self.reset(); return result

def calibration_sources(frame, captured, key):
    height, width = frame.shape[:2]
    if not (240 <= width <= 1920 and 180 <= height <= 1080 and .5 <= width/height <= 2.5):
        return None
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if np.median(gray) > 80:
        return None
    smooth = cv2.GaussianBlur(gray, (3, 3), 0)
    signal = cv2.subtract(smooth, cv2.medianBlur(smooth, 9))
    threshold = max(3, int(np.percentile(signal, 98.5)))
    count, labels, stats, centers = cv2.connectedComponentsWithStats((signal >= threshold).astype(np.uint8))
    flux = np.bincount(labels.ravel(), weights=signal.ravel(), minlength=count)
    stars = []
    for idx in np.argsort(flux[1:])[::-1] + 1:
        x, y, w, h, area = stats[idx]
        if 2 <= area <= 80 and max(w,h) <= 3 * min(w,h) and 0 < x < width-w and 0 < y < height-h:
            cx, cy = centers[idx]
            stars.append([cx+1, cy+1, float(flux[idx])])
            if len(stars) == 120:
                break
    if len(stars) >= 12:
        return dict(width=width,height=height,stars=stars,camera_key=key,captured_at=captured.isoformat())

class Session:
    def __init__(self, index, profile, report, ident, ui):
        self.index=index; self.profile=profile; self.report=report; self.ident=ident; self.ui=ui
        self.stop=threading.Event(); self.ready=threading.Event(); self.events=queue.Queue(maxsize=20)
        self.calibrations=queue.Queue(maxsize=1)
        self.camera_key=uuid.uuid4().hex
        self.preview=queue.Queue(maxsize=1); self.threads=[]
    def start(self):
        self.threads.append(threading.Thread(target=self.camera,daemon=True))
        if self.report: self.threads.append(threading.Thread(target=self.reporter,daemon=True))
        for t in self.threads:t.start()
    def camera(self):
        cam=None
        try:
            cam=cv2.VideoCapture(self.index,cv2.CAP_DSHOW if os.name=='nt' else cv2.CAP_ANY)
            if not cam.isOpened() and os.name=='nt':
                cam.release(); cam=cv2.VideoCapture(self.index)
            if not cam.isOpened():raise RuntimeError('Cannot open camera; try a different camera number.')
            cam.set(cv2.CAP_PROP_FRAME_WIDTH,640);cam.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
            screen=Screen(); failures=0; next_sample=0
            while not self.stop.is_set():
                ok, frame=cam.read()
                if not ok or frame is None:
                    failures+=1
                    if failures>=15: raise RuntimeError('Camera disconnected or unavailable.')
                    self.stop.wait(.15);continue
                failures=0
                self.ready.set()
                captured=utcnow()
                now=time.monotonic()
                result=screen.step(frame,now,captured)
                if self.report and now>=next_sample and self.calibrations.empty():
                    next_sample=now+30
                    sample=calibration_sources(frame,captured,self.camera_key)
                    if sample:
                        self.calibrations.put_nowait(sample)
                        next_sample=now+310
                rgb=cv2.cvtColor(cv2.resize(frame,(480,360)),cv2.COLOR_BGR2RGB)
                try:self.preview.get_nowait()
                except queue.Empty:pass
                try:self.preview.put_nowait(b'P6\n480 360\n255\n'+rgb.tobytes())
                except queue.Full:pass
                if result:
                    self.ui.put(('event','Locally screened motion candidate; not an identification.'))
                    if self.report:
                        try:self.events.put_nowait(result)
                        except queue.Full: self.ui.put(('status','Reporting queue full; candidate discarded.'))
                self.stop.wait(.14)
        except Exception as e:
            self.ui.put(('status',str(e))); self.stop.set()
        finally:
            if cam is not None:cam.release()
            self.ready.clear()
    def reporter(self):
        api=API(); enrolled=False; token=self.ident['token']; next_check=0; next_heartbeat=0; pending=None; next_poll=0
        while not self.stop.is_set() and not self.ready.wait(.2):pass
        while not self.stop.is_set():
            try:
                now=time.monotonic()
                if now>=next_check:
                    if not api.clock_ok():raise RuntimeError('UTC clock differs from server; enable automatic time.')
                    next_check=now+60
                if self.stop.is_set():break
                if not enrolled:
                    obj,_=api.request('device/enroll',token,dict(self.profile,claim=self.ident['claim'],consent=True,public_map=False))
                    if not obj.get('ok'):raise RuntimeError('Enrollment rejected.')
                    enrolled=True;self.ui.put(('station',str(obj['station_id'])))
                if self.stop.is_set():break
                if now>=next_heartbeat:
                    obj,_=api.request('device/telemetry',token,{'camera_state':'scanning','version':VERSION,'clock_synchronized':True})
                    if not obj.get('ok'):raise RuntimeError('Telemetry rejected.')
                    self.ui.put(('status','Reporting metadata automatically. No images are uploaded.'))
                    next_heartbeat=now+30
                if pending and now>=next_poll:
                    next_poll=now+10
                    reply,_=api.request('calibrations/'+str(pending),token)
                    if reply.get('state') in ('solved','failed') and reply.get('camera_key')==self.camera_key:
                        pending=None
                        result=reply.get('result') or {}
                        if 'azimuth' in result and 'elevation' in result:
                            self.ui.put(('aim','Catalog match: %.2f° bearing, %.2f° elevation' % (result['azimuth'], result['elevation'])))
                        else:
                            self.ui.put(('aim','Waiting for a reliable star-catalog match.'))
                if not self.calibrations.empty():
                    sample=self.calibrations.get_nowait()
                    if (utcnow()-dt.datetime.fromisoformat(sample['captured_at'])).total_seconds()<180:
                        try:
                            reply,_=api.request('calibrations',token,sample)
                            pending=int(reply['id']);next_poll=now+10
                        except urllib.error.HTTPError as err:
                            if err.code==400: self.ui.put(('aim','Check private station coordinates and automatic time.'))
                            elif err.code==403: self.ui.put(('aim','Claim the station to enable pointing.'))
                            else: self.ui.put(('aim','Calibration will retry automatically.'))
                try:event=self.events.get(timeout=.5)
                except queue.Empty:continue
                if self.stop.is_set():break
                if (utcnow()-dt.datetime.fromisoformat(event['observed_at'])).total_seconds()>300:continue
                obj,_=api.request('device/motion',token,event)
                if obj.get('ok'):self.ui.put(('sent','Motion candidate accepted for review.'))
                else:self.ui.put(('status','Motion candidate not accepted.'))
            except urllib.error.HTTPError as e:
                self.ui.put(('status',f'Reporting paused: HTTP {e.code}.'))
                self.stop.wait(60 if e.code in (401,403,429) else 15)
            except Exception:
                self.ui.put(('status','Reporting paused: secure connection or clock check failed. Retrying.'))
                next_check=0;self.stop.wait(15)

class App:
    def __init__(self, root):
        self.root=root;self.session=None;self.messages=queue.Queue();self.photo=None;self.claim='';self.closing=False
        root.title('NightScanners • Desktop alpha');root.minsize(560,620)
        root.columnconfigure(0,weight=1)
        panel=ttk.Frame(root,padding=14);panel.grid(sticky='nsew');panel.columnconfigure(1,weight=1)
        ttk.Label(panel,text='NIGHTSCANNERS',font=('Arial',20,'bold')).grid(row=0,columnspan=2,sticky='w')
        ttk.Label(panel,text='Sky observation • Developer alpha • No ads or purchases').grid(row=1,columnspan=2,sticky='w',pady=(0,12))
        self.location=tk.StringVar(value='');self.aim=tk.StringVar(value='Pointing pending.')
        self.name=tk.StringVar(value='Desktop sky station'); self.country=tk.StringVar(value=''); self.index=tk.StringVar(value='0');self.report=tk.BooleanVar(value=True);self.sky=tk.BooleanVar(value=False)
        for i,(label,v) in enumerate([('Station name',self.name),('Country (reporting only)',self.country),('Camera number (USB/webcam)',self.index)],2):
            ttk.Label(panel,text=label).grid(row=i,column=0,sticky='w');ttk.Entry(panel,textvariable=v).grid(row=i,column=1,sticky='ew',pady=3)
        ttk.Checkbutton(panel,text='Start & report automatically (metadata only)',variable=self.report).grid(row=5,columnspan=2,sticky='w')
        ttk.Checkbutton(panel,text='I confirm the camera points only at the sky',variable=self.sky).grid(row=6,columnspan=2,sticky='w')
        controls=ttk.Frame(panel);controls.grid(row=7,columnspan=2,sticky='ew',pady=8)
        self.start_btn=ttk.Button(controls,text='Start',command=self.start);self.start_btn.pack(side='left')
        self.stop_btn=ttk.Button(controls,text='Stop',command=self.stop,state='disabled');self.stop_btn.pack(side='left',padx=6)
        ttk.Button(controls,text='Copy private claim code',command=self.copy).pack(side='left')
        ttk.Button(controls,text='Claim station',command=lambda:webbrowser.open(BASE+'/station/claim')).pack(side='left',padx=6)
        self.view=ttk.Label(panel,text='Local camera preview • no image uploads',anchor='center');self.view.grid(row=8,columnspan=2,pady=8,sticky='ew')
        self.status=tk.StringVar(value='Ready. Select the sky-facing camera and start.');self.station=tk.StringVar(value='Station: not connected');self.count=tk.StringVar(value='Candidates: 0 • Reports accepted: 0');self.candidates=0;self.sent=0
        for row,v in [(9,self.status),(10,self.station),(11,self.count)]:ttk.Label(panel,textvariable=v,wraplength=530).grid(row=row,columnspan=2,sticky='w',pady=2)
        ttk.Button(panel,text='Privacy and account data',command=lambda:webbrowser.open(BASE+'/account/data')).grid(row=12,columnspan=2,sticky='w',pady=5)
        ttk.Label(panel,text='Private latitude, longitude (optional)').grid(row=13,column=0,sticky='w')
        ttk.Entry(panel,textvariable=self.location).grid(row=13,column=1,sticky='ew')
        ttk.Label(panel,textvariable=self.aim,wraplength=530).grid(row=14,columnspan=2,sticky='w')
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(80,self.poll)
    def start(self):
        if self.session is not None:return
        if not self.sky.get():messagebox.showwarning('Sky-only camera','Aim the selected camera only at the sky before continuing.');return
        try:
            index=int(self.index.get()); name=self.name.get().strip();country=self.country.get().strip()
            if not 0<=index<=31:raise ValueError('Camera number must be 0 to 31.')
            report=self.report.get()
            if report and (not 2<=len(name)<=70 or any(ord(c)<32 for c in name) or not re.fullmatch(r"[A-Za-z0-9 .,'()/_-]{1,80}",country)):
                raise ValueError('Enter a valid station name and country.')
            lat=lon=None
            if report and self.location.get().strip():
                lat,lon=map(float,self.location.get().split(','))
                if not (-90<=lat<=90 and -180<=lon<=180):raise ValueError('Enter valid latitude, longitude.')
            ident=None
            if report:
                if not messagebox.askyesno('Reporting consent','Send station name, country, camera status and locally screened motion measurements, point positions and any coordinates you entered to NightScanners over HTTPS for private pointing calibration? Images and audio stay on this computer. The station may be linked to your account using its private claim code. Stop ends reporting (an in-flight request may finish).',default='no'):return
                ident=identity();self.claim=ident['claim']
            self.session=Session(index,{'name':name,'country':country,'latitude':lat,'longitude':lon},report,ident,self.messages)
            self.start_btn.configure(state='disabled');self.stop_btn.configure(state='normal');self.status.set('Starting camera…' if report else 'Local only — no network reporting.');self.session.start()
        except (ValueError,OSError) as e:messagebox.showerror('Setup error',str(e))
    def stop(self):
        if self.session:self.session.stop.set();self.status.set('Stopping… an in-flight request may finish.');self.stop_btn.configure(state='disabled')
    def copy(self):
        if not self.claim:messagebox.showinfo('Claim code','Start reporting to create or load your station identity.');return
        self.root.clipboard_clear();self.root.clipboard_append(self.claim);self.status.set('Private claim code copied. Keep it private.')
    def close(self):
        self.closing=True;self.stop()
        if self.session is None:self.root.destroy()
    def poll(self):
        try:
            while True:
                kind,value=self.messages.get_nowait()
                if kind=='status':self.status.set(value)
                elif kind=='aim':self.aim.set(value)
                elif kind=='station':self.station.set('Station: '+value)
                elif kind=='event':self.candidates+=1
                elif kind=='sent':self.sent+=1
                self.count.set(f'Candidates: {self.candidates} • Reports accepted: {self.sent}')
        except queue.Empty:pass
        s=self.session
        if s:
            try:
                ppm=s.preview.get_nowait();self.photo=tk.PhotoImage(data=ppm,format='PPM');self.view.configure(image=self.photo,text='')
            except queue.Empty:pass
            if all(not t.is_alive() for t in s.threads):
                self.session=None;self.view.configure(image='',text='Camera stopped');self.photo=None;self.start_btn.configure(state='normal');self.stop_btn.configure(state='disabled')
                if self.closing:self.root.destroy();return
        self.root.after(80,self.poll)

if __name__=='__main__':
    root=tk.Tk();App(root);root.mainloop()
