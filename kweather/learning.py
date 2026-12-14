"""Learning step (Dec 14, watch-only for 2 weeks): each day the app looks back over its own
settled practice picks and writes down what it would change. Nothing here changes Bet now.

Two checks, on practice picks only (the app's own pretend bets, never her real bets):
- A kind of pick (category, Kalshi series and side, like NBA points Yes) that has lost money
  for a while would move to practice only; one in practice that has kept winning would come
  back to Bet now. "For a while" means enough picks that it isn't luck: 30+ picks in the last
  21 days, losing 2c a share or more, and a z-score of -1.5 or lower (it won 1.5 standard
  deviations fewer times than its prices said). Coming back needs 40+ picks, +2c a share and
  z of 1.5 or more. At most 3 moves a week, the clearest first.
- The bar: when a kind's picks said they'd make more than they did, the app would want that
  much more edge from new picks of that kind before showing them.

Replaying this on Nov 27 to Dec 13 (1,985 practice picks at 1 share): the bar kept 1,006
picks that lost $4.69 and would have hidden 979 that lost $14.32. The moves caught NBA rebounds
No and NBA assists No (assists 6 days sooner than by hand), brought points Yes back a day
sooner, and wrongly benched threes Yes on Dec 1. So it watches first.

Each day's suggestions go in the learning_log table, so after two weeks the Record card can say
how picks of each named kind did after the app first said so.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

DEFAULTS = {"enabled": True, "mode": "watch", "started": "2026-12-14", "window_days": 21,
            "min_picks": 30, "off_avg_cents": -2.0, "off_z": -1.5,
            "on_picks": 40, "on_avg_cents": 2.0, "on_z": 1.5,
            "bar_min_cents": 1.0, "max_moves_week": 3,
            "behind_min_picks": 30, "behind_avg_cents": -2.0, "behind_z": -1.0}

SCHEMA = """CREATE TABLE IF NOT EXISTS learning_log (
  day TEXT, action TEXT, kind TEXT, n INTEGER, won INTEGER, avg_cents REAL, z REAL, bar_cents REAL,
  PRIMARY KEY (day, action, kind))"""

CATEGORIES = ("props", "sports")
NAMES = {"KXNFLRECYDS": "NFL receiving yards", "KXNFLRSHYDS": "NFL rushing yards",
         "KXNFLPASSYDS": "NFL passing yards", "KXNFLREC": "NFL receptions",
         "KXNBAPTS": "NBA points", "KXNBAREB": "NBA rebounds", "KXNBAAST": "NBA assists",
         "KXNBA3PT": "NBA threes", "KXNBAGAME": "NBA game winners", "KXNFLGAME": "NFL game winners",
         "KXNHLGAME": "NHL game winners", "KXNCAAMBGAME": "Men's college basketball winners",
         "KXNCAAWBGAME": "Women's college basketball winners", "KXNCAAFGAME": "College football winners",
         "KXATPMATCH": "Men's tennis winners", "KXWTAMATCH": "Women's tennis winners"}


def settings(cfg):
    s = dict(DEFAULTS)
    s.update((cfg or {}).get("learning") or {})
    return s


def kind_of(row):
    """'props|KXNBAPTS|yes': the category, Kalshi series and side of a pick."""
    return f"{row['category']}|{str(row['ticker'] or '').split('-')[0]}|{row['side']}"


def health_kind(row):
    """The kind a pick's "Behind lately" tag and Record row go by: series and side for player
    props, series for games (each game has a market for each team), one kind for all weather."""
    if row["category"] == "weather":
        return "weather"
    if row["category"] == "sports":
        return f"sports|{str(row['ticker'] or '').split('-')[0]}"
    return kind_of(row)


def kind_name(kind):
    """'NBA points Yes' for 'props|KXNBAPTS|yes'."""
    if kind == "weather":
        return "Weather"
    cat, series, side = (kind.split("|") + ["", "", ""])[:3]
    name = NAMES.get(series, series)
    if not side:
        return name
    return f"{name} {side.capitalize()}" if cat == "props" else f"{name} ({side.capitalize()})"


def _cost(r):
    return float(r["price"] or 0) + float(r["fee"] or 0)


def _pnl(r):
    """Money per share after the fee: what 1 share of this practice pick made or lost."""
    return (1 - _cost(r)) if r["result"] == "won" else -_cost(r)


def stats(rows):
    """n, wins, money per share (summed), z and the average edge the picks claimed (dollars)."""
    n = len(rows)
    won = sum(r["result"] == "won" for r in rows)
    exp = sum(_cost(r) for r in rows)
    var = sum(_cost(r) * (1 - _cost(r)) for r in rows)
    z = (won - exp) / math.sqrt(var) if var > 0 else 0.0
    pnl = sum(_pnl(r) for r in rows)
    ev = sum(float(r["ev_cents"] or 0) / 100 for r in rows)
    return {"n": n, "won": won, "pnl": pnl, "z": z, "avg_cents": pnl / n * 100 if n else 0.0,
            "ev_cents": ev / n * 100 if n else 0.0}


def _in_practice(rows, cfg):
    """True when most of a kind's recent picks were kept off Bet now (practice only or paused)."""
    from .closing import practice_only
    off = 0
    for r in rows:
        try:
            off += bool(r["tier"] == "paused" or practice_only(dict(r), cfg))
        except Exception:
            pass
    return off * 2 >= len(rows) if rows else False


