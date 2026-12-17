package com.nightscanners.android;
import android.content.*;
public final class UpdateReschedule extends BroadcastReceiver {
    @Override public void onReceive(Context context,Intent intent){
        if(Intent.ACTION_MY_PACKAGE_REPLACED.equals(intent.getAction())&&UpdateJob.enabled(context)){
            UpdateJob.prefs(context).edit().remove("session").apply();
            UpdateJob.schedule(context,true);
        }
    }
}
