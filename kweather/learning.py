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
from datetime import date, datetime, timedelta, timezone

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
         "KXATPMATCH": "Men's tennis winners", "KXWTAMATCH": "Women's tennis winners",
         "KXNFLYDS": "NFL yards and catches", "KXNFLYDSY": "NFL yards", "KXNBAREBAST": "NBA rebounds and assists", "KXBBGAME": "Basketball game winners",
         "KXSMGAME": "Women's college basketball, college football and NHL winners"}

# Dec 17 (her yes to the plan for kinds that can't reach 100 picks): a few small kinds that behave
# alike count as one kind everywhere (Record, tags, shares, the learning step). Each merged kind
# has its own made-up series name; MEMBERS lists the Kalshi series inside it.
# Dec 21 (her "Follow your rec" and "2) fine"): NFL receptions No and passing yards No join the NFL
# No pool for the verdict (their shares stay at 1, picks.order.member_shares), and the three NFL
# Yes yards kinds count as one practice kind, "NFL yards Yes".
MERGED = {"props|KXNFLRECYDS|no": "props|KXNFLYDS|no", "props|KXNFLRSHYDS|no": "props|KXNFLYDS|no",
          "props|KXNFLREC|no": "props|KXNFLYDS|no", "props|KXNFLPASSYDS|no": "props|KXNFLYDS|no",
          "props|KXNFLRECYDS|yes": "props|KXNFLYDSY|yes", "props|KXNFLRSHYDS|yes": "props|KXNFLYDSY|yes",
          "props|KXNFLPASSYDS|yes": "props|KXNFLYDSY|yes",
          "props|KXNBAREB|no": "props|KXNBAREBAST|no", "props|KXNBAAST|no": "props|KXNBAREBAST|no",
          "sports|KXNBAGAME": "sports|KXBBGAME", "sports|KXNCAAMBGAME": "sports|KXBBGAME",
          # Dec 25 (her yes to the drawing): three game-winner kinds too small to reach 100 picks alone
          # (19 picks between them) are judged as one, so the verdict comes around March, not 2027.
          "sports|KXNCAAWBGAME": "sports|KXSMGAME", "sports|KXNCAAFGAME": "sports|KXSMGAME",
          "sports|KXNHLGAME": "sports|KXSMGAME"}
MEMBERS = {"KXNFLYDS": ("KXNFLRECYDS", "KXNFLRSHYDS", "KXNFLREC", "KXNFLPASSYDS"),
           "KXNFLYDSY": ("KXNFLRECYDS", "KXNFLRSHYDS", "KXNFLPASSYDS"), "KXNBAREBAST": ("KXNBAREB", "KXNBAAST"),
           "KXBBGAME": ("KXNBAGAME", "KXNCAAMBGAME"), "KXSMGAME": ("KXNCAAWBGAME", "KXNCAAFGAME", "KXNHLGAME")}


def merge_key(kind):
    """The kind a key counts under after the Dec 17 merges ('props|KXNBAREB|no' ->
    'props|KXNBAREBAST|no'); any other key unchanged."""
    return MERGED.get(kind, kind)


def members(series):
    """The Kalshi series inside a merged kind's series, or (series,) for a real one."""
    return MEMBERS.get(series, (series,))


def siblings(series, side=None):
    """Every Kalshi series that counts in the same kind as this one (itself included)."""
    for merged, mem in MEMBERS.items():
        if series in mem or series == merged:
            return mem
    return (series,)


# Dec 17 (her yes, same plan): the span each kind is judged on, when it isn't the last 3 weeks
# (or the last 6 game weeks for football). Kinds that get only a few picks a night count their
# last 6 weeks; the rarest count every pick since they started. Keyed by the kind's name.
SPAN_6W_DAYS = 42
SPANS = {"Basketball game winners": "6w", "NBA props on sportsbook odds over 3 hours old": "6w",
         "Props whose last games point the other way": "6w",
         "Women's college basketball winners": "all", "NHL game winners": "all",
         "College football winners": "all", "Kalshi combos": "all",
         "Women's college basketball, college football and NHL winners": "all"}


