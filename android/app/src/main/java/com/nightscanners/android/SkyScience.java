package com.nightscanners.android;

import java.time.Instant;
import java.util.*;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONArray;
import org.json.JSONObject;

/** Lightweight local motion screening and periodic star-source extraction. */
final class SkyScience {
    interface Listener {
        void diagnostics(double mean,double contrast,double unchanged,String calibration,JSONObject capture);
        boolean event(Event event);
    }
    static final class Event {
        final String id; final long utcMs; final double duration; final byte[] avi;
        final JSONObject metrics,skySamples,observation,recording;
        final byte[] trigger;
        Event(String id,long utc,double seconds,byte[] avi,JSONObject metrics,JSONObject sky,JSONObject obs,JSONObject recording,byte[] trigger){
            this.id=id;utcMs=utc;duration=seconds;this.avi=avi;this.metrics=metrics;skySamples=sky;observation=obs;this.recording=recording;this.trigger=trigger;
        }
    }
    static final class Motion {
        final double x,y,flux;Motion(double x,double y,double flux){this.x=x;this.y=y;this.flux=flux;}
    }
    private static final int MW=160,MH=120;
    private static final int STAR_COUNT=20;
    private final Reporter reporter; private final Listener listener;
    private final CoordinationRecorder coordination;
    private final StormRecorder storm;
    private final CaptureTiming.Ring ring=new CaptureTiming.Ring();
    private final CaptureTiming.Rate rate=new CaptureTiming.Rate();
    private final ShortEventDetector transientDetector=new ShortEventDetector();
    private byte[] previousShort,olderShort;
    private long lastShort=-20000,lastProcessed;
    private ShortCapture shortCapture;
    private final ThreadPoolExecutor encoder=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(1));
    private final ThreadPoolExecutor starWorker=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(1));
    private final AtomicInteger saved=new AtomicInteger(),dropped=new AtomicInteger(),failed=new AtomicInteger();
    private volatile boolean starProcessing;
    private JSONObject captureDiagnostics=new JSONObject();
    private final ArrayList<byte[]> stars=new ArrayList<>();
    private float[] background;
    private long firstFrame,lastEvent=-20000,stackStart,stackLast,lastChanged,lastUi,lastSceneCheck;
    private volatile long nextStack;
    private int lastHash,consecutive;
    private Motion previous;
    private volatile String cameraKey=StationIdentity.cameraKey();
    private volatile JSONObject solution;
    private volatile String calState="Waiting for visible stars";
    private byte[] sceneReference;
    private int starW,starH;
    private Capture current;
    private volatile boolean active=true;
    private static final class Capture {
        String id,key;long start,utc,lastRecorded;int w,h;JSONObject solution;final CaptureTiming.Clip clip=new CaptureTiming.Clip();
        List<double[]> points=new ArrayList<>();int changes,frameCount;
    }
    private static final class ShortCapture {
        final CaptureTiming.Clip clip=new CaptureTiming.Clip();
        String id,hint;long start,utc;int w,h,triggerIndex;
        byte[] reference,trigger;ShortEventDetector.Probe probe;
    }
    SkyScience(Reporter r,Listener l,java.io.File dir){storm=new StormRecorder(dir);reporter=r;if(r!=null)r.stormDirectory=dir;listener=l;coordination=r!=null&&r.coordinationRequested()?new CoordinationRecorder(r,l):null;if(r==null||!r.hasLocation())calState="Optional coordinates needed for star calibration";}
    void stop(){active=false;storm.close();if(coordination!=null)coordination.stop();encoder.shutdownNow();starWorker.shutdownNow();}
    private static byte[] scale(byte[] src,int w,int h,int ow,int oh){
        byte[] out=new byte[ow*oh];
        for(int y=0;y<oh;y++){int yy=Math.min(h-1,(int)((y+.5)*h/oh));for(int x=0;x<ow;x++){int xx=Math.min(w-1,(int)((x+.5)*w/ow));out[y*ow+x]=src[yy*w+xx];}}
        return out;
    }
    private static double[] stats(byte[] a){
        long sum=0,sq=0;for(byte b:a){int x=b&255;sum+=x;sq+=(long)x*x;}
        double mean=sum/(double)a.length;return new double[]{mean,Math.sqrt(Math.max(0,sq/(double)a.length-mean*mean))};
    }
    private static int median(int[] hist,int n){
        int t=0;for(int i=0;i<hist.length;i++){t+=hist[i];if(t>n/2)return i;}return hist.length-1;
    }
    private static boolean sceneChanged(byte[] a,byte[] b){
        if(a==null||b==null||a.length!=b.length)return false;
        int[] hist=new int[511];for(int i=0;i<a.length;i++)hist[(b[i]&255)-(a[i]&255)+255]++;
        int mid=median(hist,a.length)-255,large=0;
        for(int i=0;i<a.length;i++)if(Math.abs((b[i]&255)-(a[i]&255)-mid)>7)large++;
        return Math.abs(mid)>12||large>a.length*.18;
    }
    private void invalidate(String reason,long now){
        cameraKey=StationIdentity.cameraKey();solution=null;stars.clear();sceneReference=null;calState=reason;nextStack=now+20000;
    }
    private JSONObject validSolution(long utc){
        JSONObject s=solution;
        if(s==null||!cameraKey.equals(s.optString("camera_key")))return null;
        try{
            long time=Instant.parse(s.getString("captured_at")).toEpochMilli();
            if(Math.abs(utc-time)>900000||s.getDouble("fit_rms_deg")>.35||s.getInt("matched_stars")<12)return null;
            return s;
        }catch(Exception e){return null;}
    }
    private Motion detect(byte[] gray,boolean[] global,double mean,long elapsedMs){
        int n=gray.length;
        if(background==null){background=new float[n];for(int i=0;i<n;i++)background[i]=gray[i]&255;return null;}
        float[] d=new float[n];int[] hist=new int[511];
        for(int i=0;i<n;i++){d[i]=(gray[i]&255)-background[i];hist[Math.max(0,Math.min(510,Math.round(d[i])+255))]++;}
        int offset=median(hist,n)-255;int[] abs=new int[256];
        for(int i=0;i<n;i++){d[i]-=offset;abs[Math.min(255,Math.round(Math.abs(d[i])))]++;}
        double threshold=Math.max(mean<=60?6:9,5.0*Math.max(1.,1.4826*median(abs,n)));
        double dt=Math.max(.1,Math.min(2.5,elapsedMs/200.0));
        float quietAlpha=(float)(1-Math.pow(.91,dt)),movingAlpha=(float)(1-Math.pow(.975,dt));
        int changed=0;boolean[] mask=new boolean[n];
        for(int i=0;i<n;i++){
            if(Math.abs(d[i])>=threshold)changed++;
            mask[i]=d[i]>=threshold;
            background[i]+=(mask[i]?movingAlpha:quietAlpha)*((gray[i]&255)-background[i]);
        }
        if(Math.abs(offset)>15||changed>n*.12){global[0]=true;for(int i=0;i<n;i++)background[i]=gray[i]&255;return null;}
        int[] queue=new int[n];Motion best=null;
        for(int i=0;i<n;i++){
            if(!mask[i])continue;
            int head=0,tail=1;queue[0]=i;mask[i]=false;
            int minX=MW,maxX=0,minY=MH,maxY=0;double sx=0,sy=0,flux=0;
            while(head<tail){
                int j=queue[head++],x=j%MW,y=j/MW;double f=d[j];
                sx+=x*f;sy+=y*f;flux+=f;minX=Math.min(minX,x);maxX=Math.max(maxX,x);minY=Math.min(minY,y);maxY=Math.max(maxY,y);
                for(int yy=Math.max(0,y-1);yy<=Math.min(MH-1,y+1);yy++)for(int xx=Math.max(0,x-1);xx<=Math.min(MW-1,x+1);xx++){
                    int k=yy*MW+xx;if(mask[k]){mask[k]=false;queue[tail++]=k;}
                }
            }
            if(tail<2||tail>160||maxX-minX>20||maxY-minY>20||flux<=0)continue;
            if(best==null||flux>best.flux)best=new Motion((sx/flux+.5)*2,(sy/flux+.5)*2,flux);
        }
        return best;
    }
    private static double distance(Motion a,Motion b){return Math.hypot(a.x-b.x,a.y-b.y);}
    private void updateDiagnostics(RearCamera.Frame f,double mean,double contrast,double unchanged){
        CaptureTiming.Snapshot q=rate.snapshot();
        try{
            captureDiagnostics=new JSONObject().put("mean",mean).put("contrast",contrast)
                .put("unchanged_seconds",Math.min(86400,unchanged)).put("target_fps",CaptureTiming.TARGET_FPS)
                .put("measured_fps",Math.round(q.measuredFps*100.0)/100.0).put("frame_gap_p95_ms",Math.min(60000,q.gapP95))
                .put("frames_processed",q.processed).put("late_frame_intervals",q.late)
                .put("capture_width",f.width).put("capture_height",f.height).put("capture_busy",current!=null||shortCapture!=null||encoder.getActiveCount()>0||!encoder.getQueue().isEmpty())
                .put("capture_queue_drops",f.queueDrops).put("recordings_saved",saved.get())
                .put("recordings_dropped",dropped.get()).put("recording_failures",failed.get())
                .put("recording_queue_depth",encoder.getQueue().size());
        }catch(Exception ignored){}
    }
    private void shortEvent(RearCamera.Frame f,byte[] gray){
        if(shortCapture!=null){
            ShortCapture c=shortCapture;long age=f.monoMs-c.start;
            boolean accepted=c.clip.add(f.monoMs,f.jpeg);
            if("flash_onset".equals(c.hint)){
                if(age<=1200&&transientDetector.returned(gray,c.reference))c.hint="brief_brightness_flash";
                else if(age>1200||!accepted){shortCapture=null;}
            }
            if(shortCapture!=null&&(age>=1200||!accepted)){
                shortCapture=null;
                if(!"flash_onset".equals(c.hint))finishShort(c);
            }
        }else if(f.monoMs-firstFrame>=5000&&f.monoMs-lastShort>=15000){
            ShortEventDetector.Probe p=transientDetector.probe(gray,previousShort,olderShort);
            if(p!=null){
                ShortCapture c=new ShortCapture();c.id="android_"+StationIdentity.randomUrl(12);
                c.probe=p;c.hint=p.hint;c.start=f.monoMs;c.utc=f.utcMs;c.w=f.width;c.h=f.height;
                c.clip.seed(ring.before(f.monoMs,true));c.triggerIndex=c.clip.size();
                if(c.clip.add(f.monoMs,f.jpeg)){
                    c.trigger=f.jpeg;c.reference="flash_onset".equals(p.hint)?previousShort:null;
                    shortCapture=c;lastShort=f.monoMs;
                }
            }
        }
        olderShort=previousShort;previousShort=gray;
    }
    private void finishShort(ShortCapture c){
        try{
            boolean streak="brief_streak_candidate".equals(c.hint);
            JSONObject m=new JSONObject().put("kind","insufficient_track").put("sample_count",streak?1:0)
                .put("screening","no_consistent_track").put("transient_hint",c.hint).put("peak_delta",c.probe.peak);
            if(streak)m.put("streak_length_px",c.probe.length).put("streak_elongation",c.probe.elongation);
            dispatch(c.id,c.utc,0,c.w,c.h,c.clip,m,null,null,c.trigger,c.triggerIndex,streak);
        }catch(Exception ignored){failed.incrementAndGet();}
    }
    void onFrame(RearCamera.Frame f){
        if(!active)return;
        if(lastProcessed!=0&&f.monoMs<=lastProcessed)return;
        long elapsed=lastProcessed==0?200:f.monoMs-lastProcessed;lastProcessed=f.monoMs;
        rate.accept(f.monoMs);
        if(firstFrame==0){firstFrame=f.monoMs;lastChanged=f.monoMs;}
        byte[] gray=scale(f.luma,f.width,f.height,MW,MH);
        double[] st=stats(gray);int hash=Arrays.hashCode(gray);
        if(hash!=lastHash){lastHash=hash;lastChanged=f.monoMs;}
        double unchanged=(f.monoMs-lastChanged)/1000.;
        if(f.monoMs-lastUi>=1000||captureDiagnostics.length()==0)updateDiagnostics(f,st[0],st[1],unchanged);
        if(reporter!=null)reporter.tick(f,captureDiagnostics);
        if(coordination!=null)coordination.onFrame(f);
        storm.frame(f,reporter!=null&&reporter.stormArmed(),reporter!=null&&reporter.stormWarning());
        if(f.monoMs-lastSceneCheck>=2000){
            lastSceneCheck=f.monoMs;
            byte[] small=scale(gray,MW,MH,32,24);
            if(sceneReference!=null&&sceneChanged(sceneReference,small))invalidate("Scene changed — recalibrating",f.monoMs);
        }
        sampleStars(f,gray);
        // Short events are evaluated independently of the consecutive-frame tracker.
        ring.trim(f.monoMs);
        shortEvent(f,scale(f.luma,f.width,f.height,ShortEventDetector.W,ShortEventDetector.H));
        boolean[] changed={false};Motion m=detect(gray,changed,st[0],elapsed);
        if(changed[0]&&(solution!=null||!stars.isEmpty()))invalidate("Scene or exposure changed — recalibrating",f.monoMs);
        if(current!=null){
            Capture c=current;c.frameCount++;
            if(changed[0])c.changes++;
            boolean full=false;
            if(f.monoMs-c.lastRecorded>=110){
                full=!c.clip.add(f.monoMs,f.jpeg);if(!full)c.lastRecorded=f.monoMs;
            }
            if(m!=null&&!changed[0]&&c.points.size()<40){
                double t=(f.monoMs-c.start)/1000.;
                double[] last=c.points.isEmpty()?null:c.points.get(c.points.size()-1);
                if(last==null||(t-last[0]>=.17&&t-last[0]<=1.5&&Math.hypot(m.x-last[1],m.y-last[2])<=Math.max(8,85*(t-last[0]))))
                    c.points.add(new double[]{t,m.x,m.y});
            }
            if(f.monoMs-c.start>=5500||full)finish(c,(f.monoMs-c.start)/1000.,f.monoMs);
        }else if(m!=null&&!changed[0]&&f.monoMs-firstFrame>=3000&&unchanged<3){
            if(previous!=null&&distance(previous,m)<45)consecutive++;else consecutive=1;
            if(consecutive>=(st[0]<=60?3:2)&&f.monoMs-lastEvent>=12000){
                Capture c=new Capture();c.id="android_"+StationIdentity.randomUrl(12);c.key=cameraKey;c.start=f.monoMs;c.utc=f.utcMs;c.w=f.width;c.h=f.height;
                c.solution=validSolution(f.utcMs);c.clip.seed(ring.before(f.monoMs,false));c.clip.add(f.monoMs,f.jpeg);c.lastRecorded=f.monoMs;
                c.points.add(new double[]{0,m.x,m.y});c.frameCount=1;current=c;
                consecutive=0;previous=null;
            }else previous=m;
        }else{consecutive=0;previous=null;}
        ring.add(f.monoMs,f.jpeg);
        if(f.monoMs-lastUi>=1000){lastUi=f.monoMs;listener.diagnostics(st[0],st[1],unchanged,calState,captureDiagnostics);}
    }
    private void sampleStars(RearCamera.Frame f,byte[] motionGray){
        if(reporter==null||!reporter.hasLocation()||starProcessing||f.monoMs<nextStack||f.monoMs-stackLast<650||!reporter.canCalibrate())return;
        int bright=0;long sum=0;for(byte pixel:motionGray){int value=pixel&255;sum+=value;if(value>=250)bright++;}
        if(sum/(double)motionGray.length>145||bright>motionGray.length*.15){
            if(!stars.isEmpty()||solution!=null)invalidate("Bright or saturated field — waiting for stars",f.monoMs);
            calState="Bright or saturated field — waiting for stars";nextStack=f.monoMs+60000;return;
        }
        int w=Math.min(f.width,960),h=(int)Math.round(f.height*(double)w/f.width);
        if(w<240||h<180||h>1080)return;
        if(starW!=w||starH!=h){stars.clear();starW=w;starH=h;solution=null;sceneReference=null;cameraKey=StationIdentity.cameraKey();}
        byte[] small=scale(motionGray,MW,MH,32,24);
        if(stars.isEmpty()){stackStart=f.utcMs;sceneReference=small;}
        else if(sceneChanged(sceneReference,small)){invalidate("Scene changed during star stack",f.monoMs);return;}
        stackLast=f.monoMs;
        stars.add(scale(f.luma,f.width,f.height,w,h));
        calState="Star stack "+stars.size()+"/"+STAR_COUNT;
        if(stars.size()<STAR_COUNT)return;
        final List<byte[]> stack=new ArrayList<>(stars);stars.clear();
        final String key=cameraKey;final long t=stackStart+(f.utcMs-stackStart)/2;
        nextStack=f.monoMs+480000;calState="Analyzing stacked star field";starProcessing=true;
        try{starWorker.execute(()->{
            try{
                JSONArray found=extract(stack,w,h);
                if(!active||!key.equals(cameraKey))return;
                if(found.length()<12){calState="Waiting for clear stars ("+found.length()+" candidates)";nextStack=f.monoMs+90000;return;}
                calState="Checking "+found.length()+" star candidates";
                reporter.submitCalibration(w,h,t,key,found,result->{
                    if(!active||!key.equals(cameraKey))return;
                    if(result!=null&&key.equals(result.optString("camera_key"))&&result.optInt("matched_stars")>=12&&result.optDouble("fit_rms_deg",99)<=.35){solution=result;calState="Star calibrated · "+result.optInt("matched_stars")+" matched stars";}
                    else{solution=null;calState="No reliable star pattern match; retrying later";}
                });
            }catch(RuntimeException ignored){if(active&&key.equals(cameraKey)){calState="Star analysis unavailable; retrying later";nextStack=f.monoMs+90000;}}
            finally{starProcessing=false;}
        });}catch(RejectedExecutionException ignored){starProcessing=false;}
    }
    private static float[] trimmed(List<byte[]> a,int start,int end,int n){
        float[] out=new float[n];int count=end-start;
        for(int i=0;i<n;i++){int sum=0,min=255,max=0;for(int j=start;j<end;j++){int v=a.get(j)[i]&255;sum+=v;min=Math.min(min,v);max=Math.max(max,v);}out[i]=(sum-min-max)/(float)(count-2);}
        return out;
    }
    private static float[] bandpass(float[] a,int w,int h){
        int stride=w+1;double[] integral=new double[(h+1)*stride];
        for(int y=0;y<h;y++){double run=0;for(int x=0;x<w;x++){run+=a[y*w+x];integral[(y+1)*stride+x+1]=integral[y*stride+x+1]+run;}}
        float[] out=new float[a.length];
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            double s1=average(integral,stride,w,h,x,y,1),s2=average(integral,stride,w,h,x,y,5);
            out[y*w+x]=(float)(s1-s2);
        }
        return out;
    }
    private static double average(double[] in,int stride,int w,int h,int x,int y,int radius){
        int x0=Math.max(0,x-radius),y0=Math.max(0,y-radius),x1=Math.min(w,x+radius+1),y1=Math.min(h,y+radius+1);
        return (in[y1*stride+x1]-in[y0*stride+x1]-in[y1*stride+x0]+in[y0*stride+x0])/((x1-x0)*(y1-y0));
    }
    private static double noise(float[] a){int[] hist=new int[256];for(float v:a)hist[Math.min(255,Math.round(Math.abs(v)*10))]++;return Math.max(.15,median(hist,a.length)*.14826);}
    private static JSONArray extract(List<byte[]> frames,int w,int h){
        int n=w*h,half=frames.size()/2;float[] a=trimmed(frames,0,half,n),b=trimmed(frames,half,frames.size(),n),ha=bandpass(a,w,h),hb=bandpass(b,w,h);
        double na=noise(ha),nb=noise(hb),threshold=Math.max(.8,4.5*Math.max(na,nb));
        ArrayList<double[]> pts=new ArrayList<>();
        for(int y=6;y<h-6;y++)for(int x=6;x<w-6;x++){
            int i=y*w+x;double v=(ha[i]+hb[i])*.5;
            if(v<threshold||ha[i]<Math.max(.45,2.5*na)||hb[i]<Math.max(.45,2.5*nb))continue;
            boolean peak=true;
            for(int yy=y-2;yy<=y+2&&peak;yy++)for(int xx=x-2;xx<=x+2;xx++)if((ha[yy*w+xx]+hb[yy*w+xx])*.5>v){peak=false;break;}
            if(!peak)continue;
            double local=0;int c=0;for(int yy=-4;yy<=4;yy++)for(int xx=-4;xx<=4;xx++)if(xx*xx+yy*yy>=12){int k=(y+yy)*w+x+xx;local+=(a[k]+b[k])*.5;c++;}
            local/=c;double flux=0,sx=0,sy=0,max=0;
            for(int yy=-3;yy<=3;yy++)for(int xx=-3;xx<=3;xx++)if(xx*xx+yy*yy<=10){int k=(y+yy)*w+x+xx;double q=Math.max(0,(a[k]+b[k])*.5-local);flux+=q;sx+=xx*q;sy+=yy*q;max=Math.max(max,q);}
            if(flux<3||max/flux>.70||Math.abs(sx/flux)>1.5||Math.abs(sy/flux)>1.5)continue;
            double mx=sx/flux,my=sy/flux,vx=0,vy=0,cov=0;
            for(int yy=-3;yy<=3;yy++)for(int xx=-3;xx<=3;xx++)if(xx*xx+yy*yy<=10){int k=(y+yy)*w+x+xx;double q=Math.max(0,(a[k]+b[k])*.5-local);vx+=q*(xx-mx)*(xx-mx);vy+=q*(yy-my)*(yy-my);cov+=q*(xx-mx)*(yy-my);}
            vx/=flux;vy/=flux;cov/=flux;double root=Math.hypot(vx-vy,2*cov),lo=(vx+vy-root)/2,hi=(vx+vy+root)/2;
            if(lo<.10||hi>4.0||hi/lo>4)continue;
            if(pts.size()<3000)pts.add(new double[]{x+mx+1,y+my+1,flux});
        }
        pts.sort((x,y)->Double.compare(y[2],x[2]));ArrayList<double[]> selected=new ArrayList<>();
        JSONArray out=new JSONArray();
        for(double[] p:pts){
            boolean near=false;for(double[] q:selected)if(Math.hypot(p[0]-q[0],p[1]-q[1])<6){near=true;break;}
            if(near)continue;
            try{out.put(new JSONArray().put(p[0]).put(p[1]).put(p[2]));selected.add(p);}catch(Exception ignored){}
            if(out.length()>=120)break;
        }
        return out;
    }
    private void finish(Capture c,double duration,long now){
        current=null;lastEvent=now;
        try{
            List<double[]> p=c.points;double move=0,path=0;ArrayList<Double> rates=new ArrayList<>();
            if(p.size()>=2){double[] first=p.get(0),last=p.get(p.size()-1);move=Math.hypot(last[1]-first[1],last[2]-first[2]);for(int i=1;i<p.size();i++){double[] a=p.get(i-1),b=p.get(i);double d=Math.hypot(a[1]-b[1],a[2]-b[2]);path+=d;if(b[0]>a[0])rates.add(d/(b[0]-a[0]));}}
            Collections.sort(rates);double linearity=Math.min(1.,move/Math.max(.01,path)),global=c.changes/(double)Math.max(1,c.frameCount);
            String kind=p.size()<3?"insufficient_track":(move>=3&&linearity>=.65?"compact_moving_source":"variable_or_inconsistent_motion");
            String screen=global>.3?"global_scene_change":(p.size()<3?"no_consistent_track":("compact_moving_source".equals(kind)?"compact_moving_source":"variable_motion"));
            JSONObject metrics=new JSONObject().put("kind",kind).put("sample_count",p.size()).put("displacement_px",move)
                .put("path_length_px",path).put("linearity",linearity).put("screening",screen).put("analyzed_frames",Math.min(24,c.frameCount)).put("global_change_fraction",global);
            if(!rates.isEmpty())metrics.put("median_px_per_second",Math.min(10000,rates.get(rates.size()/2)));
            JSONObject sky=null,obs=null;
            JSONObject cal=c.solution;
            if(cal!=null&&c.key.equals(cameraKey)&&"compact_moving_source".equals(screen)&&p.size()>=4){
                int w=cal.getInt("width"),h=cal.getInt("height");
                JSONArray samples=new JSONArray();
                for(double[] q:p)samples.put(new JSONArray().put(q[0]).put(Math.max(1,Math.min(w,q[1]*w/320.+.5))).put(Math.max(1,Math.min(h,q[2]*h/240.+.5))));
                sky=new JSONObject().put("calibration_id",cal.getLong("id")).put("camera_key",c.key).put("samples",samples);
                double[] q=p.get(0);
                obs=new JSONObject().put("event_id",c.id).put("observed_at",Instant.ofEpochMilli(c.utc).toString()).put("duration_seconds",duration)
                    .put("calibration_id",cal.getLong("id")).put("camera_key",c.key).put("pixel_x",Math.max(1,Math.min(w,q[1]*w/320.+.5))).put("pixel_y",Math.max(1,Math.min(h,q[2]*h/240.+.5)));
            }
            boolean vetted="compact_moving_source".equals(screen)&&p.size()>=4&&move>=3&&linearity>=.65&&global<=.3;
            dispatch(c.id,c.utc,duration,c.w,c.h,c.clip,metrics,sky,obs,null,-1,vetted);
        }catch(Exception ignored){failed.incrementAndGet();}
    }
    private void dispatch(String id,long utc,double duration,int w,int h,CaptureTiming.Clip clip,JSONObject metrics,
                          JSONObject sky,JSONObject obs,byte[] trigger,int triggerIndex,boolean report){
        if(!active)return;
        try{encoder.execute(()->{
            if(!active)return;
            try{
                byte[] avi=null;
                try{avi=MjpegAvi.encode(clip.frames,w,h,clip.playbackFps());}catch(IllegalArgumentException ignored){}
                if(avi==null&&trigger==null){failed.incrementAndGet();return;}
                JSONArray offsets=new JSONArray();for(long t:clip.offsets())offsets.put(t);
                JSONObject recording=new JSONObject().put("event_id",id).put("observed_at",Instant.ofEpochMilli(utc).toString())
                    .put("duration_seconds",trigger==null?duration:JSONObject.NULL).put("image_metrics",metrics)
                    .put("frame_offsets_ms",offsets).put("playback_fps",clip.playbackFps())
                    .put("max_frame_gap_ms",clip.maxGap()).put("timing","host frame receipt; AVI playback is approximate");
                if(trigger!=null)recording.put("trigger_index",triggerIndex).put("short_event_video_local_only",true);
                if(!active)return;
                Event event=new Event(id,utc,duration,avi,metrics,sky,obs,recording,trigger);
                if(!listener.event(event)){if(active)failed.incrementAndGet();return;}
                saved.incrementAndGet();
                if(active&&reporter!=null&&report){
                    // Strong short streaks can report metadata but never their clip, crop or angular claims.
                    reporter.event(trigger==null?event:new Event(id,utc,0,null,metrics,null,null,null,null));
                }
            }catch(Exception ignored){if(active)failed.incrementAndGet();}
        });}catch(RejectedExecutionException ignored){if(active)dropped.incrementAndGet();}
    }
}
