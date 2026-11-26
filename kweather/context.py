"""Tonight's game, not just recent games.

A player's last 12 games say what he usually does. These say what is different
about tonight, from free sources the app already reads:

* Blowout risk (ESPN's point spread): when one team is favored by 10 or more,
  stars on both sides often sit for part of the fourth quarter.
* Game total (ESPN's over/under): a game the books expect to be high scoring
  means more points to go around than in the team's recent games.
* Rest: the second night of back-to-back games trims a busy player's numbers.
* NFL weather (Open-Meteo at the stadium, outdoor games only): wind, rain, snow
  and cold cut passing and catches.
* Teammates out: how the player has actually done without that teammate, or a
  share of the teammate's numbers when there are too few games to tell.

Each factor is a small multiplier on the player's recent numbers (1.05 = 5%
more). The app's own estimates use them directly. Sportsbook lines already
include most of them, so a pick that leans on a sportsbook only gets a note and
a slightly higher bar for a bet the factor works against. The one exception is
a teammate ruled out after the sportsbook odds were read: the books haven't
caught up, so that one moves the price too.

The sizes are rough, taken from published studies (RotoWire on back-to-backs,
FantasyPros on blowouts, PFF and 4for4 on NFL weather) and kept small on
purpose. The closing-price check on the page is how to tell whether they help.
"""
import re
from datetime import datetime, timedelta, timezone

ET = timezone(timedelta(hours=-5))

# ---------- ESPN's odds on a scoreboard ----------

DETAILS = re.compile(r"^\s*([A-Za-z]{2,4})\s+([+-]?\d+(?:\.\d+)?)\s*$")


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def game_lines(board):
    """One row per game on an ESPN scoreboard: {game_id, start, home, away,
    home_spread, total, neutral, indoor}. home_spread is negative when the home
    team is favored (-7.5 = home by 7.5). Missing odds come back as None."""
    out = []
    for e in board.get("events") or []:
        comp = (e.get("competitions") or [{}])[0]
        teams, abbr = {}, {}
        for c in comp.get("competitors") or []:
            t = c.get("team") or {}
            teams[c.get("homeAway")] = t.get("displayName")
            abbr[c.get("homeAway")] = (t.get("abbreviation") or "").upper()
        spread = total = None
        for o in comp.get("odds") or []:
            total = _float(o.get("overUnder")) if total is None else total
            if spread is not None:
                continue
            det = str(o.get("details") or "").strip()
            if det.upper() in ("EVEN", "PK", "PICK", "PICK'EM"):
                spread = 0.0
                continue
            m = DETAILS.match(det)
            if m and m.group(1).upper() in (abbr.get("home"), abbr.get("away")):
                pts = -abs(float(m.group(2)))
                spread = pts if m.group(1).upper() == abbr.get("home") else -pts
                continue
            s = _float(o.get("spread"))
            if s is not None:
                home_fav = (o.get("homeTeamOdds") or {}).get("favorite")
                away_fav = (o.get("awayTeamOdds") or {}).get("favorite")
                if home_fav or away_fav:
                    spread = -abs(s) if home_fav else abs(s)
        venue = comp.get("venue") or {}
        out.append({"game_id": str(e.get("id")), "start": e.get("date"), "home": teams.get("home"),
                    "away": teams.get("away"), "home_spread": spread, "total": total,
                    "neutral": 1 if comp.get("neutralSite") else 0,
                    "indoor": 1 if venue.get("indoor") else 0})
    return out


def save_lines(db, league, board, now_iso):
    rows = game_lines(board)
    db.many("INSERT OR REPLACE INTO game_lines VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(league, r["game_id"], r["start"], r["home"], r["away"], r["home_spread"], r["total"],
              r["neutral"], r["indoor"], now_iso) for r in rows])
    return len(rows)


# ---------- NFL weather ----------

