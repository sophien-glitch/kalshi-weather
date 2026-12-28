"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAg2ZP6ae6RPzJw3FbC4dA
7Hh1p7Wz0Ym+bNawv/Hsy4qfgIHiJOkbEvDoavDuB9/vZdWfis6gKh+ihxvIDwsA
dPm8uwNgNl6uIn/cR3mqRbMjzfgkRpbRh0VVtkxu3hx3unvr0aG1yDyoMZPhX7xo
8iJpPkXOtlxMJTksyeowqCv+sdIsch9+3U6F3M2eeJxDQXYobmGA53nHq0b5SZCG
FAMj46tOjPPRK0q48yCkj/fkyslHevtChmXokk82Flyhl7UfsP4EB6Yi62obCniX
+drYr4sXJduoHHvbMmjVYUsdaJPgLhTMitLszySNRJWMkbpGF/4EeeCiUCKrHazl
y5j7QZamY7PIFzvkGIKOpgJz7mIt/o0qBEi9JVeMtEDO05GChCvhkwQ5wGtKeXjc
V3dNOJDvumAZSSYPge3ciqonecJzjJpzSP+jvGaRILs4icIGDT547C7qZO1WjdZ8
zq6K5fQkNElUWi9CGqbIWvOozfuDTEQEB+tns8Mrk1opAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, re
    out = ["START"]
    try:
        from . import digest, page_check
        digest.write_digest(db, cfg, "/tmp/pgx2.html")
        h = open("/tmp/pgx2.html").read()
        i = h.find("<section id='record'>"); j = h.find("</section>", i)
        t = page_check.page_text(h[i:j])
        for name in ("NBA points Yes", "NBA points No", "NBA rebounds Yes, 86 to 92", "NFL yards and catches No", "Kalshi combos", "Pooled", "game winners"):
            for m in re.finditer(re.escape(name), t):
                out.append("K " + t[m.start():m.start()+260])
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
