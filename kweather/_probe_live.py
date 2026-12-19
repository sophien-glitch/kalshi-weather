"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoo6OF1BgYiM5wkxlJtW/
eKeV2GiIT1/Ejg1xZY2RfJnuEXQe8x2d5hBrTKU0kRf2Nl8E6YXgenWSNZc1tnLC
CM0RLxPQsFm6zBdegSxr110jkrpuj64p+dO0eo7QnQn6yAmYrK+/N0v2pH11WuGY
GfzYIvAFSeF/EYHpRPs5HFfgw+FalzNbP/Z1lF0+7l0dpNa/ylTTDsZWFp4OFLXc
DKKa9BbttnAIFpwa20AqvtAITR7l9h1VW1napL+NRVzffKitJinXSdWz9bSvtV31
zn5X0/DdZNSbU4XKFbL31xhNNj+r4KdtxsFTMYVE7bI/1ze2LZMX/qVDmhpdTRWm
goSMxL2UTcNMKyvUDb7oma2eIN4HKhW0UZyQoYX5a241nxe/THZG04JepzIhmoaI
Yj6cxTcdfZJgRtSPLykQWcNCkz3d5JJLjs+RLsiLKEX4mW7XPXlBchJ3Q0a7BgIT
9zhKxl4ySv4fXFTjCaZhHArQbmMw6GFvHS/W86bQe2inAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json
    from collections import Counter
    from datetime import timedelta
    from . import started_keep as sk
    from . import closing
    from .digest import is_hidden
    out = []
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    runs = db.q("SELECT * FROM runs WHERE started_at >= '2026-12-18T22:30' AND started_at <= '2026-12-19T05:00' ORDER BY id")
    s = sk.settings(cfg)
    allk = {}
    for run in runs:
        rid = run["id"]
        rows = [dict(r) for r in db.q("""SELECT e.*, p.tier AS tier, p.price AS logged_price, p.prob AS logged_prob FROM evaluations e
                    JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                    WHERE e.run_id=? AND e.flagged=0 AND e.ev_cents IS NOT NULL AND e.price > 0 AND e.skip_reason=?""", (rid, sk.STARTED))]
        kept = sk.kept(db, cfg, run, rows, starts)
        now = sk._when(run["started_at"])
        why = Counter()
        for r in rows:
            st = sk.start_of(r["ticker"], starts)
            if not st:
                why["no start"] += 1; continue
            if not (st - timedelta(minutes=10) <= now < st + timedelta(minutes=s["minutes"])):
                why["outside window"] += 1; continue
            evs = db.q("SELECT evaluated_at, prob, price, flagged, skip_reason FROM evaluations WHERE ticker=? AND side=? ORDER BY evaluated_at DESC LIMIT 40", (r["ticker"], r["side"]))
            before = [e for e in evs if (sk._when(e["evaluated_at"]) or now) <= st and e["price"] is not None]
            pre = next((e for e in before if e["skip_reason"] != sk.STARTED), None)
            if not pre:
                why["no pre eval"] += 1; continue
            if pre["flagged"] != 1:
                why["pre flagged=%s" % pre["flagged"]] += 1; continue
            if abs(r["price"] - before[0]["price"]) * 100 > s["cents"] + 1e-6:
                why["moved>3"] += 1; continue
            why["in"] += 1
        vis = []
        for k in kept:
            pr = bool(closing.practice_only(k, cfg)) or is_hidden(k, cfg)
            vis.append((k["ticker"][-28:], k["side"], k["mins_in"], round(k["tip_price"], 2), round(k["price"], 2), round(k["ev_cents"], 1), k.get("tier"), "PRAC" if pr else "BETNOW"))
            if not pr and k["mins_in"] >= 0:
                allk.setdefault((k["ticker"], k["side"]), (k["mins_in"], k["price"], k["prob"]))
        out.append("RUN %s %s started_pick_rows=%d kept=%d why=%s" % (rid, run["started_at"][11:16], len(rows), len(kept), json.dumps(why)))
        for v in vis:
            out.append("   K %s" % (v,))
    # results of the ones that would have been logged
    n = w = 0; pnl = exp = 0.0
    from .fees import taker_fee_total
    for (tk, side), (m, price, prob) in allk.items():
        res = db.q("SELECT result FROM settlements WHERE ticker=?", (tk,))
        if res and res[0]["result"] in ("yes", "no"):
            won = res[0]["result"] == side
            n += 1; w += won; exp += prob
            pnl += (1 - price if won else -price) - taker_fee_total(price, 1, 0.07)
    out.append("WOULDLOG n=%d won=%d exp=%.1f pnl=%.2f of %d" % (n, w, exp, pnl, len(allk)))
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
