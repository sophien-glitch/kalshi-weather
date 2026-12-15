"""Temporary study (Dec 14, branch only, not merged): would a "sell now" call help when a pick
goes downhill? Reads only the app's own practice picks and saved Kalshi prices, never her bets."""
import math
from collections import defaultdict
from datetime import datetime, timezone


def _t(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _fee(p):
    return math.ceil(round(7 * p * (1 - p), 6)) / 100


def run_study(db, cfg, out=print):
    out("##### STUDY Dec 14 sell-now (branch only) #####")
    try:
        _run(db, out)
    except Exception as e:
        out(f"  study failed: {type(e).__name__}: {e}")
    out("##### END STUDY #####")


def _run(db, out):
    from .gameday import game_key
    db.x("""CREATE TEMP TABLE ps AS SELECT fetched_at, ticker, yes_bid, no_bid, yes_ask, no_ask FROM market_snapshots
            WHERE ticker IN (SELECT ticker FROM picks WHERE result IN ('won','lost'))""")
    db.x("CREATE INDEX temp.ps_t ON ps (ticker, fetched_at)")
    starts = {r["ticker"]: _t(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
    by_game = {}
    for tk, s in starts.items():
        k = game_key(tk)
        if k and s:
            by_game[k] = min(s, by_game.get(k, s))
    rows = db.q("""SELECT ticker, category, side, prob, price, fee, result, created_at, settled_at, pnl_dollars, stake FROM picks
                   WHERE result IN ('won','lost') AND created_at>='2026-11-20' AND price>0""")
    rules = [
        ("bid fell to half of price paid", lambda b, p: b <= p * 0.5),
        ("bid fell to a third of price paid", lambda b, p: b <= p / 3),
        ("bid fell 20c+ below price paid", lambda b, p: b <= p - 0.20),
        ("bid fell 30c+ below price paid", lambda b, p: b <= p - 0.30),
        ("bid under 30c (paid 50c+)", lambda b, p: p >= 0.5 and b < 0.30),
        ("bid under 20c (paid 50c+)", lambda b, p: p >= 0.5 and b < 0.20),
        ("bid under 10c", lambda b, p: b < 0.10),
    ]
    stats = defaultdict(lambda: [0, 0.0, 0])   # n, sell minus hold (dollars/share), came back to win
    have = defaultdict(int)
    gaps = []
    for r in rows:
        grp = ("weather" if r["category"] == "weather" else
               "NBA" if str(r["ticker"]).startswith("KXNBA") else
               "NFL" if str(r["ticker"]).startswith("KXNFL") else "other sports")
        s = starts.get(r["ticker"]) or by_game.get(game_key(r["ticker"]))
        snaps = db.q("""SELECT fetched_at, yes_bid, no_bid FROM ps WHERE ticker=? AND fetched_at>?
                        AND fetched_at<=? ORDER BY fetched_at""",
                     (r["ticker"], r["created_at"], r["settled_at"] or "9999"))
        side = r["side"]
        path = [(_t(x["fetched_at"]), x[f"{side}_bid"]) for x in snaps if x[f"{side}_bid"] is not None]
        if grp != "weather":
            if not s:
                continue
            path = [(t, b) for t, b in path if t and t >= s]   # during the game only
        if len(path) < 2:
            continue
        have[grp] += 1
        ts = [t for t, _ in path if t]
        gaps += [(b - a).total_seconds() / 60 for a, b in zip(ts, ts[1:])]
        won = r["result"] == "won"
        p = r["price"]
        for name, hit in rules:
            first = next((b for _, b in path if b and b > 0 and hit(b, p)), None)
            if first is None:
                continue
            k = (grp, name)
            stats[k][0] += 1
            stats[k][1] += (first - _fee(first)) - (1 if won else 0)
            stats[k][2] += 1 if won else 0
    gaps.sort()
    med = gaps[len(gaps) // 2] if gaps else 0
    out(f"STUDY picks with saved in-game prices (weather: same-day prices): {dict(have)}; "
        f"median minutes between saved prices {med:.0f}")
    for grp in ("NBA", "NFL", "other sports", "weather"):
        for name, _ in rules:
            n, diff, back = stats[(grp, name)]
            if n:
                out(f"STUDY {grp:12} {name:36} happened {n:4}; came back to win {back:3}; "
                    f"selling vs holding {100 * diff / n:+5.1f}c a share ({diff:+.2f} dollars at 1 share)")

    # Would keeping picks up after tip-off (app's pre-game chance vs Kalshi's live price) have paid?
    buys = defaultdict(lambda: [0, 0.0, 0])
    pre = defaultdict(lambda: [0, 0.0])
    for r in rows:
        if r["category"] == "weather" or r["prob"] is None:
            continue
        grp = "NBA" if str(r["ticker"]).startswith("KXNBA") else "NFL" if str(r["ticker"]).startswith("KXNFL") else "other sports"
        s = starts.get(r["ticker"]) or by_game.get(game_key(r["ticker"]))
        if not s:
            continue
        side = r["side"]
        snaps = db.q("""SELECT fetched_at, yes_ask, no_ask FROM ps WHERE ticker=? AND fetched_at>=? AND fetched_at<=?
                        ORDER BY fetched_at""", (r["ticker"], s.isoformat(), r["settled_at"] or "9999"))
        won = r["result"] == "won"
        if r["stake"]:
            pre[grp][0] += 1
            pre[grp][1] += r["pnl_dollars"] / r["stake"]
        done = set()
        for x in snaps:
            t, a = _t(x["fetched_at"]), x[f"{side}_ask"]
            if not t or not a or a <= 0 or a >= 1:
                continue
            mins = (t - s).total_seconds() / 60
            stage = "first 45 min" if mins < 45 else "45-90 min" if mins < 90 else "90+ min"
            edge = r["prob"] - a - _fee(a)
            for name, ok in (("app's pre-game chance beats live price by 2c+", edge >= 0.02),
                             ("...and price fell 20c+ since the pick", edge >= 0.02 and a <= r["price"] - 0.20)):
                k = (grp, name, stage)
                if ok and k not in done:
                    done.add(k)
                    buys[k][0] += 1
                    buys[k][1] += (1 if won else 0) - a - _fee(a)
                    buys[k][2] += 1 if won else 0
    for grp in ("NBA", "NFL", "other sports"):
        n, d = pre[grp]
        if n:
            out(f"STUDY {grp:12} pre-game picks as logged: {n}, {100 * d / n:+.1f}c a share after fees")
        for name in ("app's pre-game chance beats live price by 2c+", "...and price fell 20c+ since the pick"):
            for stage in ("first 45 min", "45-90 min", "90+ min"):
                n, d, w = buys[(grp, name, stage)]
                if n:
                    out(f"STUDY {grp:12} in-game buy: {name:48} {stage:12} n={n:4} won {w:4} "
                        f"{100 * d / n:+6.1f}c a share after fees")
