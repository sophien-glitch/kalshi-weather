"""Optional: player prop odds from SportsGameOdds (sportsgameodds.com).

Off unless a key is set in the environment variable named in config.yaml
(SPORTSGAMEODDS_API_KEY by default; a GitHub secret in the cloud). The key goes
in a request header, never in a web address, and is never printed or saved.

Their free plan counts one "object" per game returned (every market for that
game comes with it), 2,500 a month. The app only asks for games starting within
`lookahead_hours`, at most every `odds_every_hours` per league.
"""
import os
import re
import unicodedata
from datetime import datetime, timezone

SGO_BASE = "https://api.sportsgameodds.com/v2"

# Kalshi series -> SportsGameOdds stat name.
STATS = {"points": "points", "rebounds": "rebounds", "assists": "assists",
         "threes": "threePointersMade", "passing_yards": "passing_yards",
         "rushing_yards": "rushing_yards", "receiving_yards": "receiving_yards",
         "receptions": "receptions"}


def sgo_key(cfg, environ=None):
    env = os.environ if environ is None else environ
    return (env.get(cfg.get("odds_key_env") or "SPORTSGAMEODDS_API_KEY") or "").strip()


def fetch_events(http, key, league, starts_after, starts_before, limit=50):
    """Upcoming games for one league with every market, props included."""
    out, cursor = [], None
    for _ in range(5):
        params = {"leagueID": league, "oddsAvailable": "true", "started": "false",
                  "startsAfter": starts_after, "startsBefore": starts_before, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        data = http.get_json(f"{SGO_BASE}/events", params=params, headers={"x-api-key": key})
        out.extend((data or {}).get("data") or [])
        cursor = (data or {}).get("nextCursor")
        if not cursor:
            break
    return out


def american_to_prob(odds):
    """'-110' -> 0.524, '+150' -> 0.40. None if it can't be read."""
    try:
        o = float(str(odds).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if o == 0:
        return None
    return 100 / (o + 100) if o > 0 else -o / (-o + 100)


def norm_name(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z ]", " ", s.lower())
    words = [w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv")]
    return " ".join(words)


def _player_name(event, player_id):
    p = ((event.get("players") or {}).get(player_id)) or {}
    name = p.get("name") or " ".join(x for x in (p.get("firstName"), p.get("lastName")) if x)
    if not name:  # LEBRON_JAMES_1_NBA -> lebron james
        name = " ".join(w for w in player_id.split("_")[:-1] if not w.isdigit())
    return name


def _start(event):
    st = (event.get("status") or {}).get("startsAt") or event.get("startsAt")
    try:
        return datetime.fromisoformat(str(st).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def prop_lines(event):
    """Every full-game player over/under in one game, as no-cut chances.
    Each book's over and under at the same line are scaled to add to 100%,
    and books at the same line are averaged. The consensus fair line is used
    too, as one more source, when no book lists that line.
    Returns {(player_name_norm, stat, line): (p_over, books)} and the start time."""
    odds = event.get("odds") or {}
    per = {}
    fair = {}
    wanted = set(STATS.values())
    for oid, o in odds.items():
        if o.get("betTypeID") != "ou" or o.get("sideID") != "over" or o.get("periodID") != "game":
            continue
        stat, ent = o.get("statID"), o.get("statEntityID") or o.get("playerID")
        if stat not in wanted or not ent or ent in ("all", "home", "away"):
            continue
        under = odds.get(o.get("opposingOddID") or oid.replace("-over", "-under")) or {}
        who = norm_name(_player_name(event, o.get("playerID") or ent))
        for book, b in (o.get("byBookmaker") or {}).items():
            u = (under.get("byBookmaker") or {}).get(book) or {}
            if not b.get("available", True) or not u.get("available", True):
                continue
            try:
                line, uline = float(b.get("overUnder")), float(u.get("overUnder"))
            except (TypeError, ValueError):
                continue
            po, pu = american_to_prob(b.get("odds")), american_to_prob(u.get("odds"))
            if line != uline or not po or not pu:
                continue
            per.setdefault((who, stat, line), []).append(po / (po + pu))
        try:
            fline = float(o.get("fairOverUnder"))
            fp = american_to_prob(o.get("fairOdds"))
        except (TypeError, ValueError):
            fline, fp = None, None
        if fline is not None and fp:
            fair[(who, stat, fline)] = fp
    out = {k: (sum(v) / len(v), len(v)) for k, v in per.items()}
    for k, p in fair.items():
        out.setdefault(k, (p, 0))  # 0 books: the site's own consensus line
    return out, _start(event)
