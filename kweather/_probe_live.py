"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4Uu0ADSE57Go5Cs4YyVg
JMnWz2BfIFwPKhUZc9GGN425wkAvGZ2FWexSPI9wdL54QH2Y/qUJBJIOdcMiaCw/
gUBAkmTGouEkNU2n2xS2V7pS+pWrm6eO8Gifx912HBJ9yLP2fxYz+GRfgQVpXU55
wv/bD5hbbB5btQgAVCZfB2lCaZYajj/2BD5lDpJgSryM1j7lBqoAXYC5eAlz5+KX
X2gwwVUdtRLtaB4x6xLWqeaxodJEcbT20e4+wtIXVmLwpOS62+MhQ8+/da2TKuq3
Em6nRum/ZEZafof2cpHklFlQ3+70mrrcH6L3BibYmrcsrTawDIGFl//AMPh+scgx
JkD+B9N1dLEg7WQrG8llom1x/+gZLQLgsWaYA8yHmarWG98/uMEib4700PUfUH1i
odPRgwv/dgsHbOA1EAv1Rm5P98fkQJGr66jfg2KalLzxwiHB41bd2a4FYPKkw2C3
hRdqHnDQ1krPGR/5YZj21ddjmdYVJI57wpGW4ROPTeIpAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import re, traceback
    out = ['START']
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        for n in ("Thompson", "Desmond Bane", "Carter Jr", "Brook Lopez", "Ware", "Maxey", "Keyonte", "Pritchard", "Derrick White"):
            for r in db.q("SELECT label, last_flagged_at, created_at, reason FROM picks WHERE market_date >= '2027-01-01' AND label LIKE ? ORDER BY created_at DESC LIMIT 1", ("%" + n + "%",)):
                r = dict(r); m = re.search(r"odds read [^)]*", r["reason"] or "")
                P("ODDS", (r["label"] or "")[:45], r["last_flagged_at"], r["created_at"], m.group(0) if m else "")
    except Exception:
        P("O ERR", traceback.format_exc()[-300:])
    try:
        for n in ("Embiid", "LeBron", "Kevin Durant", "VanVleet", "Edgecombe", "Sarr"):
            for r in db.q("SELECT fetched_at, source, player, team_name, status FROM injury_reports WHERE player LIKE ? AND fetched_at >= '2027-01-01T16' ORDER BY fetched_at DESC LIMIT 3", ("%" + n + "%",)):
                P("INJ", n, dict(r))
    except Exception:
        P("I ERR", traceback.format_exc()[-300:])
    try:
        for r in db.q("SELECT key, line, ticker, label, day, status FROM bet_results WHERE status NOT IN ('won','lost','sold')"):
            P("OB", dict(r))
    except Exception:
        P("B ERR", traceback.format_exc()[-300:])
    out.append("END")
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
