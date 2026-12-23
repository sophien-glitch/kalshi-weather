"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1hxvnKbXXl9fI5wUFrd+
UWYgghOI81xvU3jFWjQfvwfWO68vKAGcP3FrHrWpRy90LKhvlmcjLsmjFV4o+aCa
L3LcXiAUuJMCzNoF9HQrWR0bUDF+Xe/G4OMFzxgVgz0Qy8QoFP2iYACYlulQDXFb
Hx177GmtQFKQ1sE+yoXGxBhPj9n8hEMOKP7byQlMm0Rm9mCiUBp+pDkfFk/UjGdB
w+zo0y9wG1jdWfTy9+iERkEAHvmgxxLjlo2VvZbnlsdSy1vgz84QD4kWubhE3Sq1
yp1cfQ0sJOupnbrdxk3k+jnuH/X1nEC5f+er3Cky9+AN2ZZqtiNczoKtliLvKgZI
qAShwdFWHOfM9odEw/xLSyM9mFpVdrCFJ0i4xY8z2ukxifaAcZYAE6G8r4Gk2ewD
8l1oLr1p/Ao7jm10lEUFcp/Oou+nXAl6nugPH4Z1+qfN8cF6fiMUIKr34NLA2yjN
t5DlzCQ58CgkPfhRUfAoi45Q7/Ib2AHC0hA2RcOBfL7pAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, re, traceback, os, html as H
    from .digest import write_digest
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        _, g = write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        h = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S)
        h = re.sub(r"</(p|div|tr|li|h2|h3|h4|summary|section|table)>|<br\s*/?>", "\n", h)
        h = re.sub(r"<[^>]+>", " ", h)
        h = H.unescape(h)
        h = re.sub(r"[ \t]+", " ", h)
        lines = [l.strip() for l in h.split("\n") if l.strip()]
        keys = ("NBA threes No", "12+ hours", "rebounds and assists No", "NBA points No", "team away",
                "Buy-sell gap", "aren't settled", "isn't settled", "Can come back ·", "Behind ·")
        seen = set()
        for l in lines:
            if any(k in l for k in keys) and l not in seen and len(l) > 25:
                seen.add(l)
                P("L", l[:420])
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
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
