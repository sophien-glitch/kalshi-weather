"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApiSYl14WGJEIEZNI8OxS
SsupGWAUE1MkmjHAq0e08O4qrNXOhuBUasS8kbdATzI2tL5tyBdQrVlaqdDmR9I4
1ehxxSBbx8nl1s6iQbw0UmyO0ueaBMoCPwRIf/xRhfFTCb607N4kHz4P3F5Jvd9u
3fKiBLotcJi7Qf01oo+Dd6LhH9FJei59D5o0F1o5JuSpagcbwt6XSUG6ZmG4MK4K
Xph1PojYjQv7spigV83kv4nJ3F8Eb5xlSYPo+nu13k+T7BXkrM72npibkHW27IfA
6MFM4rrXSBMhx3UXR+OKw1Ay0RoLppoZ5OG/AIdm6WwB+MZyDH2Wt/eiLb442v4P
GI8crZtjyqhGKEF/BpZ7HQ84AoEcPuVH/t4h3gr5kIwcDb7n/jb7F+laUS4HYTBN
ooOsa2W4GilnoTQQhg9cXCwy59bOlZ4ve4syKRW7kNl+UFAlPlkcnYOVhhZ5qf40
t+Bn3bR/QJgy0yArETzH593S08sLO61pYawlBSUxJT4vAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from . import bets
    try:
        s = bets.summary(db)
        a = s.get("all") or {}
        n_nov3 = db.q("SELECT COUNT(*) n, ROUND(SUM(pnl),2) p FROM bet_results WHERE day <= '2026-11-04'")[0]
        st = db.q("SELECT status, COUNT(*) n FROM bet_results GROUP BY status")
        return f"ALL n={a.get('n')} pnl={a.get('pnl')}\nNOV3-4 {dict(n_nov3)}\nSTATUS {[tuple(r) for r in st]}\nKEYS {list(s.keys())}"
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
