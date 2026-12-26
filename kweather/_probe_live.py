"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAw+zjHe7/G35wcbzbR2kr
9UxgGsopUZXRA829T5I/gC6ZHT10odAE8G4CGxAuda9h3LlWL4rjwFNM3nrGxMz3
0iZysRjutn9juv7lfcQdtac9Ae840cExqtUoTJDa0kEU+AU40RXThjRMKblRn7Wb
buA1JS5SMed0GwWF6csCwH0mbxZi43Z+eeDf2i/trCvJQXro95BS3fpkIsK1Oi6j
XTRvsLUHBRhQ6ZLkhCSvsUllhV1k6WGKNaYy0OoQ8ZD8X0Ua2eWAN4OMfkzH6tlw
3FObCl9rqnLaAJeMrvdxGu78haOHaEQSPRK/K/FKjY9rY83+9iNzEgZ0N8xtjieS
cDtUGhlhTaRKhkRa/QmxI2Stnoz2VPwlDLcdi2N8jZbvIO4BxLwKKtS2a+q+cSMj
33bZcU7s0+pIVMa+jkKxtjdqOLo/wRHRq2Z80b4/bTZ5ZnqoRq8qAUGNNlDyLo0v
c86KXa3Mhw9LtLfjfOKLNIx/Jk1cfmHxh6XqrXNZp0PZAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    from collections import Counter
    from datetime import datetime, timezone, timedelta
    from .http import Http
    from .sources import sgo
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        key = sgo.sgo_key(cfg.get("props") or {})
        P("KEY", bool(key))
        http = Http("kalshi-weather study")
        now = datetime.now(timezone.utc)
        for lg in ("NBA", "NFL"):
            evs = sgo.fetch_events(http, key, lg, now.isoformat(), (now + timedelta(hours=30)).isoformat(), limit=1)[:1]
            for e in evs:
                odds = e.get("odds") or {}
                c = Counter()
                ex = {}
                for oid, o in odds.items():
                    if o.get("periodID") == "game" and o.get("betTypeID") in ("sp", "ou", "ml") and o.get("statEntityID") in ("home", "away", "all"):
                        k2 = (o.get("betTypeID"), o.get("statEntityID"), o.get("sideID"))
                        c[k2] += 1
                        ex[str(k2)] = {kk: o.get(kk) for kk in ("oddID", "bookOdds", "fairOdds", "bookSpread", "fairSpread", "bookOverUnder", "fairOverUnder")}
                        bb = o.get("byBookmaker") or {}
                        ex[str(k2)]["books"] = len(bb)
                P("EV", lg, (e.get("teams") or {}).get("home", {}).get("names", {}).get("long"), "markets", len(odds), dict((str(a), b) for a, b in c.items()))
                P("EX", lg, json.dumps(ex)[:1500])
        P("META", [tuple(r) for r in db.q("SELECT * FROM sports_meta")][:10])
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
