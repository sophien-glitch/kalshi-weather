"""Saves every finished college basketball game (Dec 19, her "Both") for a recent-form test.

The Dec 19 look back couldn't test college recent form: the app only knew past results for
18 teams. From now on each update saves yesterday's and today's finished men's and women's
college games from ESPN's free scoreboard (two calls per league), and the first run fills in
the season so far. form() gives a team's last 10 games before a date. Nothing on the page
uses it yet; a test comes later, on her word.
"""
from datetime import date, timedelta

SCHEMA = """CREATE TABLE IF NOT EXISTS college_games (
  league TEXT, game_id TEXT, game_date TEXT, home_id TEXT, home_name TEXT, home_score REAL,
  away_id TEXT, away_name TEXT, away_score REAL, saved_at TEXT, PRIMARY KEY (league, game_id))"""

LEAGUES = {"KXNCAAMBGAME": "basketball/mens-college-basketball",
           "KXNCAAWBGAME": "basketball/womens-college-basketball"}
SEASON_START = date(2026, 11, 2)
BACKFILL_MAX = 60            # days filled per league in one update


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def finals(board):
    """ESPN scoreboard -> finished games as rows for college_games (without league and time)."""
    out = []
    for e in board.get("events") or []:
        st = ((e.get("status") or {}).get("type") or {})
        if not st.get("completed"):
            continue
        comp = (e.get("competitions") or [{}])[0]
        side = {}
        for c in comp.get("competitors") or []:
            t = c.get("team") or {}
            side[c.get("homeAway")] = (str(t.get("id") or ""), t.get("displayName") or "", _num(c.get("score")))
        if "home" in side and "away" in side and None not in (side["home"][2], side["away"][2]):
            out.append((str(e.get("id") or ""), str(e.get("date") or "")[:10]) + side["home"] + side["away"])
    return out