# Outdoor stadiums by home team (domes and covered stadiums are left out, and so
# are retractable roofs, which usually close in bad weather).
OUTDOOR = {
    "Buffalo Bills": (42.774, -78.787), "Miami Dolphins": (25.958, -80.239),
    "New England Patriots": (42.091, -71.264), "New York Jets": (40.814, -74.074),
    "New York Giants": (40.814, -74.074), "Baltimore Ravens": (39.278, -76.623),
    "Cincinnati Bengals": (39.095, -84.516), "Cleveland Browns": (41.506, -81.699),
    "Pittsburgh Steelers": (40.447, -80.016), "Tennessee Titans": (36.166, -86.771),
    "Jacksonville Jaguars": (30.324, -81.637), "Denver Broncos": (39.744, -105.020),
    "Kansas City Chiefs": (39.049, -94.484), "Philadelphia Eagles": (39.901, -75.168),
    "Washington Commanders": (38.908, -76.864), "Chicago Bears": (41.862, -87.617),
    "Green Bay Packers": (44.501, -88.062), "Carolina Panthers": (35.226, -80.853),
    "Tampa Bay Buccaneers": (27.976, -82.503), "San Francisco 49ers": (37.403, -121.970),
    "Seattle Seahawks": (47.595, -122.332),
}
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def kickoff_weather(raw, start, hours=3):
    """Wind (average mph), rain and snow (inches, summed) and the coldest
    temperature over the game's first `hours` hours, from an Open-Meteo reply."""
    h = (raw or {}).get("hourly") or {}
    t0 = start.timestamp() - 1800
    t1 = t0 + hours * 3600 + 1800
    idx = [i for i, t in enumerate(h.get("time") or []) if isinstance(t, (int, float)) and t0 <= t <= t1]
    if not idx:
        return None

    def vals(k):
        v = h.get(k) or []
        return [v[i] for i in idx if i < len(v) and v[i] is not None]
    wind, rain, snow, temp = (vals("wind_speed_10m"), vals("precipitation"), vals("snowfall"),
                              vals("temperature_2m"))
    if not wind:
        return None
    return {"wind_mph": sum(wind) / len(wind), "precip_in": sum(rain), "snow_in": sum(snow),
            "temp_f": min(temp) if temp else None}


def refresh_weather(up, league, every_hours=3, ahead_hours=72):
    """Saves kickoff weather for outdoor games in the next few days. Returns how many were read."""
    if league != "NFL":
        return 0
    db, n = up.db, 0
    for g in db.q("SELECT * FROM game_lines WHERE league=?", (league,)):
        start = _utc(g["start"])
        if start is None or not (up.now - timedelta(hours=1) <= start <= up.now + timedelta(hours=ahead_hours)):
            continue
        spot = OUTDOOR.get(g["home"])
        if spot is None or g["indoor"] or g["neutral"]:
            continue
        old = db.q("SELECT fetched_at FROM game_weather WHERE league=? AND game_id=?", (league, g["game_id"]))
        if old and up.now - datetime.fromisoformat(old[0]["fetched_at"]) < timedelta(hours=every_hours):
            continue
        raw = up.http.get_json(FORECAST_URL, params={
            "latitude": spot[0], "longitude": spot[1],
            "hourly": "temperature_2m,wind_speed_10m,precipitation,snowfall",
            "wind_speed_unit": "mph", "temperature_unit": "fahrenheit", "precipitation_unit": "inch",
            "timezone": "GMT", "timeformat": "unixtime", "forecast_days": 4})
        w = kickoff_weather(raw, start)
        if w is None:
            continue
        db.x("INSERT OR REPLACE INTO game_weather VALUES (?,?,?,?,?,?,?)",
             (league, g["game_id"], up.now_iso, w["wind_mph"], w["precip_in"], w["snow_in"], w["temp_f"]))
        n += 1
    db.commit()
    return n


