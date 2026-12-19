package com.nightscanners.android;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.os.*;
import java.io.File;
import java.util.Locale;
import org.json.JSONObject;

/** Explicitly started, visible, non-sticky camera service. No boot or hidden capture. */
public final class DedicatedStationService extends Service {
    private static final String START="com.nightscanners.android.DEDICATED_START", STOP="com.nightscanners.android.DEDICATED_STOP";
    private static final String CHANNEL="nightscanners_dedicated_camera";
    private static final int NOTICE=9120;
    private static volatile boolean active,starting,stopping;
    private static volatile String message="Dedicated station stopped.", diagnostics="", calibration="";
    private static volatile int stationId,events;
    private static volatile boolean claimed;
    private static Reporter.Profile pending;
    private static boolean pendingCoordination;
    private static DedicatedStationService instance;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private volatile long generation,lastFrameAt,firstHealthyFrame;
    private volatile int retries;
    private int tier=ResolutionPolicy.FULL_HD;
    private long qualityStart,previousFrames,previousDrops;
    private RearCamera camera;
    private SkyScience science;
    private Reporter reporter;
    private Reporter.Profile profile;
    private StationIdentity identity;
    private boolean coordinate;
    private PowerManager.WakeLock wake;
    private long lastNotification;
    static boolean busy(){return active||starting||stopping;}
    static String message(){return message;}
    static String diagnostics(){return diagnostics;}
    static String calibration(){return calibration;}
    static int stationId(){return stationId;}
    static int events(){return events;}
    static boolean claimed(){return claimed;}
    static boolean notificationsAllowed(Context c){
        if(Build.VERSION.SDK_INT>=33&&c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)return false;
        NotificationManager nm=c.getSystemService(NotificationManager.class);
        if(nm==null||!nm.areNotificationsEnabled())return false;
        NotificationChannel channel=nm.getNotificationChannel(CHANNEL);
        return channel==null||channel.getImportance()!=NotificationManager.IMPORTANCE_NONE;
    }
    // All start/stop entry points run on the application's main thread. Profile is
    // process-memory only; Android cannot restore this service from an old intent.
    static boolean begin(Context c,Reporter.Profile p,boolean coord){
        if(busy()||p==null||!notificationsAllowed(c)||c.checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)return false;
        pending=p;pendingCoordination=coord;starting=true;message="Opening dedicated rear camera…";
        diagnostics="";calibration="";stationId=events=0;claimed=false;
        try{c.startForegroundService(new Intent(c,DedicatedStationService.class).setAction(START));return true;}
        catch(RuntimeException ex){pending=null;pendingCoordination=false;starting=false;message="Android refused to start the dedicated camera. Start again while the app is visible.";return false;}
    }
    static void requestStop(Context c){
        pending=null;pendingCoordination=false;
        if(instance!=null){instance.halt("Dedicated station stopped by you.");}
        else{starting=false;c.stopService(new Intent(c,DedicatedStationService.class));message="Dedicated station stopped by you.";}
    }
    @Override public void onCreate(){super.onCreate();instance=this;}
    @Override public IBinder onBind(Intent intent){return null;}
    @Override public int onStartCommand(Intent intent,int flags,int startId){
        String action=intent==null?null:intent.getAction();
        if(STOP.equals(action)){halt("Dedicated station stopped by you.");return START_NOT_STICKY;}
        if(!START.equals(action)||!starting||pending==null){
            if(!active)halt("Open NightScanners to start the dedicated camera.");
            return START_NOT_STICKY;
        }
        if(active)return START_NOT_STICKY;
        profile=pending;coordinate=pendingCoordination;pending=null;pendingCoordination=false;
        if(!notificationsAllowed(this)||checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){
            halt("Camera and visible notification permissions are required.");return START_NOT_STICKY;
        }
        try{
            NotificationManager nm=getSystemService(NotificationManager.class);
            nm.createNotificationChannel(new NotificationChannel(CHANNEL,"Dedicated sky camera",NotificationManager.IMPORTANCE_LOW));
            if(!notificationsAllowed(this))throw new IllegalStateException("Notification channel disabled");
            Notification n=notification();
            if(Build.VERSION.SDK_INT>=29)startForeground(NOTICE,n,ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA);
            else startForeground(NOTICE,n);
            identity=StationIdentity.getOrCreate(this);
            PowerManager pm=getSystemService(PowerManager.class);
            wake=pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"NightScanners:DedicatedSkyCamera");
            wake.setReferenceCounted(false);wake.acquire(60*60*1000L);
            active=true;starting=false;stopping=false;
            openCapture();
        }catch(Exception ex){halt("Dedicated camera could not start. Check permissions and rear camera availability.");}
        return START_NOT_STICKY;
    }
    private Notification notification(){
        PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,DedicatedStationService.class).setAction(STOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this,CHANNEL).setSmallIcon(android.R.drawable.ic_menu_camera)
          .setContentTitle("NightScanners dedicated sky camera").setContentText(message)
          .setStyle(new Notification.BigTextStyle().bigText(message+" Tap Stop camera to end recording."))
          .setContentIntent(open).addAction(new Notification.Action.Builder(android.R.drawable.ic_menu_close_clear_cancel,"Stop camera",stop).build())
          .setCategory(Notification.CATEGORY_SERVICE).setVisibility(Notification.VISIBILITY_PRIVATE).setOngoing(true).setOnlyAlertOnce(true).build();
    }
    private void show(String text){
        if(!active)return;
        message=text;
        long now=SystemClock.elapsedRealtime();
        if(now-lastNotification>=3000){lastNotification=now;getSystemService(NotificationManager.class).notify(NOTICE,notification());}
    }
    private boolean current(long g){return active&&generation==g;}
    private void openCapture(){
        if(!active)return;
        final long g=++generation;
        lastFrameAt=SystemClock.elapsedRealtime();firstHealthyFrame=0;
        qualityStart=lastFrameAt;previousFrames=previousDrops=0;
        show("Opening verified rear camera…");
        Reporter r=new Reporter(identity,profile,new Reporter.Listener(){
            public void status(String s){handler.post(()->{if(current(g))show(s);});}
            public void registration(int id,boolean owned,String code){if(current(g)){stationId=id;claimed=owned;}}
        },coordinate);
        reporter=r;
        SkyScience engine=new SkyScience(r,new SkyScience.Listener(){
            public void diagnostics(double mean,double contrast,double unchanged,String cal,JSONObject capture){
                handler.post(()->{
                    if(!current(g))return;
                    diagnostics=String.format(Locale.ROOT,"%.1f FPS · brightness %.1f · contrast %.1f · saved %d · drops %d",capture.optDouble("measured_fps",0),mean,contrast,capture.optLong("recordings_saved",0),capture.optLong("recordings_dropped",0));
                    calibration=cal;
                    long now=SystemClock.elapsedRealtime(),elapsed=now-qualityStart;
                    if(elapsed<20000)return;
                    long frames=capture.optLong("frames_processed",0),drops=capture.optLong("capture_queue_drops",0);
                    boolean lower=ResolutionPolicy.shouldLower(tier,capture.optDouble("measured_fps",0),frames,drops,previousFrames,previousDrops,elapsed,capture.optBoolean("capture_busy",true));
                    qualityStart=now;previousFrames=frames;previousDrops=drops;
                    if(lower){tier++;recover(g,"Reducing resolution for capture reliability",false);}
                });
            }
            public boolean event(SkyScience.Event e){
                if(!current(g)||!LocalRecordings.save(getFilesDir(),e,()->current(g)))return false;
                handler.post(()->{if(current(g))events++;});return true;
            }
        },new File(getFilesDir(),"storm-recordings"));
        science=engine;
        camera=new RearCamera(this,tier,new RearCamera.Callback(){
            public void ready(String cameraId,int w,int h){handler.post(()->{if(current(g)){
                if(w<=640&&h<=480)tier=ResolutionPolicy.STANDARD;
                else if(w<=1280&&h<=960)tier=Math.max(tier,ResolutionPolicy.HD);
                show("Rear camera scanning · "+w+" × "+h);
            }});}
            public void error(String why){handler.post(()->recover(g,why,true));}
            public void frame(RearCamera.Frame f){
                if(!current(g))return;
                long now=SystemClock.elapsedRealtime();lastFrameAt=now;
                if(firstHealthyFrame==0)firstHealthyFrame=now;
                else if(now-firstHealthyFrame>=20000)retries=0;
                engine.onFrame(f);
            }
        });
        camera.start();watch(g);
    }
    private void watch(long g){
        handler.postDelayed(()->{
            if(!current(g))return;
            if(!notificationsAllowed(this)||checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){
                halt("Dedicated capture stopped because permission or visible notification was disabled.");return;
            }
            // Bound wake-lock leases. Renew only while the explicit session is healthy.
            if(wake!=null&&!wake.isHeld())wake.acquire(60*60*1000L);
            if(SystemClock.elapsedRealtime()-lastFrameAt>20000){recover(g,"Rear camera stopped delivering frames",true);return;}
            watch(g);
        },5000);
    }
    private void recover(long g,String reason,boolean lower){
        if(!current(g))return;
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED||!notificationsAllowed(this)||retries>=RetryPolicy.MAX_CAMERA_RETRIES){
            halt(reason+" — open the app to start again.");return;
        }
        if(lower&&tier<ResolutionPolicy.MAX_TIER)tier++;
        int attempt=++retries;
        long next=++generation;handler.removeCallbacksAndMessages(null);closeCapture();
        calibration="Fresh calibration required after reconnect.";
        show("Camera reconnect "+attempt+"/"+RetryPolicy.MAX_CAMERA_RETRIES+" · "+reason);
        handler.postDelayed(()->{
            if(!current(next))return;
            if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED||!notificationsAllowed(this)){halt("Dedicated capture permission was withdrawn.");return;}
            try{openCapture();}catch(RuntimeException ex){halt("Camera reconnect failed. Open NightScanners to restart.");}
        },RetryPolicy.cameraDelay(attempt));
    }
    private void closeCapture(){
        Reporter r=reporter;reporter=null;if(r!=null)r.stop();
        RearCamera c=camera;camera=null;if(c!=null)c.stop();
        SkyScience s=science;science=null;if(s!=null)s.stop();
    }
    private void halt(String reason){
        message=reason;stopping=true;active=false;starting=false;pending=null;pendingCoordination=false;++generation;
        handler.removeCallbacksAndMessages(null);closeCapture();
        if(wake!=null&&wake.isHeld())wake.release();wake=null;
        profile=null;identity=null;stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();
    }
    @Override public void onDestroy(){
        active=false;starting=false;pending=null;pendingCoordination=false;++generation;
        handler.removeCallbacksAndMessages(null);closeCapture();
        if(wake!=null&&wake.isHeld())wake.release();wake=null;
        profile=null;identity=null;instance=null;stopping=false;
        stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();
    }
}