def review(db, cfg, now=None):
    """What the app would change today, from its own settled practice picks. Read-only.
    Returns {"moves": [...], "more": n, "bars": [...], "window": days} or None when off."""
    s = settings(cfg)
    if not s.get("enabled"):
        return None
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=int(s["window_days"]))).isoformat(timespec="seconds")
    rows = db.q("""SELECT category, ticker, side, price, fee, ev_cents, tier, result, created_at,
                          odds_at, market_date, reason FROM picks
                   WHERE result IN ('won','lost') AND created_at >= ? AND price IS NOT NULL
                   AND category IN ('props','sports')""", (since,))
    by = defaultdict(list)
    for r in rows:
        by[kind_of(r)].append(r)
    cand, bars = [], []
    for kind, rs in by.items():
        st = stats(rs)
        st["kind"] = kind
        st["name"] = kind_name(kind)
        if st["n"] >= int(s["min_picks"]):
            bar = st["ev_cents"] - st["avg_cents"]
            if bar >= float(s["bar_min_cents"]):
                bars.append(dict(st, bar_cents=bar))
        practice = _in_practice(rs, cfg)
        st["practice"] = practice
        if not practice and st["n"] >= int(s["min_picks"]) and st["avg_cents"] <= float(s["off_avg_cents"]) \
                and st["z"] <= float(s["off_z"]):
            cand.append(dict(st, action="off"))
        elif practice and st["n"] >= int(s["on_picks"]) and st["avg_cents"] >= float(s["on_avg_cents"]) \
                and st["z"] >= float(s["on_z"]):
            cand.append(dict(st, action="on"))
    cand.sort(key=lambda c: -abs(c["z"]))
    cap = int(s["max_moves_week"])
    bars.sort(key=lambda b: -b["bar_cents"])
    return {"moves": cand[:cap], "more": max(0, len(cand) - cap), "bars": bars,
            "window": int(s["window_days"]), "mode": s.get("mode", "watch"), "started": s.get("started")}


def bar_for(view, row):
    """The extra edge (cents) the learning step would want from this pick's kind, or 0."""
    if not view:
        return 0.0
    k = kind_of(row)
    return next((b["bar_cents"] for b in view.get("bars") or [] if b["kind"] == k), 0.0)


def would_hide(view, picks):
    """How many of these picks the bar would have kept off Bet now (edge below the bar)."""
    n = 0
    for p in picks or []:
        try:
            if p["category"] in CATEGORIES and float(p["ev_cents"] or 0) < bar_for(view, p):
                n += 1
        except (KeyError, IndexError, TypeError, ValueError):
            pass
    return n


def _day(now):
    from .closing import _eastern_date
    return _eastern_date(now.isoformat()) or now.date().isoformat()


