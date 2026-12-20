"""TEMP probe (deleted after): odds-read timing study, encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxC5ueBqT7010N1Qbp2RZ
Qe7JH+uDJvlqpaxK6W7JBwQMrdowg3woX+RoD8zoV2jXMylpc+qp1DLeqq02F1Yb
QlbgxG/iG0hZ7G+eTXaa5Wu+aLnyYecafFToOEtzf0Dm+v0YVzT4EzDtQiErLKbw
86hlFdZd2RjpKC/BP7zm1xirITLrPE+jTkfzj8W9zbu1KvLeILo4LmvxNqjsJWrQ
n4GxFKdvFbOluKPG9csvihzq5x8vsv9FIOTT3rZpeQN4w5vLJqy5D7ZxvhYnfjju
FIq5wtvc96dpr5jIdSZOfH9/O/DKQy0EYLcdDio1Ju6WDm/uO19NHaqbQnkERoS0
53f5sUUgoWe7Gk/Znp9SeS9X2BUK57uBadL5UooSMx8TTsdtO3v8EHNsZXu4g43j
R/b9T6tpz7P1NGAZsekOr6a7mbEK2wmrRHkvl/kBGQNQ8Xtw2VDVfJ/s0iJIPMmi
UdsSHKptiGxdALbYFwHBKrT63Y797yIVDIv4k1YwPOwHAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    from collections import defaultdict
    from datetime import datetime, timedelta, timezone
    from . import closing
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def T(s):
        if not s:
            return None
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    ET = timezone(timedelta(hours=-5))
    # 1. reads per ET day and game-start slots per read
    try:
        rows = db.q("SELECT league, fetched_at, COUNT(DISTINCT start) g, COUNT(*) n FROM props_lines WHERE fetched_at >= '2026-11-25' GROUP BY league, fetched_at")
        d = defaultdict(lambda: [0, 0, 0])
        for r in rows:
            k = (r["league"], T(r["fetched_at"]).astimezone(ET).strftime("%m-%d"))
            d[k][0] += 1; d[k][1] += r["g"]; d[k][2] += r["n"]
        for k in sorted(d, key=lambda k: (k[0], k[1])):
            P("1", k[0], k[1], "reads", d[k][0], "startslots", d[k][1], "lines", d[k][2])
        times = defaultdict(list)
        for r in rows:
            t = T(r["fetched_at"]).astimezone(ET)
            if t.strftime("%m-%d") >= "12-15":
                times[(r["league"], t.strftime("%m-%d"))].append(t.strftime("%H:%M"))
        for k in sorted(times):
            P("1t", k, sorted(times[k]))
    except Exception as e:
        P("1 ERR", e)
    # 2. how much the sportsbook chance moves between consecutive reads (NBA, same player/stat/line/game)
    try:
        rows = db.q("SELECT fetched_at, player, stat, line, p_over, start FROM props_lines WHERE league='NBA' AND fetched_at >= '2026-12-01'")
        seq = defaultdict(list)
        for r in rows:
            if r["p_over"] is None:
                continue
            seq[(r["player"], r["stat"], r["line"], r["start"])].append((r["fetched_at"], float(r["p_over"])))
        b = defaultdict(list)
        tip = defaultdict(list)
        for k, v in seq.items():
            v.sort()
            st = T(k[3])
            for (t0, p0), (t1, p1) in zip(v, v[1:]):
                h = (T(t1) - T(t0)).total_seconds() / 3600
                if h <= 0:
                    continue
                key = "<2h" if h < 2 else "2-4h" if h < 4 else "4-8h" if h < 8 else "8-16h" if h < 16 else "16h+"
                b[key].append(abs(p1 - p0))
                if st:
                    left = (st - T(t1)).total_seconds() / 3600
                    kk = "last read <2h before tip" if 0 <= left < 2 else "2-6h before" if 2 <= left < 6 else "6h+ before" if left >= 6 else "after tip"
                    tip[kk].append(abs(p1 - p0))
        def sm(name, xs):
            if not xs:
                return
            xs = sorted(xs); n = len(xs)
            P("2", name, "n", n, "median_pts %.1f" % (100 * xs[n // 2]), "mean_pts %.1f" % (100 * sum(xs) / n),
              "moved3+ %.0f%%" % (100 * sum(x >= 0.03 for x in xs) / n), "moved5+ %.0f%%" % (100 * sum(x >= 0.05 for x in xs) / n),
              "moved10+ %.0f%%" % (100 * sum(x >= 0.10 for x in xs) / n))
        for k in ("<2h", "2-4h", "4-8h", "8-16h", "16h+"):
            sm("gap " + k, b[k])
        for k in ("6h+ before", "2-6h before", "last read <2h before tip", "after tip"):
            sm("when " + k, tip[k])
    except Exception as e:
        P("2 ERR", e)
    # 3. NBA prop picks by odds age when first shown, 1 share after fees
    try:
        rows = [dict(r) for r in db.q("SELECT * FROM picks WHERE category='props' AND ticker LIKE 'KXNBA%' AND odds_at IS NOT NULL AND market_date >= '2026-11-20'")]
        P("3 rows", len(rows))
        def agg(name, rs):
            rs = [r for r in rs if r["result"] in ("won", "lost")]
            if not rs:
                P("3", name, "n 0"); return
            n = len(rs); w = sum(r["result"] == "won" for r in rs)
            exp = sum(r["prob"] or 0 for r in rs); mk = sum(r["price"] or 0 for r in rs)
            pnl = sum((r["pnl_dollars"] or 0) / (r["stake"] or 1) for r in rs)
            P("3 %-34s n=%4d won=%4d app_exp=%6.1f price_exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, n, w, exp, mk, pnl, 100 * pnl / n))
        bk = defaultdict(list); bk2 = defaultdict(list)
        for r in rows:
            a = (T(r["created_at"]) - T(r["odds_at"])).total_seconds() / 3600
            key = "0-1h" if a < 1 else "1-2h" if a < 2 else "2-3h" if a < 3 else "3-5h" if a < 5 else "5-8h" if a < 8 else "8h+"
            bk[key].append(r)
            if a < 3 and not closing.practice_only(dict(r, created_at=r["created_at"]), cfg):
                bk2[key].append(r)
        for k in ("0-1h", "1-2h", "2-3h", "3-5h", "5-8h", "8h+"):
            agg("all, odds age " + k, bk[k])
        for k in ("0-1h", "1-2h", "2-3h"):
            agg("Bet now kinds, odds age " + k, bk2[k])
        # 4. Bet now kinds: did fresher odds before tip-off exist? hours off Bet now before tip
        bn = [r for k in ("0-1h", "1-2h", "2-3h") for r in bk2[k]]
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE 'KXNBA%'")}
        tks = list({r["ticker"] for r in bn})
        ev = defaultdict(list)
        for i in range(0, len(tks), 400):
            ch = tks[i:i + 400]
            for e in db.q("SELECT ticker, side, evaluated_at, odds_at, price, flagged FROM evaluations WHERE ticker IN (%s) AND odds_at IS NOT NULL" % ",".join("?" * len(ch)), ch):
                ev[(e["ticker"], e["side"])].append(e)
        res = defaultdict(list); hrs = defaultdict(list)
        for r in bn:
            st = T(starts.get(r["ticker"]))
            if not st:
                continue
            per = "Dec 19+" if r["market_date"] >= "2026-12-19" else "Dec 15-18" if r["market_date"] >= "2026-12-15" else "Nov 20-Dec 14"
            es = [e for e in ev[(r["ticker"], r["side"])] if T(e["evaluated_at"]) <= st]
            if not es:
                continue
            last_odds = max(T(e["odds_at"]) for e in es)
            off = (st - last_odds).total_seconds() / 3600 - 3
            # price change from first shown to the last price before tip
            lastp = max(es, key=lambda e: e["evaluated_at"])["price"]
            g = "stale before tip" if off > 0 else "fresh at tip"
            res[(per, g)].append(r); hrs[(per, g)].append((max(off, 0), (lastp or 0) - (r["price"] or 0)))
        for k in sorted(res):
            hs = sorted(x[0] for x in hrs[k]); n = len(hs)
            dp = [x[1] for x in hrs[k]]
            P("4", k, "picks", n, "median_hours_off %.1f" % (hs[n // 2] if n else 0), "avg_price_move_to_tip %+.1fc" % (100 * sum(dp) / max(1, n)))
            agg("%s %s" % k, res[k])
    except Exception as e:
        import traceback
        P("3/4 ERR", traceback.format_exc()[-800:])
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
