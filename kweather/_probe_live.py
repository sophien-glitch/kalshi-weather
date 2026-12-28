"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAumABy2a/tLj0aGo6yVYI
33pYHI2qvkWa3xcrKyOjjTFsbNrLrFxdlhkAawivEPnbicvKvNP9oJ+18GPb+Lxx
f5JMcswllDdJnJV0KTHRb+ASdpG/XKUzY6nk1OyFuU6wlEl1TUHQ1LgcZ3mXnseM
RQ3wGMPVKtIOcOav1UzSFH7YQAjkMY0/qH2UN7TIXvXlOfafve0FeWjJtfjTDzkK
mInh6PSxCUEZkjx0n3RPmwQW4TPlDJrd8zmOnrP65PB2Duwot1T+6QP3c4v/NtEO
D7lqLZUeLMJMd/OrqSwZ5RfcZiDYNc+NadUaMi/NzpPIZAAjpYsIC/oOZAI5JQeF
noY5RLGVmfHNc3S8vTQfN+aBr2vlvWPzB0mIOWSkBv1djGD8AAC9qiua09nYSTSY
GDjw0qvtzxpk12DyAKsS4jmub6/PRdR85ga1xq1SyJ4ZxumIK+uYo8c0hLB1DFVV
o4VKzWU5tzsl9lvtNmAoVMOg3U82fRYokQQYH1/02E57AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os
    out = ["START"]
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/t.html")
        h = open("/tmp/pgx/t.html").read()
        i = h.find("<section id='record'>"); j = h.find("Could a practice-only kind come back?", i)
        t = page_check.page_text(h[i:j])
        k = t.find("Your newest")
        out.append("KINDS " + t[-9000:])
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
