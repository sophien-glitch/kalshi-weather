"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwa7U8FUtdCPBDBny9/IZ
122qNyjjMtQvJ29Fom65x08ONHpC4r8q9zp2hOopd3G5+5q4F+1w2xI6t4RbWetv
SdwtGYreVRF87ZNNC9VF92h6T2/DCmG8Wl2ri49oS5cfgUGFW1Sr19tjoKpiWTP3
PfKwqyoponKQPev+Y8KbiHuHi9dtlhakmH87jiQ28IZnY3EiJ7UEUtUikLMyutfw
uT8blinIM+MrlgY7h3Eo7CH3vJSsSma63PRoBHi0CXVGv/vumAjIW3/Q702BWgo2
Z9iuRPXvrNEvjvr0+Lui13b8Zx8A2Wq5qp5FzT4MMmy0Rpz0cW0IKuPCrTW23Ejh
silhEFtOIiLSBsfS5idaX9hER/Dce5rbIs8+x8odSQuJ/MT6z8g8FO1ryVKAzit0
Q5kNAfO11ZepTvCUujphl5GfHURIk8sQXcxIJDOGz+0wbO3v7nSRLZWDzMsNQxLK
QET3rcmqIY8RmNH+jOIeac7XhiB2FdI1FSV+S/RK+Gm5AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import Counter
    try:
        per = db.q("SELECT ticker, COUNT(*) n, SUM(leg_bid IS NULL OR leg_ask IS NULL) np FROM combo_leg_prices GROUP BY ticker")
        c = Counter(r["n"] for r in per)
        sg = db.q("""SELECT c.same_game sg, c.mine, COUNT(DISTINCT l.ticker) n FROM combo_leg_prices l
                     JOIN combo_checks c ON c.ticker=l.ticker GROUP BY c.same_game, c.mine""")
        tot = sum(r["n"] for r in per); np = sum(r["np"] for r in per)
        return f"COMBOS {len(per)} LEGS {tot} NOPRICE {np}\nDIST {sorted(c.items())}\nKIND {[tuple(r) for r in sg]}"
    except Exception:
        return "ERR " + traceback.format_exc()[-600:]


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
