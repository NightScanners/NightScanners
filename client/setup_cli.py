#!/usr/bin/python3
from common import *
import sys
def yes(prompt,default=False):
    answer=input(prompt+(" [Y/n] " if default else " [y/N] ")).strip().lower()
    return default if not answer else answer in ("y","yes")
def field(prompt,default=""):
    return input(prompt+(f" [{default}]" if default not in ("",None) else "")+": ").strip() or default
def show():
    c=config();r=read_json(LINK,{}) or {}
    print("\nNightScanners "+VERSION)
    print("Camera:",c["device"],"local scanning",("enabled" if c["enabled"] else "disabled"))
    print("Website reporting:",r.get("state","not connected"),"Station ID:",r.get("station_id") or "not assigned")
    if r.get("detail"):print("Connection detail:",r["detail"])
    if c.get("enroll") and c.get("claim"):
        print("Private website claim code:",c["claim"])
        print("Keep this code private. Claim your station at https://nightscanners.com/station/claim on the secure website.")
    print("Status/preview from a PC: ssh -L 8765:127.0.0.1:8765 YOUR_USER@YOUR_PI_IP")
    print("Then browse http://127.0.0.1:8765 on that PC.")
    print("Private media: snapshots", "on" if c["preview_share"] else "off", "| event clips", "on" if c["clip_share"] else "off")
    if r.get("station_id"):print("Website camera page: https://nightscanners.com/station/"+str(r["station_id"])+"/media")
    if r.get("media"):print("Media status:",r["media"])
    print("Run nightscanners-media to change upload consent.")
def configure():
    c=config()
    print("\n=== NightScanners station setup ===")
    print("No account or shared password is needed to enroll the camera.")
    print("Use Ethernet or run nightscanners-wifi after login to configure your wireless connection.")
    print("Aim at the sky, away from private property, roughly 60 degrees above the horizon.")
    devices=sorted(str(p) for p in Path("/dev").glob("video*") if re.fullmatch(r"video[0-9]+",p.name))
    if devices:print("Detected camera devices:",", ".join(devices))
    c["device"]=field("Camera device",c["device"])
    c["enabled"]=yes("I have aimed the camera at clear sky. Enable local scanning?",c["enabled"])
    print("Reporting sends station name, country, camera status, event timestamps and (if calibrated) angles.")
    print("Star calibration sends compact star positions, not images. Clips remain local unless private media uploads are separately enabled.")
    c["share"]=yes("Connect this station to NightScanners and report metadata?",c["share"])
    if c["share"]:
        if c["token"] and not c.get("enroll"):
            print("Using the existing registered station token.")
        else:
            c["enroll"]=True
            c["name"]=field("Station name",c.get("name") or "NightScanner")
            c["country"]=field("Country (e.g. USA, Norway)",c.get("country") or "")
            print("Private coordinates are needed for automatic star calibration.")
            print("Enter signed decimal degrees, or leave both blank to report motion without angles.")
            lat=field("Latitude",c.get("latitude"));lon=field("Longitude",c.get("longitude"))
            c["latitude"]=None if lat in ("",None) else float(lat)
            c["longitude"]=None if lon in ("",None) else float(lon)
            c["public_map"]=yes("Allow approximate public map location after approval?",c.get("public_map",False))
        c["auto_calibrate"]=True
    c=prepare_link(c)
    if c["enabled"] and c["share"]:
        print("Optional private media requires claiming the station at nightscanners.com.")
        print("Confirm a sky-only view again before enabling image or video uploads.")
        if yes("I confirm there are no people or private areas in the camera view"):
            preview=yes("Upload a private camera snapshot approximately every 30 seconds?")
            clips=yes("Upload private motion video clips automatically?")
            set_media_flags(c,preview,clips,renew=True)
        else:set_media_flags(c,False,False)
    else:set_media_flags(c,False,False)
    atomic_json(CONFIG,validate(c))
    print("\nSettings saved. The scanner and website link run automatically.")
    show()
if __name__=="__main__":
    try:
        if "--status" in sys.argv:show()
        else:configure()
    except (ValueError,EOFError,KeyboardInterrupt) as e:
        print("\nSetup not saved:",str(e) or "cancelled");sys.exit(1)

