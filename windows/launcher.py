"""Launch NightScanners with signed, foreground-only desktop updates.

No system service, administrator privileges, or camera/identity data access.
The packaged application is the recovery version.
"""
import argparse, os, sys, tempfile, time, subprocess
from pathlib import Path
from contextlib import contextmanager
import release_verify as rv

HOME=Path(__file__).resolve().parent
PUBLIC=(HOME/"desktop-release.pub").read_bytes()
CACHE=HOME/".desktop-updates"
BASELINE=HOME/"desktop-baseline.json"
DISABLE=HOME/"automatic-updates-disabled"

def atomic(path,raw):
    fd,name=tempfile.mkstemp(prefix=".stage-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def checked_record(raw,payload=None):
    release=rv.verify(raw,PUBLIC)
    p=payload if payload is not None else CACHE/release["file"]
    if p.is_symlink() or not p.is_file() or p.stat().st_size!=release["bytes"]:
        raise ValueError("Missing verified client")
    rv.check_source(release,p.read_bytes())
    return release,p,raw

def read_record(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>rv.MAX_MANIFEST:
        raise ValueError("Missing signed record")
    return path.read_bytes()

def good():
    baseline=checked_record(read_record(BASELINE),HOME/"nightscanners.py")
    try:
        cached=checked_record(read_record(CACHE/"good.json"))
        if rv.version(cached[0]["version"])>=rv.version(baseline[0]["version"]):
            return cached
    except Exception:
        pass
    return baseline

def failure_floor(current):
    floor=rv.version(current[0]["version"])
    for marker in ("failed.json","trial.json"):
        try:
            release=rv.verify(read_record(CACHE/marker),PUBLIC)
            floor=max(floor,rv.version(release["version"]))
            if marker=="trial.json":
                atomic(CACHE/"failed.json",read_record(CACHE/marker))
                (CACHE/marker).unlink()
        except Exception:
            pass
    return floor

def candidate(current):
    floor=failure_floor(current)
    if DISABLE.exists():
        print("NightScanners: automatic update checks disabled.",flush=True)
        return None
    try:
        raw=rv.fetch(rv.MANIFEST,rv.MAX_MANIFEST)
        release=rv.verify(raw,PUBLIC)
        if rv.version(release["version"])<=floor:
            return None
        source=rv.fetch(release["file"],release["bytes"])
        rv.check_source(release,source)
        p=CACHE/release["file"]
        if p.exists() and (p.is_symlink() or not p.is_file()):
            raise ValueError("Invalid cache path")
        atomic(p,source)
        result=checked_record(raw)
        print("NightScanners: verified update "+release["version"],flush=True)
        return result
    except Exception as exc:
        print("NightScanners: update unavailable ("+type(exc).__name__+"); using verified installed version.",flush=True)
        return None

@contextmanager
def instance_lock():
    path=CACHE/"instance.lock"
    if path.is_symlink():raise ValueError("Invalid lock path")
    with path.open("a+b") as f:
        if os.name=="nt":
            import msvcrt
            if f.tell()==0:f.write(b"\0");f.flush()
            f.seek(0)
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise RuntimeError("NightScanners is already open.")
            try:yield
            finally:
                f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            try:fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:raise RuntimeError("NightScanners is already open.")
            try:yield
            finally:fcntl.flock(f.fileno(),fcntl.LOCK_UN)

def run_client(record):
    # Recheck the exact signed file immediately before launch.
    _,path,_=checked_record(record[2],record[1])
    return subprocess.run([sys.executable,str(path)],cwd=HOME,check=False).returncode

def launch():
    if CACHE.is_symlink():raise ValueError("Invalid update directory")
    CACHE.mkdir(mode=0o700,exist_ok=True)
    with instance_lock():
        current=good()
        new=candidate(current)
        if new is None:return run_client(current)
        atomic(CACHE/"trial.json",new[2])
        started=time.monotonic()
        code=run_client(new)
        if code==0:
            atomic(CACHE/"good.json",new[2])
            (CACHE/"failed.json").unlink(missing_ok=True)
            (CACHE/"trial.json").unlink(missing_ok=True)
            return 0
        atomic(CACHE/"failed.json",new[2])
        (CACHE/"trial.json").unlink(missing_ok=True)
        print("NightScanners: update did not exit successfully; previous release retained.",flush=True)
        if time.monotonic()-started<20:
            return run_client(current)
        return code

def settings():
    import tkinter as tk
    from tkinter import ttk
    win=tk.Tk()
    win.title("NightScanners update settings")
    win.resizable(False,False)
    frm=ttk.Frame(win,padding=18);frm.grid()
    on=tk.BooleanVar(value=not DISABLE.exists())
    ttk.Label(frm,text="Signed software updates",font=("TkDefaultFont",13,"bold")).grid(sticky="w")
    ttk.Label(frm,text="Check for official updates when NightScanners opens.\nNo camera images or station data are sent by the updater.").grid(sticky="w",pady=10)
    ttk.Checkbutton(frm,text="Automatically install verified releases on launch",variable=on).grid(sticky="w")
    def save():
        if on.get():DISABLE.unlink(missing_ok=True)
        else:atomic(DISABLE,b"disabled\n")
        win.destroy()
    ttk.Button(frm,text="Save",command=save).grid(sticky="e",pady=(15,0))
    win.mainloop()

def main():
    if (hasattr(os,"geteuid") and os.geteuid()==0) or (os.name=="nt" and __import__("ctypes").windll.shell32.IsUserAnAdmin()):
        print("Run NightScanners as an ordinary user, not an administrator.",file=sys.stderr);return 2
    p=argparse.ArgumentParser(description="NightScanners desktop launcher")
    p.add_argument("--settings",action="store_true")
    args=p.parse_args()
    if args.settings:
        settings();return 0
    return launch()

if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:
        print("NightScanners could not start: "+str(e),file=sys.stderr)
        raise SystemExit(1)
