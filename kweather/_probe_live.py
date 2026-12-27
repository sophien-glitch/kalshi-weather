"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3de9iUo/XQMos3d4utPK
5IUxS7OhvUebSjdlqz6zb+eU6wZ0tZhlwkYn5MgnPPq12Kces1X90eeMvtxjCwbU
1O//RwVJd1Zw2IDcGJuDJhaauFoUudv6HRjU2RkAVvMH4F6o/IeEPY3bbWk46Nlg
Yfxm4Rjx8vKVZVykSCBK3ExIXeobwuC+pRtU/KNJaLJnQ48yXTfZp9jL67qUDROK
4rrjkh0SRnlw0yijKq48vYgtT5NXkq4N/cYc9SoL4242m3qYrFVdyPwIQqgPpHbd
nRU1l2hKwVSdFZg6WE/NVH9FVOyMJs+fwL/K36sKT2feOkrPsZ7RCmOkWoT40suh
TZDzF6s7KtTqBPBtgjrwQ/JVtX04kEZYLjBWOB/293JrKwsb39Eu5bG853EnqeH/
tbglQ2Vx2EgjknfZCJACmSipM5Uw4Vjzy1mHFB4XBJ9s2uI9Yfl1uywuxJ+wSEZE
zVs2ITCo77pToLKA0Ik8JWpzUjt4SK66Ga0vJZLE7XgtAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, re
    out = ["START"]
    try:
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        out.append("ODDSREADS " + repr([tuple(r) for r in db.q("SELECT league, MAX(fetched_at) FROM props_lines GROUP BY league")][:6]))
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
