"""Temporary study (branch only, not merged): research list from Dec 13. Reads only the
app's own practice picks, market prices, forecasts and Kalshi's public rules, never her bets."""
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime


def _t(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except Exception:
        return None


def _c(pnl, n):
    return 100 * pnl / n if n else 0.0


def _z(wins, n, exp):
    if not n or exp <= 0 or exp >= 1:
        return 0.0
    return (wins - n * exp) / math.sqrt(n * exp * (1 - exp))


def _settled(db):
    rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND pnl_dollars IS NOT NULL
                   AND stake > 0 ORDER BY settled_at""")
    out = []
    for r in rows:
        r = dict(r)
        r["series"] = str(r["ticker"]).split("-", 1)[0]
        r["cps"] = r["pnl_dollars"] / r["stake"]          # dollars per share after fees
        r["fee_ps"] = (r["fee"] or 0)
        r["entry"] = (r["price"] or 0) + r["fee_ps"]
        out.append(r)
    return out


def _line(out, label, rs):
    n = len(rs)
    if not n:
        out(f"  {label:42} n=0")
        return
    w = sum(1 for r in rs if r["result"] == "won")
    exp = sum(r["price"] for r in rs) / n
    pnl = sum(r["cps"] for r in rs)
    out(f"  {label:42} n={n:4}  won {w:4} ({w / n:5.1%}) price said {exp:5.1%}  "
        f"{_c(pnl, n):+6.1f}c/share  z {_z(w, n, exp):+.1f}")


def _kind(r):
    return f"{r['category']}/{r['series']}/{r['side']}"


def sec_stations(db, cfg, out):
    out("=== S1 Settlement stations: Kalshi's rules vs the station the app reads ===")
    want = {c["series"]: c for c in cfg.get("cities", [])}
    for series, c in sorted(want.items()):
        r = db.q("""SELECT * FROM weather_rules WHERE series=? ORDER BY last_seen DESC LIMIT 1""", (series,))
        if not r:
            out(f"  {series}: no rules text saved")
            continue
        r = r[0]
        txt = " ".join(str(r["text"]).split())
        out(f"  {series} app reads {c.get('station')} ({c.get('station_name')}); rules source={r['source']} "
            f"names station={bool(r['station_named'])} first_seen={r['first_seen']} last_seen={r['last_seen']}")
        out(f"    rules: {txt[:420]}")


def sec_bands(rows, out):
    out("=== S6 Entry price bands, practice picks, entry = price + fee per share ===")
    bands = [(0, .5), (.5, .7), (.7, .8), (.8, .86), (.86, .93), (.93, .96), (.96, 1.01)]
    for title, sel in (("all non-weather", lambda r: r["category"] != "weather"),
                       ("non-weather since Dec 5", lambda r: r["category"] != "weather" and str(r["created_at"]) >= "2026-12-05"),
                       ("weather", lambda r: r["category"] == "weather")):
        out(f" -- {title} --")
        for lo, hi in bands:
            _line(out, f"{lo * 100:.0f}-{min(hi, 1) * 100:.0f}c", [r for r in rows if sel(r) and lo <= r["entry"] < hi])


def sec_hourly(db, out):
    rows = db.q("SELECT yes_price, result FROM hourly_practice WHERE result IN ('yes','no') AND yes_price IS NOT NULL")
    if not rows:
        out("  hourly: none")
        return
    bands = [(0, .05), (.05, .5), (.5, .86), (.86, .93), (.93, .96), (.96, .99), (.99, 1.01)]
    fee = lambda p: math.ceil(round(7 * p * (1 - p), 6)) / 100
    out("=== S6b Hourly test, buying the Yes at its price (1 share, after fee) by price ===")
    for lo, hi in bands:
        rs = [r for r in rows if lo <= r["yes_price"] < hi]
        if not rs:
            continue
        n = len(rs)
        w = sum(1 for r in rs if r["result"] == "yes")
        pnl = sum((1 if r["result"] == "yes" else 0) - r["yes_price"] - fee(r["yes_price"]) for r in rs)
        worst = max(r["yes_price"] for r in rs)
        out(f"  {lo * 100:.0f}-{min(hi, 1) * 100:.0f}c  n={n:5} won {w / n:6.1%} avg price "
            f"{sum(r['yes_price'] for r in rs) / n:6.1%}  {_c(pnl, n):+6.2f}c/share  one loss costs ~{worst * 100:.0f}c")


def _bracket(db, ticker):
    r = db.q("""SELECT strike_type, floor, cap FROM ps WHERE ticker=? LIMIT 1""", (ticker,))
    return dict(r[0]) if r else None


def _in(high, b):
    h = round(high)
    st = b["strike_type"]
    if st == "greater":
        return h > b["floor"]
    if st == "less":
        return h < b["cap"]
    return b["floor"] <= h <= b["cap"]


def sec_weather(db, rows, out):
    w = [r for r in rows if r["category"] == "weather"]
    out("=== S3 Weather practice: picks that side with where the price leans vs fight it ===")
    _line(out, "agree (buying the side priced 50c+)", [r for r in w if r["price"] >= .5])
    _line(out, "fight (buying the side priced under 50c)", [r for r in w if r["price"] < .5])
    _line(out, "agree, since Dec 1", [r for r in w if r["price"] >= .5 and str(r["created_at"]) >= "2026-12-01"])
    _line(out, "fight, since Dec 1", [r for r in w if r["price"] < .5 and str(r["created_at"]) >= "2026-12-01"])
    out("=== S2/S4 Ensemble share and spread at pick time vs results ===")
    feats = []
    for r in w:
        b = _bracket(db, r["ticker"])
        if not b:
            continue
        mem = db.q("""SELECT ensemble, high_f, fetched_at FROM fm WHERE city=? AND market_date=?
                      AND fetched_at<=? AND high_f IS NOT NULL ORDER BY fetched_at DESC LIMIT 400""",
                   (r["city"], r["market_date"], r["created_at"]))
        if not mem:
            continue
        last = {}
        for m in mem:
            last.setdefault(m["ensemble"], m["fetched_at"])
        highs = [m["high_f"] for m in mem if m["fetched_at"] == last[m["ensemble"]]]
        gfs = [m["high_f"] for m in mem if m["fetched_at"] == last[m["ensemble"]] and "gfs" in str(m["ensemble"]).lower()]
        if len(highs) < 5:
            continue
        yes_share = sum(1 for h in highs if _in(h, b)) / len(highs)
        side_share = yes_share if r["side"] == "yes" else 1 - yes_share
        g_share = None
        if len(gfs) >= 5:
            gy = sum(1 for h in gfs if _in(h, b)) / len(gfs)
            g_share = gy if r["side"] == "yes" else 1 - gy
        nws = db.q("""SELECT high_f FROM official_forecasts WHERE city=? AND market_date=? AND fetched_at<=?
                      ORDER BY fetched_at DESC LIMIT 1""", (r["city"], r["market_date"], r["created_at"]))
        nws_ok = None
        if nws and nws[0]["high_f"] is not None:
            y = _in(nws[0]["high_f"], b)
            nws_ok = y if r["side"] == "yes" else not y
        feats.append(dict(r=r, share=side_share, g=g_share, sd=statistics.pstdev(highs), nws=nws_ok, n=len(highs)))
    out(f"  weather picks with ensemble data at pick time: {len(feats)} of {len(w)}")
    if feats:
        def brier(get):
            vals = [(get(f) - (1 if f["r"]["result"] == "won" else 0)) ** 2 for f in feats]
            return sum(vals) / len(vals)
        out(f"  accuracy (Brier, lower is better): ensemble share {brier(lambda f: f['share']):.3f}  "
            f"Kalshi price {brier(lambda f: f['r']['price']):.3f}  app {brier(lambda f: f['r']['prob']):.3f}")
        gf = [f for f in feats if f["g"] is not None]
        if gf:
            vals = [(f["g"] - (1 if f["r"]["result"] == "won" else 0)) ** 2 for f in gf]
            pv = [(f["r"]["price"] - (1 if f["r"]["result"] == "won" else 0)) ** 2 for f in gf]
            out(f"  GFS-only share (n={len(gf)}): {sum(vals) / len(vals):.3f} vs Kalshi price {sum(pv) / len(pv):.3f}")
        for lo, hi in ((0, .2), (.2, .4), (.4, .6), (.6, .8), (.8, 1.01)):
            _line(out, f"ensemble share {lo:.0%}-{min(hi, 1):.0%}", [f["r"] for f in feats if lo <= f["share"] < hi])
        _line(out, "ensemble share beats price by 10pt+", [f["r"] for f in feats if f["share"] - f["r"]["price"] >= .10])
        _line(out, "ensemble share below price", [f["r"] for f in feats if f["share"] < f["r"]["price"]])
        sds = sorted(f["sd"] for f in feats)
        t1, t2 = sds[len(sds) // 3], sds[2 * len(sds) // 3]
        out(f"  spread terciles: under {t1:.1f}F, {t1:.1f}-{t2:.1f}F, over {t2:.1f}F")
        _line(out, f"tight spread (<{t1:.1f}F)", [f["r"] for f in feats if f["sd"] < t1])
        _line(out, "middle spread", [f["r"] for f in feats if t1 <= f["sd"] < t2])
        _line(out, f"wide spread (>={t2:.1f}F)", [f["r"] for f in feats if f["sd"] >= t2])
        _line(out, "NWS agrees + ensemble agrees + tight", [f["r"] for f in feats if f["nws"] and f["share"] >= .5 and f["sd"] < t1])
        _line(out, "NWS agrees + ensemble 50%+", [f["r"] for f in feats if f["nws"] and f["share"] >= .5])
        _line(out, "NWS or ensemble disagrees", [f["r"] for f in feats if not (f["nws"] and f["share"] >= .5)])
    out("=== S5 Same-day vs day-ahead weather picks (same-day picks already see the running high) ===")
    same = [r for r in w if str(r["created_at"])[:10] >= str(r["market_date"])[:10]]
    ahead = [r for r in w if str(r["created_at"])[:10] < str(r["market_date"])[:10]]
    _line(out, "picked the day before (UTC date)", ahead)
    _line(out, "picked on the day", same)


def sec_demote(rows, out):
    out("=== S7 Rolling auto-demote: a kind goes to practice when its last N picks are behind after fees ===")
    by = defaultdict(list)
    for r in rows:
        if r["category"] == "weather":
            continue
        by[_kind(r)].append(r)
    for N in (15, 25, 40):
        live_pnl = live_n = all_pnl = all_n = 0
        flips = 0
        for k, rs in by.items():
            live = False  # new kinds prove themselves first
            for i, r in enumerate(rs):
                all_pnl += r["cps"]
                all_n += 1
                if live:
                    live_pnl += r["cps"]
                    live_n += 1
                win = rs[max(0, i - N + 1):i + 1]
                if len(win) >= N:
                    now = sum(x["cps"] for x in win) > 0
                    if now != live:
                        flips += 1
                    live = now
        out(f"  N={N:2}: picks it would have let through {live_n:5} at {_c(live_pnl, live_n):+5.1f}c/share "
            f"(${live_pnl:+.2f} at 1 share); all {all_n} at {_c(all_pnl, all_n):+5.1f}c; switches {flips}")


def sec_weeks(rows, out):
    out("=== S11 Week by week per kind (40+ picks): steady or one good week? ===")
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        d = _t(r["created_at"])
        if not d:
            continue
        wk = d.strftime("%G-W%V")
        by[_kind(r)][wk].append(r["cps"])
    for k in sorted(by, key=lambda k: -sum(len(v) for v in by[k].values())):
        weeks = by[k]
        n = sum(len(v) for v in weeks.values())
        if n < 40:
            continue
        sums = {w: sum(v) for w, v in weeks.items()}
        tot = sum(sums.values())
        pos = sum(1 for s in sums.values() if s > 0)
        best = max(sums.values())
        cells = " ".join(f"{w[-3:]}:{_c(sums[w], len(weeks[w])):+.0f}c/{len(weeks[w])}" for w in sorted(weeks))
        share = f"best week {100 * best / tot:.0f}% of total" if tot > 0 else "behind overall"
        out(f"  {k:34} n={n:4} {_c(tot, n):+5.1f}c  weeks up {pos}/{len(sums)}  {share}")
        out(f"      {cells}")


def sec_paths(db, rows, out):
    out("=== S13/S8 Price paths after the pick (from saved Kalshi prices) ===")
    have = 0
    sub = defaultdict(list)
    res = defaultdict(lambda: [0, 0.0, 0])
    stop = defaultdict(lambda: [0, 0.0])
    tk = defaultdict(lambda: [0.0, 0.0, 0.0])
    for r in rows:
        snaps = db.q("""SELECT fetched_at, yes_bid, yes_ask, no_bid, no_ask FROM ps
                        WHERE ticker=? AND fetched_at>? AND fetched_at<=? ORDER BY fetched_at""",
                     (r["ticker"], r["created_at"], r["settled_at"] or "9999"))
        if len(snaps) < 2:
            continue
        have += 1
        sub[("weather" if r["category"] == "weather" else "props/games")].append(r)
        side = r["side"]
        asks = [s[f"{side}_ask"] for s in snaps if s[f"{side}_ask"] is not None]
        bids = [s[f"{side}_bid"] for s in snaps if s[f"{side}_bid"] is not None]
        won = r["result"] == "won"
        p = r["price"]
        grp = "weather" if r["category"] == "weather" else "props/games"
        for d in (1, 2, 3, 5):
            target = round(p - d / 100, 2)
            filled = any(a <= target + 1e-9 for a in asks)
            k = (grp, d)
            res[k][2] += 1
            if filled:  # resting buy at target, no maker fee on most markets
                res[k][0] += 1
                res[k][1] += (1 if won else 0) - target
                tk[k][0] += r["cps"]
                tk[k][2] += r["fee_ps"]
            else:
                tk[k][1] += r["cps"]
        # stop-loss: sell the first time the bid falls under 10c; take-profit at 95c+
        for name, hit in (("cut under 10c", lambda b: b < .10), ("sell at 95c+", lambda b: b >= .95)):
            first = next((b for b in bids if hit(b)), None)
            if first is None:
                continue
            fee = math.ceil(round(7 * first * (1 - first), 6)) / 100
            held = (1 if won else 0)
            k = (grp, name)
            stop[k][0] += 1
            stop[k][1] += (first - fee) - held
    out(f"  picks with saved prices after the pick: {have}")
    for grp in ("props/games", "weather"):
        base = [r for r in rows if (r["category"] == "weather") == (grp == "weather")]
        tak = sum(r["cps"] for r in base)
        out(f"  {grp}: taking the price as the app did: {_c(tak, len(base)):+.1f}c/share over {len(base)}")
        sb = sub[grp]
        if sb:
            w = sum(1 for r in sb if r["result"] == "won")
            out(f"    same picks that have saved prices, taking the price: {_c(sum(r['cps'] for r in sb), len(sb)):+.1f}c/share "
                f"over {len(sb)}, won {w}, avg taker fee {100 * sum(r['fee_ps'] for r in sb) / len(sb):.2f}c/share, "
                f"dates {min(str(r['created_at'])[:10] for r in sb)} to {max(str(r['created_at'])[:10] for r in sb)}")
        for d in (1, 2, 3, 5):
            f, pnl, n = res[(grp, d)]
            if n:
                a, b, fe = tk[(grp, d)]
                out(f"    resting order {d}c under the price: filled {f} of {n} ({f / n:.0%}); "
                    f"filled ones {_c(pnl, f):+.1f}c/share (no fee) vs {_c(a, f):+.1f}c taking those same picks "
                    f"(fee {100 * fe / max(f, 1):.2f}c); missed ones {_c(b, n - f):+.1f}c taking; "
                    f"limit plan total {100 * pnl:+.0f}c vs taking all {100 * (a + b):+.0f}c (per share)")
        for name in ("cut under 10c", "sell at 95c+"):
            n, diff = stop[(grp, name)]
            if n:
                out(f"    {name}: happened {n} times; vs holding {diff:+.2f} dollars at 1 share ({_c(diff, n):+.1f}c each)")


def sec_poly(out):
    out("=== S10 Polymarket: gamma's best bid/ask vs the live order book ===")
    try:
        from .http import Http
        from datetime import timezone, timedelta
        h = Http("kalshi-weather-study", timeout=20)
        now = datetime.now(timezone.utc)
        ev = h.get_json("https://gamma-api.polymarket.com/events", params={
            "series_id": "10345", "closed": "false", "limit": 40,
            "end_date_min": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_date_max": (now + timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")}) or []
        diffs, same, n = [], 0, 0
        for e in ev:
            for m in e.get("markets") or []:
                if n >= 40 or m.get("closed") or not m.get("sportsMarketType"):
                    continue
                toks = m.get("clobTokenIds")
                toks = json.loads(toks) if isinstance(toks, str) else toks
                if not toks or m.get("bestBid") is None:
                    continue
                book = h.get_json("https://clob.polymarket.com/book", params={"token_id": toks[0]}) or {}
                bids = [float(b["price"]) for b in book.get("bids") or []]
                asks = [float(a["price"]) for a in book.get("asks") or []]
                if not bids or not asks:
                    continue
                n += 1
                gb, ga = float(m["bestBid"]), float(m["bestAsk"])
                d = max(abs(gb - max(bids)), abs(ga - min(asks)))
                diffs.append(d)
                same += d < 0.005
        if n:
            diffs.sort()
            out(f"  markets compared: {n}; same best bid and ask: {same}; median gap {diffs[n // 2] * 100:.1f}c; "
                f"largest {diffs[-1] * 100:.1f}c; gaps of 2c+: {sum(1 for d in diffs if d >= .02)}")
        else:
            out("  no open NBA prop markets with books right now")
    except Exception as e:
        out(f"  poly compare failed: {e}")


def run_study(db, cfg, out=print):
    out("##### STUDY Dec 13 (branch only) #####")
    rows = _settled(db)
    out(f"settled practice picks: {len(rows)}")
    try:
        db.x("""CREATE TEMP TABLE ps AS SELECT fetched_at, ticker, strike_type, floor, cap, yes_bid, yes_ask,
                no_bid, no_ask FROM market_snapshots WHERE ticker IN (SELECT ticker FROM picks)""")
        db.x("CREATE INDEX temp.ps_t ON ps (ticker, fetched_at)")
        db.x("""CREATE TEMP TABLE fm AS SELECT city, market_date, fetched_at, ensemble, high_f FROM forecast_members
                WHERE market_date IN (SELECT DISTINCT market_date FROM picks WHERE category='weather')""")
        db.x("CREATE INDEX temp.fm_i ON fm (city, market_date, fetched_at)")
        out(f"saved price rows for pick markets: {db.q('SELECT COUNT(*) n FROM ps')[0]['n']}")
    except Exception as e:
        out(f"  temp table failed: {e}")
    for f in (lambda: sec_paths(db, rows, out),):
        try:
            f()
        except Exception as e:
            out(f"  section failed: {type(e).__name__}: {e}")
    out("##### END STUDY #####")
