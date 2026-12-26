"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsThHN9/i8GuRUm8IGrhE
sXplVC6cTX4mfIvM+OWImWtSEF1G8GNIIi0FhJ026XfMqwg48ja8DCStVcMO1L/w
ix5aiFP/NSBuPOKKfizadW+dRfC3De2dzu0EzZvlAubCD6KDSl1NQefu4S/RgLig
1aQDL08ruWXaU/t4w5Yvs/boTwR78lFFGaEvl7KmcQCSLkxgjq8okvZR//TPl/4b
aOk+gfjztUkQnOBOfTJ0R1X8LP/AAfx3osdauoGrIrHYcq8PnIdEfLYeHm7VEymQ
b8Iya8QwQaDD8QS+XL+5459RVPA4ot+0TEZWzL+eoSUifbmPjI+o/G0o72kXPIRb
WNacxOrC1dUtj3Toy4XcVGt+GooTpD7pyQVQ5TaQ3plaUqFOjhptmOy9sJbDmY4L
h7xFLYpEN00we9nLDzejBCuFOMGzbP4Jg8qsKL2Lfi+cA2Agca3FvacTvkLI1M9a
Jogn+we7zWvC7lTOyvKAgdQaLGwiANTOvb9ztO17K0ZfAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, traceback
    from . import digest
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        return "HTMLSTART\n" + open("/tmp/pgx/today.html").read()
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
