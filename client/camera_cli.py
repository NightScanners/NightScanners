#!/usr/bin/python3
from common import config,validate,atomic_json,CONFIG,STATUS,read_json
import sys
def main():
    c=config()
    args=sys.argv[1:]
    if not args or args==["status"]:
        s=read_json(STATUS,{}) or {}
        print("Adaptive exposure:", "enabled" if c.get("auto_camera") else "manual")
        print("Operator-confirmed night focus:",c.get("night_focus"))
        print("Camera diagnostics:",s.get("camera_profile","not yet reported"))
        print("High-speed capture:", "automatic" if c.get("fast_capture",True) else "configured FPS")
        print("Commands: nightscanners-camera auto | manual | fast | normal | focus NUMBER | focus clear")
        return
    if args==["auto"]:c["auto_camera"]=True
    elif args==["manual"]:c["auto_camera"]=False
    elif args==["fast"]:c["fast_capture"]=True
    elif args==["normal"]:c["fast_capture"]=False
    elif len(args)==2 and args[0]=="focus":
        if args[1]=="clear":c["night_focus"]=None
        else:
            from auto_camera import controls
            val=int(args[1])
            a=controls(c["device"]).get("focus_absolute")
            if not a or not a["min"]<=val<=a["max"]:raise ValueError("Focus must be supported by this camera.")
            c["night_focus"]=val
    else:raise ValueError("Unknown command")
    atomic_json(CONFIG,validate(c))
    print("Camera preferences saved; scanner applies the settings automatically.")
if __name__=="__main__":
    try:main()
    except (ValueError,OSError,KeyError) as e:print("Camera configuration unchanged:",e);sys.exit(1)
