"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA0kxxHnuERhyZNHsFKY09
IyKHQUAIqWSATOk2F9+qGdzART7IeJ3x8QDOcxwQVKWb1bsp8o7QBP9nofF2pybl
jUsImNoxAuQsoE4pCIL1aiJDQDPICaWuuls8l8e+xVO9w4K1GGTbWDyAjIc4KqUY
EzNDmbiKAh8beLqO2fh3/KfaZ8NHe+GdpipQb3Eke8S/2Z48gI0JUlhQ/duiEwNe
9eNUDrfHjzUkK2W7TqwvlbCQIIcmhEnrgti0CFefFa6/MoASOGTEyfaOGQ7UdToS
vNr04Rke0gcbQh2B7a8AwYe6+9bSxAKAzaHsokRgFEnOh7skU/s19vmfi87XM/my
gVjzbCOuslVc+l1/CHjWsaCuuaSlLx3rVA7YIGzSFW6J3dnnhiViuLpOpYyi8nB7
rt7MSLSQVeysNXCmjFwGA1x81XLx6xdL9K1XOFyzBnVfxzqScrX8eHRsBqtNwm9H
OLh1Br4jVY+NNRE4tC3ljG+MkhySTrj0OlzlyhuQdGwVAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, time, math, json, random
    from collections import defaultdict
    from .http import Http
    from .sources.kalshi import KalshiClient
    from .fees import taker_fee_total
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    t0 = time.time()
    try:
        k = KalshiClient(Http("kalshi-weather study"), cfg["kalshi"]["base_urls"])
        rows = db.q("""SELECT c.ticker, c.same_game sg, c.legs n, c.legs_prob lp, c.yes_ask ya, c.yes_bid yb, c.checked_at at, c.mine
                       FROM combo_checks c JOIN (SELECT ticker, MIN(rowid) rid FROM combo_checks
                         WHERE legs_priced=legs AND legs_prob>0 AND yes_ask>0 AND checked_at < '2026-12-25' GROUP BY ticker) f ON f.rid=c.rowid""")
        random.seed(7)
        sg = [r for r in rows if r["sg"] == 1]; ot = [r for r in rows if r["sg"] == 0]
        P("POOL", len(sg), len(ot))
        sample = random.sample(sg, min(2400, len(sg))) + random.sample(ot, min(900, len(ot)))
        res = {}
        tick = [r["ticker"] for r in sample]
        for i in range(0, len(tick), 100):
            if time.time() - t0 > 300:
                break
            chunk = tick[i:i + 100]
            try:
                d = k._get("/markets", {"tickers": ",".join(chunk), "limit": 1000})
                for m in d.get("markets") or []:
                    res[m["ticker"]] = m.get("result") or ""
            except Exception as e:
                P("MERR", str(e)[:120])
            miss = [t for t in chunk if t not in res]
            if miss:
                try:
                    d = k._get("/historical/markets", {"tickers": ",".join(miss), "limit": 1000})
                    for m in d.get("markets") or []:
                        res[m["ticker"]] = m.get("result") or ""
                except Exception as e:
                    P("HERR", str(e)[:120])
        P("FETCHED", len(res), "of", len(tick), "secs", round(time.time() - t0))
        g = defaultdict(list)
        for r in sample:
            rr = res.get(r["ticker"])
            if rr not in ("yes", "no"):
                continue
            g[r["sg"]].append((r["lp"], r["ya"], r["yb"] or 0, 1 if rr == "yes" else 0, r["at"][:10], r["n"], r["mine"]))
        for key, lst in g.items():
            P("SET", "same" if key == 1 else "other", json.dumps(lst))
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
