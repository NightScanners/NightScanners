package com.nightscanners.android;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.Context;
import android.content.pm.PackageManager;
import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.graphics.YuvImage;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Range;
import android.util.Size;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.Collections;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.RejectedExecutionException;

/** Camera2 stream. A camera without an affirmative BACK designation is never opened. */
final class RearCamera {
    static final long SAMPLE_INTERVAL_MS=CaptureTiming.SAMPLE_INTERVAL_MS;
    interface Callback {
        void ready(String cameraId,int width,int height);
        void frame(Frame frame);
        void error(String reason);
    }
    static final class Frame {
        final int width,height,rotation; final byte[] jpeg,luma;
        final long utcMs,monoMs;
        final Long exposureNs; final Integer sensitivity;final long queueDrops;
        Frame(int w,int h,int rot,byte[] jpg,byte[] y,long utc,long mono,Long exp,Integer iso,long drops) {
            width=w;height=h;rotation=rot;jpeg=jpg;luma=y;utcMs=utc;monoMs=mono;exposureNs=exp;sensitivity=iso;queueDrops=drops;
        }
    }
    private final Context context; private final Callback callback;private final int resolutionTier;
    private final HandlerThread thread=new HandlerThread("NightScanners rear camera");
    private Handler handler;
    private final ThreadPoolExecutor processor=new ThreadPoolExecutor(1,1,0L,TimeUnit.MILLISECONDS,new ArrayBlockingQueue<>(1));
    private long queueDrops;
    private volatile boolean active;
    private CameraDevice device; private CameraCaptureSession session; private ImageReader reader;
    private CameraCharacteristics selected; private String selectedId; private Size size;
    private long lastFrame; private int orientation;
    private Long exposure; private Integer iso;
    private CaptureRequest.Builder repeatingBuilder;
    private CameraCaptureSession.CaptureCallback repeatingCallback;
    private long lastMeter;
    private int exposureCompensation, previousMeterDirection=9;
    private boolean adaptiveCompensationDisabled;

