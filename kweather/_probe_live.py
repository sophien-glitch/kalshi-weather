"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAraOkmi9zCgTUuixPZkUj
+8rkcz5DG28XGCoyUahrpw7mTz9wMzhlAtq9r6CKtcvmwc/NqKM/sNGyMNaY1AFI
Qx9NwtlBwr3XJ7LkmqIYxdsUeLae0X9e5WqQPI8ZyJ4csl7/GIic03v2iRECJEY6
aVrttx+RfMzREjSIpnnC4Xos5JOZTcz5ZAW/w4HCZoSQp0qn2AXh+HA0zYL6c1nI
D6DjWiXKeixKg7mCdBJOaMgUMqP3C8u13xm5Eh1Z6U7hqrzpGXwd6ZjSsMF3sTQw
rdXtcllAyuMwWvoR7VnMtShX/MJtdjkyDQOvgXPC+k49mGX8A+ad/RXBhiRle7Vl
ywvkEUyJMSaTeAvcbmy6MWwo/DATAfjqF/tF4UIen8tWCV1NeCP9F72oPZ92t8yU
fREDHsmVsOvNcr0hfeEBWYTaxYFFMkky3ar+2lKy68sxxFmeuEz2d/HqNDBGX7q6
k5yJS+cxwIIgYpH7xbXb4Al1974dzrip1N450oGCH0lPAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, traceback
    from . import digest
    try:
        a = db.q("SELECT league, COUNT(*), MAX(fetched_at), SUM(home_spread IS NOT NULL), SUM(total IS NOT NULL) FROM sgo_game_lines GROUP BY league")
        b = db.q("SELECT COUNT(*), COUNT(DISTINCT ticker) FROM combo_leg_prices")
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        import re
        cards = re.findall(r"<summary><b>((?:NBA|NFL) game spreads[^<]*)(<i class='vdue'>[^<]*</i>)?</b><span>([^<]*)</span>", h)
        ns = "game spreads and totals (a test)" in h
        return f"LINES {[tuple(r) for r in a]}\nLEGS {[tuple(r) for r in b]}\nCARDS {cards}\nNOTSHOWN {ns}"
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
