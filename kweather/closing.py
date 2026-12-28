"""Closing price check: did Kalshi's price move toward the app's pick before the
game started?

Sharp bettors grade themselves this way (they call it closing line value).
Wins and losses take hundreds of bets to mean anything; whether the price moved
your way by the start shows up in a few dozen. A pick bought at 40¢ whose side
costs 46¢ just before tipoff beat the close by 6¢.

The "close" here is Kalshi's price for the pick's side the last time the app
read it before the game began. The app runs once an hour, so that's up to an
hour before the start, not the very last trade.

Any pick can use this: save its start with save_start (pipeline.record does it
for any market that carries a 'starts_at'), and closing_price / grade read it back.
"""
import re
from collections import defaultdict
from datetime import datetime, timezone

KIND_WORDS = {"book": "Sportsbook line", "alt": "Sportsbook alternate line",
              "stretched": "Stretched sportsbook line",
              "recent": "Recent games only", "game": "Games", "other": "Other"}


def save_start(db, ticker, start_iso):
    if ticker and start_iso:
        db.x("INSERT OR REPLACE INTO market_starts VALUES (?,?)", (ticker, str(start_iso)))


def start_of(db, ticker):
    r = db.q("SELECT start FROM market_starts WHERE ticker=?", (ticker,))
    return r[0]["start"] if r else None


def _norm(ts):
    """Any saved timestamp as a comparable UTC string (YYYY-MM-DDTHH:MM:SS)."""
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def closing_price(db, ticker, side, start=None):
    """Kalshi's buy price for `side` the last time the app read it before the game
    started, or None when the start isn't known or nothing was read before it."""
    start = start or start_of(db, ticker)
    s = _norm(start)
    if not s:
        return None
    for r in db.q("""SELECT evaluated_at, side, price FROM evaluations WHERE ticker=? AND price IS NOT NULL
                     ORDER BY evaluated_at DESC""", (ticker,)):
        at = _norm(r["evaluated_at"])
        if not at or at >= s:
            continue
        # Only the other side was read then: its buy price leaves roughly this side's.
        return r["price"] if r["side"] == side else _other_side(db, ticker, side, r["evaluated_at"], r["price"])
    return None


def _other_side(db, ticker, side, at, other_price):
    r = db.q("SELECT price FROM evaluations WHERE ticker=? AND side=? AND evaluated_at=? AND price IS NOT NULL",
             (ticker, side, at))
    return r[0]["price"] if r else 1 - other_price


def prop_kind(model_version):
    v = model_version or ""
    if "recent-games-kalshi" in v:
        return "recent"
    if "estimate" in v:
        return "stretched"
    if "props-alt" in v:
        return "alt"
    if v.startswith("sportsbook-props") or "props-books" in v:
        return "book"
    return "other"


def grade(db, now_iso, category="props", kind_fn=prop_kind):
    """{kind: {name, n, beat, cents}} over picks whose game has started: n picks with a
    close, how many beat it, and the average move in cents (+ = toward the pick)."""
    now = _norm(now_iso)
    out = defaultdict(lambda: {"n": 0, "beat": 0, "moves": []})
    for p in db.q("""SELECT p.ticker, p.side, p.price, p.model_version, s.start FROM picks p
                     JOIN market_starts s ON s.ticker=p.ticker
                     WHERE p.category=? AND p.price IS NOT NULL""", (category,)):
        st = _norm(p["start"])
        if not st or (now and st > now):
            continue  # game not started: no close yet
        close = closing_price(db, p["ticker"], p["side"], p["start"])
        if close is None:
            continue
        d = out[kind_fn(p["model_version"])]
        mv = close - p["price"]
        d["n"] += 1
        d["beat"] += mv > 0.005
        d["moves"].append(mv)
    res = {}
    for k, d in out.items():
        res[k] = {"name": KIND_WORDS.get(k, k), "n": d["n"], "beat": d["beat"],
                  "cents": 100 * sum(d["moves"]) / len(d["moves"])}
    return res


SERIES_WORDS = {"KXNFLRECYDS": "NFL receiving yards", "KXNFLRSHYDS": "NFL rushing yards",
                "KXNFLPASSYDS": "NFL passing yards", "KXNFLREC": "NFL catches",
                "KXNBAPTS": "NBA points", "KXNBAREB": "NBA rebounds", "KXNBAAST": "NBA assists",
                "KXNBA3PT": "NBA threes"}


