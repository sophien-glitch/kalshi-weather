"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAr3pssVMNjYtKQK10xZcV
+zZXblKwE0A3Uv9EGRr5hxKv9LyWnL09tAWet8IIBgCkZjiSAn05tnnH+Iuq96xl
nMHOOPNvc1Q9uswwjeNyKIzCAdZ4w/B6Ld9UdZzRE5jDTBbS+uWeGIBcPCqBCr9R
MLTEptbBkbAJE0ZMxBuA1cBejaauh/x/wv8jl2jXZbSZ8QZ6hYHGZueyAm5QmmDW
qAtgmE5yoQaJx26lY9ORB9JV21bTQQulONZzdPWaqlrRZnemylaiCCpA6bJWIN+w
9hFhwrhY8c9qi+p+Pv72GTfeoeV/313asmeFl9ypzrkR7QYq9+w5XISEUXzaacVz
iTd2wKdhuF/uwyLwz9LVL1JczoxMQcSI9pDJrCUYR5mePLaGL1L2PFLWvbIxhnEp
J2bcbD10vFpt/jzr9t4jh7ObA9LDh8w4+AAazciA3VI1CLMEjaNxn/svMU8Vs1xb
wcwfY98PQRTR0xG4babadakoy04vG5k+3vRWPUq6BzWnAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import re, traceback
    out = ['START']
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        for n in ("Thompson", "Desmond Bane", "Carter Jr", "Brook Lopez", "Ware", "Maxey", "Keyonte", "Pritchard", "Derrick White"):
            for r in db.q("SELECT label, odds_at, logged_at, reason, flagged FROM picks WHERE market_date >= '2027-01-01' AND label LIKE ? ORDER BY logged_at DESC LIMIT 1", ("%" + n + "%",)):
                r = dict(r); m = re.search(r"odds read [^)]*", r["reason"] or "")
                P("ODDS", (r["label"] or "")[:45], r["odds_at"], r["logged_at"], m.group(0) if m else "")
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
