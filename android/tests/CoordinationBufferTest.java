package com.nightscanners.android;
public final class CoordinationBufferTest {
    public static void main(String[] args){
        CoordinationBuffer b=new CoordinationBuffer();
        long t=1700000000000L;
        byte[] jpeg=new byte[16384];
        for(int i=0;i<500;i++)b.add(t+1000L*i,1000L*i,jpeg);
        if(b.size()>360||b.bytes()>8*1024*1024)throw new AssertionError("bounds");
        var window=new CoordinationBuffer.Window(1,t+410000,t+499000);
        var frames=b.select(window);
        if(frames.size()!=90||frames.get(0).utc!=window.start||frames.get(89).utc!=window.end)throw new AssertionError("window selection");
        if(!b.select(new CoordinationBuffer.Window(2,t,t+90000)).isEmpty())throw new AssertionError("expiration");
        b.add(t+600000,500000,jpeg);
        if(b.size()!=1)throw new AssertionError("clock jump reset");
        b.add(t+601000,501000,new byte[32769]);
        if(b.size()!=1)throw new AssertionError("oversize");
        b.clear();
        if(b.bytes()!=0||b.size()!=0)throw new AssertionError("stop clears history");
        try{new CoordinationBuffer.Window(3,t,t+90001);throw new AssertionError("invalid window accepted");}
        catch(IllegalArgumentException expected){}
        System.out.println("NIGHTSCANNERS_COORDINATION_BUFFER_PASS");
    }
}
