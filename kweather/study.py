"""Temporary study (Dec 14, branch only, not merged): which practice-only kinds could earn a way
back to Bet now? Reads only the app's own practice picks, saved prices, forecasts and box scores,
never her bets. Prints practice results at 1 share after Kalshi's fee."""
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone


def _t(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _fee(p):
    return math.ceil(round(7 * p * (1 - p), 6)) / 100


def _pnl(r):
    p = float(r["price"])
    return (1 - p if r["result"] == "won" else -p) - _fee(p)


def run_study(db, cfg, out=print):
    out("##### STUDY Dec 14 practice-only kinds (branch only) #####")
    for name, fn in (("history", _history), ("labels", _labels)):
        try:
            fn(db, cfg, out)
        except Exception as e:
            out(f"  {name} failed: {type(e).__name__}: {e}")
    out("##### END STUDY #####")


def _line(out, label, rows, extra=""):
    if not rows:
        return
    n = len(rows)
    w = sum(r["result"] == "won" for r in rows)
    pn = [_pnl(r) for r in rows]
    avg = sum(pn) / n * 100
    imp = sum(float(r["price"]) for r in rows) / n
    sd = (sum((x * 100 - avg) ** 2 for x in pn) / max(1, n - 1)) ** 0.5
    z = avg / (sd / math.sqrt(n)) if sd and n > 1 else 0
    half = sorted(rows, key=lambda r: r["created_at"])
    a, b = half[: n // 2], half[n // 2:]
    ha = sum(_pnl(r) for r in a) / max(1, len(a)) * 100
    hb = sum(_pnl(r) for r in b) / max(1, len(b)) * 100
    out(f"  {label:44} n {n:4} won {w:4} ({w / n:.0%} vs price {imp:.0%}) {avg:+5.1f}c z {z:+.1f} "
        f"halves {ha:+.1f}/{hb:+.1f}{extra}")


def _settled(db, where, args=()):
    return db.q(f"""SELECT * FROM picks WHERE result IN ('won','lost') AND created_at>='2026-11-20'
                    AND {where}""", args)


def _band(p, edges):
    for lo, hi in edges:
        if lo <= p < hi:
            return f"{int(lo * 100)}-{int(hi * 100)}c"
    return "other"


def _weather(db, cfg, out):
    out("== Weather daily highs (practice, since Nov 20) ==")
    rows = _settled(db, "category='weather'")
    _line(out, "all weather", rows)
    by = defaultdict(list)
    for r in rows:
        by[r["city"]].append(r)
    for c, rs in sorted(by.items()):
        _line(out, f"city {c}", rs)
    by = defaultdict(list)
    for r in rows:
        by[r["side"]].append(r)
    for k, rs in sorted(by.items()):
        _line(out, f"side {k}", rs)
    edges = [(0, .15), (.15, .35), (.35, .65), (.65, .85), (.85, .93), (.93, 1.01)]
    by = defaultdict(list)
    for r in rows:
        by[_band(float(r["price"]), edges)].append(r)
    for k, rs in sorted(by.items()):
        _line(out, f"price {k}", rs)
    # Lead time: when the pick was first logged against the market's day (Eastern).
    by = defaultdict(list)
    for r in rows:
        t = _t(r["created_at"])
        if not t or not r["market_date"]:
            continue
        et = (t - timedelta(hours=5)).date().isoformat()
        h = (t - timedelta(hours=5)).hour
        k = ("day before or earlier" if et < r["market_date"] else
             f"same day {'before 10 AM' if h < 10 else '10 AM-2 PM' if h < 14 else 'after 2 PM'}")
        by[k].append(r)
    for k, rs in sorted(by.items()):
        _line(out, f"logged {k}", rs)
    by = defaultdict(list)
    for r in rows:
        by[_band(float(r["prob"]), [(0, .5), (.5, .7), (.7, .85), (.85, 1.01)])].append(r)
    for k, rs in sorted(by.items()):
        _line(out, f"app said {k}", rs)
    by = defaultdict(list)
    for r in rows:
        by[_band(float(r["ev_cents"]) / 100, [(0, .05), (.05, .10), (.10, .20), (.20, 1)])].append(r)
    for k, rs in sorted(by.items()):
        _line(out, f"claimed edge {k}", rs)
    cs = db.q("""SELECT DISTINCT category, substr(ticker,1,instr(ticker,'-')-1) s FROM market_snapshots
                 WHERE category='weather' AND fetched_at>='2026-12-10' LIMIT 40""")
    out("  weather series seen in snapshots since Dec 10: " + ", ".join(sorted({r["s"] for r in cs})))


def _forecast_miss(db, cfg, out):
    out("== Forecast misses: official high minus last forecast the evening before (°F) ==")
    highs = {}
    for r in db.q("""SELECT city, market_date, settled_value FROM picks WHERE category='weather'
                     AND settled_value IS NOT NULL AND market_date>='2026-11-15'"""):
        try:
            highs[(r["city"], r["market_date"])] = float(r["settled_value"])
        except (TypeError, ValueError):
            pass
    miss = defaultdict(list)
    for (city, d), hi in highs.items():
        evening = (datetime.fromisoformat(d) + timedelta(hours=1)).replace(tzinfo=timezone.utc).isoformat()
        rows = db.q("""SELECT source, model, high_f, fetched_at FROM point_forecasts WHERE city=? AND market_date=?
                       AND fetched_at<=? ORDER BY fetched_at""", (city, d, evening))
        last = {}
        for r in rows:
            if r["high_f"] is not None:
                last[(r["source"], r["model"])] = r["high_f"]
        for k, v in last.items():
            miss[(city, f"{k[0]}/{k[1]}")].append(hi - v)
    for (city, src), m in sorted(miss.items()):
        if len(m) < 5:
            continue
        mean = sum(m) / len(m)
        sd = (sum((x - mean) ** 2 for x in m) / max(1, len(m) - 1)) ** 0.5
        mae = sum(abs(x) for x in m) / len(m)
        out(f"  {city:11} {src:28} days {len(m):3} mean {mean:+.2f} sd {sd:.2f} avg miss {mae:.2f}")


def _hourly(db, cfg, out):
    out("== Hourly temperature practice (buy the favorite 30 min before the hour) ==")
    try:
        rows = db.q("SELECT * FROM hourly_practice WHERE result IN ('yes','no')")
    except Exception:
        rows = []
    by = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        p = r["yes_price"]
        if p is None:
            continue
        side = "yes" if p >= 0.5 else "no"
        cost = min(0.99, (p if side == "yes" else 1 - p) + 0.01)
        won = r["result"] == side
        pn = (1 - cost if won else -cost) - _fee(cost)
        b = _band(p, [(0, .05), (.05, .15), (.15, .35), (.35, .65), (.65, .85), (.85, .95), (.95, 1.01)])
        x = by[(r["series"], b)]
        x[0] += 1
        x[1] += won
        x[2] += pn
    tot = defaultdict(lambda: [0, 0, 0.0])
    for (s, b), x in sorted(by.items()):
        out(f"  {s:13} yes {b:8} n {x[0]:4} won {x[1]:4} {x[2] / x[0] * 100:+.1f}c")
        t = tot[b]
        t[0] += x[0]
        t[1] += x[1]
        t[2] += x[2]
    for b, x in sorted(tot.items()):
        out(f"  ALL           yes {b:8} n {x[0]:4} won {x[1]:4} {x[2] / x[0] * 100:+.1f}c")


def _starts(db):
    return {r["ticker"]: _t(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}


def _hours_before(r, starts):
    s = starts.get(r["ticker"])
    t = _t(r["created_at"])
    if not s or not t:
        return None
    return (s - t).total_seconds() / 3600


def _props(db, cfg, out):
    out("== Practice-only prop kinds: splits (since Nov 20) ==")
    starts = _starts(db)
    kinds = [("NBA rebounds No", "ticker LIKE 'KXNBAREB-%' AND side='no'"),
             ("NBA assists No", "ticker LIKE 'KXNBAAST-%' AND side='no'"),
             ("NFL catches No", "ticker LIKE 'KXNFLREC-%' AND side='no'"),
             ("NBA points No", "ticker LIKE 'KXNBAPTS-%' AND side='no'"),
             ("NBA rebounds Yes", "ticker LIKE 'KXNBAREB-%' AND side='yes'"),
             ("NBA assists Yes", "ticker LIKE 'KXNBAAST-%' AND side='yes'"),
             ("NFL rec yards Yes", "ticker LIKE 'KXNFLRECYDS-%' AND side='yes'"),
             ("NFL rush yards Yes", "ticker LIKE 'KXNFLRSHYDS-%' AND side='yes'"),
             ("NFL pass yards Yes", "ticker LIKE 'KXNFLPASSYDS-%' AND side='yes'"),
             ("NFL catches Yes", "ticker LIKE 'KXNFLREC-%' AND side='yes'"),
             ("93c+ after fee, any prop/game", "category IN ('props','sports') AND price+fee>=0.93")]
    pe = [(0, .4), (.4, .6), (.6, .7), (.7, .8), (.8, .86), (.86, .93), (.93, 1.01)]
    for name, where in kinds:
        rows = _settled(db, where)
        if not rows:
            continue
        out(f" -- {name}")
        _line(out, "all", rows)
        _line(out, "since Dec 5", [r for r in rows if r["created_at"] >= "2026-12-05"])
        by = defaultdict(list)
        for r in rows:
            by[_band(float(r["price"]), pe)].append(r)
        for k, rs in sorted(by.items()):
            if len(rs) >= 15:
                _line(out, f"price {k}", rs)
        by = defaultdict(list)
        for r in rows:
            h = _hours_before(r, starts)
            k = ("unknown start" if h is None else "after start" if h < 0 else "0-2h" if h < 2 else
                 "2-6h" if h < 6 else "6-12h" if h < 12 else "12-24h" if h < 24 else "24h+")
            by[k].append(r)
        for k, rs in sorted(by.items()):
            if len(rs) >= 15:
                _line(out, f"logged {k} before start", rs)
        by = defaultdict(list)
        for r in rows:
            by[_band(float(r["ev_cents"]) / 100, [(0, .04), (.04, .08), (.08, .15), (.15, 1)])].append(r)
        for k, rs in sorted(by.items()):
            if len(rs) >= 15:
                _line(out, f"claimed edge {k}", rs)
        by = defaultdict(list)
        for r in rows:
            tail = (r["ticker"] or "").rsplit("-", 1)[-1]
            try:
                L = float(tail)
            except ValueError:
                continue
            by["line low" if L <= 4 else "line mid" if L <= 9 else "line high"].append(r)
        if "NBA" in name or "catches" in name:
            for k, rs in sorted(by.items()):
                if len(rs) >= 15:
                    _line(out, k, rs)


def _history(db, cfg, out):
    out("== Props by how many past games the app had for the player ==")
    rows = _settled(db, "category='props'")
    cache = {}
    by = defaultdict(list)
    from .sources.sgo import norm_name
    for r in rows:
        lab = (r["label"] or "").split(":")[0].strip()
        if not lab:
            continue
        lg = "NBA" if r["ticker"].startswith("KXNBA") else "NFL" if r["ticker"].startswith("KXNFL") else None
        if not lg:
            continue
        key = (lg, norm_name(lab), r["created_at"][:10])
        if key not in cache:
            c = db.q("""SELECT COUNT(*) n FROM player_games WHERE league=? AND norm=?
                        AND replace(game_date,'-','')<? AND played=1""", (lg, key[1], key[2].replace('-', '')))
            cache[key] = c[0]["n"] if c else 0
        n = cache[key]
        k = f"{lg} {'0 games' if n == 0 else '1-9' if n < 10 else '10-19' if n < 20 else '20-39' if n < 40 else '40+'}"
        by[(k, r["side"])].append(r)
    for (k, side), rs in sorted(by.items()):
        _line(out, f"{k} games, {side}", rs)


def _series(db, cfg, out):
    out("== Every prop series and side with 40+ settled, best first ==")
    rows = _settled(db, "category='props'")
    by = defaultdict(list)
    for r in rows:
        by[(r["ticker"].split("-")[0], r["side"])].append(r)
    res = []
    for k, rs in by.items():
        if len(rs) >= 40:
            res.append((sum(_pnl(r) for r in rs) / len(rs), k, rs))
    for _, (s, side), rs in sorted(res, key=lambda x: -x[0]):
        _line(out, f"{s} {side}", rs)


def _gdate(db, cfg, out):
    r = db.q("SELECT league, MIN(game_date) a, MAX(game_date) b, COUNT(*) n FROM player_games GROUP BY league")
    for x in r:
        out(f"  player_games {x['league']}: {x['a']} to {x['b']}, {x['n']} rows")


def _hourly2(db, cfg, out):
    out("== Hourly favorite at 85-95c and 65-85c, by week and by series ==")
    rows = db.q("SELECT * FROM hourly_practice WHERE result IN ('yes','no') ORDER BY close_time")
    for lo, hi in ((0.85, 0.95), (0.65, 0.85), (0.05, 0.15), (0.15, 0.35)):
        by = defaultdict(lambda: [0, 0, 0.0])
        for r in rows:
            p = r["yes_price"]
            if p is None:
                continue
            side = "yes" if p >= 0.5 else "no"
            sp = p if side == "yes" else 1 - p
            if not (lo <= sp < hi):
                continue
            cost = min(0.99, sp + 0.01)
            won = r["result"] == side
            pn = (1 - cost if won else -cost) - _fee(cost)
            for k in (str(r["close_time"])[:10] <= "2026-12-10" and "Dec 7-10" or "Dec 11+",
                      "hour ET " + str((int(str(r["close_time"])[11:13]) - 5) % 24).zfill(2)[:1] + "x"):
                x = by[k]
                x[0] += 1
                x[1] += won
                x[2] += pn
        for k, x in sorted(by.items()):
            out(f"  favorite {int(lo*100)}-{int(hi*100)}c {k:14} n {x[0]:4} won {x[1]:4} {x[2] / x[0] * 100:+.1f}c")


def _labels(db, cfg, out):
    for r in db.q("SELECT ticker, label, created_at FROM picks WHERE category='props' ORDER BY created_at DESC LIMIT 4"):
        out(f"  label sample {r['ticker'][:14]} | {r['label']} | {r['created_at']}")
    for r in db.q("SELECT league, norm, game_date, played FROM player_games ORDER BY game_date DESC LIMIT 3"):
        out(f"  pg sample {r['league']} | {r['norm']} | {r['game_date']} | {r['played']}")
