#!/usr/bin/python3
"""NightScanners signed, fixed-file client updater. No downloaded installer is executed."""
import hashlib,json,os,pathlib,re,ssl,subprocess,sys,tarfile,tempfile,urllib.request,fcntl,time,shutil,ast
BASE=pathlib.Path("/opt/nightscanners")
STATE=pathlib.Path("/var/lib/nightscanners-update")
URL="https://nightscanners.com/releases/"
PUB=BASE/"update-signing.pub"
FILES=("common.py","scanner.py","link.py","calibration_client.py","star_extract.py","auto_camera.py","event_metrics.py","camera_cli.py","media_client.py","media_cli.py","web.py","setup_cli.py")
SERVICES=("nightscanners-web.service","nightscanners-link.service","nightscanners-scanner.service")
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def get(name,limit):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,150}",name):raise ValueError("Invalid release name")
    req=urllib.request.Request(URL+name,headers={"User-Agent":"NightScanners signed updater","Accept-Encoding":"identity"})
    with urllib.request.build_opener(NoRedirect).open(req,timeout=15) as r:
        data=r.read(limit+1)
    if len(data)>limit:raise ValueError("Release size limit")
    return data
def version(v):
    m=re.fullmatch(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})-alpha",str(v))
    if not m:raise ValueError("Invalid version")
    return tuple(map(int,m.groups()))
def current():
    m=re.search(r'^VERSION="([^"]+)"$',(BASE/"common.py").read_text(),re.M)
    if not m:raise ValueError("Installed version missing")
    version(m[1]);return m[1]
def verify_manifest(data,sig,pub=PUB):
    if len(data)>16384 or len(sig)!=64:raise ValueError("Invalid signature envelope")
    with tempfile.TemporaryDirectory(prefix="ns-signature-") as d:
        p=pathlib.Path(d);(p/"manifest").write_bytes(data);(p/"sig").write_bytes(sig)
        subprocess.run(["/usr/bin/openssl","pkeyutl","-verify","-pubin","-inkey",str(pub),"-rawin","-in",str(p/"manifest"),"-sigfile",str(p/"sig")],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=10)
    m=json.loads(data)
    if m.get("format")!=1 or set(m.get("files",{}))!=set(FILES):raise ValueError("Unsupported update file set")
    v=m["version"];version(v)
    if m["archive"]!="nightscanners-client-"+v+".tar.gz":raise ValueError("Unexpected archive")
    if not 1<=int(m["size"])<=512*1024:raise ValueError("Invalid archive size")
    for digest in [m["sha256"],*m["files"].values()]:
        if not re.fullmatch(r"[a-f0-9]{64}",digest):raise ValueError("Invalid SHA-256")
    return m
def checked_files(m,raw):
    if len(raw)!=m["size"] or hashlib.sha256(raw).hexdigest()!=m["sha256"]:raise ValueError("Archive integrity failure")
    import io
    out={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:gz") as t:
        for member in t:
            if member.name not in FILES or member.name in out or not member.isreg() or not 1<=member.size<=200*1024:
                raise ValueError("Unexpected archive member")
            b=t.extractfile(member).read()
            if hashlib.sha256(b).hexdigest()!=m["files"][member.name]:raise ValueError("File integrity failure")
            ast.parse(b,filename=member.name)
            out[member.name]=b
    if set(out)!=set(FILES):raise ValueError("Incomplete client")
    if not re.search(rb'^VERSION="'+m["version"].encode()+rb'"$',out["common.py"],re.M):raise ValueError("Version mismatch")
    return out
def call(*a,check=True):return subprocess.run(list(a),check=check,timeout=50)
def start_services():
    call("systemctl","start",*SERVICES[:2])
    if pathlib.Path("/var/lib/nightscanners/deps.ready").exists():call("systemctl","start",SERVICES[2])
def install(m,files):
    if version(m["version"])<=version(current()):return
    backup=pathlib.Path(tempfile.mkdtemp(prefix="backup-",dir=STATE))
    for name in FILES:
        src=BASE/name
        if src.is_symlink() or not src.is_file():raise ValueError("Unexpected installed file")
        shutil.copy2(src,backup/name)
    try:
        call("systemctl","stop",*SERVICES)
        for name,data in files.items():
            fd,tmp=tempfile.mkstemp(prefix=".update-",dir=BASE)
            try:
                with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
                os.chmod(tmp,0o644);os.replace(tmp,BASE/name)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
        start_services()
        time.sleep(4)
        for service in SERVICES[:2]:call("systemctl","is-active","--quiet",service)
        if pathlib.Path("/var/lib/nightscanners/deps.ready").exists():call("systemctl","is-active","--quiet",SERVICES[2])
    except Exception:
        call("systemctl","stop",*SERVICES,check=False)
        for name in FILES:shutil.copy2(backup/name,BASE/name)
        start_services()
        print("NIGHTSCANNERS_SIGNED_UPDATE_ROLLBACK",flush=True)
        raise
    print("NIGHTSCANNERS_SIGNED_UPDATE_PASS",m["version"],flush=True)
    # Keep a bounded number of backups, never touch station data.
    for old in sorted(STATE.glob("backup-*"),key=lambda p:p.stat().st_mtime,reverse=True)[3:]:
        if old.is_dir() and not old.is_symlink():shutil.rmtree(old)
def main():
    if os.geteuid()!=0:raise ValueError("Run nightscanners-update using sudo")
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    action=sys.argv[1] if len(sys.argv)>1 else "check"
    marker=STATE/"enabled"
    if action=="enable":
        marker.touch(mode=0o600)
        call("systemctl","enable","--now","nightscanners-update.timer")
        print("Signed automatic client updates enabled");return
    if action=="disable":
        marker.unlink(missing_ok=True)
        call("systemctl","disable","--now","nightscanners-update.timer",check=False)
        print("Automatic updates disabled");return
    if action=="scheduled" and not marker.exists():return
    if action not in ("check","apply","scheduled"):raise ValueError("Use check, apply, enable, or disable")
    with (STATE/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        m=verify_manifest(get("nightscanners-client-latest.json",16384),get("nightscanners-client-latest.json.sig",64))
        installed=current()
        print("Installed:",installed,"Signed release:",m["version"])
        if version(m["version"])<=version(installed):print("Current version is up to date");return
        if action=="check":print("Run nightscanners-update apply to install");return
        if action=="scheduled" and not marker.exists():return
        install(m,checked_files(m,get(m["archive"],int(m["size"]))))
if __name__=="__main__":
    try:main()
    except Exception as e:print("Update not applied:",str(e)[:200]);sys.exit(1)

