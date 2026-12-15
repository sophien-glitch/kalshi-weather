"""Temporary study (Dec 14): what predicts how a prop pick does: hours to tip, odds age, time of day.
Practice picks only (the app's own data)."""
from collections import defaultdict
from datetime import datetime, timezone, timedelta


def _t(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def run_study(db, cfg, now):
    from .gameday import game_key
    ET = timezone(timedelta(hours=-5))
    starts = {r["ticker"]: _t(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
    by_game = {}
    for tk, s in starts.items():
        k = game_key(tk)
        if k and s:
            by_game[k] = min(s, by_game.get(k, s))
    rows = db.q("""SELECT ticker, side, price, fee, result, created_at, odds_at FROM picks
                   WHERE category='props' AND result IN ('won','lost') AND created_at>='2026-11-20'""")
    data = []
    for r in rows:
        c = _t(r["created_at"])
        s = starts.get(r["ticker"]) or by_game.get(game_key(r["ticker"]))
        o = _t(r["odds_at"]) if r["odds_at"] else None
        if not c or not s:
            continue
        cents = ((1 if r["result"] == "won" else 0) - r["price"] - (r["fee"] or 0)) * 100
        lg = "NBA" if r["ticker"].startswith("KXNBA") else "NFL" if r["ticker"].startswith("KXNFL") else "other"
        data.append(dict(lg=lg, side=r["side"], tip=(s - c).total_seconds() / 3600,
                         age=None if o is None else (c - o).total_seconds() / 3600,
                         hour=c.astimezone(ET).hour, c=cents, won=r["result"] == "won"))
    print(f"STUDY picks with start time: {len(data)} of {len(rows)}")

    def tipb(h):
        return "0-1h" if h < 1 else "1-3h" if h < 3 else "3-6h" if h < 6 else "6-12h" if h < 12 else "12h+"

    def ageb(a):
        return "no odds time" if a is None else "0-1h" if a < 1 else "1-3h" if a < 3 else "3-6h" if a < 6 else "6h+"

    def hourb(h):
        return "before noon" if h < 12 else "noon-4" if h < 16 else "4-7" if h < 19 else "7 PM+"

    def show(title, keyf, filt=lambda d: True):
        g = defaultdict(list)
        for d in data:
            if filt(d):
                g[keyf(d)].append(d)
        print(f"STUDY == {title}")
        for k in sorted(g, key=str):
            v = g[k]
            n = len(v)
            avg = sum(x["c"] for x in v) / n
            sd = (sum((x["c"] - avg) ** 2 for x in v) / max(n - 1, 1)) ** 0.5
            z = avg / (sd / n ** 0.5) if sd else 0
            print(f"STUDY   {str(k):38} n={n:4} won={sum(x['won'] for x in v):4} avg={avg:+5.1f}c z={z:+.2f}")

    for lg in ("NBA", "NFL"):
        for side in ("yes", "no"):
            f = lambda d, lg=lg, side=side: d["lg"] == lg and d["side"] == side
            show(f"{lg} {side}: hours to tip", lambda d: tipb(d["tip"]), f)
            show(f"{lg} {side}: odds age", lambda d: ageb(d["age"]), f)
            show(f"{lg} {side}: time of day ET", lambda d: hourb(d["hour"]), f)
            show(f"{lg} {side}: tip x odds age", lambda d: (tipb(d["tip"]), ageb(d["age"])), f)
            show(f"{lg} {side}: time of day x tip", lambda d: (hourb(d["hour"]), tipb(d["tip"])), f)
    # Odds credits used this month, from the app's own fetch log (one per game per fetch).
    m = (now or datetime.now(timezone.utc)).strftime("%Y-%m")
    for r in db.q("""SELECT league, COUNT(DISTINCT fetched_at) AS fetches,
                            COUNT(DISTINCT fetched_at || '|' || start) AS starts
                     FROM props_lines WHERE substr(fetched_at,1,7)=? GROUP BY league""", (m,)):
        print(f"STUDY props fetches {m} {r['league']}: {r['fetches']} reads, {r['starts']} read x start-time pairs")
    try:
        import os
        from .sources.sgo import SGO_BASE, sgo_key
        from .http import Http
        key = sgo_key(cfg.get("props") or {})
        if key:
            d = Http("kalshi-weather-app").get_json(f"{SGO_BASE}/account/usage", headers={"x-api-key": key}) or {}
            def walk(x, p=""):
                if isinstance(x, dict):
                    for k2, v2 in x.items():
                        walk(v2, f"{p}.{k2}")
                elif isinstance(x, (int, float)) and any(w in p.lower() for w in ("month", "object", "used", "max", "limit", "remaining", "current")):
                    print(f"STUDY sgo usage {p}={x}")
            walk(d.get("data", d))
    except Exception as e:
        print(f"STUDY sgo usage check failed: {type(e).__name__}")
