"""NightScanners desktop release verification. No camera or station data is accessed."""
import base64, hashlib, json, re, ssl
import urllib.request
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

BASE_URL = "https://nightscanners.com/releases/"
MANIFEST = "nightscanners-desktop-latest.json"
MAX_MANIFEST = 8192
MAX_SOURCE = 262144
BASE_VERSION = "0.1.1-alpha"

def version(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}-alpha",value):
        raise ValueError("Invalid release version")
    return tuple(map(int,value[:-6].split(".")))

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")

def verify(raw,public):
    if not isinstance(raw,bytes) or len(raw)>MAX_MANIFEST:
        raise ValueError("Manifest size")
    envelope=json.loads(raw)
    if not isinstance(envelope,dict) or set(envelope)!={"release","signature"}:
        raise ValueError("Invalid envelope")
    release=envelope["release"]
    if not isinstance(release,dict) or set(release)!={"format","channel","version","file","bytes","sha256"}:
        raise ValueError("Invalid release fields")
    if release["format"]!=1 or release["channel"]!="nightscanners-desktop-alpha":
        raise ValueError("Wrong release channel")
    sig=base64.b64decode(envelope["signature"],validate=True)
    if len(sig)!=64:raise ValueError("Invalid signature")
    Ed25519PublicKey.from_public_bytes(public).verify(sig,canonical(release))
    v=release["version"]
    version(v)
    if release["file"]!="nightscanners-desktop-client-"+v+".py":
        raise ValueError("Invalid payload name")
    if type(release["bytes"]) is not int or not 1<=release["bytes"]<=MAX_SOURCE:
        raise ValueError("Invalid payload size")
    if not re.fullmatch(r"[a-f0-9]{64}",release["sha256"]):
        raise ValueError("Invalid payload digest")
    return release

def check_source(release,raw):
    if len(raw)!=release["bytes"] or sha(raw)!=release["sha256"]:
        raise ValueError("Payload integrity failure")
    text=raw.decode("utf-8")
    compile(text,release["file"],"exec")
    wanted=release["version"].replace("-alpha","-desktop-alpha")
    if not re.search(r"^VERSION\s*=\s*['\"]"+re.escape(wanted)+r"['\"]\s*$",text,re.M):
        raise ValueError("Source version mismatch")
    return raw

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):
        return None

def fetch(name,limit):
    if not re.fullmatch(r"nightscanners-desktop-(?:latest\.json|client-[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}-alpha\.py)",name):
        raise ValueError("Unexpected release path")
    ctx=ssl.create_default_context()
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    opener=urllib.request.build_opener(NoRedirect(),urllib.request.HTTPSHandler(context=ctx))
    req=urllib.request.Request(BASE_URL+name,headers={"User-Agent":"NightScanners Desktop Update","Accept-Encoding":"identity"})
    with opener.open(req,timeout=5) as f:
        raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError("Release exceeds limit")
    return raw
