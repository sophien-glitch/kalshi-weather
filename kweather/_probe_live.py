"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEArZ3X52jR35BJ4MbDt4+h
Oc3R/iA52224NyTqYB6NnSv08Pf1AnE7gHZ54Qii8NcjF/NV3O49+OTashqhouWY
espDS/EZFSxaEvin5YtRoOJsgNaBm3lpoW5O0jiZgV3c+/k8SfBW6xXVMklYlOrR
ifdXHAMU++HjtR5mDg3GqN955Zo63JJU3nbp//+dGdpM6bLiw+V/T0xZ+oIHabpD
Q1XGE/L5FIgt71BlcUAyg4dwPPl0ZB/Wr+3wd1y8IC2z5eXAyoX5yUfoepWf7uQ2
SE1qaqu2wWFlJRb4pD3dUq6o3tV4vnSeIUCY7+1pISqGVTiI/kvXT2H/4gXiHrEw
d5alX8J43u6QKhdhD5cIhykKcTspudkK0zChzSuGjffsMv5BZZ0IVPplRmOvrmHV
wIi59KLwCMRJCZ/aRJVAhioTEAH+T3rgG1YHYAp0DWRtaDpdLhZFKfLkyx7quaf/
3FXbZo7f36yOpsW/bjcRD8UewwFzr1Op0zGbA2u+YXeXAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html
    from .digest import write_digest
    from .page_check import page_text
    p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, cfg, p); s = open(p).read()
    w = page_text(s)
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s)[:1])]
    for pat in (r"How many : [^.]*\.[^.]*\.[^.]*\.", r"Thin-day picks don't show[^.]*\.", r"beat the close [\d,]+ of [\d,]+",
                r"Bet now's line counts again[^.]*\.", r"Bet now's line under the day[^.]*\."):
        m = re.search(pat, w); out.append("TEXT " + (m.group(0) if m else "none:" + pat))
    out.append("MORENOTE " + str(re.findall(r"<p class='sub morenote'[^>]*>.*?</p>", s)[:1]))
    out.append("CK %d" % s.count("data-ck="))
    out.append("MORELINEJS %s" % ("function moreLine()" in s))
    # open college / NHL bets for the My bets drawing
    rows = db.q("SELECT ticker, label, status FROM bet_results WHERE status IN ('open','waiting')")
    out.append("OPEN %d" % len(rows))
    out.append("OPENGAMES " + str([(r["ticker"].split("-")[0], r["label"][:30]) for r in rows if r["ticker"] and r["ticker"].split("-")[0] in ("KXNCAAMBGAME", "KXNCAAWBGAME", "KXNHLGAME", "KXNCAAFGAME")]))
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
