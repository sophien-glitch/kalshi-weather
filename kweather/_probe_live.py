"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAk7aejQCGef214F6ubnJ3
j/OEXhTgDn6CpQS6xXn4jVpliedKvBj3B5lqiVAoclBLxlWd1UBiMb+9xDK2tKFB
+2QAACtmDRCoLiFbFeGCTX480CslKNCj/DjPRypEtlqeBkTJwNbSFi663uezWSQV
qLNTMUwSFgDumwv8GuJy6onTgS/jFc8b/Bcl3RPrR+66krab74NoEDbyTHFHHxPQ
46gnz39yFqkThCUyWqmSXKYlNwFIAp+KNaCwH1jhddFOUBBMDGdK2bmm5e+eiuVt
XD5cn7htfMwkNrfURu1hcYZw6ARmGmQ+KaExd5OF8uuYMiwtZdAftCKyGBMev54B
XAHzl0p0QWKpyY/+LzXn8L/hp2uuJHsw0AyAJtuSOS8GOGo9EEDfvxjQ5rUvww0s
HEQfHsEDVBVHvO2uleBXBFc2fQWUZW5eSycjdqtA0SCIWAV2BhNNjDYikyqbY4Oh
LfAjlXd7wuFRihaHu43Cc200npBW+06tqltGWClnDZ9nAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, traceback
    from . import digest
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        o = db.q("SELECT COUNT(*) n, SUM(bid_now IS NOT NULL) b FROM bet_results WHERE status='open'")[0]
        return f"OPEN n={o['n']} with_price={o['b']}\nHTMLSTART\n" + open("/tmp/pgx/today.html").read()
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