def span_of(name):
    """'6w', 'all' or None (the usual 3 weeks, or 6 game weeks for football)."""
    if not name:
        return None
    if name.startswith("Props and games ") and name.endswith("+ with the fee"):
        return "all"
    return SPANS.get(name)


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
    if row["category"] == "combo":
        return "combo"     # Kalshi combos the app found cheap (Dec 15: their own row on Record)
    if row["category"] == "sports":
        return merge_key(f"sports|{str(row['ticker'] or '').split('-')[0]}")
    return merge_key(kind_of(row))


def kind_name(kind):
    """'NBA points Yes' for 'props|KXNBAPTS|yes'."""
    if kind == "weather":
        return "Weather"
    if kind == "combo":
        return "Kalshi combos"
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
    price = sum(float(r["price"] or 0) for r in rows)
    return {"n": n, "won": won, "pnl": pnl, "z": z, "avg_cents": pnl / n * 100 if n else 0.0,
            "ev_cents": ev / n * 100 if n else 0.0, "price_cents": price / n * 100 if n else 0.0}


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
        by[pick_group(r)].append(r)   # Dec 17: the same kinds Record shows, merged kinds included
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
    k = pick_group(row)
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


def _logged_kind(kind):
    """A learning_log kind in today's terms: before Dec 17 games were logged with a side
    ('sports|KXNBAGAME|yes') and kinds weren't merged."""
    parts = kind.split("|")
    if parts[0] == "sports" and len(parts) == 3:
        kind = "|".join(parts[:2])
    return merge_key(kind)


def graded(db, cfg, now=None):
    """How picks of each kind the app named did after the first day it said so, at 1 share.
    One row per (action, kind): first day, n, won, money per share summed."""
    try:
        logged = db.q("SELECT action, kind, MIN(day) AS first FROM learning_log GROUP BY action, kind")
    except Exception:
        return []
    first = {}
    for lg in logged:
        if lg["action"] in ("off", "on"):
            key = (lg["action"], _logged_kind(lg["kind"]))
            first[key] = min(first.get(key) or lg["first"], lg["first"])
    out = []
    for (action, kind), day in first.items():
        lg = {"action": action, "first": day}
        cat = kind.split("|")[0]
        rows = db.q("""SELECT category, ticker, side, price, fee, ev_cents, result, created_at FROM picks
                       WHERE result IN ('won','lost') AND category=? AND substr(created_at,1,10) > ?""",
                    (cat, lg["first"]))
        rows = [r for r in rows if pick_group(r) == kind]
        st = stats(rows)
        out.append(dict(st, action=lg["action"], kind=kind, name=kind_name(kind), first=lg["first"]))
    return out


RULE_PICKS = 100   # her rule (Dec 15): a kind is judged once it has 100 finished picks in 3 weeks
RULE_DAYS = 21     # ...and has been tracked for 3 weeks (Dec 16: the label checks both)


def days_tracked(first, now=None):
    """Whole days since a kind's first finished pick (its market day), capped at RULE_DAYS."""
    if not first:
        return 0
    from .closing import _eastern_date
    now = now or datetime.now(timezone.utc)
    today = date.fromisoformat(_eastern_date(now.isoformat()) or now.date().isoformat())
    try:
        d = (today - date.fromisoformat(str(first)[:10])).days
    except ValueError:
        return 0
    return max(0, min(RULE_DAYS, d))


def bar_fill(n, days, need=RULE_DAYS):
    """Dec 16 (her progress bar): how far a kind is toward being judged under her rule, 0 to 1,
    on whichever part is further behind, 100 finished picks or its tracking (21 days, or 3 game
    weeks for football)."""
    return max(0.0, min(1.0, (n or 0) / RULE_PICKS, (days or 0) / (need or RULE_DAYS)))


def pace(rows, now, window_days=RULE_DAYS):
    """Dec 16 (her ask: how many drop off tomorrow, the pace they're added): for a kind's
    finished picks in the rolling window, how many came in over the last 7 days ("add7"), how
    many leave the window by this time tomorrow ("drop1") and over the next 7 days ("drop7"),
    about how many it will have in a week if the next 7 days bring as many as the last 7
    ("next"), and where the count levels off at that pace ("level"). Counts only, no money."""
    since = now - timedelta(days=int(window_days))
    a7 = (now - timedelta(days=7)).isoformat(timespec="seconds")
    d1 = (since + timedelta(days=1)).isoformat(timespec="seconds")
    d7 = (since + timedelta(days=7)).isoformat(timespec="seconds")
    made = [str(r["created_at"] or "") for r in rows]
    add7 = sum(1 for c in made if c >= a7)
    drop1 = sum(1 for c in made if c < d1)
    drop7 = sum(1 for c in made if c < d7)
    return {"add7": add7, "drop1": drop1, "drop7": drop7, "next": max(0, len(made) - drop7 + add7),
            "level": round(add7 * int(window_days) / 7)}


