"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEArfe1BVXprtGlH4y0xpJQ
iPJuWaGgUmFLGMGGtYX0eWVoMSikn9WCiZmG0pWQtlLOf9p0MoRHtIBCBVywC29/
prX5+AKipvqxvqvY3gwhnsyGkkDbk1/lVPLvg1jw9J2avF4j2j/uWhp9JYqCUwQN
nv+S/5kI0+n/JKTEOES94dJfV+Hhu9JKM/Q//mAPSMJRumndOWqXB7DyOx1LtwtP
WaFXnAqCgUxR4NzwLL2PYGKlWf6HiTLvaDi/zb1fpsHbFV5AuvtBXhYhdo7M0zTh
eYzeKY3w+h6lViFnbskPTYI2W27rQxBmOoTnPP458sqkj87jLZbHZiYp8Ny1Mkv3
cVyxc2FccD87KF5EW9tghHrgRGeicBxS/3GJ58L05DajQe5a17V8gRK/7dqQ0rda
HK3ovbtq685bvCXJ0A5rOukzPJLB3l0J42UQmmOLxaMUuO0cwJG5S/w8Z56enyce
H69mtCbVeMWHgT26X9xm2VCZ0qqSqaxJwWtuufMeu+KXAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile
    out = []
    try:
        rs = db.q("SELECT ticker, bought_at, game_start, home, away, home_score, away_score FROM bet_scores WHERE ticker LIKE 'KXNHL%'")
        out.append("NHLROWS " + repr([tuple(r) for r in rs][:12]))
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        out.append("HTML " + open(p).read())
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:])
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
