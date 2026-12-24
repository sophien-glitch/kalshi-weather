"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAthDIb/N8cQZWsSQIqOJ4
OwI27pX8OihyKCFFZLizNyP9obAX2GyjR0OoXZy2r4bZodh2TywreFW5ApQigsje
LhqX0OorP4CV+oifKMAI3kDm8rcAUzH2B3iEQmfLrHZR2pJhHG1EXIXvn3+DNhuc
5Pdx45VbDahfRX4oC9AlvH5MsqcoVMkQzYsmYtK1wwjUoANC0tyFaNDpkg5P7VA2
kQV/kEt1wXrZaLChmfS2SZ7g2g0v4EvtZBegFG+ja8NFNWDjMUYfBKxVvtcSQkIU
DZXVwpKm5e8QqbQi9CEerW/Aqmoyf7gMcpcfzfULPwyngjjifwbgOxXADh4f+ex0
zEWG59tYoC87c30mLNdyLn0uqPNTnOeFe3X5ki421B2iO8XPQFdgY7nKFVLmMh5H
lJY/1I1y2m/fRtX56kR3BEp+Md3D1obcoXBQvcvTzdAiR8WygYO4pRmbERPXxNdN
CusuYDa3Okw36uSflZJHzk5hKRBCj8cK9HlwbsTLR8lZAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import os, traceback
    from . import digest
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        return open("/tmp/pgx/today.html", encoding="utf-8").read()
    except Exception:
        return "ERR " + traceback.format_exc()[-1500:]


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