# Dec 16 (her pick, option 1): football is played about one day a week, so a football kind
# counts its picks from the last 6 NFL game weeks instead of the last 21 days, and needs 3 game
# weeks of tracking instead of 21 days. A game week runs Tuesday to Monday, and only weeks with a
# finished football pick count, so the playoffs and the offseason don't empty a kind. The third
# part of her rule, ahead after fees, is the same for every kind.
WEEKLY_WEEKS = 6
WEEKLY_RULE_WEEKS = 3


def is_football(row):
    """True for an NFL or college football pick (props and game winners)."""
    return str(row["ticker"] or "").startswith(("KXNFL", "KXNCAAF"))


def week_of(day):
    """The Tuesday that starts the game week holding `day` (a date or ISO date), as ISO text."""
    try:
        d = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
    except ValueError:
        return None
    return (d - timedelta(days=(d.weekday() - 1) % 7)).isoformat()


def game_week(row):
    md = str(row["market_date"] or "")[:10]
    return week_of(md) if md else None


def football_weeks(rows):
    """Every game week with at least one finished football pick, oldest first."""
    return sorted({w for w in (game_week(r) for r in rows if is_football(r)) if w})


def is_weekly(rows):
    """True when every pick of a kind is football, so the kind is counted in game weeks."""
    return bool(rows) and all(is_football(r) for r in rows)


def weeks_tracked(first, weeks):
    """Game weeks from a kind's first finished pick (its market day) through the latest one,
    capped at WEEKLY_RULE_WEEKS."""
    w0 = week_of(first) if first else None
    if not w0:
        return 0
    return min(WEEKLY_RULE_WEEKS, sum(1 for w in weeks if w >= w0))


def weekly_pace(rows, weeks, today):
    """pace() for a football kind, in game weeks: "add7" is how many came in over the last
    finished game week, "drop7" how many leave when the next game week starts (the oldest of
    the 6, once there are 6), "next" about how many after the next game week if it brings as
    many as the last, "level" where the count levels off at that pace. drop1 is 0 (football
    picks leave a week at a time). Counts only, no money."""
    win = weeks[-WEEKLY_WEEKS:]
    cur = week_of(today)
    done = [w for w in weeks if cur is None or w < cur]
    last = done[-1] if done else None
    add = sum(1 for r in rows if last and game_week(r) == last)
    drop = sum(1 for r in rows if len(win) >= WEEKLY_WEEKS and game_week(r) == win[0])
    return {"add7": add, "drop1": 0, "drop7": drop, "next": max(0, len(rows) - drop + add),
            "level": add * WEEKLY_WEEKS, "weekly": True, "last_week": last}


def _today_et(now):
    from .closing import _eastern_date
    return date.fromisoformat(_eastern_date(now.isoformat()) or now.date().isoformat())


def _window(rows, since, weeks, span=None, now=None):
    """A kind's picks in its window: the last 6 game weeks for football, else the last 21 days.
    Dec 17: span '6w' counts the last 6 weeks, span 'all' every pick since the kind started."""
    weekly = is_weekly(rows)
    if span == "all":
        return list(rows), weekly
    if span == "6w":
        since = (now - timedelta(days=SPAN_6W_DAYS)).isoformat(timespec="seconds")
        return [r for r in rows if (r["created_at"] or "") >= since], False
    if weekly:
        win = set(weeks[-WEEKLY_WEEKS:])
        return [r for r in rows if game_week(r) in win], True
    return [r for r in rows if (r["created_at"] or "") >= since], False