def _smaller_type_stats(db):
    """Settled smaller-bet player props by (series, side): bets with a closing price, the
    average move of Kalshi's price toward the pick (in dollars, summed), money and wins."""
    acc = defaultdict(lambda: {"n": 0, "moves": 0.0, "pnl": 0.0, "won": 0})
    for p in db.q("""SELECT ticker, side, price, result, pnl_dollars, stake FROM picks
                     WHERE category='props' AND tier IN ('smaller','paused') AND price IS NOT NULL
                     AND result IN ('won','lost')"""):
        c = closing_price(db, p["ticker"], p["side"])
        if c is None:
            continue
        d = acc[(p["ticker"].split("-")[0], p["side"])]
        d["n"] += 1
        d["moves"] += c - p["price"]
        d["pnl"] += (p["pnl_dollars"] or 0) / (p["stake"] or 1)  # Dec 16: 1 share (sign unchanged)
        d["won"] += p["result"] == "won"
    return acc


def _summary(k, d):
    return {"n": d["n"], "cents": 100 * d["moves"] / d["n"], "pnl": d["pnl"], "won": d["won"],
            "name": SERIES_WORDS.get(k[0], k[0])}


def paused_types(db, cfg, now_iso=None):
    """Smaller-bet prop types to keep off the page for now: {(series, side): stats}.

    Sharp bettors judge a kind of bet by whether the price moves their way before the
    game starts, because wins and losses take hundreds of bets to settle down. A type
    is paused when, over at least `min_picks` settled smaller bets with a closing price,
    Kalshi's price moved toward the pick by `min_move_cents` or less on average AND the
    type has lost money. Paused bets are still logged and graded as practice, so a type
    comes back on its own once its record recovers."""
    pc = ((cfg.get("picks") or {}).get("pause") or {})
    if not pc.get("enabled", False):
        return {}
    need = int(pc.get("min_picks", 15))
    floor = float(pc.get("min_move_cents", 0))
    out = {}
    for k, d in _smaller_type_stats(db).items():
        s = _summary(k, d)
        if d["n"] >= need and s["cents"] <= floor and d["pnl"] < 0:
            out[k] = s
    return out


def proven_types(db, cfg, now_iso=None):
    """Smaller-bet prop types that have earned more shares: {(series, side): stats}.

    The mirror of paused_types: over at least `min_picks` settled smaller bets, Kalshi's
    price moved toward the pick by at least `min_move_cents` on average before the game
    (the sign the app is seeing something real, not luck) AND the type has made money.
    Both have to hold, so a lucky streak alone doesn't count. A type drops back to the
    normal share count by itself as soon as either slips."""
    pc = ((cfg.get("picks") or {}).get("step_up") or {})
    if not pc.get("enabled", False):
        return {}
    need = int(pc.get("min_picks", 20))
    floor = float(pc.get("min_move_cents", 0.25))
    held_back = set(pc.get("held_back") or [])
    out = {}
    for k, d in _smaller_type_stats(db).items():
        if k[0] in held_back:
            continue
        s = _summary(k, d)
        if d["n"] >= need and s["cents"] >= floor and d["pnl"] > 0:
            out[k] = s
    return out


def cut_stats(db):
    """Practice record of the picks the books' own far-line prices cut, by (series, side):
    bets, wins, the win rate needed to break even (average price plus fee), money per share
    after fees, and the first and last game day."""
    from .props import CUT_SCHEMA
    db.x(CUT_SCHEMA)
    acc = defaultdict(lambda: {"n": 0, "won": 0, "need": 0.0, "pnl": 0.0, "first": None, "last": None,
                               "open": 0})
    for r in db.q("SELECT ticker, side, price, fee, result, pnl_dollars, market_date FROM cut_practice"):
        d = acc[(r["ticker"].split("-")[0], r["side"])]
        if r["result"] is None:
            d["open"] += 1
            continue
        if r["result"] not in ("won", "lost"):
            continue  # settled at a set price (player out, game cancelled): not counted
        d["n"] += 1
        d["won"] += r["result"] == "won"
        d["need"] += (r["price"] or 0) + (r["fee"] or 0)
        d["pnl"] += r["pnl_dollars"] or 0
        day = r["market_date"]
        d["first"] = day if not d["first"] or day < d["first"] else d["first"]
        d["last"] = day if not d["last"] or day > d["last"] else d["last"]
    out = {}
    for k, d in acc.items():
        n = d["n"]
        out[k] = {"name": SERIES_WORDS.get(k[0], k[0]), "n": n, "won": d["won"], "open": d["open"],
                  "win_rate": d["won"] / n if n else None, "break_even": d["need"] / n if n else None,
                  "pnl": d["pnl"], "first": d["first"], "last": d["last"]}
    return out


