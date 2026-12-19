package com.nightscanners.android;

import android.app.*;
import android.app.job.JobScheduler;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.widget.*;

public final class WebsiteUpdates extends Activity {
    private TextView status;
    private Button toggle;
    private boolean granting;
    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);
        if(ReleaseNotice.installedFromPlay(this)){finish();return;}
        granting=saved!=null&&saved.getBoolean("granting");
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);int pad=(int)(20*getResources().getDisplayMetrics().density);
        layout.setPadding(pad,pad,pad,pad);setContentView(layout);
        TextView intro=new TextView(this);intro.setText("Receive signed NightScanners website releases automatically. Android checks about every six hours when online. On some phones Android asks you to approve each update. Installing an update may interrupt camera reporting.");layout.addView(intro);
        status=new TextView(this);layout.addView(status);
        toggle=new Button(this);layout.addView(toggle);
        toggle.setOnClickListener(v->{if(UpdateJob.enabled(this))disable();else enable();});
        Button approve=new Button(this);approve.setText("Approve pending update");layout.addView(approve);
        approve.setOnClickListener(v->{
            PendingIntent action=UpdateResult.confirmation;
            if(action==null){refresh();Toast.makeText(this,"If Android is awaiting approval, tap its notification or check again.",Toast.LENGTH_LONG).show();return;}
            try{action.send();}catch(PendingIntent.CanceledException e){UpdateResult.confirmation=null;refresh();}
        });
        Button retry=new Button(this);retry.setText("Check for update now");layout.addView(retry);
        retry.setOnClickListener(v->{if(!UpdateJob.enabled(this)){enable();return;}
            if(!getPackageManager().canRequestPackageInstalls()){enable();return;}
            clearSession();if(UpdateJob.schedule(this,false))UpdateJob.status(this,"Checking for a signed release.");refresh();});
    }
    private void clearSession(){
        UpdateResult.confirmation=null;
        int id=UpdateJob.prefs(this).getInt("session",-1);
        if(id>=0)try{getPackageManager().getPackageInstaller().abandonSession(id);}catch(RuntimeException ignored){}
        UpdateJob.prefs(this).edit().remove("session").apply();
        getSystemService(NotificationManager.class).cancel(UpdateResult.NOTICE);
    }
    private void enable(){
        if(!getPackageManager().canRequestPackageInstalls()){
            granting=true;
            try{startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+getPackageName())));}
            catch(ActivityNotFoundException e){granting=false;UpdateJob.status(this,"Open Android Settings and allow installs from NightScanners.");refresh();}
            return;
        }
        granting=false;UpdateJob.prefs(this).edit().putBoolean("enabled",true).commit();
        if(!UpdateJob.schedule(this,true)){UpdateJob.prefs(this).edit().putBoolean("enabled",false).apply();refresh();return;}
        if(UpdateJob.schedule(this,false))UpdateJob.status(this,"Automatic updates enabled.");
        if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},1);
        refresh();
    }
    private void disable(){UpdateJob.prefs(this).edit().putBoolean("enabled",false).commit();
        JobScheduler scheduler=getSystemService(JobScheduler.class);scheduler.cancel(UpdateJob.PERIODIC);scheduler.cancel(UpdateJob.IMMEDIATE);
        clearSession();UpdateJob.status(this,"Automatic updates off.");refresh();}
    private void refresh(){if(status!=null){status.setText(UpdateJob.prefs(this).getString("status","Automatic updates off."));toggle.setText(UpdateJob.enabled(this)?"Turn automatic updates off":"Turn automatic updates on");}}
    @Override protected void onResume(){super.onResume();if(granting&&getPackageManager().canRequestPackageInstalls())enable();else refresh();}
    @Override protected void onSaveInstanceState(Bundle b){super.onSaveInstanceState(b);b.putBoolean("granting",granting);}
}