def _rule_parts(st, judged, first, now, weeks, weekly, window_days, span=None):
    """Fills a kind's tracking ("days", "need_days") and pace, the calendar or football way.
    Dec 17: "span" ('6w', 'all' or None) and "first" (its first finished pick's day) too. A kind
    that counts every pick loses none, so nothing leaves and it has no level-off point."""
    if weekly:
        st["days"], st["need_days"] = weeks_tracked(first, weeks), WEEKLY_RULE_WEEKS
        st.update(weekly_pace(judged, weeks, _today_et(now)))
    else:
        st["days"], st["need_days"] = days_tracked(first, now), RULE_DAYS
        st.update(pace(judged, now, SPAN_6W_DAYS if span == "6w" else window_days))
        st["weekly"] = False
    st["span"], st["first"] = span, first
    if span == "all":
        st.update(drop1=0, drop7=0, next=int(st["n"]) + int(st["add7"]), level=None)
    return st


def kind_live(kind, cfg):
    """True when picks of this kind (a health_kind key) can show on Bet now at all under today's
    settings; False for a kind kept wholly to practice (weather, Yes props not listed under
    picks.shown_series, No props in practice_only.no_series, games in practice_only.sports_series).
    Partial rules (a price range, a timing rule) leave a kind live."""
    pk = (cfg or {}).get("picks") or {}
    hidden = set(pk.get("hidden_kinds") or [])
    po = pk.get("practice_only") or {}
    if kind == "weather":
        return "weather" not in hidden
    if kind == "combo":
        return "combo" not in hidden
    cat, series, side = (kind.split("|") + ["", "", ""])[:3]
    if cat in hidden:
        return False
    mem = members(series)   # Dec 17: a merged kind is practice only when all of its series are
    if cat == "sports":
        return not all(m in set(po.get("sports_series") or ()) for m in mem)
    if f"props-{side}" in hidden:
        return any(m in (((pk.get("shown_series") or {}).get(f"props-{side}")) or {}) for m in mem)
    if side == "no" and all(m in set(po.get("no_series") or ()) for m in mem):
        return False
    return True


def on_bet_now(row, cfg):
    """True when this practice pick would have shown on Bet now under today's rules (the
    page's own checks: hidden kinds, picks.shown_series and its lowest price, practice_only,
    paused smaller-bet types). The Dec 15 study's "B" group."""
    pk = (cfg or {}).get("picks") or {}
    keys = row.keys() if hasattr(row, "keys") else []
    tier = row["tier"] if "tier" in keys else None
    if tier == "paused":
        return False
    from .betnow import watch
    if watch(row, cfg):
        return False   # Dec 28 (4-part plan): a tagged small pick, or one under the bar, is Watchlist / Practice
    cat, side = row["category"], row["side"]
    hidden = set(pk.get("hidden_kinds") or [])
    if tier not in ("smaller", "eight"):
        if cat in hidden:
            return False
        kind = f"props-{side}" if cat == "props" else cat
        if kind in hidden:
            shown = (pk.get("shown_series") or {}).get(kind) or {}
            series = str(row["ticker"] or "").split("-")[0]
            if series not in shown:
                return False
            floor = shown.get(series) if isinstance(shown, dict) else None
            if floor and float(row["price"] or 0) < float(floor) - 1e-9:
                return False
    from .closing import practice_only
    try:
        return not practice_only(dict(row), cfg, row["created_at"] if "created_at" in keys else None)
    except Exception:
        return True


def pick_group(row):
    """The kind a pick counts under on Record: its health_kind. Dec 17 (her yes): thin-day picks
    count under their own kind too (they were two groups of their own, "tier|smaller" and
    "tier|eight", that mixed every kind together)."""
    return health_kind(row)


# Dec 17 (her yes): plain label names. "Your call" meant two things, so it's two labels now.
STILL = "Still collecting"           # under 100 finished picks, or tracked under 3 weeks (was Too new to judge)
BACK = "Can come back"               # practice only, 100+ picks, 3 weeks, ahead after fees: waits for her word
MOVE = "Losing: move to practice?"   # on Bet now, 100+ picks, 3 weeks, not ahead after fees: waits for her word
ON_BET_NOW, PRACTICE_ONLY = "On Bet now", "Practice only"   # was "Bet now kind" / "practice kind"


# Dec 21 (her "3) yes"): a kind far behind is judged early, before 100 picks or 3 weeks: at
# FAR_MIN_PICKS finished picks once it's FAR_Z of its normal swing behind the prices it paid.
FAR_MIN_PICKS = 30
FAR_Z = -2.5


def far_behind(st):
    return bool(st and st.get("n", 0) >= FAR_MIN_PICKS and st.get("z") is not None
                and st["z"] <= FAR_Z and st.get("pnl", 0) < 0)