def record(up):
    """Save finished games: the season so far on the first run, then yesterday and today."""
    from .gameday import GROUPS
    from .sources import espn
    from .sports import EASTERN
    db = up.db
    db.x(SCHEMA)
    if (((getattr(up, "cfg", None) or {}).get("picks") or {}).get("college_form") or {}).get("enabled") is False:
        return {"off": 1}
    today = up.now.astimezone(EASTERN).date()
    stamp = up.now.isoformat(timespec="seconds")
    before = db.q("SELECT COUNT(*) AS n FROM college_games")[0]["n"]
    calls = 0
    for series, sport in LEAGUES.items():
        first = db.q("SELECT COUNT(*) AS n FROM college_games WHERE league=?", (series,))[0]["n"] == 0
        days = []
        if first:
            d = SEASON_START
            while d < today - timedelta(days=1) and len(days) < BACKFILL_MAX:
                days.append(d)
                d += timedelta(days=1)
        days += [today - timedelta(days=1), today]
        for d in days:
            try:
                params = {"dates": d.strftime("%Y%m%d"), "limit": 400}
                if GROUPS.get(sport):
                    params["groups"] = GROUPS[sport]
                calls += 1
                rows = finals(espn.scoreboard(up.http, sport, **params))
            except Exception as ex:
                up.problems.append(f"College form: ESPN games for {d} unavailable ({str(ex)[:80]})")
                continue
            for row in rows:
                db.x("INSERT OR IGNORE INTO college_games VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (series, row[0], d.isoformat()) + row[2:] + (stamp,))
    db.commit()
    return {"calls": calls, "saved": db.q("SELECT COUNT(*) AS n FROM college_games")[0]["n"] - before}


def form(db, series, team_id, before, n=10):
    """A team's last n finished games before a date: games, wins, average margin (+ = won by)."""
    rows = db.q("""SELECT * FROM college_games WHERE league=? AND (home_id=? OR away_id=?) AND game_date < ?
                   ORDER BY game_date DESC LIMIT ?""", (series, str(team_id), str(team_id), str(before)[:10], n))
    if not rows:
        return {"games": 0, "wins": 0, "margin": None}
    wins, margin = 0, 0.0
    for r in rows:
        mine, theirs = ((r["home_score"], r["away_score"]) if r["home_id"] == str(team_id)
                        else (r["away_score"], r["home_score"]))
        wins += mine > theirs
        margin += mine - theirs
    return {"games": len(rows), "wins": wins, "margin": round(margin / len(rows), 1)}


# ---- Practice only (Dec 19, her yes to the mockup): college teams in better recent form ----
# A look back over this season through Dec 19 (prices saved before 11 AM ET on game day) found
# teams whose average margin over their last 10 games was at least 5 points better than their
# opponent's came out +$13.43 on 494 games at 1 share after fees, while buying every college team
# at the price lost $9.03 on 1,423. Measured by last-10 wins instead, it pointed the other way, so
# this tests the margin version going forward. Nothing goes on Bet now; the app stays read-only.
PRACTICE_SCHEMA = """CREATE TABLE IF NOT EXISTS college_form_practice (
  id INTEGER PRIMARY KEY, ticker TEXT UNIQUE, side TEXT, series TEXT, label TEXT, game_id TEXT,
  market_date TEXT, logged_at TEXT, my_margin REAL, their_margin REAL, price REAL, fee REAL,
  result TEXT, settled_at TEXT, pnl_dollars REAL)"""

FORM_EDGE = 5.0              # points of average margin, last 10 games
FORM_MIN_GAMES = 5
LOG_BEFORE_HOUR = 11         # Eastern: the first price of game day, like the look back
FORM_NAME = "College basketball teams in better recent form"
FORM_VERDICT = "Jan 9"


def record_practice(up):
    """On game-day mornings, log 1 share on each college team whose last-10 average margin is 5+
    points better than its opponent's, at Kalshi's price then. Returns counts for the run log."""
    from .fees import taker_fee_total
    from .gameday import find_game, parse_bet
    from .ingame_fav import _boards
    from .sports import EASTERN
    db = up.db
    db.x(PRACTICE_SCHEMA)
    if (((getattr(up, "cfg", None) or {}).get("picks") or {}).get("college_form") or {}).get("enabled") is False:
        return {"off": 1}
    local = up.now.astimezone(EASTERN)
    if local.hour >= LOG_BEFORE_HOUR:
        return {"later": 1}
    today = local.date()
    since = (up.now - timedelta(minutes=30)).isoformat(timespec="seconds")
    marks = ",".join("?" * len(LEAGUES))
    rows = db.q(f"""SELECT ticker, label, yes_ask, market_date, MAX(fetched_at) AS at FROM market_snapshots
                    WHERE category='sports' AND series IN ({marks}) AND fetched_at >= ?
                    GROUP BY ticker""", tuple(LEAGUES) + (since,))
    have = {r["ticker"] for r in db.q("SELECT ticker FROM college_form_practice")}
    cache, logged = {}, 0
    stamp = up.now.isoformat(timespec="seconds")
    for r in rows:
        ask = r["yes_ask"]
        if r["ticker"] in have or ask is None or not (0.03 <= float(ask) <= 0.97):
            continue
        series = r["ticker"].split("-")[0]
        info = parse_bet(r["ticker"], r["label"])
        if not info or info.get("kind") != "winner" or info.get("date") != today:
            continue
        games, live, _ = _boards(up, info["sport"], info["date"], cache)
        g, mine = find_game(info, games)
        if not g or mine is None or g["id"] in live:
            continue
        other = "away" if mine == "home" else "home"
        a = form(db, series, g[mine]["id"], today)
        b = form(db, series, g[other]["id"], today)
        if min(a["games"], b["games"]) < FORM_MIN_GAMES or a["margin"] - b["margin"] < FORM_EDGE:
            continue
        price = round(float(ask), 2)
        db.x("""INSERT OR IGNORE INTO college_form_practice (ticker, side, series, label, game_id, market_date,
                logged_at, my_margin, their_margin, price, fee) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
             (r["ticker"], "yes", series, r["label"], g["id"], str(r["market_date"])[:10], stamp,
              a["margin"], b["margin"], price, round(taker_fee_total(price, 1), 4)))
        logged += 1
    db.commit()
    return {"logged": logged}


def practice_stats(db):
    """1 share each, after Kalshi's fee: finished, won, money, still waiting, by league too."""
    try:
        db.x(PRACTICE_SCHEMA)
        rows = db.q("SELECT * FROM college_form_practice")
    except Exception:
        return {}
    out = {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "logged": len(rows), "by": {}}
    for r in rows:
        d = out["by"].setdefault(r["series"], {"n": 0, "won": 0, "pnl": 0.0, "open": 0})
        if r["result"] in ("won", "lost"):
            for x in (out, d):
                x["n"] += 1
                x["won"] += r["result"] == "won"
                x["pnl"] += r["pnl_dollars"] or 0
        elif r["result"] is None:
            out["open"] += 1
            d["open"] += 1
    return out
