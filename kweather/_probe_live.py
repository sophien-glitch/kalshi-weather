"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAm/SuHvrr+kKan1e15pm2
rqNowXUnQcqxTINoFgmKDnd5LbcfTh3u4Zo2/95XktvCJUA5QbkvNZJmKEZWjZIZ
drBPQbnweyzxPhgNp+CDQA7p4G4QltSc8H4oL9VI0/LlJsH8ew1mXvyQKvSIF5Py
RrGvkU16kHVSTt0dWCURikaHIpuyX/49WhyucBaqwHNmmVCRDRj4QFSkBti7X1eE
6ongZxvL0lgq8LzASouokldjybjcs4hGhx04Y0Okl3bm/9EoLrMxJZeZn37uQyld
gZ0bj11R7CMu0JZ73wEYdK9zNby8nUokf+CE32k541vBLDAGFKsRThbBoQqvvjU6
HFke/FqcXofLIvCnb3AMQiqwoXRPQMa1IHjJypYzAn9rPMx7TudPf9DsIbPnii3L
oKbCAQ5BJ14bzowTXXc69guBpi+m5eChzSdCxwWuvnjyhJhvzbWzI/8ZnN7kSHe5
Hz3c8c+Lw7eGcG4uf2x3zx8orUwh19bZTty+70FPCTnBAgMBAAE=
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
        sample = sg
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
        for t in tick:
            if t in res or time.time() - t0 > 320:
                continue
            for path in (f"/markets/{t}", f"/historical/markets/{t}"):
                try:
                    m = k._get(path).get("market") or {}
                    if m.get("ticker"):
                        res[t] = m.get("result") or ""
                        break
                except Exception:
                    pass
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