def cut_ready(db, cfg):
    """Cut kinds the app prices the old way again: the ones cut_met finds, but only while
    cut_practice.auto_back is on. Off since Dec 15 (her rule: nothing goes back to Bet now until
    she says so), so a kind that meets the rule shows as Can come back on Record instead."""
    pc = ((cfg.get("picks") or {}).get("cut_practice") or {})
    return cut_met(db, cfg) if pc.get("auto_back", True) else {}


def cut_met(db, cfg):
    """Cut kinds that have earned their way back: {(series, side): stats}. All of these have
    to hold: tracked for at least `min_days` game days, at least `min_picks` settled bets, a
    win rate above the break-even rate (price plus Kalshi's fee), and ahead after fees. Once back, its
    picks are ordinary smaller bets again, so the pause rule takes the kind off if it slips."""
    pc = ((cfg.get("picks") or {}).get("cut_practice") or {})
    if not pc.get("enabled", False):
        return {}
    need, days = int(pc.get("min_picks", 30)), int(pc.get("min_days", 14))
    out = {}
    for k, s in cut_stats(db).items():
        if not s["n"] or not s["first"]:
            continue
        span = (datetime.fromisoformat(s["last"]) - datetime.fromisoformat(s["first"])).days + 1
        s = dict(s, days=span)
        if s["n"] >= need and span >= days and s["win_rate"] > s["break_even"] and s["pnl"] > 0:
            out[k] = s
    return out


def coin_flip(row, cfg):
    """True for a No player prop whose price sits in picks.coin_flip's range (40 to 60¢): close
    to a coin flip, where a small miss in the odds flips the result and Kalshi's fee is at its
    biggest. Since Dec 2 these stay off Bet now; they're still logged and graded as practice."""
    cc = (cfg.get("picks") or {}).get("coin_flip")
    if not cc or row["category"] != "props" or row["side"] != "no" or row["price"] is None:
        return False
    cents = round(float(row["price"]) * 100)
    return int(cc.get("low_cents", 40)) <= cents < int(cc.get("high_cents", 60))


def _eastern_hour(stamp):
    """The hour (0-23, US Eastern) of an ISO time, or None."""
    if not stamp:
        return None
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return t.astimezone(ZoneInfo("America/New_York")).hour
    except Exception:
        return (t.astimezone(timezone.utc).hour - 5) % 24


def first_shown(row):
    """When the app first showed this pick: the pick's own first time when the row has it
    (logged_at on page rows), else when this evaluation ran."""
    keys = row.keys() if hasattr(row, "keys") else []
    for k in ("logged_at", "first_shown", "evaluated_at"):
        if k in keys and row[k]:
            return row[k]
    return None


def odds_age_hours(row):
    """Hours between when this evaluation ran (or, for a row from picks, when the pick was first
    shown) and when the sportsbook odds behind it were read (odds_at), or None when the row
    doesn't say."""
    keys = row.keys() if hasattr(row, "keys") else []
    seen = next((row[k] for k in ("evaluated_at", "created_at") if k in keys and row[k]), None)
    if "odds_at" not in keys or not row["odds_at"] or not seen:
        return None
    try:
        a = datetime.fromisoformat(str(row["odds_at"]).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(seen).replace("Z", "+00:00"))
    except ValueError:
        return None
    if a.tzinfo is None:
        a = a.replace(tzinfo=timezone.utc)
    if b.tzinfo is None:
        b = b.replace(tzinfo=timezone.utc)
    return (b - a).total_seconds() / 3600


def stale_odds(row, po):
    """True when a prop in po["odds_series"] went by sportsbook odds older than
    po["max_odds_age_hours"] (see practice_only)."""
    most = po.get("max_odds_age_hours")
    prefixes = tuple(po.get("odds_series") or ())
    if most is None or not prefixes or not str(row["ticker"]).startswith(prefixes):
        return False
    age = odds_age_hours(row)
    return age is not None and age > float(most)


