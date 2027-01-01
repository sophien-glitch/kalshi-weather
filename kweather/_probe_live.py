"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA0jrOEIH/O7MM79IhmqJA
erZql83uQo5OqPsS65AnN3yYE8b+sUFb5JCQNWDkx1B6SwSTHxduulSwtbFxpoEU
kRVbFXASo+WKgIz0OQYkW8oVKLaE+dmFaN0/s3bM5XJJkiFcVWVbFA+6sDAaaoQh
SZMbY7dY6B3gVgMzIi4kqufn5WBdHOCnuGVihg8kSG6Utp6QnXoS/YdHQ7CAvoh7
buvAfluJ/Lxm+/4aPRyGpr88iOaqIdYmZrfQ8pTCIQiNuUJHmKouFUzjuwfYJfBq
/dFMFeb9gr3Nag099I1n1zuVyzSbXWUFxTSxy9H5mbYGPDC1tkcb/7V+dInf5yo+
nlQbfNaLPl1LEhu0vvKnNBD2gl2uLu15pU2jGq1ypoX9GLmRMMzJHL531Kyd7a3z
Zq016GBkE0w20t7uTqyXvOxEXF4LP5cL+zy6TGjl3yXvcTCKYVyc+h4pebW0Ng2m
h956o+fL9p8Gu1PMGrCx0gDQqvknWLnkCeuXyACMMXDdAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    out = ['START']
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        from . import digest, closing
        po = (cfg.get("picks") or {}).get("practice_only") or {}
        gg = digest.gather(db, cfg)
        for p in gg.get("picks") or []:
            d = dict(p)
            if "Utah" in (d.get("label") or "") or "Boston" in (d.get("label") or ""):
                P("BU", (d.get("label") or "")[:50], d.get("ticker"), "flagged=%s" % d.get("flagged"), "odds_at=%s" % d.get("odds_at"), "eval=%s" % d.get("evaluated_at"), "logged=%s" % d.get("logged_at"), "age=%s" % closing.odds_age_hours(p), "stale=%s" % closing.stale_odds(p, po))
        for r in db.q("SELECT ticker, MAX(evaluated_at) e, odds_at FROM evaluations WHERE ticker LIKE 'KXNBAPTS-27JAN01BOSUTA%' GROUP BY ticker LIMIT 8"):
            P("EV", dict(r))
    except Exception:
        P("ERR", traceback.format_exc()[-700:])
    out.append("END")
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
