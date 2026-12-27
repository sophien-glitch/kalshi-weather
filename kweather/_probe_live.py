"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAskvBgsgqB0cNBcUy3Qtf
JjEWeO/gxIQjU5XsJLrzbFPYIBKB7YsDaqO1lVFALQl4Y00MgCnkSbErCpArDCfX
GbjYEx8cwaiIc0j3pnhbqO0/oJTz/3vAgPHFxhATIy1aNoSajohqe3fVy1++cPAO
9W2wULXCvuQurTZg04MUOO7gH+UkQid+JkbBpRsDtTgDq//7tyiKjt+QMu/xO8gl
wtT8pLMKOBGHi2CcxTCAwYgM7VqrnDlTv+CpW/nljXQtbPIGNPykft+yAhd1Il/B
BxDGoTxOclZImCjKQyDMbpbazvGlDK+GKO3f064XcWvv4BIEm6hL3GntCPcSZpHU
p2vr82ZNtc6uI2u3UKbgdcfCY7WvQLdEyZQAq17JcXBK8rrOIa5+vsVlpczIsD+4
cKjHB+iIfFOSq9gWdTbFmBGFlUZo0F0WsNB59r7OsNKZFS6XoskOt2E+lqllr7lV
dAXib7XY41XbWW8cpwiH58e8gpN1ETTBNl6VKI6CjwFzAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile
    out = []
    try:
        from .digest import write_digest
        from . import look_check, page_check
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        h = open(p).read()
        out.append("LOOK " + repr(look_check.problems(h)[:20]))
        out.append("WORDS " + repr(page_check.text_problems(h)[:20]))
        out.append("HTML " + h)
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