def _eastern_date(stamp):
    """The US Eastern calendar date (YYYY-MM-DD) of an ISO time, or None."""
    if not stamp:
        return None
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return t.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:
        from datetime import timedelta
        return (t.astimezone(timezone.utc) - timedelta(hours=5)).date().isoformat()


def eastern_day(stamp, back_minutes=0):
    """Dec 27 (her yes): the Eastern calendar day of a stored UTC time, so an evening game or an
    hour that ends late at night counts on its own day, not the next UTC day. back_minutes moves
    the time earlier first (an hour that closes at exactly midnight belongs to the day before).
    Falls back to the first 10 characters when the time can't be read."""
    if not stamp:
        return None
    if len(str(stamp)) <= 10:
        return str(stamp)   # a bare date is already a day
    if back_minutes:
        try:
            from datetime import timedelta
            t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
            stamp = (t - timedelta(minutes=back_minutes)).isoformat()
        except ValueError:
            return str(stamp)[:10]
    return _eastern_date(stamp) or str(stamp)[:10]


def before_game_day(row, po):
    """True for a prop in po["game_day_series"] (NFL) seen before its game's day, Eastern
    (see practice_only). Goes by this run's time (or, for a row from picks, when the pick was
    first shown), so a pick seen Saturday comes back to Bet now on Sunday."""
    prefixes = tuple(po.get("game_day_series") or ())
    if not prefixes or not str(row["ticker"]).startswith(prefixes):
        return False
    keys = row.keys() if hasattr(row, "keys") else []
    seen = next((row[k] for k in ("evaluated_at", "created_at") if k in keys and row[k]), None)
    day = _eastern_date(seen)
    game = str(row["market_date"])[:10] if "market_date" in keys and row["market_date"] else None
    return bool(day and game and day < game)


FORM = re.compile(r"Last (\d+) games: \d+\+ in (\d+) of \d+")


def practice_stopped(row, cfg, now_iso):
    """Dec 24 (her yes to "stop" both): the name of a practice kind that no longer logs new picks,
    or None. No props at 40 to 60¢ stop from Dec 24; props whose last games point the other way stop
    after their opposite-side test ends (Jan 7), so that test keeps getting its picks.
    picks.practice_stopped: {coin_flip: "2026-12-24", form_against: "2027-01-08"}."""
    stops = ((cfg or {}).get("picks") or {}).get("practice_stopped") or {}
    if not stops or row.get("category") != "props":
        return None
    day = str(now_iso or "")[:10]
    po = ((cfg.get("picks") or {}).get("practice_only") or {})
    if stops.get("coin_flip") and day >= str(stops["coin_flip"]) and coin_flip(row, cfg):
        return "Props bet No at 40 to 60¢"
    if stops.get("form_against") and day >= str(stops["form_against"]) and form_against(row, po):
        return "Props whose last games point the other way"
    return None


STOP_NAMES = {"coin_flip": "Props bet No at 40 to 60¢", "form_against": "Props whose last games point the other way"}


def stopped_kinds(cfg, today):
    """{practice kind's Record name: the day it stopped} for the stops in picks.practice_stopped
    that have started by `today` (a date or 'YYYY-MM-DD'). Record shows them under Stopped."""
    stops = ((cfg or {}).get("picks") or {}).get("practice_stopped") or {}
    day = str(today)[:10]
    return {STOP_NAMES[k]: str(v)[:10] for k, v in stops.items() if k in STOP_NAMES and v and day >= str(v)[:10]}


def form_against(row, po):
    """True for a player prop whose recent games point the other way: the player's hit rate on
    this pick's side over the last games (from the pick's reason) is po["form_against_points"]
    or more points below the price paid (see practice_only)."""
    pts = po.get("form_against_points")
    keys = row.keys() if hasattr(row, "keys") else []
    if pts is None or "reason" not in keys or not row["reason"] or row["price"] is None:
        return False
    m = FORM.search(str(row["reason"]))
    if not m or not int(m.group(1)):
        return False
    rate = int(m.group(2)) / int(m.group(1))
    side_rate = rate if row["side"] == "yes" else 1 - rate
    return side_rate <= float(row["price"]) - float(pts) / 100


