"""TEMP probe (deleted after): why older-odds picks did better, encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4MSFS5UTzWUf9URGY2t5
f64TuxxC2gu91xJcyGmbofuAT0s3JSeKCrFZ9a+eUEdW763Tb6rukd3x9Qw5OPxq
Rpo7YrfCVxk0ejfjWaf6CMQ3w6w4WyAyXRM5L8/2XKSIfxn24TFhQmFv/Vspy5mh
Rp/Mg6umGr1dchd6WRstPSb0kElYBvMG+bdMjOYc+WufccKz9jQE2+Q0CgILiXOM
I1FWWwQ4/LV+sGXqEVogoZDl7H6v41om0zm8Wg+aEHC0FGKuvpV9PLA62FLixIID
zxYCgFm0VHnXY71UzFT6Vu8VU4ipK/vItNX9dkR9+2tSzsJetL3F5zbo9ju9sx4I
DqSlQSGhUdgb7qkbSu5woRuOsShvAu4pq2/Wg4C6y6keIoCtP4dCfk8k4s2tQGre
rPbLmoXJvuIeawvZW6ljVAncQ6S/f484QvBkMvc8BecDHMEuxA3wNTeO7PoJH86E
Yzoev1y1loB81b2FDIJrSnXvATFHSC0/2bDFEus73U5XAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    from collections import defaultdict
    from datetime import datetime, timedelta, timezone
    from . import learning
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def T(s):
        if not s:
            return None
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    ET = timezone(timedelta(hours=-5))
    rows = [dict(r) for r in db.q("SELECT * FROM picks WHERE category='props' AND ticker LIKE 'KXNBA%' AND odds_at IS NOT NULL AND market_date >= '2026-11-20' AND result IN ('won','lost')")]
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE 'KXNBA%'")}
    tks = list({r["ticker"] for r in rows})
    ev = defaultdict(list)
    for i in range(0, len(tks), 400):
        ch = tks[i:i + 400]
        for e in db.q("SELECT ticker, side, evaluated_at, odds_at, price, prob, flagged FROM evaluations WHERE ticker IN (%s)" % ",".join("?" * len(ch)), ch):
            ev[(e["ticker"], e["side"])].append(dict(e))
    groups = defaultdict(list)
    for r in rows:
        ca, oa = T(r["created_at"]), T(r["odds_at"])
        age = (ca - oa).total_seconds() / 3600
        r["old"] = "old 3h+" if age >= 3 else "fresh <3h"
        st = T(starts.get(r["ticker"]))
        es = sorted(ev[(r["ticker"], r["side"])], key=lambda e: e["evaluated_at"])
        before = [e for e in es if st and T(e["evaluated_at"]) <= st and e["price"]]
        r["clv"] = (before[-1]["price"] - r["price"]) if before else None
        # same odds read, earlier evaluation: price then
        same = [e for e in es if e["odds_at"] == r["odds_at"] and T(e["evaluated_at"]) < ca and e["price"]]
        r["drop"] = (r["price"] - same[0]["price"]) if same else None
        r["prob_then"] = same[0]["prob"] if same else None
        # later flagged on fresh odds (odds read after first shown, under 3h old at that evaluation)
        fr = [e for e in es if e["flagged"] and T(e["odds_at"]) and T(e["odds_at"]) > ca
              and (T(e["evaluated_at"]) - T(e["odds_at"])).total_seconds() < 3 * 3600 and (not st or T(e["evaluated_at"]) <= st)]
        r["later_fresh"] = bool(fr)
        r["later_price"] = fr[0]["price"] if fr else None
        r["hour"] = ca.astimezone(ET).hour
        r["htip"] = (st - ca).total_seconds() / 3600 if st else None
        r["kind"] = learning.practice_reason(r, cfg) if hasattr(learning, "practice_reason") else ""
    def agg(name, rs):
        if not rs:
            return
        n = len(rs); w = sum(r["result"] == "won" for r in rs)
        pe = sum(r["price"] for r in rs); ae = sum(r["prob"] or 0 for r in rs)
        pnl = sum((r["pnl_dollars"] or 0) / (r["stake"] or 1) for r in rs)
        cl = [r["clv"] for r in rs if r["clv"] is not None]
        P("%-46s n=%4d won=%4d price_exp=%6.1f app_exp=%6.1f pnl=%+7.2f avg=%+5.1fc avgprice=%2.0fc clv=%+.1fc" % (
            name, n, w, pe, ae, pnl, 100 * pnl / n, 100 * pe / n, 100 * sum(cl) / max(1, len(cl))))
    for g in ("fresh <3h", "old 3h+"):
        rs = [r for r in rows if r["old"] == g]
        agg(g, rs)
        for side in ("yes", "no"):
            agg("  side " + side, [r for r in rs if r["side"] == side])
        for s in ("KXNBAPTS", "KXNBAREB", "KXNBAAST", "KXNBA3PT"):
            agg("  " + s, [r for r in rs if r["ticker"].startswith(s)])
        for lo, hi in ((0, .7), (.7, .86), (.86, .93), (.93, 1.01)):
            agg("  price %d-%dc" % (lo * 100, hi * 100), [r for r in rs if lo <= r["price"] < hi])
        for lo, hi in ((0, 12), (12, 16), (16, 19), (19, 24)):
            agg("  shown ET hour %d-%d" % (lo, hi), [r for r in rs if lo <= r["hour"] < hi])
        for lo, hi in ((-99, 2), (2, 6), (6, 12), (12, 99)):
            agg("  hours before tip %d-%d" % (lo, hi), [r for r in rs if r["htip"] is not None and lo <= r["htip"] < hi])
        agg("  later on Bet now with fresh odds", [r for r in rs if r["later_fresh"]])
        agg("  never on fresh odds", [r for r in rs if not r["later_fresh"]])
        dr = [r["drop"] for r in rs if r["drop"] is not None]
        lp = [(r["later_price"] - r["price"]) for r in rs if r["later_price"] is not None]
        P("  price change since same-odds earlier check: n=%d avg %+.1fc; later fresh price vs first: n=%d avg %+.1fc" % (
            len(dr), 100 * sum(dr) / max(1, len(dr)), len(lp), 100 * sum(lp) / max(1, len(lp))))
        kc = defaultdict(list)
        for r in rs:
            kc[r["kind"] or "?"].append(r)
        for k, v in sorted(kc.items(), key=lambda kv: -len(kv[1]))[:8]:
            agg("  kind " + str(k)[:40], v)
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