def weather_effect(w, stat):
    """(multiplier, words) for one NFL stat in this weather. PFF found 10+ mph wind
    cuts yards per pass about 4%, snow cuts completions about 4% and passing plays
    about 6%; 4for4 found receivers lose targets and running backs gain them."""
    if not w:
        return 1.0, ""
    f, why = 1.0, []
    pass_stat = stat in ("passing_yards", "receiving_yards")
    wind = w.get("wind_mph") or 0
    if wind >= 15:
        f *= {"passing_yards": 0.92, "receiving_yards": 0.93, "receptions": 0.96, "rushing_yards": 1.02}.get(stat, 1)
        why.append(f"wind about {wind:.0f} mph")
    elif wind >= 10:
        f *= {"passing_yards": 0.96, "receiving_yards": 0.96, "receptions": 0.98}.get(stat, 1)
        why.append(f"wind about {wind:.0f} mph")
    if (w.get("snow_in") or 0) >= 0.2:
        f *= {"passing_yards": 0.90, "receiving_yards": 0.91, "receptions": 0.95, "rushing_yards": 1.03}.get(stat, 1)
        why.append("snow")
    elif (w.get("precip_in") or 0) >= 0.15:
        f *= {"passing_yards": 0.95, "receiving_yards": 0.95, "receptions": 0.96}.get(stat, 1)
        why.append("rain")
    if w.get("temp_f") is not None and w["temp_f"] < 30 and pass_stat:
        f *= 0.97
        why.append(f"{w['temp_f']:.0f}°F")
    f = max(0.85, f)
    if abs(f - 1) < 0.005:
        return 1.0, ""
    return f, f"Kickoff weather: {' and '.join(why)}, so {_pct_words(f)} for this stat"


# ---------- the other factors ----------

def blowout_effect(league, spread_for_team, minutes, sc):
    """Point spread from the player's side (-12 = favored by 12). Starters lose late
    minutes in a likely blowout either way (FantasyPros: stars scored 5% to 25% less
    in blowout wins). NFL: a big underdog throws more and runs less, a big favorite
    the other way round."""
    if spread_for_team is None:
        return {}, ""
    big = abs(spread_for_team)
    if league == "NBA":
        at = float(sc.get("blowout_spread", 10))
        if big < at or (minutes or 0) < float(sc.get("blowout_min_minutes", 28)):
            return {}, ""
        cut = min(float(sc.get("blowout_max_cut", 0.08)), 0.02 * (big - at + 1))
        f = 1 - cut
        side = "favored" if spread_for_team < 0 else "the underdog"
        return ({"points": f, "rebounds": f, "assists": f, "threes": f},
                f"The team is {side} by {big:g}, so starters may sit late ({_pct_words(f)})")
    at = float(sc.get("nfl_script_spread", 7))
    if big < at:
        return {}, ""
    if spread_for_team > 0:  # underdog: playing from behind
        return ({"passing_yards": 1.03, "receiving_yards": 1.03, "receptions": 1.03, "rushing_yards": 0.95},
                f"The team is the underdog by {big:g}, so it may be throwing more and running less late")
    return ({"passing_yards": 0.97, "receiving_yards": 0.97, "receptions": 0.98, "rushing_yards": 1.03},
            f"The team is favored by {big:g}, so it may be running more and throwing less late")


def total_effect(implied, recent_avg, stat):
    """NBA: the team's expected points tonight (from the total and spread) against its
    recent average. More scoring lifts points and threes most, assists a bit less,
    rebounds least. Capped at 8% either way."""
    if not implied or not recent_avg:
        return 1.0, ""
    r = implied / recent_avg - 1
    w = {"points": 0.7, "threes": 0.7, "assists": 0.5, "rebounds": 0.2}.get(stat, 0)
    f = max(0.92, min(1.08, 1 + w * r))
    if abs(f - 1) < 0.015:
        return 1.0, ""
    return f, (f"The books expect the team to score about {implied:.0f} tonight vs {recent_avg:.0f} "
               f"lately, so {_pct_words(f)}")


def rest_effect(back_to_back, minutes, stat):
    """Second night of back-to-back games. RotoWire: busy stars lose 1 to 2 minutes
    and about 5% of points and assists, 2% of rebounds; light-minute players barely change."""
    if not back_to_back or (minutes or 0) < 24:
        return 1.0, ""
    heavy = (minutes or 0) >= 30
    f = {"points": 0.95, "assists": 0.95, "threes": 0.95, "rebounds": 0.98}.get(stat, 1.0) if heavy else \
        {"points": 0.98, "assists": 0.98, "threes": 0.98, "rebounds": 0.99}.get(stat, 1.0)
    if f == 1.0:
        return 1.0, ""
    return f, f"Second night of back-to-back games ({_pct_words(f)})"


def _pct_words(f):
    p = round(abs(f - 1) * 100)
    return f"about {p}% {'more' if f > 1 else 'less'}" if p else "about the same"


def _utc(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None