LATE_MATE_RE = re.compile(r"News after these odds were read: (.+?) (?:is|are) out\.")


def late_mate(row, po):
    """The teammates' names (a true value) for a No player prop in po["late_mate_series"] whose
    reason says a key teammate was ruled out after its sportsbook odds were read, else ''. Dec 26
    (her "Yes to all"): Samaje Perine's No was priced on odds read before Chase Brown was ruled out.
    Goes by this run's reason, so the pick comes back after the next odds read if it still passes."""
    prefixes = tuple(po.get("late_mate_series") or ())
    keys = row.keys() if hasattr(row, "keys") else []
    if (not prefixes or row["side"] != "no" or not str(row["ticker"]).startswith(prefixes)
            or "reason" not in keys or not row["reason"]):
        return ""
    m = LATE_MATE_RE.search(str(row["reason"]))
    return m.group(1).strip() if m else ""


def practice_series(row, po):
    """True for a game winner whose series is in po['sports_series'] (see practice_only)."""
    series = str(row["ticker"] or "").split("-")[0]
    return series in set(po.get("sports_series") or ())


def too_pricey(row, po):
    """True when price plus the fee per share is at least po['max_entry_cents']. Uses the
    row's own fee when it has one, else Kalshi's taker fee on 1 share."""
    cut = po.get("max_entry_cents")
    if cut is None:
        return False
    try:
        price = float(row["price"])
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    try:
        fee = row["fee"]
    except (KeyError, IndexError):
        fee = None
    if fee is None:
        from .fees import fee_per_contract
        fee = fee_per_contract(price, 1)
    return (price + float(fee)) * 100 >= float(cut) - 1e-9


def practice_only(row, cfg, shown_at=None):
    """True for a pick that stays off Bet now and is only tracked as practice (still logged,
    graded and shown on Record):
    - coin flips: No player props priced 40 to 60¢ (coin_flip);
    - No player props in picks.practice_only.no_series (Dec 3: NBA rebounds No won 54 of 78
      since Nov 20 when their prices implied about 57, -$2.64 a share);
    - No player props in picks.practice_only.no_series_from_cents priced at or above that
      series' cents (Dec 14: NFL receptions No at 70c+ won 31 of 41 in practice since Nov 20,
      -$2.39 a share at 1 share, while under 70c won 17 of 26, +$1.57);
    - No player props in picks.practice_only.morning_series (NBA) first shown
      picks.practice_only.early_hours or more before tip-off (Dec 14: NBA No props first shown
      12h+ before tip lost 6.6c a share over 252 in practice, 6 to 12h +3.4c over 139). When the
      game's start isn't known, the older rule: first shown before
      picks.practice_only.morning_before_hour, Eastern (Dec 3: NBA ones first shown before noon
      won 56 of 89 since Nov 20 when prices implied about 65, -$8.75 a share, and the ones still
      shown after noon did no better; after noon 153 of 201 vs about 145, +$7.96. NFL mornings
      were about even, -$0.82 over 102, so NFL isn't covered).
    - player props in picks.practice_only.odds_series (NBA) priced from sportsbook odds read
      more than picks.practice_only.max_odds_age_hours before this run (Dec 4: NBA prop picks
      first flagged on odds 3 to 5 hours old lost $4.14 a share over 57, 5 to 8 hours old
      $5.35 over 88; under 3 hours about even). Goes by this run's odds, so a pick comes back
      to Bet now when fresh odds are read.
    - player props in picks.practice_only.game_day_series (NFL) seen before game day, Eastern
      (Dec 5: NFL prop picks first shown more than a day before kickoff won 60 of 79 when
      prices implied about 61, -$2.33 a share; on game day 64 of 74 vs about 58, +$5.11).
    - player props whose last games point the other way (form_against; Dec 13: 63 such picks
      lost 3.6c a share, 39 since Dec 5 lost 5.5c; practice first to check).
    - props and games costing picks.practice_only.max_entry_cents or more, price plus fee
      (too_pricey; Dec 13: practice picks at 93 to 96c after the fee won 54 of 62 when prices
      implied about 58, -7.0c a share; 86 to 93c +1.3c over 486).
    - No player props in picks.practice_only.late_mate_series (NBA, NFL) whose sportsbook odds were
      read before a key teammate was ruled out (late_mate; Dec 26, her "Yes to all").
    - game winners in picks.practice_only.sports_series (Dec 15, on her yes: over the last 3
      weeks on Bet now, men's college basketball winners won 18 of 50, -5.5c a share, and NBA
      winners 12 of 27, -1.7c).
    `shown_at` is when the pick was first shown, if the row doesn't carry it."""
    if coin_flip(row, cfg):
        return True
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    if po and row["category"] == "sports" and practice_series(row, po):
        return True
    if po and row["category"] in ("props", "sports") and too_pricey(row, po):
        return True
    if po and row["category"] == "props" and stale_odds(row, po):
        return True
    if po and row["category"] == "props" and before_game_day(row, po):
        return True
    if po and row["category"] == "props" and form_against(row, po):
        return True
    if po and row["category"] == "props" and late_mate(row, po):
        return True
    if row["category"] == "props" and row["side"] == "yes":
        from .close_line import practice_close   # Dec 21 (her "3) yes"): close to average is practice now
        if practice_close(row, cfg):
            return True
    if not po or row["category"] != "props" or row["side"] != "no":
        return False
    series = str(row["ticker"]).split("-")[0]
    if series in set(po.get("no_series") or []):
        return True
    floor = (po.get("no_series_from_cents") or {}).get(series)
    if floor is not None and row["price"] is not None and float(row["price"]) * 100 >= float(floor) - 1e-9:
        return True
    if away_game(row, po):
        return True
    return early_no(row, po, shown_at)