def rule_label(st, live, days=None, need=RULE_DAYS):
    """Her rule (Dec 15) as one label: under 100 finished picks in 3 weeks is Still collecting;
    with 100+, a kind on Bet now is Ahead (up after fees) or Losing: move to practice? (down: her rule
    says practice, and she decides); a practice kind is Can come back when it's up (it meets her rule to
    come back) or Behind. `need` is the tracking it needs: 21 days, or 3 game weeks for football."""
    if st and far_behind(st) and (st["n"] < RULE_PICKS or (days is not None and days < need)):
        return MOVE if live else "Behind"
    if not st or st["n"] < RULE_PICKS or (days is not None and days < need):
        return STILL
    up = st["pnl"] > 0
    if live:
        return "Ahead" if up else MOVE
    return BACK if up else "Behind"


def _skip(rows, skip_day):
    """Dec 17 (Reflect): the picks as they stood before one game day's results came in."""
    if not skip_day:
        return rows
    return [r for r in rows if str(r["market_date"] or "")[:10] != skip_day]


def kind_health(db, cfg, now=None, skip_day=None):
    """Dec 14 (her question: why does every prop say Not beating Kalshi, then show an edge?):
    how each kind of pick did over the last window_days (3 weeks), at 1 share after the fee.
    Dec 15 (her audit): one pick set per kind. A kind that can show on Bet now is judged on the
    picks that would have shown there under today's rules (on_bet_now); its other picks are in
    "kept_off". A practice-only kind is judged on all its picks. Dec 17: thin-day picks count
    under their own kind, and a few kinds count a longer span (span_of). Each stats dict has "name", "live",
    "label" (rule_label), "behind" (100+ picks and down after fees) and "kept_off".
    Dec 16: also "days", whole days since the kind's first finished pick (capped at 21), so
    the label waits for both parts of her rule and the Record bar can show them. Football
    kinds count the last 6 game weeks and 3 game weeks of tracking ("weekly", "need_days").
    Practice picks only."""
    s = settings(cfg)
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=int(s["window_days"]))).isoformat(timespec="seconds")
    every = db.q("""SELECT * FROM picks
                    WHERE result IN ('won','lost') AND price IS NOT NULL
                    AND category IN ('props','sports','weather','combo')""")
    every = _skip(every, skip_day)
    byk = defaultdict(list)
    first = {}
    for r in every:
        k = pick_group(r)
        byk[k].append(r)
        md = str(r["market_date"] or "")[:10]
        if md and (k not in first or md < first[k]):
            first[k] = md
    weeks = football_weeks(every)
    out = {}
    for kind, rows in byk.items():
        name = kind_name(kind)
        span = span_of(name)
        keep, weekly = _window(rows, since, weeks, span, now)
        if not keep:
            continue
        shown, off = [], []
        for r in keep:
            (shown if on_bet_now(r, cfg) else off).append(r)
        live = kind_live(kind, cfg)
        judged = shown if live else shown + off
        st = stats(judged)
        st["name"] = name
        st["live"] = live
        _rule_parts(st, judged, first.get(kind), now, weeks, weekly, s["window_days"], span)
        st["label"] = rule_label(st, live, st["days"], st["need_days"])
        st["behind"] = (st["n"] >= RULE_PICKS and st["days"] >= st["need_days"] and st["pnl"] <= 0) or far_behind(st)
        st["kept_off"] = stats(off) if live and off else None
        out[kind] = st
    return out


def is_behind(st, cfg):
    s = settings(cfg)
    return bool(st and st["n"] >= int(s["behind_min_picks"]) and st["avg_cents"] <= float(s["behind_avg_cents"])
                and st["z"] <= float(s["behind_z"]))


