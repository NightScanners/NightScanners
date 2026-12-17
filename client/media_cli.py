#!/usr/bin/python3
from common import *
import sys
def yes(prompt):
    return input(prompt+" [y/N] ").strip().lower() in ("y","yes")
def show(c):
    s=read_json(LINK,{}) or {}
    print("Private snapshots:", "enabled" if c["preview_share"] else "off")
    print("Private event videos:", "enabled" if c["clip_share"] else "off")
    print("Station:",s.get("station_id") or "not linked","Claimed:", "yes" if s.get("claimed") else "not yet confirmed")
    for k,v in (s.get("media",{}) or {}).items():print(k+":",v)
    if s.get("station_id"):
        print("Camera page: https://nightscanners.com/station/"+str(s["station_id"])+"/media")
    if not s.get("claimed") and c.get("claim"):
        print("Claim at https://nightscanners.com/station/claim using the private code from nightscanners-status.")
if __name__=="__main__":
    try:
        c=config()
        if len(sys.argv)>1:
            if sys.argv[1]=="status":show(c);sys.exit(0)
            if sys.argv[1]!="off":raise ValueError("Use nightscanners-media, nightscanners-media off, or nightscanners-media status.")
            set_media_flags(c,False,False)
            atomic_json(CONFIG,validate(c));print("Media uploads disabled. Local recordings and metadata reporting are unchanged.");show(c);sys.exit(0)
        print("\nNightScanners private camera uploads")
        print("Pause uploads before moving the camera. Enable them only when it is aimed at clear sky.")
        print("Only your claimed station account can view uploaded footage. Snapshots overwrite the previous image; clips expire after seven days.")
        if not c.get("enabled") or not c.get("share"):
            raise ValueError("Enable scanning and website reporting first with nightscanners-setup.")
        if not yes("I confirm the camera points only at sky, with no people, homes or private areas"):
            set_media_flags(c,False,False)
        else:
            preview=yes("Upload a private camera snapshot approximately every 30 seconds")
            clips=yes("Upload private motion-event video clips automatically (up to 8 MiB each)")
            set_media_flags(c,preview,clips,renew=True)
        atomic_json(CONFIG,validate(c))
        show(c)
    except (ValueError,KeyboardInterrupt,EOFError) as e:
        print("Media setup not saved:",str(e) or "cancelled");sys.exit(1)