def early_no(row, po, shown_at=None):
    """True for an NBA No prop (practice_only.morning_series) first shown early_hours or more
    before tip-off, or, with no start time known, before morning_before_hour Eastern."""
    if not po or row["category"] != "props" or row["side"] != "no":
        return False
    prefixes = tuple(po.get("morning_series") or ())
    if prefixes and str(row["ticker"]).startswith(prefixes):
        shown = shown_at or first_shown(row)
        early = po.get("early_hours")
        start = game_start(row["ticker"]) if early is not None else None
        seen = _when(shown)
        if start is not None and seen is not None:
            # Dec 14, on her yes: by hours before tip-off instead of the time of day.
            return (start - seen).total_seconds() / 3600 >= float(early)
        cut = po.get("morning_before_hour")   # no start time known: the old time-of-day rule
        hour = _eastern_hour(shown)
        if cut is not None and hour is not None and hour < int(cut):
            return True
    return False


AWAY_NAME = "NBA points No with the player's team away"


def away_game(row, po):
    """Dec 23 (her "Yes do 1234"): NBA points No picks with the player's team away
    (practice_only.away_series) are practice only. Since Nov 20 they won 115 of 164 when the app
    expected 126, -$5.45 at 1 share after fees, while home games were about even (+$0.27 on 191)."""
    if not po or row["category"] != "props" or row["side"] != "no":
        return False
    series = str(row["ticker"]).split("-")[0]
    if series not in set(po.get("away_series") or ()):
        return False
    from .home_away import where
    return where(row["ticker"]) == "away"


# The game start times (market_starts), read from the run's database. storage.DB registers
# itself here, so practice_only can tell how long before tip-off a pick was first shown.
_DB = None
_STARTS = {}


def use_db(db):
    global _DB, _STARTS
    _DB, _STARTS = db, {}
    _KEYSTARTS.clear()


def _when(stamp):
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def twin_ticker(ticker):
    """The other listing of the same player bet: KXNBAPTSPROT-... <-> KXNBAPTS-...; None if none."""
    from .kinds import same_market
    from .marks import twin_of
    t = str(ticker or "")
    base = same_market(t)
    return base if base != t else twin_of(t)


def majority_start(starts):
    """The start most of a game's markets have saved (ties: the earliest). Dec 28 (her yes,
    "Started" fix): it used to take the earliest, so one market saved with the wrong night's
    start made the whole game read Started a day early."""
    seen = {}
    for st in starts:
        n = _norm(st)
        if n:
            c, first = seen.get(n, (0, st))
            seen[n] = (c + 1, first)
    if not seen:
        return None
    n = min(seen, key=lambda k: (-seen[k][0], k))
    return seen[n][1]


