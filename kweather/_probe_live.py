"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyVqSNVz5/i6LQHJW0KCq
lTB7o7TnxTHy+WliWXYMqAT+DcIpOpe84l6GICXChPHztzzb0OF3VOCnd/M26Lw5
WIjHqp3U0BEhdXPsi5Ijw9pAbe+eurjrXm3/XKMwFaZYeZ82cFpJLWK3GrC0SjoG
6274+U8vJBM3Byf2NiMDFXUSBP6MrBKb6vilsAgsyBiS/5m8sO1dpOCaqR99l9BO
lCrIcwX1Y8akNPpV0B+VxxlAGsimzi6hS5QDr2cKSF3P6oYVljCA8xA6FuTgURKj
9lZsGixAfS4HGndXPWYFdYE5rrhNZSiytUq6n55xY7wE8rgCvclJ0JMcuyQVEmUU
0ft9irOdNLkZ8gdt80YFcUB5QW2TbG1lZuv9AEgLtatbkUv6MOQZ1r4z08AyUZYG
yR+2ibEsgA1ZjRwRA8dr9Ul/mLbVlThqt8ezRuSEfj0ol41JxP8bgSoEeGHSILvJ
Js8RrTL14sxc3MhXiw5b4I5yO1xL+VbPEY0bCN8b9XAHAgMBAAE=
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
