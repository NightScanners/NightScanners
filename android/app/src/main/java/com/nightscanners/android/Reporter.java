package com.nightscanners.android;

import android.content.Context;
import android.os.SystemClock;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.ArrayDeque;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONArray;
import org.json.JSONObject;

/** Authenticated outbound HTTPS only. Reporting is never started without the user's affirmative choice. */
final class Reporter {
    static final String BASE="https://nightscanners.com";
    static final String VERSION="android-"+BuildConfig.VERSION_NAME;
    interface Listener {void status(String s);void registration(int stationId,boolean claimed,String claim);}
    interface CalibrationListener {void solution(JSONObject result);}
    static final class Profile {
        final String name,country;final Double lat,lon; final boolean media;
        Profile(String n,String c,Double a,Double b,boolean m){name=n;country=c;lat=a;lon=b;media=m;}
    }
    static final class Reply {final int code;final JSONObject body;Reply(int c,JSONObject b){code=c;body=b;}}
    volatile java.io.File stormDirectory;
    private final StationIdentity identity;
    private final Profile profile;
    private final Listener listener;
    private final boolean coordinateLocally;
    private volatile CoordinationState coordination;
    private static final class CoordinationState {
        final long checked;final List<CoordinationBuffer.Window> windows;
        CoordinationState(long t,List<CoordinationBuffer.Window> w){checked=t;windows=java.util.Collections.unmodifiableList(w);}
    }
    private final ThreadPoolExecutor worker=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(6));
    private volatile boolean active=true,registered,claimed,paused,clockGood;
    private volatile HttpsURLConnection inFlight;
    private volatile long lastVerifiedClock,calibrationId;
    private volatile String calKey;
    private volatile int polls;
    private volatile CalibrationListener calListener;
    private long lastBeat=-60000,lastPoll;
    private volatile boolean heartbeatQueued,pollQueued,calQueued;
    private volatile long nextHeartbeat,nextCalibration,nextPreview,nextClip,nextMotion;
    // Only bounded JSON metadata is retained for transient failures, never raw media.
    private final ArrayDeque<Pending> pending=new ArrayDeque<>();
    private static final class Pending {
        final long observed;
        final JSONObject motion,observation;
        boolean motionAccepted,finished;
        Pending(long observed,JSONObject motion,JSONObject observation){this.observed=observed;this.motion=motion;this.observation=observation;}
    }
    private static long retryAt(Reply reply,long fallback){
        return SystemClock.elapsedRealtime()+RetryPolicy.delay(reply.code,reply.body.optString("error"),reply.body.optLong("retry_after_seconds",0),fallback);
    }
    private void rejected(Reply reply){
        if(reply.code==401){registered=false;claimed=false;paused=true;clockGood=false;coordination=null;}
    }
    Reporter(StationIdentity id,Profile p,Listener l){this(id,p,l,false);}
    Reporter(StationIdentity id,Profile p,Listener l,boolean coordinate){identity=id;profile=p;listener=l;coordinateLocally=coordinate;}
    private volatile long stormLease,stormEnd;
    boolean stormArmed(){return active&&registered&&claimed&&profile.media&&!paused&&SystemClock.elapsedRealtime()<stormLease;}
    boolean stormWarning(){return stormArmed()&&SystemClock.elapsedRealtime()<stormEnd;}
    boolean coordinationRequested(){return coordinateLocally;}
    boolean coordinationReady(){CoordinationState c=coordination;return coordinateLocally&&active&&registered&&claimed&&!paused&&clockSynced()&&c!=null&&SystemClock.elapsedRealtime()-c.checked<=75000L;}
    List<CoordinationBuffer.Window> coordinationWindows(){CoordinationState c=coordination;return c!=null&&coordinationReady()?c.windows:java.util.Collections.emptyList();}
    private void refreshCoordination(){
        if(!coordinateLocally||!active||!claimed||paused||!clockSynced()){coordination=null;return;}
        try{
            Reply r=request("/api/v1/device/evidence/windows",null,null,null,false);
            if(r.code!=200||!r.body.optBoolean("enabled")){rejected(r);coordination=null;return;}
            JSONArray entries=r.body.optJSONArray("windows");ArrayList<CoordinationBuffer.Window> windows=new ArrayList<>();
            if(entries==null||entries.length()>10){coordination=null;return;}
            long now=System.currentTimeMillis();
            for(int i=0;i<entries.length();i++)try{
                JSONObject w=entries.getJSONObject(i);
                long id=w.getLong("id"),start=Instant.parse(w.getString("start_utc")).toEpochMilli(),end=Instant.parse(w.getString("end_utc")).toEpochMilli();
                if(end>=now-CoordinationBuffer.HISTORY_MS&&end<=now+120000L)windows.add(new CoordinationBuffer.Window(id,start,end));
            }catch(Exception ignored){}
            if(active)coordination=new CoordinationState(SystemClock.elapsedRealtime(),windows);
        }catch(Exception ignored){coordination=null;}
    }
    boolean clockSynced(){return clockGood&&SystemClock.elapsedRealtime()-lastVerifiedClock<180000;}
    boolean hasLocation(){return profile.lat!=null&&profile.lon!=null;}
    boolean canCalibrate(){return active&&registered&&hasLocation()&&clockSynced()&&calibrationId==0&&!calQueued&&SystemClock.elapsedRealtime()>=nextCalibration;}
    private static JSONObject json(Object... kv){
        JSONObject j=new JSONObject();
        try{for(int i=0;i<kv.length;i+=2)j.put((String)kv[i],kv[i+1]==null?JSONObject.NULL:kv[i+1]);}
        catch(Exception e){throw new IllegalArgumentException("Invalid report");}
        return j;
    }
    private boolean enqueue(Runnable run){
        if(!active)return false;
        try{worker.execute(()->{if(active)try{run.run();}catch(Exception e){if(active)listener.status("Report connection unavailable; retrying during this session.");}});return true;}
        catch(java.util.concurrent.RejectedExecutionException e){return false;}
    }
    private Reply request(String path,byte[] body,String mime,String captured,boolean skyOnly)throws Exception{
        if(!active||!path.matches("/api/v1/[A-Za-z0-9/_-]+"))throw new IllegalStateException("Reporting stopped");
        HttpsURLConnection c=(HttpsURLConnection)new URL(BASE+path).openConnection();
        inFlight=c;
        try{
            if(!active)throw new IllegalStateException("Reporting stopped");
            c.setInstanceFollowRedirects(false);c.setConnectTimeout(7000);c.setReadTimeout(9000);
            c.setRequestProperty("Authorization","Bearer "+identity.token);
            c.setRequestProperty("User-Agent","NightScanners/"+VERSION);
            c.setRequestProperty("Accept","application/json");
            long before=System.currentTimeMillis();
            if(body!=null){
                c.setRequestMethod("POST");c.setDoOutput(true);c.setRequestProperty("Content-Type",mime);
                if(skyOnly)c.setRequestProperty("X-NS-Consent","sky-only");
                if(captured!=null)c.setRequestProperty("X-NS-Captured-At",captured);
                c.setFixedLengthStreamingMode(body.length);
                if(!active)throw new IllegalStateException("Reporting stopped");
                try(java.io.OutputStream o=c.getOutputStream()){if(!active)throw new IllegalStateException("Reporting stopped");o.write(body);}
            }else c.setRequestMethod("GET");
            int code=c.getResponseCode();long after=System.currentTimeMillis(),date=c.getDate();
            if(date>0&&after>=before&&after-before<7000){
                clockGood=Math.abs(date-(before+(after-before)/2))<=3500+(after-before)/2;
                lastVerifiedClock=SystemClock.elapsedRealtime();
            }
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            try(InputStream is=code>=400?c.getErrorStream():c.getInputStream()){
                if(is!=null){byte[] buf=new byte[4096];int n;
                    while((n=is.read(buf))!=-1){if(out.size()+n>32768)throw new IllegalStateException("Response limit");out.write(buf,0,n);}
                }
            }
            JSONObject reply;
            try{reply=new JSONObject(out.toString(StandardCharsets.UTF_8.name()));}
            catch(Exception ignored){reply=json("error","HTTP "+code);}
            if(!active)throw new IllegalStateException("Reporting stopped");
            return new Reply(code,reply);
        }finally{if(inFlight==c)inFlight=null;c.disconnect();}
    }
    private Reply post(String endpoint,JSONObject j)throws Exception{
        return request("/api/v1/"+endpoint,j.toString().getBytes(StandardCharsets.UTF_8),"application/json",null,false);
    }
    private void update(Reply r){
        claimed=r.body.optBoolean("claimed",claimed);paused=r.body.optBoolean("media_paused",paused);
        int id=r.body.optInt("station_id",0);
        if(id>0)listener.registration(id,claimed,identity.claim);
    }
    private boolean enroll()throws Exception{
        if(registered)return true;
        Reply r=post("device/enroll",json("name",profile.name,"country",profile.country,"latitude",profile.lat,"longitude",profile.lon,
            "claim",identity.claim,"public_map",false,"consent",true));
        if((r.code==200||r.code==201)&&r.body.optBoolean("ok")){
            registered=true;update(r);return true;
        }
        nextHeartbeat=retryAt(r,30);
        listener.status("Registration not accepted (HTTP "+r.code+"). No images sent.");
        return false;
    }
    void tick(RearCamera.Frame f,JSONObject diagnostics){
        if(!active)return;
        long now=SystemClock.elapsedRealtime();
        if(!heartbeatQueued&&now-lastBeat>=30000&&now>=nextHeartbeat){
            heartbeatQueued=true;lastBeat=now;
            if(!enqueue(()->{try{
                if(!enroll())return;
                JSONObject telemetry=json("camera_state","scanning","version",VERSION,"clock_synchronized",clockSynced(),"camera_diagnostics",diagnostics);
                java.util.ArrayList<java.io.File> included=new java.util.ArrayList<>();
                java.io.File directory=stormDirectory;
                java.io.File[] files=directory==null?null:directory.listFiles((d,n)->n.endsWith(".avi.receipt"));
                if(files!=null){
                    java.util.Arrays.sort(files);
                    JSONArray receipts=new JSONArray();
                    for(java.io.File file:files){
                        if(System.currentTimeMillis()-file.lastModified()>172800000L){file.delete();continue;}
                        if(file.length()>200)continue;
                        try{
                            receipts.put(new JSONArray(new String(java.nio.file.Files.readAllBytes(file.toPath()),java.nio.charset.StandardCharsets.US_ASCII)));
                            included.add(file);
                        }catch(Exception ignored){}
                        if(included.size()>=64)break;
                    }
                    if(!included.isEmpty())telemetry.put("storm_receipts",receipts);
                }
                Reply r=post("device/telemetry",telemetry);
                if(r.body.optBoolean("ok")&&r.body.optBoolean("storm_receipts_ack"))
                    for(java.io.File file:included)file.delete();
                if(!r.body.optBoolean("ok")){
                    rejected(r);coordination=null;nextHeartbeat=retryAt(r,30);
                    listener.status("Report rejected (HTTP "+r.code+"); retry delayed.");return;
                }
                update(r);
                long seen=SystemClock.elapsedRealtime();
                stormLease=r.body.optBoolean("native_storm_armed")?seen+95000:0;
                stormEnd=seen+1000L*Math.max(0,Math.min(7200,r.body.optInt("native_storm_seconds",0)));
                if(!claimed){
                    if(active)listener.status("Setup pending. Verify email on your dashboard and claim this station to report motion.");
                    return;
                }
                drainPending();
                String status="Reporting motion and camera status";
                if(claimed&&profile.media&&!paused&&active&&clockSynced()&&SystemClock.elapsedRealtime()>=nextPreview&&System.currentTimeMillis()-f.utcMs<90000){
                    Reply image=request("/api/v1/device/media/preview",f.jpeg,"image/jpeg",Instant.ofEpochMilli(f.utcMs).toString(),true);
                    if(!image.body.optBoolean("ok")){rejected(image);nextPreview=retryAt(image,60);}
                    status=image.body.optBoolean("ok")?"Reporting · private snapshot uploaded":"Reporting · snapshot held ("+image.code+")";
                }else if(paused)status="Reporting metadata · media paused on website";
                if(active)listener.status(status);
                refreshCoordination();
            }catch(Exception e){coordination=null;nextHeartbeat=SystemClock.elapsedRealtime()+30000L;if(active)listener.status("Connection unavailable. Retrying in this session.");}
            finally{heartbeatQueued=false;}}))heartbeatQueued=false;
        }
        if(calibrationId>0&&!pollQueued&&now-lastPoll>=5000){
            pollQueued=true;lastPoll=now;
            if(!enqueue(()->{try{poll();}catch(Exception ignored){if(++polls>=18)clearCalibration();}finally{pollQueued=false;}}))pollQueued=false;
        }
    }
    void submitCalibration(int w,int h,long captured,String key,JSONArray stars,CalibrationListener cb){
        if(!canCalibrate()||stars.length()<12)return;
        calQueued=true;
        if(!enqueue(()->{
            try{
                if(!registered||!clockSynced())return;
                Reply r=post("calibrations",json("width",w,"height",h,"camera_key",key,"captured_at",Instant.ofEpochMilli(captured).toString(),"stars",stars));
                long id=r.body.optLong("id",0);
                if((r.code==202||r.code==429)&&id>0){calKey=key;calibrationId=id;polls=0;calListener=cb;}
                else{rejected(r);nextCalibration=retryAt(r,120);cb.solution(null);}
            }catch(Exception ignored){nextCalibration=SystemClock.elapsedRealtime()+120000L;cb.solution(null);}
            finally{calQueued=false;}
        }))calQueued=false;
    }
    private void clearCalibration(){CalibrationListener cb=calListener;calibrationId=0;calListener=null;calKey=null;if(cb!=null)cb.solution(null);}
    private void poll()throws Exception{
        long id=calibrationId;if(id<=0)return;
        Reply r=request("/api/v1/calibrations/"+id,null,null,null,false);
        String state=r.body.optString("state");
        if("solved".equals(state)&&calKey!=null&&calKey.equals(r.body.optString("camera_key"))){
            JSONObject sol=r.body.optJSONObject("result");
            CalibrationListener cb=calListener;String key=calKey;
            calibrationId=0;calListener=null;calKey=null;
            if(sol!=null&&cb!=null){sol.put("id",id);sol.put("camera_key",key);cb.solution(sol);}
        }else if("failed".equals(state)||r.code>=400||++polls>=18)clearCalibration();
    }
    private boolean deliver(Pending p){
        if(!active||!RetryPolicy.freshMetadata(p.observed,System.currentTimeMillis()))return true;
        if(!registered||!clockSynced()||SystemClock.elapsedRealtime()<nextMotion)return false;
        try{
            if(!p.motionAccepted){
                Reply r=post("device/motion",p.motion);
                if(!r.body.optBoolean("ok")){
                    rejected(r);
                    if(RetryPolicy.transientHttp(r.code)){nextMotion=retryAt(r,30);return false;}
                    return true;
                }
                p.motionAccepted=true;
            }
            if(p.observation!=null&&active){
                Reply r=post("observations",p.observation);
                if(!r.body.optBoolean("ok")){
                    rejected(r);
                    if(RetryPolicy.transientHttp(r.code)){nextMotion=retryAt(r,30);return false;}
                }
            }
            p.finished=true;return true;
        }catch(Exception e){nextMotion=SystemClock.elapsedRealtime()+30000L;return false;}
    }
    private void retain(Pending p){
        if(!active||!RetryPolicy.freshMetadata(p.observed,System.currentTimeMillis()))return;
        while(pending.size()>=RetryPolicy.MAX_PENDING_METADATA)pending.removeFirst();
        pending.addLast(p);
    }
    private void drainPending(){
        for(int i=0;i<2&&!pending.isEmpty()&&active;i++){
            Pending p=pending.peekFirst();
            if(!deliver(p))break;
            pending.removeFirst();
        }
    }
    void event(SkyScience.Event e){
        if(!active || !claimed)return;
        if(!enqueue(()->{
            JSONObject report=json("event_id",e.id,"observed_at",Instant.ofEpochMilli(e.utcMs).toString(),"duration_seconds",e.duration,"image_metrics",e.metrics);
            try{if(e.skySamples!=null)report.put("sky_samples",e.skySamples);}catch(Exception ignored){return;}
            Pending p=new Pending(e.utcMs,report,e.observation);
            if(!deliver(p)){
                retain(p);
                if(active)listener.status("Motion metadata queued briefly for retry. Video stays local.");
                return;
            }
            if(!p.finished){if(active)listener.status("Motion report not accepted; recording stays local.");return;}
            if(active&&profile.media&&claimed&&!paused&&clockSynced()&&e.avi!=null&&SystemClock.elapsedRealtime()>=nextClip){
                try{
                    Reply clip=request("/api/v1/device/media/event/"+e.id,e.avi,"video/x-msvideo",null,true);
                    if(!clip.body.optBoolean("ok")){rejected(clip);nextClip=retryAt(clip,60);}
                    if(active)listener.status(clip.body.optBoolean("ok")?"Motion reported · private clip uploaded":"Motion reported · clip held locally ("+clip.code+")");
                }catch(Exception e1){nextClip=SystemClock.elapsedRealtime()+60000L;if(active)listener.status("Motion reported · video retained locally");}
            }else if(active)listener.status("Motion candidate reported · video local or deferred");
        })&&active)listener.status("Reporting queue full; recording stays local.");
    }
    private volatile boolean sensorQueued;
    private volatile long nextSensor;
    void submitSensors(JSONObject nativeValues, android.content.ContentResolver resolver, android.net.Uri external, boolean sensorOnly){
        long now=SystemClock.elapsedRealtime();
        if(!active||sensorQueued||now<nextSensor)return;
        sensorQueued=true;nextSensor=now+65000L;
        if(!enqueue(()->{try{
            if(sensorOnly&&!registered&&!enroll())return;
            if(sensorOnly&&registered&&!claimed){Reply state=post("station/heartbeat",json());if(state.body.optBoolean("ok")){claimed="approved".equals(state.body.optString("state"));update(state);}}
            if(!registered||!claimed||!active){if(sensorOnly)listener.status("Claim station and activate optional sensors on the website.");return;}
            JSONObject merged=SensorPayload.external(resolver,external);
            java.util.Iterator<String> it=nativeValues.keys();while(it.hasNext()){
                String k=it.next();Object v=nativeValues.get(k);if(v instanceof Number)SensorPayload.put(merged,k,((Number)v).doubleValue());
            }
            if(merged.length()==0)return;
            Reply r=post("station/sensors",json("observed_at",Instant.now().toString(),"values",merged));
            if(!r.body.optBoolean("ok")){if(r.code==401)rejected(r);if(sensorOnly)listener.status("Sensor report not accepted; check station owner consent.");}
            else if(sensorOnly)listener.status("Private sensor sample accepted.");
        }catch(Exception e){if(sensorOnly&&active)listener.status("Sensor connection unavailable; retrying during this session.");}finally{sensorQueued=false;}}))sensorQueued=false;
    }
    void stop(){
        active=false;coordination=null;HttpsURLConnection c=inFlight;if(c!=null)c.disconnect();
        worker.shutdownNow();calibrationId=0;calListener=null;
    }
    // Explicit user action, not part of foreground camera reporting.
    static Reply deleteUnclaimed(StationIdentity identity)throws Exception{
        Profile p=new Profile("unused","US",null,null,false);
        Reporter r=new Reporter(identity,p,new Listener(){public void status(String s){}public void registration(int i,boolean c,String k){}});
        try{return r.post("device/forget-unclaimed",json("claim",identity.claim,"confirm",true));}
        finally{r.stop();}
    }
}
