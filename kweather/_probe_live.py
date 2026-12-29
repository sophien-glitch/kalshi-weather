"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAuUYPA/BmKWzKdEH2ukZg
sh782IWGB2lYidWiGLmsTvLnaegiOsG13d6ZlZaL97opEGi04+Ef5uJ0vwkrXVXt
7J+cZP8PWu6V57yj6MApidz4iZJvjxpWUHrxTVO0Th524P33RDb+K+9NvbG+IKiT
XwoybiGeFvNQqBpA9ApajGjmSWvxPzvT7ew8qy+VpotBoL9DxlyxbSqibiNfKTlb
F+TyQtSOTCI9MW11tXYTFQjgfQAxIBmbrJRmmyO+9qVdZeh+V6jj7W6yE/vNWCmb
TT4FKtyOCXL4y7pyIV+ivhi4L7Fan4SA3pJC0gWLKqt28CYM0WAu3NcMbIFzKLiW
2VCn5/hdEhn29p5f+s7s4fqC0JX0xwl781R+FhivNCDhuxyvQWig5uhEp8/MPLiY
xJ6IjOdkHuL3JW3Fw867GjTHG920OiIhLF90dOzfTJbl9+cW0niIo07ti9b5wriY
Nu1QHurkJZmd+nUTcKozXIYR9jGsqFNFugcLIRh67MDrAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json
    rows = db.q("SELECT leg, side, event_ticker, title, seen_at FROM combo_legs WHERE combo LIKE 'KXMVECROSSCATEGORY-S2026BPDSZRBPK7JIDY4V%'")
    return "START\nLEGS " + json.dumps([dict(r) for r in rows])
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
