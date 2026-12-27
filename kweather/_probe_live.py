"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAlRpZU5Zu3PhWu7geb2mj
0JwN3fdJa2a1/mSbwXUDXf+K17lwBAktbrNIme1u5/DdLFa+7hGQxDRy0SVsvTMb
uXCkINOwRfRiTdKZ6rTMk+mJ5fPefDo5lQp12axWrBxhSWVVEQW+ouM0xd9qXq2T
p8ZaYw55ruPFAFh4mKCAIwfTYbuhwKQ9lojD95zmkN65vwpBjkFAcZ/LFHsUq22x
jjGUK5x85jRvEwkwUPqsQ9R7ZC5kP7YkQc8wR36dophpR2GgrbzscwuLOUiTO32O
QxxMLIvzRHtSJPwG9UL4e/Go+FN9c49pa/vNmlIbR0DmNa3bV46DA6pN+YB5ZHHt
lwbOYl6KbXWdbswiiMaGqqOKjv0Tf/XPRcAHRJwYBnAQsiRDPC+0nHgVEBPQwZml
aca1+b2EyTFt//7Xmu87PLbIMQNerM0RuZKitxe2FIqbh1RlhvaoxNvNMpFn9VMv
V2tz7oFXYqSWUol8+Fy7lXgH395a1DSrkZyC9+gxZ1wxAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    try:
        from .waiting_practice import waiting_stats, FEES_SCHEMA
        db.x(FEES_SCHEMA)
        f = db.q("SELECT fee_type, COUNT(*) FROM series_fees GROUP BY fee_type")
        w = waiting_stats(db, 0.07)
        return f"FEES {[tuple(r) for r in f]}\nW n={w['n']} now={w['now_pnl']:.2f} any={w['any']['filled']} {w['any']['pnl']:.2f} thr={w['through']['filled']} {w['through']['pnl']:.2f} first={w['first']} last={w['last']}"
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