def practice_reason(row, cfg):
    """Why a practice pick was kept off Bet now, as a group name for Record ("NFL props before
    game day"), or None when it would show on Bet now. Checked in the order the page applies its
    rules (the Dec 15 study's groups)."""
    if on_bet_now(row, cfg):
        return None
    pk = (cfg or {}).get("picks") or {}
    po = pk.get("practice_only") or {}
    keys = row.keys() if hasattr(row, "keys") else []
    tier = row["tier"] if "tier" in keys else None
    cat, side = row["category"], row["side"]
    series = str(row["ticker"] or "").split("-")[0]
    if tier == "paused":
        return PAUSED
    from .betnow import watch, WATCH
    if watch(row, cfg) and not _plain_practice(row, cfg):
        return WATCH
    if cat == "weather":
        return "Weather"
    hidden = set(pk.get("hidden_kinds") or [])
    if cat in hidden:
        return kind_name(health_kind(row))
    from .closing import (coin_flip, too_pricey, stale_odds, before_game_day, form_against, practice_series,
                          game_start, _when, early_no, away_game, AWAY_NAME)
    floor_name = None
    if cat == "props" and f"props-{side}" in hidden and tier not in ("smaller", "eight"):
        shown = (pk.get("shown_series") or {}).get(f"props-{side}") or {}
        if series not in shown:
            return kind_name(health_kind(row))
        floor = shown.get(series) if isinstance(shown, dict) else None
        if floor and float(row["price"] or 0) < float(floor) - 1e-9:
            # Dec 25 (her yes to the drawing): a pick under the lowest price goes to its own row only
            # when no other practice rule keeps it off, so no pick counts in two rows. Before, this
            # came first and took in every pick kept off Bet now, at any price (255 rebounds Yes).
            floor_name = f"{kind_name(health_kind(row))} under {round(float(floor) * 100)}¢"
    try:
        if cat == "sports" and practice_series(row, po):
            return kind_name(health_kind(row))
        if coin_flip(row, cfg):
            return "Props bet No at 40 to 60¢"
        if too_pricey(row, po):
            return f"Props and games {float(po.get('max_entry_cents', 93)):g}¢+ with the fee"
        if cat == "props" and stale_odds(row, po):
            return "NBA props on sportsbook odds over 3 hours old"
        if cat == "props" and before_game_day(row, po):
            return "NFL props before game day"
        if cat == "props" and form_against(row, po):
            return "Props whose last games point the other way"
        from .close_line import practice_close, NAME as CLOSE_NAME
        if practice_close(row, cfg):
            return CLOSE_NAME
        if away_game(row, po):
            return AWAY_NAME
        # Dec 23 (her "Yes do 1234"): a pick kept off for being shown 12+ hours early stays in
        # that group even when its kind is practice only. Before, a kind moved to practice (threes
        # No, Dec 22) took in its early picks too, so its practice row counted 187 picks where its
        # Bet now row had counted 103.
        if early_no(row, po, row["created_at"] if "created_at" in keys else None):
            return f"NBA No props shown {float(po.get('early_hours', 12)):g}+ hours before tip-off"
    except Exception:
        pass
    if floor_name:
        return floor_name
    if cat == "props" and side == "no":
        if series in (po.get("no_series") or ()):
            return kind_name(health_kind(row))
        floor = (po.get("no_series_from_cents") or {}).get(series)
        if floor is not None and float(row["price"] or 0) * 100 >= float(floor) - 1e-9:
            # Dec 21: named for its own series (receptions), not the pool it joined for the verdict.
            return f"{kind_name(f'props|{series}|{side}')} at {float(floor):g}¢+"
        if series.startswith(tuple(po.get("morning_series") or ())):
            return f"NBA No props shown {float(po.get('early_hours', 12)):g}+ hours before tip-off"
    return "Other practice-only picks"


def _plain_practice(row, cfg):
    """True when a pick would be kept off Bet now even without the strict Bet now (a hidden or
    practice-only kind), so it stays in that kind's own practice row, not Watchlist / Practice."""
    from . import betnow
    off = dict(cfg or {})
    off["picks"] = dict((cfg or {}).get("picks") or {}, betnow={})
    try:
        return not on_bet_now(row, off)
    except Exception:
        return False


# Dec 16 (her ask: what does "Paused smaller-bet types" mean?): thin-day picks of a type the app
# paused for losing (closing.paused_types). None since Dec 15, so it isn't a kind that can come
# back: it's left off "Could a practice-only kind come back?" and stays in the totals and How it went lately.
PAUSED = "Thin-day picks the app paused for losing"