def log_today(db, cfg, now=None):
    """Saves today's suggestions (one row per kind and action) and returns run-log lines.
    Practice picks only, so the lines are safe for the public run log."""
    now = now or datetime.now(timezone.utc)
    view = review(db, cfg, now)
    if not view:
        return []
    db.x(SCHEMA)
    day = _day(now)
    db.x("DELETE FROM learning_log WHERE day=?", (day,))
    for m in view["moves"]:
        db.x("INSERT OR REPLACE INTO learning_log VALUES (?,?,?,?,?,?,?,?)",
             (day, m["action"], m["kind"], m["n"], m["won"], m["avg_cents"], m["z"], None))
    for b in view["bars"]:
        db.x("INSERT OR REPLACE INTO learning_log VALUES (?,?,?,?,?,?,?,?)",
             (day, "bar", b["kind"], b["n"], b["won"], b["avg_cents"], b["z"], b["bar_cents"]))
    db.commit()
    lines = [f"Learning step ({view['mode']} only, Bet now unchanged), last {view['window']} days of practice picks:"]
    for m in view["moves"]:
        verb = "would move to practice" if m["action"] == "off" else "would bring back to Bet now"
        lines.append(f"  {m['name']} {verb}: won {m['won']} of {m['n']}, {m['avg_cents']:+.1f}c a share, z {m['z']:+.1f}")
    if view["more"]:
        lines.append(f"  {view['more']} more held back by the 3-a-week limit")
    for b in view["bars"]:
        lines.append(f"  {b['name']}: claimed {b['ev_cents']:+.1f}c a share, made {b['avg_cents']:+.1f}c; "
                     f"would want {b['bar_cents']:.1f}c more edge")
    if len(lines) == 1:
        lines.append("  nothing to change")
    return lines


def graded(db, cfg, now=None):
    """How picks of each kind the app named did after the first day it said so, at 1 share.
    One row per (action, kind): first day, n, won, money per share summed."""
    try:
        logged = db.q("SELECT action, kind, MIN(day) AS first FROM learning_log GROUP BY action, kind")
    except Exception:
        return []
    out = []
    for lg in logged:
        if lg["action"] not in ("off", "on"):
            continue
        cat, series, side = (lg["kind"].split("|") + ["", "", ""])[:3]
        rows = db.q("""SELECT category, ticker, side, price, fee, ev_cents, result, created_at FROM picks
                       WHERE result IN ('won','lost') AND category=? AND side=? AND ticker LIKE ?
                       AND substr(created_at,1,10) > ?""", (cat, side, series + "-%", lg["first"]))
        rows = [r for r in rows if kind_of(r) == lg["kind"]]
        st = stats(rows)
        out.append(dict(st, action=lg["action"], kind=lg["kind"], name=kind_name(lg["kind"]), first=lg["first"]))
    return out


def kind_health(db, cfg, now=None):
    """Dec 14 (her question: why does every prop say Not beating Kalshi, then show an edge?):
    how each kind of pick did over the last window_days, at 1 share after the fee. A kind is
    "Behind lately" when it has behind_min_picks or more finished picks, lost behind_avg_cents a
    share or more, and won fewer times than its prices said (z at or under behind_z). The old tag
    judged all player props as one group, so NBA points Yes (ahead) carried the props' loss.
    Practice picks only. Returns {kind: stats}; each stats has "behind" and "name"."""
    s = settings(cfg)
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=int(s["window_days"]))).isoformat(timespec="seconds")
    rows = db.q("""SELECT category, ticker, side, price, fee, ev_cents, result FROM picks
                   WHERE result IN ('won','lost') AND created_at >= ? AND price IS NOT NULL
                   AND category IN ('props','sports','weather')""", (since,))
    by = defaultdict(list)
    for r in rows:
        by[health_kind(r)].append(r)
    out = {}
    for kind, rs in by.items():
        st = stats(rs)
        st["name"] = kind_name(kind)
        st["behind"] = is_behind(st, cfg)
        out[kind] = st
    return out


def is_behind(st, cfg):
    s = settings(cfg)
    return bool(st and st["n"] >= int(s["behind_min_picks"]) and st["avg_cents"] <= float(s["behind_avg_cents"])
                and st["z"] <= float(s["behind_z"]))
