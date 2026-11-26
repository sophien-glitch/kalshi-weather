"""NHL back-to-backs: is a team playing its second game in two nights?

Since 2005, NHL teams with no rest day have won about 45% of games (42% on the
road) against about 51% with one day off (nhlscraper, 50,568 team-games). One
betting analyst counts it as about 5 points off a team's chance after travel,
3 without. Sportsbooks price most of this in, so the app doesn't change its
chance: it notes the back-to-back on the pick and asks a bigger edge before
backing the tired team. Schedule from NHL.com's free public data, read-only.
"""
from datetime import timedelta

from .hockey import EASTERN, NHL_API, _due, _mark, team_key

SCHEMA = """CREATE TABLE IF NOT EXISTS nhl_schedule (
  game_id TEXT PRIMARY KEY, game_date TEXT, home TEXT, away TEXT, fetched_at TEXT
)"""


def _key(side):
    name = (side.get("commonName") or {}).get("default") or (side.get("name") or {}).get("default") or ""
    return team_key(name)


def parse_schedule(data):
    """[(game_id, game_date, home key, away key)] from NHL.com's week schedule."""
    out = []
    for wk in data.get("gameWeek") or []:
        for g in wk.get("games") or []:
            if g.get("gameType") not in (2, 3, None):
                continue  # preseason and all-star games don't count
            h, a = _key(g.get("homeTeam") or {}), _key(g.get("awayTeam") or {})
            if h and a and g.get("id") is not None:
                out.append((str(g["id"]), wk.get("date"), h, a))
    return out


def refresh(up, every_hours=6):
    """Saves the week from yesterday on, at most every few hours. Returns games saved."""
    up.db.x(SCHEMA)
    if not _due(up.db, "schedule", up.now, every_hours * 60):
        return 0
    yday = up.now.astimezone(EASTERN).date() - timedelta(days=1)
    rows = parse_schedule(up.http.get_json(f"{NHL_API}/schedule/{yday.isoformat()}") or {})
    up.db.many("INSERT OR REPLACE INTO nhl_schedule VALUES (?,?,?,?,?)", [r + (up.now_iso,) for r in rows])
    _mark(up.db, "schedule", up.now_iso)
    return len(rows)


def status(db, team, day):
    """For a team (any name with its nickname last) playing on `day`: None if it
    rested yesterday or the app doesn't know, else {'travel': bool}. Travel means
    last night's game was in a different arena from tonight's."""
    tk = team_key(team)
    d = day.isoformat()
    y = (day - timedelta(days=1)).isoformat()
    try:
        tonight = db.q("SELECT home FROM nhl_schedule WHERE game_date=? AND (home=? OR away=?)", (d, tk, tk))
        last = db.q("SELECT home FROM nhl_schedule WHERE game_date=? AND (home=? OR away=?)", (y, tk, tk))
    except Exception:
        return None
    if not tonight or not last:
        return None
    return {"travel": tonight[0]["home"] != last[0]["home"]}