def _price_floor_groups(cfg):
    """Dec 17 (her yes): the practice groups made by a price floor on a Bet now kind ("NFL
    receptions No at 70¢+"). They can't reach 100 picks and their rule doesn't need a verdict, so
    they have no row under Could a practice-only kind come back?; their picks still count in the
    totals, How it went lately and Latest results, and on their kind's row as kept off Bet now."""
    po = (((cfg or {}).get("picks") or {}).get("practice_only") or {})
    return {f"{kind_name(f'props|{s}|no')} at {float(c):g}¢+"   # Dec 21: own series name, as practice_reason
            for s, c in (po.get("no_series_from_cents") or {}).items()}


def _group_stats(name, rows, weekly, first, now, weeks, window_days):
    st = dict(_pick_stats(rows), name=name)
    _rule_parts(st, rows, first, now, weeks, weekly, window_days, span_of(name))
    st["label"] = rule_label(st, False, st["days"], st["need_days"])
    return st


def _pick_stats(rows):
    """stats() for any finished picks, with money at 1 share after the fee."""
    return stats([r for r in rows if r["price"] is not None])


def practice_summary(db, cfg, now=None, skip_day=None):
    """Record's Practice summary (Dec 15, her plan v3), all at 1 share after Kalshi's fee:
    the last window_days split into picks that would show on Bet now under today's rules and
    practice-only picks, all picks, and all-time. Also the groups kept off Bet now (by
    practice_reason) for "Could a practice-only kind come back?", and the last game day and last 7
    days by group for "How it went lately". Practice picks only, never her bets."""
    s = settings(cfg)
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=int(s["window_days"]))).isoformat(timespec="seconds")
    rows = _skip(db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL"), skip_day)
    whys = [practice_reason(r, cfg) for r in rows]
    recent = [r for r in rows if (r["created_at"] or "") >= since]
    live, prac = [], []
    for r, why in zip(rows, whys):
        if (r["created_at"] or "") < since:
            continue
        (live if why is None else prac).append(r)
    days = sorted({str(r["market_date"])[:10] for r in rows if r["market_date"]})
    # Dec 16: each practice group's first finished pick (all-time), for the tracking half of her
    # rule, and its picks in its own window (football: the last 6 game weeks).
    first_by, by_why = {}, defaultdict(list)
    for r, why in zip(rows, whys):
        if not why:
            continue
        by_why[why].append(r)
        md = str(r["market_date"] or "")[:10]
        if md and (why not in first_by or md < first_by[why]):
            first_by[why] = md
    weeks = football_weeks(rows)
    groups = {}
    off_rows = _price_floor_groups(cfg)
    for why, rs in by_why.items():
        if why == PAUSED:
            continue   # Dec 16: no new paused picks since Dec 15; still in the totals above
        if why in off_rows:
            continue   # Dec 17 (her yes): counted on its kind's Bet now row as kept off, not a row of its own
        keep, weekly = _window(rs, since, weeks, span_of(why), now)
        if keep:
            groups[why] = (keep, weekly)
    from .closing import _eastern_date
    today = _eastern_date(now.isoformat()) or now.date().isoformat()
    past = [d for d in days if d < today]
    last = past[-1] if past else None
    week0 = (date.fromisoformat(last) - timedelta(days=6)).isoformat() if last else None
    lately = defaultdict(lambda: {"last": [], "week": []})
    for r, why in zip(rows, whys):
        md = str(r["market_date"] or "")[:10]
        if not last or md < week0 or md > last:
            continue
        key = why or "__live__"
        lately[key]["week"].append(r)
        if md == last:
            lately[key]["last"].append(r)
    # Dec 16 (text audit #20): both ends in Eastern time, so the span doesn't jump a day after 7 PM.
    from .closing import _eastern_date
    first = min(((_eastern_date(str(r["created_at"])) or str(r["created_at"])[:10]) for r in recent
                 if r["created_at"]), default=None)
    return {"window": int(s["window_days"]), "from": first,
            "to": _eastern_date(now.isoformat()) or now.date().isoformat(),
            "live": _pick_stats(live), "practice": _pick_stats(prac), "all": _pick_stats(recent),
            "ever": _pick_stats(rows), "ever_from": days[0] if days else None,
            "groups": {k: _group_stats(k, v, w, first_by.get(k), now, weeks, s["window_days"])
                       for k, (v, w) in groups.items()},
            "last_day": last, "week_from": week0,
            "lately": {k: {"last": _pick_stats(v["last"]), "week": _pick_stats(v["week"])} for k, v in lately.items()}}
