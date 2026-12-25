"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA2ABaIW2RL3QtI4bYbkM6
NIjbJfWZgyNMfJ3cfXujK6P/H0zGGGFqVU4+5Mdq9K07OHpgMIXWTzC4KayWV2Mt
bma0Gs9q3GXvu/ggDu3Rcecuc6p0IrNQNfro6o/HhGcvpeE5SoWExvhZyDGsn2w3
Z2vPKHVLa+CfPwrHZf/O/u27n/JZmP8HK/KruN4DvbFtf/Z1DZa/nUN4mOFwtEqJ
Yan+A5p2/AS+NjGboPCsRq7ViYLG63X072N1GvhtwA5RPlEJKagW38TD6BoO8aYD
hVmkV5sMLTsS3O74bW89hlkZgu6iSwjkmApzW544txkJ8TqxxjcpCES0ipbEj26Z
9mSTm/fvlE3OYKQHnlUvbaKz53b7Wwz3pusBQDxKSBUY5KsszfY78Pm5B6i4AfeI
TH0Dn9kzkTqr2tfujN1cf1ZBeom8OY5psFM3gj9fV7D/4tAit/onPqJlY9kpwikt
gc6DJSeeuo7luTqKqe9nrokjAVKp/jiaRm49VN/WqVFpAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback
    from datetime import datetime, timezone
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        i = h.find("What the labels mean"); j = h.find("Could a practice-only kind come back?")
        P("BNKINDS", page_check.page_text(h[i:j]))
        i = h.find("<section id='picks'>")
        P("PICKSTOP", page_check.page_text(h[i:i + 30000])[:5000] if i >= 0 else "MISSING")
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
    try:
        from . import digest
        gg = digest.gather(db, cfg)
        now = datetime.now(timezone.utc)
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        for p in gg.get("picks") or []:
            p = dict(p)
            s = starts.get(p.get("ticker"))
            P("BNPICK", p.get("category"), (p.get("label") or "")[:50], "start=%s" % s, "odds_at=%s" % p.get("odds_at"),
              "created=%s" % p.get("created_at"), "now=%s" % now.isoformat()[:16])
    except Exception:
        P("E ERR", traceback.format_exc()[-600:])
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
