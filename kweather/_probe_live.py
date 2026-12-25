"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAo8b7L6nzuJKi4SYUOI8r
gKaohgx9SIFbUCUQN+ouaG9fwAE+Uw20PCV/Pb9m/L20xX2eaMtK8Ca3Fl2LiSbI
AUO20yzLP55h6MJqwqXOQpD57xdAab0WqlX5qac/rgVoPDNKCbCSUzjGNpedZRq7
Y5whRjKg142iVC6wdmGPfkmJrq2N95IONPxZAyPmIertvDBcyLzxDoHZ1/7St6p5
qNLgAMAR98QP9u24rYpWKO1dDCdy/gqPmQtJPQnpyUSFjAJCI1pQEl5Dm37/r1m9
hSbDQ8Z8ncDDwYh4uyz097erEAE1WKzlb//2Krnsk1ZU6hrnSeMrchQDqGqMWU3b
qlfkS8j4Q0nXcBin4xd4SGm2r4pijluP/kS4NZL9Cv4b3kza3HIW9fXrzhVLtDV2
mmLck9MhvQ6moTbdyOp5qkTGdynVcG0FY4M9z04AF9Ann4Z044tw9+H6TpcJ61w9
TTZqtAx2csG88eAacyKiEUQ/5CRKuIvnxwELs17p7FFRAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from datetime import datetime
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        from . import digest, page_check
        g = digest.gather(db, cfg)
        today = datetime.now(digest.EASTERN).date()
        for name, fn in (("BNKINDS", lambda: digest.render_kinds_on_bet_now(g, cfg, today)),
                         ("KEPT", lambda: digest.render_started_keep(g, cfg)),
                         ("CLOSE", lambda: digest.render_close_line(g, cfg)),
                         ("HOMEAWAY", lambda: digest.render_home_away(g, cfg)),
                         ("EARLYLATE", lambda: digest.render_early_late(g, cfg))):
            try:
                P(name, page_check.page_text(fn() or "EMPTY"))
            except Exception:
                P(name, "ERR", traceback.format_exc()[-500:])
    except Exception:
        P("ERR", traceback.format_exc()[-800:])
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
