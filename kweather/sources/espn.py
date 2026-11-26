"""Box scores and injury lists from ESPN's public JSON (no key, read-only).

NBA.com's own feeds refuse GitHub's cloud computers, so recent games come from
ESPN: one scoreboard per day (NBA) or per week (NFL), then one game summary per
finished game, which lists every player's line. The app asks for each finished
game once and keeps it, so after the first few runs it only fetches yesterday's.
"""
from datetime import datetime, timezone

from .sgo import norm_name

BASE = "https://site.api.espn.com/apis/site/v2/sports"


def scoreboard(http, sport, **params):
    """sport: 'basketball/nba' or 'football/nfl'. NBA takes dates=YYYYMMDD (one
    day; ranges are refused), NFL takes seasontype=2&week=N."""
    return http.get_json(f"{BASE}/{sport}/scoreboard", params=params or None) or {}


def finished_games(board):
    """[(event_id, start_utc_iso, home_abbr, away_abbr)] for completed regular- and post-season games."""
    out = []
    for e in board.get("events") or []:
        st = ((e.get("status") or {}).get("type") or {})
        if not st.get("completed"):
            continue
        if (e.get("season") or {}).get("type") not in (2, 3, None):
            continue  # 1 = preseason, which says little about real minutes
        comp = (e.get("competitions") or [{}])[0]
        teams = {c.get("homeAway"): (c.get("team") or {}).get("abbreviation") for c in comp.get("competitors") or []}
        out.append((str(e.get("id")), e.get("date"), teams.get("home"), teams.get("away")))
    return out


def upcoming(board):
    """[(event_id, start_utc_iso, home team name, away team name)] for every game on a scoreboard."""
    out = []
    for e in board.get("events") or []:
        comp = (e.get("competitions") or [{}])[0]
        teams = {c.get("homeAway"): (c.get("team") or {}).get("displayName") for c in comp.get("competitors") or []}
        out.append((str(e.get("id")), e.get("date"), teams.get("home"), teams.get("away")))
    return out


def all_games(board):
    """Every game on a scoreboard, finished or not: [(event_id, completed)]."""
    return [(str(e.get("id")), bool(((e.get("status") or {}).get("type") or {}).get("completed")))
            for e in board.get("events") or []]


def summary(http, sport, event_id):
    return http.get_json(f"{BASE}/{sport}/summary", params={"event": event_id}) or {}


def _num(x):
    try:
        return float(str(x).split("-")[0].split("/")[0])
    except (TypeError, ValueError):
        return None


# ESPN's stat keys -> the app's stat names (Kalshi's prop kinds).
NBA_KEYS = {"points": "points", "rebounds": "rebounds", "assists": "assists",
            "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "threes"}
NFL_KEYS = {("passing", "passingYards"): "passing_yards",
            ("rushing", "rushingYards"): "rushing_yards",
            ("rushing", "rushingAttempts"): "rush_attempts",
            ("receiving", "receivingYards"): "receiving_yards",
            ("receiving", "receptions"): "receptions",
            ("receiving", "receivingTargets"): "targets"}


def box_rows(data, league):
    """One row per player in a finished game:
    {player_id, player, norm, team, team_name, position, minutes, played, stats{...}}.
    NBA lists everyone on the roster, with didNotPlay for those who sat. NFL only
    lists players who recorded something, so anyone listed counts as having played
    and a stat they're missing from counts as 0."""
    rows = {}
    for team in (data.get("boxscore") or {}).get("players") or []:
        t = team.get("team") or {}
        for grp in team.get("statistics") or []:
            keys = grp.get("keys") or []
            for a in grp.get("athletes") or []:
                ath = a.get("athlete") or {}
                pid = str(ath.get("id") or "")
                if not pid:
                    continue
                r = rows.setdefault(pid, {
                    "player_id": pid, "player": ath.get("displayName") or "",
                    "norm": norm_name(ath.get("displayName") or ""),
                    "team": t.get("abbreviation"), "team_name": t.get("displayName"),
                    "position": (ath.get("position") or {}).get("abbreviation"),
                    "minutes": None, "played": 0, "stats": {}})
                vals = a.get("stats") or []
                if league == "NBA":
                    if a.get("didNotPlay") or not vals:
                        continue
                    got = dict(zip(keys, vals))
                    mins = _num(got.get("minutes"))
                    r["minutes"] = mins
                    r["played"] = 1 if (mins or 0) > 0 else 0
                    for k, name in NBA_KEYS.items():
                        v = _num(got.get(k))
                        if v is not None:
                            r["stats"][name] = v
                else:
                    r["played"] = 1
                    got = dict(zip(keys, vals))
                    for (g, k), name in NFL_KEYS.items():
                        if grp.get("name") == g and k in got:
                            v = _num(got[k])
                            if v is not None:
                                r["stats"][name] = v
    if league != "NBA":
        for r in rows.values():
            for name in NFL_KEYS.values():
                r["stats"].setdefault(name, 0.0)
    return list(rows.values())


def injuries(http, sport):
    """ESPN's injury list: [{player, norm, team_name, status, comment, position, date}].
    NBA statuses are only 'Out' or 'Day-To-Day'; NFL has Out, Doubtful,
    Questionable, Injured Reserve and Active."""
    data = http.get_json(f"{BASE}/{sport}/injuries") or {}
    out = []
    for t in data.get("injuries") or []:
        for i in t.get("injuries") or []:
            ath = i.get("athlete") or {}
            name = ath.get("displayName") or ""
            if not name:
                continue
            out.append({"player": name, "norm": norm_name(name), "team_name": t.get("displayName"),
                        "status": i.get("status") or "", "comment": i.get("shortComment") or "",
                        "date": i.get("date"),
                        "position": (ath.get("position") or {}).get("abbreviation")})
    return out


def utc(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None
