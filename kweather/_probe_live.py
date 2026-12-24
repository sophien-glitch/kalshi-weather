"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAypDtD7JUu3p35NjYCBj/
A2sJ6NCkCSORVk2vybR7MtykwtGUqq6or4nn/GjI0P3bHQeCHuLOBgFTlJowqTJ+
IRUBiFHQZ38fkyzQ5KPRVAreqmiG3sCZJN72TzwIWro15+XqurmCZ8optnHIKNPO
ibXAL9nDN2Bga5DaAUX0VQGgDInK1ACmfsDap73CZRjr+o7ZQyZCujRVdrDYPDKM
+7Q2b5JkYlL4Z0WMLfpyDDfVU/NAcJ7+VXSM+8EYLfIqqojJllTFpM9rcKCezzlp
59r9b7Gx2ph3qEDz75AgzcJPs1l2MR0vyMkvSIy9RnuP+YmyvwiBDo3uFvY8i7jG
vcqxny4avkl4rwEvcCUSLu8HswOfgn2ukyOu9xAWcocHsW53AzmiOIgmc18CdT95
293mU+jJNmsFTY0E3Sr31f3bsWREtt5PvnJF6PgmZnoNlV1/4eoeH9hu3lax9IlZ
h7GfjC2+P/zfTqi976e0E0Yok+OjQqAxIDE2bunVIkTfAgMBAAE=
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
