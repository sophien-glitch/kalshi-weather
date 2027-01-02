"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4YXi1dIAHgM6kP9DpOBP
+diP+Tp/bWlFB9AJzqtb6X6DdD1bjhyL5Hjs3h76AnTyC16n5jrLNLc02QroO33Y
rsSTJMVSZzxIDxZlMiMr9/qscANC54A91XK6b1P/fDOBoI3KHkzsfqY7bpKre3Lf
sMo15b6EuA3qybAW42+ui+Xkwp2b2G7CQe2n6KuAAOyJ2lReOz07+pLq31CzvQ27
VgaL6LKnZTTSwZ7xwjkb1kYePjI70HuoSZJfCnEqRzuQEuVicaxCVYrZQqq7Zvnn
17ZCqQLWmYGj4U1Cu8fu++akulfJSRDqUsXyLHSwNapvKH9wtwi0i61Do30h70fo
VinpA2gLWVJq1TDn23bxGcRxx7DSnYyAsttWnJYIh/UDvPjaN9VN4miGQsuMuQ9d
kIC1xrwMxVV49DbKhc46vBo8WMJQJHTWViSq4a1BEniZKm3tqIN1mea0evCOTaOW
d1Iq3sJRzCOoBdpFaFCaD+JrjxjOn5iyIrODy3VpCmaJAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import re, html as _h
    from . import digest, page_check
    out = []
    rid = db.q("SELECT MAX(id) m FROM runs")[0]["m"]
    out.append("RUN %s %s" % (rid, db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"]))
    digest.write_digest(db, cfg, "/tmp/pgx_bn.html")
    h = open("/tmp/pgx_bn.html").read()
    for chunk in h.split("data-pane='picks:now'")[1:2]:
        part = chunk.split("data-pane='picks:", 1)[0]
        for card in part.split("<details class='pick prow")[1:]:
            out.append("BN " + page_check.page_text("<details class='pick prow" + card.split("</details>")[0])[:330])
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
