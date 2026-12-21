"""Nightly log: the last day's practice results, by kind, printed in the run log.

The daily review reads the public run log, which keeps her real bets out (privacy.py).
Practice picks are the app's own pretend bets, so they can go in. This lists the practice
picks that settled in the last `hours` hours, split by category, side and Kalshi series,
worst first, plus the hourly weather test's hours that closed in the same window. With it,
a review can say which kinds lost without reading anything from her account.
"""
from datetime import datetime, timedelta, timezone

from .hourly_practice import SCHEMA as HOURLY_SCHEMA, band_of, favorite_result, settings as hourly_settings


def _series(ticker):
    return str(ticker or "").split("-", 1)[0] or "?"


def last_day(db, cfg, now=None, hours=24, max_rows=15):
    """The log lines for practice picks settled in the last `hours` hours."""
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(hours=hours)).isoformat(timespec="seconds")
    rows = db.q("""SELECT category, side, ticker, price, stake, result, pnl_dollars FROM picks
                   WHERE result IN ('won','lost') AND settled_at >= ?""", (since,))
    lines = []
    if not rows:
        lines.append(f"Last {hours}h of practice picks: none settled.")
    else:
        stake = max((r["stake"] or 1) for r in rows)
        n = len(rows)
        w = sum(r["result"] == "won" for r in rows)
        pnl = sum(r["pnl_dollars"] or 0 for r in rows)
        lines.append(f"Last {hours}h of practice picks: {w} of {n} won, {pnl:+.2f} dollars after fees "
                     f"at {stake} shares a pick ({pnl / stake:+.2f} at 1 share).")
        kinds = {}
        for r in rows:
            k = kinds.setdefault((r["category"], r["side"], _series(r["ticker"])),
                                 {"n": 0, "w": 0, "pnl": 0.0, "price": 0.0, "lost_price": [], "stake": 0})
            k["n"] += 1
            k["w"] += r["result"] == "won"
            k["pnl"] += r["pnl_dollars"] or 0
            k["price"] += r["price"] or 0
            k["stake"] = max(k["stake"], r["stake"] or 1)
            if r["result"] != "won":
                k["lost_price"].append(r["price"] or 0)
        ordered = sorted(kinds.items(), key=lambda kv: kv[1]["pnl"])
        for (cat, side, series), k in ordered[:max_rows]:
            lost = (f", misses paid {sum(k['lost_price']) / len(k['lost_price']) * 100:.0f}c on average"
                    if k["lost_price"] else "")
            lines.append(f"  {cat} {str(side).upper()} {series}: {k['w']} of {k['n']} won, "
                         f"paid {k['price'] / k['n'] * 100:.0f}c on average{lost}, "
                         f"{k['pnl']:+.2f} dollars ({k['pnl'] / k['stake']:+.2f} at 1 share)")
        if len(ordered) > max_rows:
            rest = ordered[max_rows:]
            lines.append(f"  {len(rest)} more kind(s): {sum(k['n'] for _, k in rest)} picks, "
                         f"{sum(k['pnl'] for _, k in rest):+.2f} dollars")
    lines.extend(_hourly_lines(db, cfg, since, hours))
    return lines


def _hourly_lines(db, cfg, since, hours):
    hc = hourly_settings(cfg)
    if not hc.get("enabled"):
        return []
    db.x(HOURLY_SCHEMA)
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    over = int(hc.get("over_cents", 1))
    rows = db.q("""SELECT yes_price, result FROM hourly_practice
                   WHERE yes_price IS NOT NULL AND close_time >= ?""", (since,))
    if not rows:
        return [f"Last {hours}h of the hourly weather test: no hours with a trade before the cutoff."]
    bands = {}
    for r in rows:
        _, won, pnl = favorite_result(r["yes_price"], r["result"], over, rate)
        b = bands.setdefault(band_of(r["yes_price"]), {"n": 0, "w": 0, "pnl": 0.0})
        b["n"] += 1
        b["w"] += won
        b["pnl"] += pnl
    n = sum(b["n"] for b in bands.values())
    w = sum(b["w"] for b in bands.values())
    pnl = sum(b["pnl"] for b in bands.values())
    out = [f"Last {hours}h of the hourly weather test (1 share each): {w} of {n} won, {pnl:+.2f} dollars"]
    for (lo, hi), b in sorted(bands.items()):
        out.append(f"  Yes at {lo * 100:.0f}-{min(hi, 1) * 100:.0f}c: {b['w']} of {b['n']} won, "
                   f"{b['pnl'] / b['n'] * 100:+.1f}c a share")
    out.extend(_hourly_live_lines(db, cfg))
    return out


def _hourly_live_lines(db, cfg):
    """The real-price version (since Dec 21): each hour logged once at Kalshi's ask then."""
    from .hourly_practice import live_stats
    d = live_stats(db, cfg)
    if not d["n"]:
        return [f"Hourly weather at real prices: {d['open']} logged, none finished yet."]
    return [f"Hourly weather at real prices (1 share each, after the fee): {d['won']} of {d['n']} won, "
            f"{d['pnl']:+.2f} dollars, {d['pnl'] / d['n'] * 100:+.1f}c a share; {d['open']} waiting"]
