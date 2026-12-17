package com.nightscanners.android;

import android.app.*;
import android.content.*;
import android.content.pm.PackageInstaller;
import android.os.Build;

public final class UpdateResult extends BroadcastReceiver {
    static final String CHANNEL="nightscanners_updates";
    static final int NOTICE=9110;
    static volatile PendingIntent confirmation;
    @Override public void onReceive(Context c,Intent result){
        int id=result.getIntExtra(PackageInstaller.EXTRA_SESSION_ID,-1);
        if(id<0||id!=UpdateJob.prefs(c).getInt("session",-2))return;
        int state=result.getIntExtra(PackageInstaller.EXTRA_STATUS,PackageInstaller.STATUS_FAILURE);
        NotificationManager nm=c.getSystemService(NotificationManager.class);
        if(state==PackageInstaller.STATUS_PENDING_USER_ACTION){
            if(!UpdateJob.enabled(c))return;
            Intent confirm=result.getParcelableExtra(Intent.EXTRA_INTENT);
            if(confirm==null)return;
            UpdateJob.status(c,"Android requires confirmation. Tap the update notification or Approve pending update here.");
            PendingIntent action=PendingIntent.getActivity(c,id,confirm,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            confirmation=action;
            nm.createNotificationChannel(new NotificationChannel(CHANNEL,"App updates",NotificationManager.IMPORTANCE_DEFAULT));
            if(nm.areNotificationsEnabled())nm.notify(NOTICE,new Notification.Builder(c,CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download_done).setContentTitle("NightScanners update ready")
                .setContentText("Tap to approve the signed NightScanners update.").setContentIntent(action).setAutoCancel(true).build());
            return;
        }
        confirmation=null;nm.cancel(NOTICE);UpdateJob.prefs(c).edit().remove("session").apply();
        UpdateJob.status(c,state==PackageInstaller.STATUS_SUCCESS?"Update installed.":"Android did not complete the update. You can retry in Automatic updates.");
    }
}
