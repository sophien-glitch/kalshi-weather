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
