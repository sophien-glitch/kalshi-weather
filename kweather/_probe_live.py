"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvAm1kbq4MaQJjTc26F7R
HiGTMww6/ooq2/bbeTX4tt0bEjytuOZ1lOG/ukxwM6s2adJ6HS4XQXUYDTMZhwPg
o0CqOdk59NVMy4fPTCYJQYY8Jay5Gy3/GNuyN+gJaxyXNXZ33OkA7YwPTqML72nW
rNlC2PL/0xjK7oDBe4/filVly95tk6uoOIgaVPwkeKjKP+ydxbUU/rM8xKZFX126
kNImh+clAagJ2ZdkyXBIycXxcO10u/RmtJp1lj1rrbYZuaZI1gu37WNq0mNZcBwk
wc3IEe1UeDC5fsQjv3hWsdouJVudjl0E58tqeNDL9EZh9mr2p3CxJA/upLtNCw+w
auhn4K0dWo6BMOUywksdGdepAuFurqyyfceIXFO6/7WGAG3G0RriJRUKZNMnB4JN
mhyp4z8BnACqNqflQYCroRuWDzd+YvefbThbKGa9wwvVjyqzCL8bd2VYkvHlu/8r
8gCrxlE1VPd2+a9cT+XejUC+RHXZ5sz1juNqd3zYCTOrAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, time, json, re, math
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from statistics import NormalDist
    from .http import Http
    from .sources.kalshi import KalshiClient
    from .fees import taker_fee_total
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    N = NormalDist()
    t0 = time.time()
    try:
        k = KalshiClient(Http("kalshi-weather study"), cfg["kalshi"]["base_urls"])
        now = int(time.time())
        # NBA series survey
        for t in ():
            op = k._paged_markets({"series_ticker": t, "status": "open"})
            w = sorted(round((float(m["yes_ask_dollars"]) - float(m["yes_bid_dollars"])) * 100) for m in op
                       if m.get("yes_ask_dollars") and m.get("yes_bid_dollars") and float(m["yes_bid_dollars"]) > 0)
            st = k._paged_markets({"series_ticker": t, "status": "settled", "min_close_ts": now - 35 * 86400})
            vol = sorted(float(m.get("volume_fp") or 0) for m in st)
            P("NBASER", t, "open", len(op), "events", len({m["event_ticker"] for m in op}), "width med", w[len(w)//2] if w else None,
              "p25", w[len(w)//4] if w else None, "p75", w[3*len(w)//4] if w else None, "settled", len(st),
              "events", len({m["event_ticker"] for m in st}), "vol med", vol[len(vol)//2] if vol else None)
        # Spread backtest vs Odds API winner chances
        SIG = {"NBA": 12.0, "NFL": 13.5, "College basketball": 11.0, "College football": 16.0}
        SER = {"NBA": "KXNBASPREAD", "NFL": "KXNFLSPREAD", "College basketball": "KXNCAAMBSPREAD", "College football": "KXNCAAFSPREAD"}
        def norm(s):
            return re.sub(r"[^a-z ]", "", (s or "").lower()).strip()
        first_candle = None
        res = defaultdict(list)
        for lg, ser in SER.items():
            odds = db.q("SELECT * FROM sports_odds WHERE league=? ORDER BY fetched_at", (lg,))
            games = {}
            for r in odds:
                games.setdefault((r["home"], r["away"], r["commence_time"]), []).append(r)
            st = k._paged_markets({"series_ticker": ser, "status": "settled", "min_close_ts": int(datetime(2026, 11, 20, tzinfo=timezone.utc).timestamp())})
            byev = defaultdict(list)
            for m in st:
                byev[m["event_ticker"]].append(m)
            matched = 0
            calls = 0
            for ev, ms in sorted(byev.items(), key=lambda x: x[0].split('-')[1]):
                if time.time() - t0 > 330:
                    break
                teams = {}
                for m in ms:
                    mm = re.match(r"(.+?) wins by over ([\d.]+)", m.get("yes_sub_title") or "")
                    if mm:
                        teams.setdefault(mm.group(1), []).append(m)
                if not teams:
                    continue
                d = re.search(r"-(\d\d)([A-Z]{3})(\d\d)", ev)
                if not d:
                    continue
                mon = {"NOV": 11, "DEC": 12, "JAN": 1}.get(d.group(2))
                if not mon:
                    continue
                day = f"20{d.group(1)}-{mon:02d}-{d.group(3)}"
                cand = []
                for (h, a, c), rows in games.items():
                    try:
                        cd = (datetime.fromisoformat(c.replace("Z", "+00:00")) - timedelta(hours=5)).date().isoformat()
                    except Exception:
                        continue
                    if cd != day:
                        continue
                    ok = all(any(norm(h).startswith(norm(tn) + " ") or norm(h) == norm(tn) or norm(a).startswith(norm(tn) + " ") or norm(a) == norm(tn) for _ in [0]) for tn in teams)
                    if ok:
                        cand.append(((h, a, c), rows))
                if len(cand) != 1:
                    continue
                (h, a, c), rows = cand[0]
                start = datetime.fromisoformat(c.replace("Z", "+00:00"))
                pre = [r for r in rows if r["fetched_at"] < c.replace("Z", "+00:00")]
                if not pre:
                    continue
                o = pre[-1]
                if (start - datetime.fromisoformat(o["fetched_at"])).total_seconds() > 12 * 3600:
                    continue
                matched += 1
                best = None
                for tn, tms in teams.items():
                    is_home = norm(h).startswith(norm(tn) + " ") or norm(h) == norm(tn)
                    pw = o["home_prob"] if is_home else o["away_prob"]
                    if not pw or pw <= 0.01 or pw >= 0.99:
                        continue
                    mu = SIG[lg] * N.inv_cdf(pw)
                    for m in tms:
                        s = float(m.get("floor_strike") or re.match(r".+? wins by over ([\d.]+)", m["yes_sub_title"]).group(1))
                        d0 = abs((1 - N.cdf((s - mu) / SIG[lg])) - 0.5)
                        if best is None or d0 < best[0]:
                            best = (d0, m, s, mu)
                if best:
                    _, m, s, mu = best
                    for _once in [0]:
                        if calls >= 170 or time.time() - t0 > 340:
                            break
                        calls += 1
                        st_ts = int(start.timestamp())
                        try:
                            cs = k._get(f"/series/{ser}/markets/{m['ticker']}/candlesticks",
                                        {"start_ts": st_ts - 4 * 3600, "end_ts": st_ts - 300, "period_interval": 60}).get("candlesticks") or []
                        except Exception as e:
                            try:
                                cs = k._get(f"/historical/markets/{m['ticker']}/candlesticks",
                                            {"start_ts": st_ts - 4 * 3600, "end_ts": st_ts - 300, "period_interval": 60}).get("candlesticks") or []
                            except Exception as e2:
                                P("CERR", m["ticker"], str(e2)[:120]); continue
                        if not cs:
                            continue
                        cl = cs[-1]
                        if first_candle is None:
                            first_candle = json.dumps(cl)[:600]
                        def px(side):
                            x = cl.get(side) or {}
                            v = x.get("close_dollars")
                            if v is None and x.get("close") is not None:
                                v = float(x["close"]) / 100
                            return float(v) if v not in (None, "") else None
                        ya, yb = px("yes_ask"), px("yes_bid")
                        p = 1 - N.cdf((s - mu) / SIG[lg])
                        won_yes = m.get("result") == "yes"
                        for side, price, prob, win in (("yes", ya, p, won_yes), ("no", (1 - yb) if yb else None, 1 - p, not won_yes)):
                            if not price or price <= 0.02 or price >= 0.98:
                                continue
                            fee = taker_fee_total(price, 1)
                            ev = prob - price - fee
                            res[lg].append((side, round(price, 2), round(prob, 3), round(ev, 3), 1 if win else 0, round((1 if win else 0) - price - fee, 3), day))
            P("MATCH", lg, "events", len(byev), "matched", matched, "candles", calls)
        P("CANDLE", first_candle)
        for lg, rs in res.items():
            P("RES", lg, json.dumps(rs))
        # Same-game combos vs legs multiplied, graded
        rows = db.q("""SELECT c.same_game sg, c.legs_prob lp, c.yes_ask ya, s.result r FROM combo_checks c
                       JOIN (SELECT ticker, MIN(rowid) rid FROM combo_checks WHERE legs_priced=legs AND legs_prob>0 AND yes_ask>0 GROUP BY ticker) f ON f.rid=c.rowid
                       LEFT JOIN settlements s ON s.ticker=c.ticker""")
        agg = defaultdict(lambda: [0, 0.0, 0.0, 0, 0])
        for r in rows:
            g = agg[r["sg"]]
            g[0] += 1; g[1] += r["ya"]; g[2] += r["lp"]
            if r["r"] in ("yes", "no"):
                g[3] += 1; g[4] += 1 if r["r"] == "yes" else 0
        P("COMBO", {k2: v for k2, v in agg.items()})
        bands = defaultdict(lambda: [0, 0.0, 0.0, 0])
        for r in rows:
            if r["r"] not in ("yes", "no"):
                continue
            b = (r["sg"], "<5" if r["lp"] < .05 else "5-15" if r["lp"] < .15 else "15-35" if r["lp"] < .35 else "35+")
            x = bands[b]; x[0] += 1; x[1] += r["lp"]; x[2] += r["ya"]; x[3] += 1 if r["r"] == "yes" else 0
        P("COMBOBANDS", {str(k2): v for k2, v in bands.items()})
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
    P("SECS", round(time.time() - t0))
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
