"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1Bh1OgShBdXKgtzb7pMF
rLW/KTHMbYzhWGt+ALs3gNc6T5zNA1wFko6SJYunAqwEjHTu52YDSP9ykvoMEYAb
ACVnqLSsv/o9mJfZJKW5I74IDmF+/64jgh5q63C642ZrdEIA4905xpZc+P0iWwem
jQRqU7fiDjXNSkJjxZHyDCaPDajx/wDP0n5IYWRcLcj0mXvZuFnqMya0Z2InQzJc
wd1RR3skbpjxSO951p6czC4kBpkRoRZOXalqpLoR4sS/DyR8Qgn4QDi628O/0vPU
BX3SXR+WCOgQ/x1qDsdFuLhl783qqnN7mMgICqYLV8oaO2jJeU0vVw043poH6Skp
cWukMXjwmFY9UfQOiPy2q5oRZjtZZgtHyTLzPpvgCOPB9KqVNP9jDDP6udE6M4hD
/Qx880sIQDjOdvtCATmviPXU5/iUCWAyFy593IuwdClhRd3R1RLecQuqRhRr7paw
E5bf0rS9gb/O/9h9X/bCbXZOQb0tzEUkJI8z4RHZ93ZHAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from zoneinfo import ZoneInfo
    out = ["START"]
    try:
        from .closing import ticker_day, _when
        et = ZoneInfo("America/New_York")
        n = off = 0
        for r in db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE 'KXNBA%'"):
            d = ticker_day(r["ticker"]); w = _when(r["start"])
            if not d or not w: continue
            n += 1
            if w.astimezone(et).date().isoformat() != d: off += 1
        out.append(f"NBA starts {n} off_by_a_day {off}")
        r = db.q("SELECT start FROM market_starts WHERE ticker=?", ("KXNBAREB-26DEC27PHILAC-LACBMILLER18-2",))
        out.append("BAD row now " + (r[0]["start"] if r else "none"))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-800:])
    out.append("HTML x")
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