def ticker_day(ticker):
    """The game's date written in a sports ticker (KXNBAREB-26DEC27PHILAC-... -> '2026-12-27')."""
    from .sources.kalshi import MONTHS
    parts = str(ticker or "").split("-")
    m = re.match(r"(\d{2})([A-Z]{3})(\d{2})", parts[1]) if len(parts) > 1 else None
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return datetime(2000 + int(m.group(1)), MONTHS[m.group(2)], int(m.group(3))).date().isoformat()
    except ValueError:
        return None


_KEYSTARTS = {}


def game_start(ticker):
    """When this market's game starts (aware datetime): its own saved start; else its twin
    listing's; else the start most of the same game's markets have. None when unknown."""
    if _DB is None or not ticker:
        return None
    if ticker in _STARTS:
        return _STARTS[ticker]
    parts = str(ticker).split("-")
    key = parts[1] if len(parts) > 1 else None
    try:
        st = start_of(_DB, ticker)
        if not st:
            tw = twin_ticker(ticker)
            st = start_of(_DB, tw) if tw else None
        if not st and key:
            if key not in _KEYSTARTS:
                r = _DB.q("SELECT start FROM market_starts WHERE ticker LIKE ? OR ticker LIKE ?",
                          (f"%-{key}-%", f"%-{key}"))
                _KEYSTARTS[key] = majority_start([x["start"] for x in r])
            st = _KEYSTARTS[key]
    except Exception:
        return None
    t = _when(st) if st else None
    _STARTS[ticker] = t
    return t


def repair_nba_starts(db):
    """Dec 28 (her yes, "Started" fix): NBA starts saved on another night than the market's own
    date (the props lookup took the team's next game, Friday's, for Sunday's markets) are saved
    again with the start the rest of that game's markets have on its date. Returns how many."""
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    games = defaultdict(list)
    for r in db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE 'KXNBA%'"):
        parts = str(r["ticker"]).split("-")
        if len(parts) > 1:
            games[parts[1]].append((r["ticker"], r["start"]))
    fixed = 0
    for key, rows in games.items():
        day = ticker_day(rows[0][0])
        if not day:
            continue
        good, bad = [], []
        for t, st in rows:
            w = _when(st)
            (good if w and w.astimezone(et).date().isoformat() == day else bad).append((t, st))
        if not bad:
            continue
        maj = majority_start([st for _, st in good])
        if not maj:
            continue
        for t, _ in bad:
            db.x("UPDATE market_starts SET start=? WHERE ticker=?", (str(maj), t))
            fixed += 1
    if fixed:
        _STARTS.clear()
        _KEYSTARTS.clear()
    return fixed


def safer_stats(db):
    """Practice record of the safer-line test (props.record_safer_lines): for each No prop
    pick that also got its next safer line logged, both finished, one share each after the fee.
    {"n", "pick_won", "pick_pnl", "safer_won", "safer_pnl", "open", "first", "last"}."""
    from .props import SAFER_SCHEMA
    db.x(SAFER_SCHEMA)
    out = {"n": 0, "pick_won": 0, "pick_pnl": 0.0, "safer_won": 0, "safer_pnl": 0.0, "open": 0,
           "first": None, "last": None}
    for r in db.q("""SELECT s.result, s.price, s.fee, COALESCE(s.market_date, p.market_date) AS market_date,
                            s.pick_price, s.pick_fee, p.result AS pick_result
                     FROM safer_practice s
                     LEFT JOIN picks p ON p.ticker=s.pick_ticker AND p.side=s.side"""):
        if "void" in (r["result"], r["pick_result"]):
            continue  # settled at a set price (player out, game cancelled): not counted
        if r["result"] not in ("won", "lost") or r["pick_result"] not in ("won", "lost"):
            out["open"] += 1
            continue
        out["n"] += 1
        for who, res, price, fee in (("pick", r["pick_result"], r["pick_price"], r["pick_fee"]),
                                     ("safer", r["result"], r["price"], r["fee"])):
            cost = (price or 0) + (fee or 0)
            out[f"{who}_won"] += res == "won"
            out[f"{who}_pnl"] += (1 - cost) if res == "won" else -cost
        day = str(r["market_date"])[:10] if r["market_date"] else None
        if not day:
            continue
        out["first"] = day if not out["first"] or day < out["first"] else out["first"]
        out["last"] = day if not out["last"] or day > out["last"] else out["last"]
    return out