    RearCamera(Context c,int tier,Callback cb){context=c.getApplicationContext();resolutionTier=tier;callback=cb;}
    static boolean isRear(Integer facing){return facing!=null&&facing==CameraCharacteristics.LENS_FACING_BACK;}
    private static Size pickSize(CameraCharacteristics c,int tier){
        StreamConfigurationMap map=c.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        if(map==null)return null;
        Size[] sizes=map.getOutputSizes(ImageFormat.YUV_420_888);
        if(sizes==null)return null;
        Size best=null;long score=Long.MIN_VALUE;
        for(Size candidate:sizes){
            long min=0;
            try{min=map.getOutputMinFrameDuration(ImageFormat.YUV_420_888,candidate);}catch(IllegalArgumentException ignored){}
            long q=ResolutionPolicy.score(candidate.getWidth(),candidate.getHeight(),min,tier);
            if(q>score){score=q;best=candidate;}
        }
        return best;
    }
    private void select(CameraManager manager)throws CameraAccessException {
        long best=Long.MIN_VALUE;
        for(String id:manager.getCameraIdList()){
            CameraCharacteristics c=manager.getCameraCharacteristics(id);
            if(!isRear(c.get(CameraCharacteristics.LENS_FACING)))continue;
            Size candidate=pickSize(c,resolutionTier);if(candidate==null)continue;
            // Prefer the existing main rear camera where available.
            long q=(long)candidate.getWidth()*candidate.getHeight()+("0".equals(id)?3_000_000L:0L);
            if(q>best){best=q;selected=c;selectedId=id;size=candidate;}
        }
    }
    @SuppressLint("MissingPermission")
    void start(){
        active=true;thread.start();handler=new Handler(thread.getLooper());
        handler.post(()->{
            try{
                if(context.checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)throw new IllegalStateException("Camera permission is required");
                CameraManager manager=(CameraManager)context.getSystemService(Context.CAMERA_SERVICE);
                select(manager);
                if(selectedId==null||!isRear(selected.get(CameraCharacteristics.LENS_FACING))){
                    fail("No compatible rear-facing camera. The selfie camera will not be used.");return;
                }
                if(!isRear(manager.getCameraCharacteristics(selectedId).get(CameraCharacteristics.LENS_FACING))){
                    fail("Rear camera could not be verified.");return;
                }
                Integer o=selected.get(CameraCharacteristics.SENSOR_ORIENTATION);orientation=o==null?0:o;
                reader=ImageReader.newInstance(size.getWidth(),size.getHeight(),ImageFormat.YUV_420_888,3);
                reader.setOnImageAvailableListener(this::onImage,handler);
                manager.openCamera(selectedId,new CameraDevice.StateCallback(){
                    @Override public void onOpened(CameraDevice camera){
                        if(!active){camera.close();return;}
                        device=camera;configure();
                    }
                    @Override public void onDisconnected(CameraDevice c){c.close();if(active)fail("Rear camera disconnected.");}
                    @Override public void onError(CameraDevice c,int error){c.close();if(active)fail("Rear camera unavailable ("+error+").");}
                },handler);
            }catch(CameraAccessException|RuntimeException e){fail("Cannot open a verified rear camera. Check permission or camera use in another app.");}
        });
    }
    private static boolean has(int[] a,int n){if(a==null)return false;for(int v:a)if(v==n)return true;return false;}
    private void configure(){
        try{
            device.createCaptureSession(Collections.singletonList(reader.getSurface()),new CameraCaptureSession.StateCallback(){
                @Override public void onConfigured(CameraCaptureSession configured){
                    if(!active){configured.close();return;}session=configured;
                    try{
                        CaptureRequest.Builder b=device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                        b.addTarget(reader.getSurface());
                        b.set(CaptureRequest.CONTROL_MODE,CaptureRequest.CONTROL_MODE_AUTO);
                        b.set(CaptureRequest.FLASH_MODE,CaptureRequest.FLASH_MODE_OFF);
                        int[] ae=selected.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_MODES);
                        int aeMode=CaptureRequest.CONTROL_AE_MODE_ON;
                        if(android.os.Build.VERSION.SDK_INT>=35&&has(ae,CaptureRequest.CONTROL_AE_MODE_ON_LOW_LIGHT_BOOST_BRIGHTNESS_PRIORITY))
                            aeMode=CaptureRequest.CONTROL_AE_MODE_ON_LOW_LIGHT_BOOST_BRIGHTNESS_PRIORITY;
                        if(has(ae,aeMode))b.set(CaptureRequest.CONTROL_AE_MODE,aeMode);
                        int[] af=selected.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES);
                        Float focus=selected.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE);
                        if(focus!=null&&focus>0&&has(af,CaptureRequest.CONTROL_AF_MODE_OFF)){
                            b.set(CaptureRequest.CONTROL_AF_MODE,CaptureRequest.CONTROL_AF_MODE_OFF);
                            b.set(CaptureRequest.LENS_FOCUS_DISTANCE,0f);
                        }else if(has(af,CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE))b.set(CaptureRequest.CONTROL_AF_MODE,CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
                        Range<Integer>[] ranges=selected.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES);
                        Range<Integer> best=null;int bestScore=Integer.MAX_VALUE;
                        if(ranges!=null)for(Range<Integer> r:ranges){
                            if(r.getLower()<1||r.getUpper()<5||r.getUpper()>30)continue;
                            // Favor variable exposure-friendly ranges capable of at least 15 FPS.
                            int score=(r.getUpper()<CaptureTiming.TARGET_FPS?10000:0)+r.getLower()*100
                                +Math.abs(r.getUpper()-CaptureTiming.TARGET_FPS);
                            if(score<bestScore){bestScore=score;best=r;}
                        }
                        if(best!=null)b.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE,best);
                        repeatingBuilder=b;
                        repeatingCallback=new CameraCaptureSession.CaptureCallback(){
                            @Override public void onCaptureCompleted(CameraCaptureSession s,CaptureRequest r,TotalCaptureResult result){
                                exposure=result.get(CaptureResult.SENSOR_EXPOSURE_TIME);
                                iso=result.get(CaptureResult.SENSOR_SENSITIVITY);
                            }
                        };
                        configured.setRepeatingRequest(b.build(),repeatingCallback,handler);
                        callback.ready(selectedId,size.getWidth(),size.getHeight());
                    }catch(CameraAccessException|RuntimeException e){fail("Rear camera stream could not be configured.");}
                }
                @Override public void onConfigureFailed(CameraCaptureSession s){s.close();if(active)fail("Rear camera stream failed.");}
            },handler);
        }catch(CameraAccessException|RuntimeException e){fail("Rear camera stream unavailable.");}
    }
    private static void copyPlane(Image.Plane p,byte[] out,int start,int w,int h,int outStride){
        ByteBuffer b=p.getBuffer().duplicate();int base=b.position(),row=p.getRowStride(),pix=p.getPixelStride();
        for(int y=0;y<h;y++){
            int off=base+y*row;
            if(pix==1&&outStride==1){b.position(off);b.get(out,start+y*w,w);}
            else for(int x=0;x<w;x++)out[start+y*w*outStride+x*outStride]=b.get(off+x*pix);
        }
    }
    private void onImage(ImageReader r){
        try(Image im=r.acquireLatestImage()){
            if(im==null||!active)return;
            long now=SystemClock.elapsedRealtime();if(now-lastFrame<SAMPLE_INTERVAL_MS)return;
            lastFrame=now;long utc=System.currentTimeMillis();
            // No unlimited raw-frame backlog: skip an attempted sample if the
            // single waiting slot is full. Hardware frames may also be skipped by ImageReader.
            if(processor.getQueue().remainingCapacity()==0){queueDrops++;return;}
            int w=im.getWidth(),h=im.getHeight();Image.Plane[] ps=im.getPlanes();
            if(ps.length!=3)return;
            byte[] nv=new byte[w*h*3/2];
            copyPlane(ps[0],nv,0,w,h,1);copyPlane(ps[2],nv,w*h,w/2,h/2,2);copyPlane(ps[1],nv,w*h+1,w/2,h/2,2);
            final int rot=orientation;final Long exp=exposure;final Integer sensitivity=iso;final long drops=queueDrops;
            try{processor.execute(()->processFrame(nv,w,h,rot,utc,now,exp,sensitivity,drops));}
            catch(RejectedExecutionException ignored){if(active)queueDrops++;}
        }catch(IllegalStateException|IndexOutOfBoundsException e){if(active)fail("Rear camera frame format unavailable.");}
        catch(RuntimeException e){if(active)fail("Rear camera processing failed.");}
    }
    private void updateMoonExposure(int direction){
        if(!active||adaptiveCompensationDisabled||repeatingBuilder==null||session==null)return;
        try{
            Range<Integer> supported=selected.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE);
            android.util.Rational step=selected.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP);
            if(supported==null||step==null||supported.getLower().equals(supported.getUpper()))return;
            // Two consistent measurements prevent oscillation on transient clouds/flashes.
            if(direction!=previousMeterDirection){previousMeterDirection=direction;return;}
            int next=MoonExposure.next(exposureCompensation,direction,supported.getLower(),supported.getUpper(),step.doubleValue());
            if(next==exposureCompensation)return;
            repeatingBuilder.set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION,next);
            session.setRepeatingRequest(repeatingBuilder.build(),repeatingCallback,handler);
            exposureCompensation=next;
            android.util.Log.i("NightScanners","Lunar glare exposure compensation requested: "+next);
        }catch(CameraAccessException|RuntimeException e){
            // Unsupported or rejected exposure adjustment must never end recording.
            adaptiveCompensationDisabled=true;
            try{repeatingBuilder.set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION,exposureCompensation);}catch(RuntimeException ignored){}
            android.util.Log.w("NightScanners","Moon metering unavailable; preserving current auto-exposure",e);
        }
    }
    private void processFrame(byte[] nv,int w,int h,int rot,long utc,long mono,Long exp,Integer sensitivity,long drops){
        if(!active)return;
        try{
            byte[] gray=Arrays.copyOf(nv,w*h);
            if(mono-lastMeter>=15000){
                lastMeter=mono;
                int direction=MoonExposure.direction(gray,w,h);
                Handler hnd=handler;
                if(hnd!=null)hnd.post(()->updateMoonExposure(direction));
            }
            YuvImage yuv=new YuvImage(nv,ImageFormat.NV21,w,h,null);
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            int quality=82;byte[] jpg;
            do{
                out.reset();if(!yuv.compressToJpeg(new Rect(0,0,w,h),quality,out))return;
                jpg=out.toByteArray();quality-=12;
            }while(jpg.length>ResolutionPolicy.JPEG_LIMIT&&quality>=34);
            if(jpg.length>ResolutionPolicy.JPEG_LIMIT||!active)return;
            callback.frame(new Frame(w,h,rot,jpg,gray,utc,mono,exp,sensitivity,drops));
        }catch(RuntimeException e){
            Handler hnd=handler;if(active&&hnd!=null)hnd.post(()->fail("Rear camera processing failed."));
        }
    }
    private void fail(String why){if(!active)return;active=false;processor.shutdownNow();closeOnThread();callback.error(why);}
    private void closeOnThread(){
        if(session!=null){session.close();session=null;}
        if(device!=null){device.close();device=null;}
        if(reader!=null){reader.close();reader=null;}
        thread.quitSafely();
    }
    void stop(){active=false;processor.shutdownNow();Handler h=handler;if(h!=null)h.post(this::closeOnThread);}
}
