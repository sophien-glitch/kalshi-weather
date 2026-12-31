"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAkb2tGQtj0BPmdrq/HCib
L6D+c+k/PAOzMdgQzvEtxx80k43RKKXFDnLPZNRFNqg3I9sHSYi5bLMmW75nwdD/
LenCMjWBlBeCeK2yiwEgVr7BVL59LDCLCnnUpf/BxuF1poR5Rh7xfoDPewwGWHd1
nUoVyt3GYgCndZKLRzpml2krp0PUpBlV9DYmXF6DNShFK+NXHxnUar2+nokQQb2e
gGJ4yIvG4Bra8PGsNIbb/FseDde8EEtl1mqBlebT5Dav6rM5GjzRgHN2dLp5RJue
t2yhBgEbls2Of+KqkfHUjf+NMXYTv8FB2dXKQHxHOXuDz+EKG/4SRhnly4rAyeTx
PKQ7jcss6RjGalsRGoPnPtJb8I3W/wo85/zawJ3OOdaaZFDcCm6nLT78+k3CxqIh
jvHlWqxYIJwDFcUqNnpXWpXCBlEZkiVj0L9J26F2TJaWwq437bYa8N5zXPhbQQ47
IzAdngONsOQa0YephC9rZ9rU5bXGwAIcXl0Z1X95wA6dAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html, copy, math, time
    from .digest import write_digest

    def render(show):
        c = copy.deepcopy(cfg); c["picks"].setdefault("likely", {})["show"] = show
        p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, c, p); return open(p).read()

    def cards(s):
        out = {}; parts = []; j = 0
        for mm in re.finditer(r"<div class='sortable notbet' data-pane='picks:now'>", s):
            j = mm.start(); seg = s[j:s.find("data-pane='picks:", j + 60)]
            parts += seg.split("<details class='pick prow")[1:]
        if not parts:
            out["_dbg"] = ({}, "NOCARDS seglen=%d j=%d" % (len(seg), j))
        for c in parts:
            a = dict(re.findall(r"data-([a-z]+)='([^']*)'", c[:c.find("<summary")]))
            t = re.sub(r"<[^>]+>", " | ", c); t = html.unescape(re.sub(r"(\s*\|\s*)+", " | ", t))
            out[a.get("key")] = (a, t)
        return out
    s8 = render(int((cfg["picks"].get("likely") or {}).get("show", 8))); sall = render(9999)
    shown, every = cards(s8), cards(sall)
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s8)[:1]),
           f"SHOWN {len(shown)} ALL {len(every)}"]
    now = time.time() * 1000
    if "_dbg" in every: out.append(every["_dbg"][1])
    for k, (a, t) in every.items():
        if k in shown:
            continue
        st = a.get("start") or ""
        started = bool(st) and float(st) <= now
        out.append(f"HID started={started} start={st} {k} prob={a.get('prob')} price={a.get('price')} maxp={a.get('maxp')} "
                   f"oddsread={a.get('oddsread')} | {t[:1200]}")
    for k, (a, t) in shown.items():
        out.append(f"SHOWNCARD {k} start={a.get('start')} | {t[:200]}")
    return "\n".join(out)
def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            t = _summary(db, cfg)
        except Exception:
            import traceback
            t = "ERR " + traceback.format_exc()
    data = zlib.compress(t.encode(), 9)
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    ct = Fernet(key).encrypt(data)
    pub = serialization.load_pem_public_key(PUB)
    ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    print("PROBEKEY " + base64.b64encode(ek).decode())
    s = ct.decode()
    for i in range(0, len(s), 3000):
        print("PROBECT %04d %s" % (i // 3000, s[i:i + 3000]))
