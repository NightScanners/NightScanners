package com.nightscanners.android;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.os.PersistableBundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.Surface;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.*;
import java.io.File;
import java.io.FileOutputStream;
import java.util.Arrays;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
    private static final int CAMERA_REQUEST=400,GPS_REQUEST=401;
    private static final int BG=Color.rgb(8,16,28),PANEL=Color.rgb(17,32,48),FG=Color.rgb(235,245,251),MUTED=Color.rgb(164,191,205),ACCENT=Color.rgb(105,225,208);
    private LinearLayout content;private EditText name,country,latitude,longitude;
    private CheckBox useGps,coordinateHistory;private TextView gpsState;
    private StationGps gps;private Reporter.Profile gpsProfile;
    private TextView updateState;private Button updateLink;
    private boolean releaseChecking;private long lastReleaseCheck=-21600000L;
    private final Handler releaseHandler=new Handler(Looper.getMainLooper());
    private final Runnable releasePulse=new Runnable(){public void run(){if(!foreground||isDestroyed())return;automaticReleaseCheck();releaseHandler.postDelayed(this,300000L);}};
    private int resolutionTier;private long qualityWindowStart,qualityPreviousFrames,qualityPreviousDrops;
    private boolean resolutionChanging;
    private boolean foreground,gpsPermissionPending,gpsPermissionResolved;
    private TextView cameraState,networkState,health,starState,eventsState,stationState;
    private ImageView preview;
    private Button startReport,startLocal,stop,claim,deleteData,clearClips;
    private volatile boolean running;
    private volatile long generation;
    private final Handler cameraHandler=new Handler(Looper.getMainLooper());
    private volatile long lastFrameAt,firstHealthyFrame;
    private volatile int cameraRetries;
    private boolean cameraStartPending;
    private RearCamera camera;private Reporter reporter;private SkyScience science;
    private boolean pendingReport,pendingMedia,pendingPermission,deleting;
    private Reporter.Profile pendingProfile;
    private String claimCode;private int stationId,events;
    private long lastPreview;
    private final AtomicBoolean previewQueued=new AtomicBoolean(false);
    private SharedPreferences prefs;
    private int dp(float n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable bg(int color,int radius){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
    private TextView text(String s,int sp,int color,boolean bold){
        TextView v=new TextView(this);v.setText(s);v.setTextSize(sp);v.setTextColor(color);v.setLineSpacing(dp(2),1f);if(bold)v.setTypeface(null,Typeface.BOLD);return v;
    }
    private void add(LinearLayout l,android.view.View v,int h,int gap){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,h<0?h:dp(h));p.bottomMargin=dp(gap);l.addView(v,p);}
    private LinearLayout panel(){LinearLayout v=new LinearLayout(this);v.setOrientation(LinearLayout.VERTICAL);v.setPadding(dp(14),dp(14),dp(14),dp(14));v.setBackground(bg(PANEL,14));return v;}
    private Button button(String title,boolean primary,android.view.View.OnClickListener listener){
        Button b=new Button(this);b.setText(title);b.setAllCaps(false);b.setTextSize(16);b.setMinHeight(dp(48));
        b.setTextColor(primary?BG:FG);b.setBackgroundTintList(ColorStateList.valueOf(primary?ACCENT:Color.rgb(45,66,84)));b.setOnClickListener(listener);return b;
    }
    private EditText field(LinearLayout p,String label,String hint,String value,int type){
        add(p,text(label,13,MUTED,true),-2,3);
        EditText t=new EditText(this);t.setSingleLine(true);t.setTextSize(16);t.setTextColor(FG);t.setHintTextColor(MUTED);t.setHint(hint);t.setText(value);t.setInputType(type);
        add(p,t,48,8);return t;
    }
    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);
        prefs=StationIdentity.prefs(this);
        ScrollView sc=new ScrollView(this);sc.setFillViewport(true);sc.setBackgroundColor(BG);
        content=new LinearLayout(this);content.setOrientation(LinearLayout.VERTICAL);content.setPadding(dp(18),dp(16),dp(18),dp(22));content.setBackgroundColor(BG);
        sc.addView(content,new ScrollView.LayoutParams(-1,-2));
        sc.setOnApplyWindowInsetsListener((v,i)->{
            if(Build.VERSION.SDK_INT>=30){
                android.graphics.Insets bars=i.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
                content.setPadding(dp(18)+bars.left,dp(16)+bars.top,dp(18)+bars.right,dp(22)+bars.bottom);
            }else content.setPadding(dp(18)+i.getSystemWindowInsetLeft(),dp(16)+i.getSystemWindowInsetTop(),dp(18)+i.getSystemWindowInsetRight(),dp(22)+i.getSystemWindowInsetBottom());
            return i;
        });
        setContentView(sc);sc.requestApplyInsets();
        add(content,text("NIGHTSCANNERS",27,FG,true),-2,3);
        add(content,text("NightScanners 0.1.7  •  Free  •  Rear camera only",13,ACCENT,true),-2,8);
        updateState=text("Software update status",13,MUTED,false);add(content,updateState,-2,8);
        LinearLayout cam=panel();
        cameraState=text("Camera stopped",18,FG,true);add(cam,cameraState,-2,8);
        preview=new ImageView(this);preview.setScaleType(ImageView.ScaleType.FIT_CENTER);preview.setBackground(bg(Color.BLACK,8));preview.setContentDescription("Rear-facing sky camera preview");add(cam,preview,240,10);
        networkState=text("Reporting starts when you choose Start & report.",14,MUTED,false);add(cam,networkState,-2,6);
        health=text("Camera brightness and motion diagnostics will appear here.",13,MUTED,false);add(cam,health,-2,5);
        starState=text("Star calibration needs optional station coordinates and clear skies.",13,MUTED,false);add(cam,starState,-2,5);
        eventsState=text("This session: 0 motion candidates",13,MUTED,false);add(cam,eventsState,-2,0);
        add(content,cam,-2,14);
        LinearLayout actions=panel();
        add(actions,text("Observe and contribute",18,FG,true),-2,7);
        add(actions,text("Point the rear camera only at the sky. Reporting is the standard mode; private images are uploaded only after the station is claimed. No microphone, ads, purchases or background recording.",13,MUTED,false),-2,10);
        startReport=button("Start & report",true,v->requestStart(true,true));add(actions,startReport,-2,6);
        startLocal=button("Observe locally only",false,v->requestStart(false,false));add(actions,startLocal,-2,6);
        stop=button("Stop camera & reporting",false,v->stopScan("Stopped — no further reporting"));stop.setEnabled(false);add(actions,stop,-2,0);
        add(content,actions,-2,14);
        LinearLayout info=panel();add(info,text("Station setup",18,FG,true),-2,6);
        add(info,text("Use a fresh phone GPS fix at the start of reporting. Coordinates are private and used for star calibration and sky-object comparison. No location history or background tracking. Turn GPS off below to enter manual coordinates.",13,MUTED,false),-2,8);
        String defaultCountry=Locale.getDefault().getCountry();if(defaultCountry.isEmpty())defaultCountry="US";
        name=field(info,"Station name","Android Sky Station",prefs.getString("name","Android Sky Station"),InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        country=field(info,"Country","US",prefs.getString("country",defaultCountry),InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        useGps=new CheckBox(this);useGps.setTextColor(FG);useGps.setText("Automatically use phone GPS when reporting");useGps.setChecked(prefs.getBoolean("use_station_gps",true));add(info,useGps,-2,5);
        gpsState=text(useGps.isChecked()?"GPS will obtain one fresh fix before reporting starts.":"Manual coordinates selected.",13,MUTED,false);add(info,gpsState,-2,6);
        int number=InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL|InputType.TYPE_NUMBER_FLAG_SIGNED;
        latitude=field(info,"Manual latitude (optional)","e.g. 33.75",prefs.getString("lat",""),number);
        longitude=field(info,"Manual longitude (optional)","e.g. -84.39",prefs.getString("lon",""),number);
        useGps.setOnCheckedChangeListener((b,enabled)->{
            prefs.edit().putBoolean("use_station_gps",enabled).apply();
            latitude.setEnabled(!running&&gpsProfile==null&&!enabled);longitude.setEnabled(!running&&gpsProfile==null&&!enabled);
            gpsState.setText(enabled?"GPS will obtain one fresh fix before reporting starts.":"Manual coordinates selected.");
        });
        latitude.setEnabled(!useGps.isChecked());longitude.setEnabled(!useGps.isChecked());
        stationState=text("Station not connected",14,MUTED,false);add(info,stationState,-2,8);
        claim=button("Copy private claim code",false,v->copyClaim());claim.setEnabled(false);add(info,claim,-2,5);
        add(info,button("Claim station on website",false,v->open("/station/claim")),-2,5);
        add(info,button("Open private dashboard",false,v->open("/dashboard")),-2,0);
        add(content,info,-2,14);
        LinearLayout privacy=panel();add(privacy,text("Privacy and storage",18,FG,true),-2,8);
        add(privacy,text("Scanning stops when the app leaves the foreground. An upload already in progress may finish. Local recordings, timing metadata and short-event trigger images are limited to 20 events / 64 MiB. Brief flash recordings and short-event video stay local. Strong short streaks may report metadata only. Ordinary website images and clips follow the station privacy settings.",13,MUTED,false),-2,10);
        coordinateHistory=new CheckBox(this);coordinateHistory.setTextColor(FG);coordinateHistory.setText("Preserve coordinated sky context locally (optional)");coordinateHistory.setChecked(prefs.getBoolean("coordination_local_opt_in",false));add(privacy,coordinateHistory,-2,6);
        coordinateHistory.setOnCheckedChangeListener((v,enabled)->prefs.edit().putBoolean("coordination_local_opt_in",enabled).apply());
        add(privacy,text("Requires separate evidence-coordination consent on your claimed station dashboard. During foreground reporting, a rolling in-memory history keeps up to six minutes of reduced grayscale sky frames (one per second; max 8 MiB). Only advisory windows are saved as private local context clips. No automatic upload, background capture, or extra camera access. Stop reporting to change this option.",13,MUTED,false),-2,6);
        add(privacy,button("Tornado warning recordings",false,v->viewStormRecordings()),-2,6);
        add(privacy,text("While reporting, an armed station automatically saves rear-camera video during matching official tornado warnings. Warning clips use up to 1 GB of private storage.",13,MUTED,false),-2,6);
        add(privacy,button("View local recordings",false,v->viewLocalRecordings()),-2,6);
        clearClips=button("Delete local recordings",false,v->confirmLocalDelete());add(privacy,clearClips,-2,6);
        deleteData=button("Delete station / account data",false,v->confirmStationDelete());add(privacy,deleteData,-2,6);
        add(privacy,button("Privacy policy",false,v->open("/privacy")),-2,0);
        add(content,privacy,-2,14);
        LinearLayout updates=panel();add(updates,text("Software updates",18,FG,true),-2,6);
        boolean play=ReleaseNotice.installedFromPlay(this);
        add(updates,text(play?"Google Play manages updates according to your Play settings.":"Version checks run on opening a previously reporting app and periodically during use. Android installation approval is required for website APK updates.",13,MUTED,false),-2,6);
        updateState.setText(play?"Google Play manages updates.":"Automatic update checks enabled by default.");
        CheckBox autoCheck=new CheckBox(this);autoCheck.setTextColor(FG);autoCheck.setText("Automatically check for new releases");autoCheck.setChecked(prefs.getBoolean("auto_release_check",true));
        autoCheck.setOnCheckedChangeListener((b,enabled)->{prefs.edit().putBoolean("auto_release_check",enabled).apply();if(enabled)automaticReleaseCheck();else updateState.setText("Automatic update checks off.");});
        if(!play){add(updates,autoCheck,-2,6);add(updates,button("Check for updates",false,v->checkRelease(true)),-2,6);}
        Intent selfUpdate=new Intent().setClassName(this,getPackageName()+".WebsiteUpdates");
        if(!play&&getPackageManager().resolveActivity(selfUpdate,0)!=null)
            add(updates,button("Automatic updates",false,v->startActivity(selfUpdate)),-2,0);
        updateLink=button(play?"Open Google Play":"Official Android download",false,v->openUpdatePage());add(updates,updateLink,-2,0);
        add(content,updates,-2,0);
        // Restore the private claim code only; do not connect or enroll on app launch.
        try{StationIdentity existing=StationIdentity.existing(this);if(existing!=null){claimCode=existing.claim;claim.setEnabled(true);stationState.setText("Saved station identity — start reporting to reconnect.");}}
        catch(Exception ignored){stationState.setText("Saved identity unavailable. Use data deletion controls before re-enrolling.");}
    }
    private Reporter.Profile profile(boolean media){
        String n=name.getText().toString().trim(),c=country.getText().toString().trim();
        String a=useGps.isChecked()?"":latitude.getText().toString().trim(),b=useGps.isChecked()?"":longitude.getText().toString().trim();
        if(n.length()<2||n.length()>70||n.chars().anyMatch(x->x<32)||!c.matches("[A-Za-z0-9 .,'()/_-]{1,80}"))throw new IllegalArgumentException("Enter a valid station name and country.");
        if(a.isEmpty()!=b.isEmpty())throw new IllegalArgumentException("Enter both coordinates, or leave both blank.");
        Double lat=null,lon=null;
        if(!a.isEmpty()){
            lat=Double.parseDouble(a);lon=Double.parseDouble(b);
            if(!Double.isFinite(lat)||!Double.isFinite(lon)||lat< -90||lat>90||lon< -180||lon>180)throw new IllegalArgumentException("Latitude or longitude is out of range.");
        }
        return new Reporter.Profile(n,c,lat,lon,media);
    }
    private void requestStart(boolean report,boolean media){
        if(running||pendingPermission||cameraStartPending||deleting||gpsProfile!=null)return;
        Reporter.Profile p=null;
        if(report)try{p=profile(media);}catch(IllegalArgumentException e){notice("Station setup",e.getMessage());return;}
        final Reporter.Profile selected=p;
        boolean hasPermission=checkSelfPermission(Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED;
        if(report){
            // Affirmative action; no station is registered and no frame leaves the device before consent.
            if(!prefs.getBoolean("report_disclosure_v2",false)||!hasPermission){
                new AlertDialog.Builder(this).setTitle("Start sky reporting?")
                    .setMessage("NightScanners uses only the rear camera while this app is open. Start & report registers a private station at NightScanners.com and sends camera status, motion measurements, star positions, station name/country and private station coordinates from one foreground GPS fix (if enabled and granted), or coordinates you enter manually. GPS stops after obtaining a fix; no background tracking or location history. Coordinates are used for sky calibration and matching, not public mapping. Once you claim the station, it also sends private sky-only snapshots and motion clips. You can stop at any time. Do not aim at people, homes or private areas. No ads or purchases. OpenAI analysis is separately controlled on the website. Brief flashes and short-event video stay local; strong short streaks may report metadata only. An optional software version check runs when reporting begins; it sends no station or camera data. You can use Local only without transmitting data.")
                    .setPositiveButton("I agree — start & report",(d,w)->{
                        prefs.edit().putBoolean("report_disclosure_v2",true).apply();beginReporting(selected);
                    })
                    .setNeutralButton("Local only",(d,w)->authorize(false,null))
                    .setNegativeButton("Cancel",null).show();
            }else beginReporting(selected);
        }else if(!hasPermission){
            new AlertDialog.Builder(this).setTitle("Rear camera access")
                .setMessage("Local only uses the rear camera while the app is open. Local motion clips stay in private app storage. Nothing is sent to NightScanners.")
                .setPositiveButton("Continue",(d,w)->authorize(false,null)).setNegativeButton("Cancel",null).show();
        }else authorize(false,null);
    }
    private void beginReporting(Reporter.Profile p){
        if(running||gpsProfile!=null||p==null)return;
        if(!useGps.isChecked()){gpsState.setText("Using optional manual station coordinates.");authorize(true,p);return;}
        gpsProfile=p;setControls(true);stop.setEnabled(true);deleteData.setEnabled(false);clearClips.setEnabled(false);
        gpsState.setText("Preparing a single private GPS fix…");
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){
            gpsPermissionPending=true;
            requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION,Manifest.permission.ACCESS_COARSE_LOCATION},GPS_REQUEST);
        }else{
            gpsPermissionResolved=true;
            resumeGps();
        }
    }
    private void resumeGps(){
        if(!foreground||gpsProfile==null||gpsPermissionPending||!gpsPermissionResolved||gps!=null)return;
        gpsPermissionResolved=false;
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){
            gpsFallback("Precise GPS permission was not granted. Reporting can continue without coordinates.");return;
        }
        gpsState.setText("Acquiring GPS fix (up to 30 seconds)…");networkState.setText("GPS setup · camera and reporting have not started.");
        final StationGps lookup=new StationGps(this);gps=lookup;
        lookup.start(new StationGps.Result(){
            public void located(double lat,double lon,float accuracy){
                if(gps!=lookup||!foreground||gpsProfile==null)return;
                Reporter.Profile p=gpsProfile;
                // Six decimal places are sufficient; do not persist the GPS fix as a manual coordinate.
                double a=Math.round(lat*1000000.0)/1000000.0,b=Math.round(lon*1000000.0)/1000000.0;
                clearGps();
                gpsState.setText(String.format(Locale.ROOT,"Private GPS fix acquired · accuracy estimate %.0f m",accuracy));
                authorize(true,new Reporter.Profile(p.name,p.country,a,b,p.media));
            }
            public void unavailable(String reason){if(gps==lookup&&gpsProfile!=null)gpsFallback(reason);}
        });
    }
    private void gpsFallback(String reason){
        Reporter.Profile p=gpsProfile;clearGps();
        gpsState.setText(reason);
        if(!foreground||p==null)return;
        new AlertDialog.Builder(this).setTitle("GPS unavailable").setMessage(reason+" Continue without coordinates, or turn off GPS and enter manual coordinates. No location will be guessed.")
            .setPositiveButton("Report without coordinates",(d,w)->{if(foreground&&!running&&!deleting)authorize(true,new Reporter.Profile(p.name,p.country,null,null,p.media));})
            .setNegativeButton("Return to setup",null).show();
    }
    private void clearGps(){
        if(gps!=null){gps.cancel();gps=null;}
        gpsProfile=null;gpsPermissionPending=false;gpsPermissionResolved=false;
        if(startReport!=null){setControls(running);deleteData.setEnabled(!deleting);clearClips.setEnabled(true);}
    }
    private void authorize(boolean report,Reporter.Profile p){
        pendingReport=report;pendingMedia=p!=null&&p.media;pendingProfile=p;
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){pendingPermission=true;requestPermissions(new String[]{Manifest.permission.CAMERA},CAMERA_REQUEST);}
        else {cameraStartPending=true;resumeCameraStart();}
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(code,permissions,grants);
        if(code==GPS_REQUEST){
            if(gpsProfile!=null&&gpsPermissionPending){gpsPermissionPending=false;gpsPermissionResolved=true;resumeGps();}
            return;
        }
        if(code!=CAMERA_REQUEST||!pendingPermission)return;
        pendingPermission=false;
        if(grants.length>0&&grants[0]==PackageManager.PERMISSION_GRANTED){cameraStartPending=true;resumeCameraStart();}
        else {pendingProfile=null;pendingReport=false;pendingMedia=false;notice("Camera permission","Rear camera permission is required to scan. No data was sent.");}
    }
    private void resumeCameraStart(){
        if(!foreground||!cameraStartPending)return;
        cameraStartPending=false;
        Reporter.Profile p=pendingProfile;boolean report=pendingReport;
        pendingProfile=null;pendingReport=false;pendingMedia=false;
        if(!running&&!deleting)startScan(report,p);
    }
    private void setControls(boolean active){
        startReport.setEnabled(!active);startLocal.setEnabled(!active);stop.setEnabled(active);
        if(coordinateHistory!=null)coordinateHistory.setEnabled(!active);
        name.setEnabled(!active);country.setEnabled(!active);useGps.setEnabled(!active);latitude.setEnabled(!active&&!useGps.isChecked());longitude.setEnabled(!active&&!useGps.isChecked());
    }
    private void startScan(boolean report,Reporter.Profile p){
        cameraRetries=0;resolutionTier=ResolutionPolicy.FULL_HD;resolutionChanging=false;
        startScan(report,p,false);
    }
    private void startScan(boolean report,Reporter.Profile p,boolean recovering){
        if(running)return;
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)return;
        final long g=++generation;
        Reporter r=null;
        if(report){
            if(p==null){notice("Station setup","Missing station details");return;}
            try{
                StationIdentity id=StationIdentity.getOrCreate(this);claimCode=id.claim;claim.setEnabled(true);
                SharedPreferences.Editor save=prefs.edit().putString("name",p.name).putString("country",p.country);
                if(!useGps.isChecked())save.putString("lat",p.lat==null?"":p.lat.toString()).putString("lon",p.lon==null?"":p.lon.toString());
                save.apply();
                r=new Reporter(id,p,new Reporter.Listener(){
                    public void status(String s){runOnUiThread(()->{if(running&&generation==g)networkState.setText(s);});}
                    public void registration(int id,boolean claimed,String code){
                        runOnUiThread(()->{if(!running||generation!=g)return;stationId=id;claimCode=code;
                            stationState.setText("Station #"+id+(claimed?" · Claimed":" · Claim on website for private media"));
                            claim.setEnabled(!claimed);});
                    }
                },coordinateHistory!=null&&coordinateHistory.isChecked());
            }catch(Exception e){notice("Station identity","Cannot open private station credentials. No reporting started.");return;}
        }
        reporter=r;running=true;resolutionChanging=false;qualityWindowStart=SystemClock.elapsedRealtime();qualityPreviousFrames=0;qualityPreviousDrops=0;if(!recovering)events=0;lastPreview=0;lastFrameAt=SystemClock.elapsedRealtime();firstHealthyFrame=0;setControls(true);
        if(report&&prefs.getBoolean("auto_release_check",true))checkRelease(false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        cameraState.setText("Opening verified rear camera…");
        networkState.setText(report?"Connecting after the first rear-camera frame…":"Local only · no network reporting");
        eventsState.setText("This session: "+events+" motion candidates");
        final SkyScience engine=new SkyScience(r,new SkyScience.Listener(){
            public void diagnostics(double mean,double contrast,double unchanged,String calibration,JSONObject capture){
                runOnUiThread(()->{if(running&&generation==g){
                    health.setText(String.format(Locale.ROOT,"%.1f measured FPS · brightness %.1f / 255 · contrast %.1f%s\nLong intervals: %d · capture queue skips: %d · saved: %d · recording drops: %d · failures: %d",capture.optDouble("measured_fps",0),mean,contrast,unchanged>60?" · check unchanged image":"",capture.optLong("late_frame_intervals",0),capture.optLong("capture_queue_drops",0),capture.optLong("recordings_saved",0),capture.optLong("recordings_dropped",0),capture.optLong("recording_failures",0)));
                    starState.setText(calibration);
                    checkCaptureQuality(report,p,g,capture);}});
            }
            public boolean event(SkyScience.Event e){
                if(!running||generation!=g||!saveLocal(g,e))return false;
                runOnUiThread(()->{if(running&&generation==g){events++;eventsState.setText("This session: "+events+" saved observations · not identifications");}});
                return true;
            }
        },new File(getFilesDir(),"storm-recordings"));
        science=engine;
        camera=new RearCamera(this,resolutionTier,new RearCamera.Callback(){
            public void ready(String cameraId,int w,int h){runOnUiThread(()->{if(running&&generation==g){cameraState.setText("Rear camera scanning · "+w+" × "+h);if(w<=640&&h<=480)resolutionTier=ResolutionPolicy.STANDARD;else if(w<=1280&&h<=960)resolutionTier=Math.max(resolutionTier,ResolutionPolicy.HD);}});}
            public void error(String why){runOnUiThread(()->{if(running&&generation==g)recoverCamera(report,p,why,g);});}
            public void frame(RearCamera.Frame f){
                if(!running||generation!=g)return;
                long now=SystemClock.elapsedRealtime();lastFrameAt=now;
                if(firstHealthyFrame==0)firstHealthyFrame=now;
                else if(now-firstHealthyFrame>=20000)cameraRetries=0;
                engine.onFrame(f);
                if(f.monoMs-lastPreview<450||!previewQueued.compareAndSet(false,true))return;
                lastPreview=f.monoMs;
                Bitmap bm=null;
                try{bm=BitmapFactory.decodeByteArray(f.jpeg,0,f.jpeg.length);
                    int display=getWindowManager().getDefaultDisplay().getRotation();
                    int degrees=display==Surface.ROTATION_90?90:display==Surface.ROTATION_180?180:display==Surface.ROTATION_270?270:0;
                    int rot=(f.rotation-degrees+360)%360;
                    if(bm!=null&&rot!=0){Matrix m=new Matrix();m.postRotate(rot);Bitmap b2=Bitmap.createBitmap(bm,0,0,bm.getWidth(),bm.getHeight(),m,true);if(b2!=bm){bm.recycle();bm=b2;}}
                }catch(RuntimeException ignored){}
                final Bitmap image=bm;
                runOnUiThread(()->{try{if(running&&generation==g&&image!=null)preview.setImageBitmap(image);else if(image!=null)image.recycle();}finally{previewQueued.set(false);}});
            }
        });
        camera.start();
        watchCamera(report,p,g);
    }
    private void checkCaptureQuality(boolean report,Reporter.Profile p,long g,JSONObject capture){
        if(!running||!foreground||generation!=g||resolutionChanging)return;
        long now=SystemClock.elapsedRealtime(),elapsed=now-qualityWindowStart;
        if(elapsed<20000)return;
        long frames=capture.optLong("frames_processed",0),drops=capture.optLong("capture_queue_drops",0);
        boolean lower=ResolutionPolicy.shouldLower(resolutionTier,capture.optDouble("measured_fps",0),frames,drops,qualityPreviousFrames,qualityPreviousDrops,elapsed,capture.optBoolean("capture_busy",true));
        qualityWindowStart=now;qualityPreviousFrames=frames;qualityPreviousDrops=drops;
        if(lower){
            resolutionChanging=true;resolutionTier++;
            recoverCamera(report,p,"Reducing resolution to maintain capture throughput",g);
        }
    }
    private void watchCamera(boolean report,Reporter.Profile p,long g){
        cameraHandler.postDelayed(()->{
            if(!running||!foreground||generation!=g)return;
            if(SystemClock.elapsedRealtime()-lastFrameAt>20000){recoverCamera(report,p,"Rear camera stopped delivering frames",g);return;}
            watchCamera(report,p,g);
        },5000);
    }
    private void closeCapture(){
        Reporter r=reporter;reporter=null;if(r!=null)r.stop();
        RearCamera c=camera;camera=null;if(c!=null)c.stop();
        SkyScience s=science;science=null;if(s!=null)s.stop();
    }
    private void recoverCamera(boolean report,Reporter.Profile p,String reason,long g){
        if(!running||!foreground||generation!=g)return;
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED||cameraRetries>=RetryPolicy.MAX_CAMERA_RETRIES){
            stopScan(reason+" — start again when the rear camera is available.");return;
        }
        final int attempt=++cameraRetries;
        if(!resolutionChanging&&resolutionTier<ResolutionPolicy.MAX_TIER)resolutionTier++;
        final long next=++generation;
        cameraHandler.removeCallbacksAndMessages(null);
        closeCapture();preview.setImageDrawable(null);
        cameraState.setText("Rear camera unavailable · reconnect "+attempt+"/"+RetryPolicy.MAX_CAMERA_RETRIES);
        networkState.setText("Capture paused; no new reports while reconnecting.");
        starState.setText("Calibration reset; a new star solution is required.");
        cameraHandler.postDelayed(()->{
            if(!running||!foreground||generation!=next)return;
            if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){stopScan("Camera permission revoked.");return;}
            running=false;
            startScan(report,p,true);
            if(!running)stopScan("Camera reconnect could not start.");
        },RetryPolicy.cameraDelay(attempt));
    }
    private void stopScan(String reason){
        generation++;running=false;
        cameraHandler.removeCallbacksAndMessages(null);
        cameraStartPending=false;pendingPermission=false;pendingProfile=null;
        clearGps();closeCapture();
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);setControls(false);
        preview.setImageDrawable(null);cameraState.setText("Camera stopped");networkState.setText(reason);
        if(claimCode!=null)claim.setEnabled(true);
    }
    @Override protected void onResume(){super.onResume();foreground=true;resumeGps();resumeCameraStart();releaseHandler.removeCallbacks(releasePulse);releasePulse.run();}
    @Override protected void onPause(){
        foreground=false;releaseHandler.removeCallbacks(releasePulse);
        if(gpsProfile!=null&&!gpsPermissionPending){clearGps();gpsState.setText("GPS request cancelled on leaving the app.");}
        if(running)stopScan("Stopped on leaving the app — reopen and start to report.");
        super.onPause();
    }
    @Override protected void onStop(){super.onStop();if(gpsProfile!=null||cameraStartPending||pendingPermission)stopScan("Setup cancelled when leaving the app.");}
    @Override protected void onDestroy(){releaseHandler.removeCallbacksAndMessages(null);cameraHandler.removeCallbacksAndMessages(null);clearGps();if(running)stopScan("Stopped");super.onDestroy();}
    private void automaticReleaseCheck(){
        if(foreground&&prefs.getBoolean("report_disclosure_v2",false)&&prefs.getBoolean("auto_release_check",true))checkRelease(false);
    }
    private void checkRelease(boolean manual){
        if(ReleaseNotice.installedFromPlay(this)){
            updateState.setText("Google Play manages updates.");return;
        }
        if(releaseChecking||(!manual&&SystemClock.elapsedRealtime()-lastReleaseCheck<21600000L))return;
        releaseChecking=true;lastReleaseCheck=SystemClock.elapsedRealtime();updateState.setText("Checking the official release channel…");
        new Thread(()->{
            String result;
            try{
                String v=ReleaseNotice.check(this);
                result=v==null?"You have the latest website release.":"Update available: NightScanners "+v+" — tap here to install.";
                final String available=v;
                runOnUiThread(()->{if(!isDestroyed()&&!isFinishing()){updateState.setOnClickListener(available==null?null:view->openUpdatePage());updateState.setTextColor(available==null?MUTED:ACCENT);updateLink.setText(available==null?"Official Android download":"Install update "+available);}});
            }catch(Exception e){result="Update check unavailable. Your installed app remains usable.";lastReleaseCheck=SystemClock.elapsedRealtime()-21000000L;}
            final String message=result;
            runOnUiThread(()->{releaseChecking=false;if(!isDestroyed()&&!isFinishing())updateState.setText(message);});
        },"NightScanners release check").start();
    }
    private void openUpdatePage(){
        String target=ReleaseNotice.installedFromPlay(this)?ReleaseNotice.PLAY_PAGE:ReleaseNotice.WEB_PAGE;
        try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(target)));}
        catch(Exception e){notice("Software updates","Open "+target+" in your browser.");}
    }
    private void notice(String title,String message){if(!isFinishing())new AlertDialog.Builder(this).setTitle(title).setMessage(message).setPositiveButton("OK",null).show();}
    private void open(String path){
        try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse("https://nightscanners.com"+path)));}
        catch(Exception e){notice("Website","Open https://nightscanners.com"+path+" in your browser.");}
    }
    private void copyClaim(){
        if(claimCode==null)return;
        ClipboardManager c=(ClipboardManager)getSystemService(Context.CLIPBOARD_SERVICE);
        ClipData clip=ClipData.newPlainText("NightScanners private claim code",claimCode);
        if(Build.VERSION.SDK_INT>=33){PersistableBundle extras=new PersistableBundle();extras.putBoolean(android.content.ClipDescription.EXTRA_IS_SENSITIVE,true);clip.getDescription().setExtras(extras);}
        c.setPrimaryClip(clip);Toast.makeText(this,"Private claim code copied",Toast.LENGTH_SHORT).show();
    }
    private static boolean eventFile(File f){return f.isFile()&&f.getName().matches("android_[A-Za-z0-9_-]{16}\\.(avi|jpg|json)");}
    private static void writeLocal(File file,byte[] bytes)throws java.io.IOException{
        File temp=new File(file.getParentFile(),"."+file.getName()+".tmp");
        try{
            try(FileOutputStream out=new FileOutputStream(temp)){out.write(bytes);}
            if(!temp.renameTo(file))throw new java.io.IOException("recording rename failed");
        }finally{temp.delete();}
    }
    private synchronized boolean saveLocal(long g,SkyScience.Event e){
        if(!running||generation!=g||!e.id.matches("android_[A-Za-z0-9_-]{16}")||
                (e.avi==null&&e.trigger==null)||e.avi!=null&&e.avi.length>8*1024*1024||
                e.trigger!=null&&e.trigger.length>ResolutionPolicy.JPEG_LIMIT||e.recording==null)return false;
        File dir=new File(getFilesDir(),"recordings");if(!dir.exists()&&!dir.mkdirs())return false;
        File avi=new File(dir,e.id+".avi"),jpg=new File(dir,e.id+".jpg"),json=new File(dir,e.id+".json");
        try{
            if(e.avi!=null)writeLocal(avi,e.avi);
            if(e.trigger!=null)writeLocal(jpg,e.trigger);
            byte[] meta=e.recording.toString().getBytes(StandardCharsets.UTF_8);
            if(meta.length>32768)throw new java.io.IOException("metadata limit");
            writeLocal(json,meta);
        }catch(Exception ignored){avi.delete();jpg.delete();json.delete();return false;}
        File[] files=dir.listFiles(MainActivity::eventFile);
        if(files!=null){
            Arrays.sort(files,Comparator.comparingLong(File::lastModified).reversed());
            Map<String,Long> totals=new LinkedHashMap<>();
            for(File f:files){
                String id=f.getName().substring(0,f.getName().lastIndexOf('.'));
                totals.put(id,totals.getOrDefault(id,0L)+f.length());
            }
            long total=0;int i=0;
            for(Map.Entry<String,Long> row:totals.entrySet()){
                total+=row.getValue();
                if(i++>=20||total>64L*1024*1024){
                    for(String ext:new String[]{".avi",".jpg",".json"})new File(dir,row.getKey()+ext).delete();
                }
            }
        }
        return json.isFile()&&(avi.isFile()||jpg.isFile());
    }
    private File stormExport;
    private void viewStormRecordings(){
        File dir=new File(getFilesDir(),"storm-recordings");
        File[] clips=dir.listFiles((d,n)->n.startsWith("storm-")&&n.endsWith(".avi"));
        if(clips==null||clips.length==0){notice("Tornado warning recordings","No warning video has been saved on this phone yet.");return;}
        Arrays.sort(clips,Comparator.comparingLong(File::lastModified).reversed());
        String[] names=new String[clips.length];for(int i=0;i<clips.length;i++)names[i]=clips[i].getName();
        new AlertDialog.Builder(this).setTitle("Save a warning video").setItems(names,(d,i)->{
            stormExport=clips[i];Intent pick=new Intent(Intent.ACTION_CREATE_DOCUMENT);
            pick.setType("video/x-msvideo");pick.addCategory(Intent.CATEGORY_OPENABLE);
            pick.putExtra(Intent.EXTRA_TITLE,stormExport.getName());startActivityForResult(pick,8401);
        }).setNegativeButton("Close",null).show();
    }
    @Override protected void onActivityResult(int code,int result,Intent data){
        super.onActivityResult(code,result,data);
        if(code!=8401||result!=RESULT_OK||data==null||data.getData()==null||stormExport==null)return;
        File source=stormExport;stormExport=null;android.net.Uri target=data.getData();
        new Thread(()->{try(java.io.OutputStream out=getContentResolver().openOutputStream(target)){
            if(out==null)throw new java.io.IOException();java.nio.file.Files.copy(source.toPath(),out);
            runOnUiThread(()->notice("Storm video","Warning clip exported."));
        }catch(Exception e){runOnUiThread(()->notice("Storm video","Could not export the clip."));}}).start();
    }
    private void viewLocalRecordings(){
        // Only app-private paths; no external viewer, share action or network access.
        File dir=new File(getFilesDir(),"recordings");
        File[] fs=dir.listFiles(f->eventFile(f)&&(f.getName().endsWith(".json")||f.getName().endsWith(".avi")));
        if(fs==null||fs.length==0){notice("Local recordings","No recordings have been saved.");return;}
        Arrays.sort(fs,Comparator.comparingLong(File::lastModified).reversed());
        LinkedHashMap<String,String> records=new LinkedHashMap<>();
        for(File f:fs){
            String id=f.getName().substring(0,f.getName().lastIndexOf('.'));
            if(records.containsKey(id)||records.size()>=20)continue;
            String label="Motion candidate";
            File meta=new File(dir,id+".json");
            try{
                if(meta.isFile()&&meta.length()<=32768){
                    JSONObject j=new JSONObject(new String(java.nio.file.Files.readAllBytes(meta.toPath()),StandardCharsets.UTF_8));
                    JSONObject metrics=j.optJSONObject("image_metrics");
                    if(metrics!=null)label=metrics.optString("transient_hint","motion candidate").replace('_',' ');
                    label+=" · "+j.optString("observed_at","");
                }
            }catch(Exception ignored){}
            records.put(id,label);
        }
        String[] ids=records.keySet().toArray(new String[0]),labels=records.values().toArray(new String[0]);
        new AlertDialog.Builder(this).setTitle("Private local recordings").setItems(labels,(d,which)->showLocalRecord(ids[which],labels[which])).setNegativeButton("Close",null).show();
    }
    private void showLocalRecord(String id,String label){
        if(!id.matches("android_[A-Za-z0-9_-]{16}"))return;
        File dir=new File(getFilesDir(),"recordings"),jpg=new File(dir,id+".jpg"),meta=new File(dir,id+".json"),avi=new File(dir,id+".avi");
        LinearLayout body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(16),dp(8),dp(16),dp(8));
        if(jpg.isFile()&&jpg.length()<=ResolutionPolicy.JPEG_LIMIT){
            Bitmap image=BitmapFactory.decodeFile(jpg.getAbsolutePath());
            if(image!=null){ImageView view=new ImageView(this);view.setScaleType(ImageView.ScaleType.FIT_CENTER);view.setContentDescription("Locally saved short-event trigger frame");view.setImageBitmap(image);add(body,view,220,8);}
        }
        String details=avi.isFile()?"Local AVI recording saved.":"Trigger image saved; video unavailable.";
        try{
            if(meta.isFile()&&meta.length()<=32768){
                JSONObject j=new JSONObject(new String(java.nio.file.Files.readAllBytes(meta.toPath()),StandardCharsets.UTF_8));
                if(j.optBoolean("short_event_video_local_only"))details+=" Short-event video remains on this phone.";
                if(j.optBoolean("coordination_local_only"))details+=" Coordinated context: reduced grayscale frames, one per second; not a motion detection. "+(j.optBoolean("context_partial")?"Partial window.":"Window covered within sample tolerance.")+" No automatic upload.";
                details+="\\nPlayback FPS: "+j.optInt("playback_fps")+" · largest measured gap: "+j.optLong("max_frame_gap_ms")+" ms. Host receipt timestamps are not sensor timestamps.";
            }
        }catch(Exception ignored){}
        add(body,text(details.replace("\\n","\n"),14,MUTED,false),-2,0);
        new AlertDialog.Builder(this).setTitle(label).setView(body).setPositiveButton("Close",null).show();
    }
    private synchronized void deleteLocalClips(){File[] storm=new File(getFilesDir(),"storm-recordings").listFiles();if(storm!=null)for(File f:storm)if(f.isFile())f.delete();File[] fs=new File(getFilesDir(),"recordings").listFiles();if(fs!=null)for(File f:fs)if(f.isFile())f.delete();}
    private void confirmLocalDelete(){
        new AlertDialog.Builder(this).setTitle("Delete local clips?").setMessage("This permanently removes recordings saved by this app on the phone. Website copies are managed separately.")
            .setPositiveButton("Delete local clips",(d,w)->{if(running)stopScan("Stopped for local cleanup");deleteLocalClips();Toast.makeText(this,"Local recordings removed",Toast.LENGTH_SHORT).show();})
            .setNegativeButton("Cancel",null).show();
    }
    private void confirmStationDelete(){
        new AlertDialog.Builder(this).setTitle("Delete station and associated data")
            .setMessage("Claimed stations and accounts can be permanently deleted from the NightScanners website. For an unclaimed Android station, you can remove its server record and local identity directly. Camera and reporting stop first.")
            .setPositiveButton("Website deletion",(d,w)->{if(running)stopScan("Stopped for data deletion");open("/account/data");})
            .setNeutralButton("Delete unclaimed station",(d,w)->deleteUnclaimed())
            .setNegativeButton("Cancel",null).show();
    }
    private void deleteUnclaimed(){
        if(running)stopScan("Stopped for data deletion");
        deleting=true;deleteData.setEnabled(false);startReport.setEnabled(false);startLocal.setEnabled(false);
        new Thread(()->{
            boolean ok=false,claimed=false;
            try{StationIdentity id=StationIdentity.existing(this);
                if(id!=null){Reporter.Reply r=Reporter.deleteUnclaimed(id);claimed=r.code==409;ok=r.body.optBoolean("ok")||r.code==404;}
                else ok=true;
                if(ok){StationIdentity.forget(this);deleteLocalClips();}
            }catch(Exception ignored){}
            boolean done=ok,owned=claimed;
            runOnUiThread(()->{deleting=false;deleteData.setEnabled(true);setControls(running);if(done){
                claimCode=null;stationId=0;claim.setEnabled(false);stationState.setText("Station identity removed");notice("Deleted","Unclaimed station and local data removed. A new station will be created only if you choose Start & report.");
            }else if(owned){notice("Claimed station","Use the website data deletion page to remove a claimed station.");}
            else notice("Deletion not completed","Server deletion could not be confirmed. Your local identity has been preserved; try again or use the website.");});
        },"NightScanners explicit delete").start();
    }
}
