package com.nightscanners.android;
import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.security.KeyStore;
import java.security.SecureRandom;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;

/** Private random installation credentials; no IMEI, advertising ID or hardware serial. */
final class StationIdentity {
    private static final String ALIAS="NightScanners.station.identity.v1";
    final String token,claim;
    private StationIdentity(String token,String claim){this.token=token;this.claim=claim;}
    static String randomUrl(int n){byte[] b=new byte[n];new SecureRandom().nextBytes(b);return Base64.encodeToString(b,Base64.URL_SAFE|Base64.NO_WRAP|Base64.NO_PADDING);}
    static String cameraKey(){byte[] b=new byte[16];new SecureRandom().nextBytes(b);StringBuilder s=new StringBuilder(32);for(byte v:b)s.append(String.format(java.util.Locale.ROOT,"%02x",v&255));return s.toString();}
    static SharedPreferences prefs(Context c){return c.getSharedPreferences("station",Context.MODE_PRIVATE);}
    private static SecretKey key()throws Exception{
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
        if(ks.containsAlias(ALIAS))return (SecretKey)ks.getKey(ALIAS,null);
        KeyGenerator kg=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
        kg.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
        return kg.generateKey();
    }
    static StationIdentity existing(Context c)throws Exception{
        SharedPreferences p=prefs(c);
        String v=p.getString("encrypted_identity",null);if(v==null)return null;
        String[] parts=v.split("\\.",-1);if(parts.length!=2)throw new IllegalStateException("Invalid local identity");
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)));
        JSONObject j=new JSONObject(new String(cipher.doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),StandardCharsets.UTF_8));
        String t=j.getString("token"),cl=j.getString("claim");
        if(!t.matches("ns_[A-Za-z0-9_-]{48}")||!cl.matches("nsc_[A-Za-z0-9_-]{32}"))throw new IllegalStateException("Invalid local identity");
        return new StationIdentity(t,cl);
    }
    static StationIdentity getOrCreate(Context c)throws Exception{
        StationIdentity id=existing(c);if(id!=null)return id;
        id=new StationIdentity("ns_"+randomUrl(36),"nsc_"+randomUrl(24));
        JSONObject j=new JSONObject();j.put("token",id.token);j.put("claim",id.claim);
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.ENCRYPT_MODE,key());
        byte[] encoded=cipher.doFinal(j.toString().getBytes(StandardCharsets.UTF_8));
        String s=Base64.encodeToString(cipher.getIV(),Base64.NO_WRAP)+"."+Base64.encodeToString(encoded,Base64.NO_WRAP);
        if(!prefs(c).edit().putString("encrypted_identity",s).commit())throw new IllegalStateException("Cannot save station identity");
        return id;
    }
    static void forget(Context c)throws Exception{
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
        if(ks.containsAlias(ALIAS))ks.deleteEntry(ALIAS);
        prefs(c).edit().clear().commit();
    }
}
