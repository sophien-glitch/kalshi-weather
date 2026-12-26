"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1MnmTrNOYvLPljQi50u/
MKO5IABOaktA3LW/z2Z9xYJBN9BQj+wSS9y4iYAfK72KfGGnQvonovUkNDE4i3YA
VWHfLKypY9rmHQEoP6B+7TA7cumXFUASycltXGYsjZb1Xk88SojSzpwiuJ9nChBX
mAjcQoQgRzw+neLwaFHcJwCvy7TAYuItIl12/PyQzXBoB/BtRg/tBAbojHtMrzan
3A154ap+phS2SHo8KUsITK9zhdEVkCvFp5TtQ1tyFNlErvI5ax5BrW0je/D0fZeZ
387oJ0+beDytda1vHdPEo8EK7mMd5cbd4jl1C6q8cLhQ9+rqCL2Fx8ScRTku0BQP
43IWsvrvVKDhgxO2UDYYC6FsDO5JcPFQT3RMC7QBgetM70tphR9WvA3QJcLQiB2F
zjE5V2qkJqNlbHq9awiVOZ+yeBdhTWk7hgy5b2JaxRRf8gXMi9seNN8rylYyG6eM
+AabozLcUEjRrrS+f9A3FIjLwLOQq1tOCoAlp/WqgptBAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from . import bets
    try:
        s = bets.summary(db)
        o = s.get("own") or {}
        f = s.get("followed") or {}
        days = db.q("SELECT day, COUNT(*) n, ROUND(SUM(COALESCE(pnl,0)),2) p FROM bet_results WHERE day <= '2026-11-05' OR day >= '2026-12-25' GROUP BY day ORDER BY day")
        return (f"OWN n={o.get('n')} pnl={o.get('pnl')}  APP n={f.get('n')} pnl={f.get('pnl')}\n"
                f"DAYS {[tuple(r) for r in days]}\nPROBLEMS {s.get('problems')}")
    except Exception:
        return "ERR " + traceback.format_exc()[-800:]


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
