"""Hockey news for NHL game picks: who's hurt and who starts in goal.

The NHL picks compare Kalshi's price with the sportsbooks' odds, and those odds
are read only every few hours (they cost credits). In hockey the biggest news
of the day is the starting goalie, and it usually lands a few hours before the
game, often after the odds were read. A backup starting, or a top player
ruled out, moves the fair price. Kalshi moves with it; the saved odds don't.
That's when the app would see a "gap" that's really just old odds.

So for each NHL game the app now checks:

1. Starting goalies, from Daily Faceoff (confirmed, or their projection).
2. Who usually starts: the goalie with the most starts in the team's last 10
   games, from NHL.com box scores.
3. Injury news, from ESPN's NHL list, for the players who matter most: the
   usual starting goalie and each team's top skaters by ice time.

If any of that news (a backup confirmed in goal, a key player newly out) came
out after the sportsbook odds were read, the game is skipped until the next
odds check, which will have priced it in. Either way, the pick's reason lists
the goalies and anyone important who's out.

All free, no key, read-only.
"""
from datetime import datetime, timedelta, timezone
import json
import re

from .sources import espn
from .sources.sgo import norm_name

NHL_API = "https://api-web.nhle.com/v1"
DAILY_FACEOFF = "https://www.dailyfaceoff.com/starting-goalies"
EASTERN = timezone(timedelta(hours=-5))
LEAGUE = "NHL"
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
# ESPN's NHL statuses: Day-To-Day, Out, Injured Reserve, Suspension.
OUT = ("out", "injured reserve", "suspension", "suspended")
DAY_TO_DAY = ("day-to-day", "day to day")

SCHEMA = """
CREATE TABLE IF NOT EXISTS nhl_box (
  game_id TEXT, game_date TEXT, team TEXT, player_id TEXT, name TEXT, pkey TEXT, pos TEXT,
  toi REAL, started INTEGER, UNIQUE (game_id, player_id)
);
CREATE INDEX IF NOT EXISTS nhl_box_team ON nhl_box (team, game_date);
CREATE TABLE IF NOT EXISTS nhl_injuries (
  fetched_at TEXT, team TEXT, player TEXT, pkey TEXT, pos TEXT, status TEXT, posted TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS nhl_injury_seen (
  team TEXT, pkey TEXT, bucket TEXT, first_seen TEXT, PRIMARY KEY (team, pkey, bucket)
);
CREATE TABLE IF NOT EXISTS nhl_goalies (
  fetched_at TEXT, game_date TEXT, start TEXT, team TEXT, goalie TEXT, pkey TEXT, status TEXT,
  posted TEXT, PRIMARY KEY (game_date, team)
);
"""


# ---------- names ----------

def team_key(name):
    """A team by its nickname: 'Toronto Maple Leafs' -> 'leafs'. NHL nicknames are all different,
    and this survives 'St. Louis' vs 'St Louis' and 'Montréal' vs 'Montreal'."""
    w = norm_name(name).split()
    return w[-1] if w else ""


def player_key(name):
    """'Jeremy Swayman' and NHL.com's 'J. Swayman' -> 'j swayman'."""
    w = norm_name(name).split()
    return f"{w[0][0]} {w[-1]}" if len(w) >= 2 else (w[0] if w else "")


def _minutes(toi):
    try:
        m, s = str(toi).split(":")
        return int(m) + int(s) / 60
    except (ValueError, AttributeError):
        return None


def _utc(s):
    return espn.utc(s) if s else None


def _setup(db):
    for stmt in SCHEMA.strip().split(";"):
        if stmt.strip():
            db.x(stmt)


def _due(db, key, now, minutes):
    r = db.q("SELECT fetched_at FROM stats_fetched WHERE league=? AND key=?", (LEAGUE, key))
    if not r:
        return True
    try:
        return now - datetime.fromisoformat(r[0]["fetched_at"]) >= timedelta(minutes=minutes)
    except (TypeError, ValueError):
        return True


def _mark(db, key, now_iso):
    db.x("INSERT OR REPLACE INTO stats_fetched VALUES (?,?,?,1)", (LEAGUE, key, now_iso))


# ---------- fetching ----------

def parse_box(data):
    """One row per player in a finished NHL.com box score."""
    rows = []
    gid, gday = str(data.get("id")), str(data.get("gameDate") or "")[:10]
    pbs = data.get("playerByGameStats") or {}
    for side in ("homeTeam", "awayTeam"):
        t = data.get(side) or {}
        team = team_key(f"{(t.get('placeName') or {}).get('default', '')} {(t.get('commonName') or {}).get('default', '')}")
        for grp, pos in (("forwards", "F"), ("defense", "D"), ("goalies", "G")):
            for p in (pbs.get(side) or {}).get(grp) or []:
                name = (p.get("name") or {}).get("default") or ""
                toi = _minutes(p.get("toi"))
                rows.append((gid, gday, team, str(p.get("playerId")), name, player_key(name), pos, toi,
                             1 if (pos == "G" and p.get("starter")) else 0))
    return rows


def refresh_games(up, hc):
    """Saves box scores of finished games from the last two weeks, a few per run."""
    db = up.db
    today = up.now.astimezone(EASTERN).date()
    have = {r[0] for r in db.q("SELECT DISTINCT game_id FROM nhl_box")}
    todo = []
    for back in (13, 6):
        day = today - timedelta(days=back)
        data = up.http.get_json(f"{NHL_API}/schedule/{day.isoformat()}") or {}
        for wk in data.get("gameWeek") or []:
            for g in wk.get("games") or []:
                if g.get("gameState") in ("OFF", "FINAL") and g.get("gameType") in (2, 3, None) \
                        and str(g.get("id")) not in have:
                    todo.append(str(g["id"]))
    added = 0
    for gid in sorted(set(todo), reverse=True)[:int(hc.get("max_box_scores_per_run", 40))]:
        try:
            rows = parse_box(up.http.get_json(f"{NHL_API}/gamecenter/{gid}/boxscore") or {})
        except Exception as e:
            up.problems.append(f"NHL news: box score {gid} unavailable ({str(e)[:100]})")
            continue
        if rows:
            db.many("INSERT OR IGNORE INTO nhl_box VALUES (?,?,?,?,?,?,?,?,?)", rows)
            added += 1
    keep = (today - timedelta(days=int(hc.get("keep_days", 30)))).isoformat()
    db.x("DELETE FROM nhl_box WHERE game_date<?", (keep,))
    return added


def bucket(status):
    s = str(status or "").lower()
    return "out" if s.startswith(OUT) else ("dtd" if s.startswith(DAY_TO_DAY) else None)


def refresh_injuries(up):
    """Saves ESPN's NHL injury list, and when the app first saw each player listed out.

    ESPN's own date on an item changes whenever a new note is added (a player on
    injured reserve for weeks gets a fresh date for 'skated Tuesday'), so the app
    keeps its own first-seen time. On the very first fetch nothing is known yet,
    so those players count as old news."""
    rows = []
    for r in espn.injuries(up.http, "hockey/nhl"):
        rows.append((up.now_iso, team_key(r["team_name"]), r["player"], player_key(r["player"]),
                     r.get("position"), r["status"], r.get("date"), r.get("comment") or ""))
    db = up.db
    seeded = bool(db.q("SELECT 1 FROM nhl_injury_seen LIMIT 1"))
    for _, team, _, pk, _, status, posted, _ in rows:
        b = bucket(status)
        if not b:
            continue
        when = ""
        if seeded:
            # When ESPN dates it earlier than this fetch (it was posted between runs), use that.
            p = _utc(posted)
            when = min(p, up.now).isoformat(timespec="seconds") if p else up.now_iso
        db.x("INSERT OR IGNORE INTO nhl_injury_seen VALUES (?,?,?,?)", (team, pk, b, when))
    if rows:
        listed = {(r[1], r[3], bucket(r[5])) for r in rows}
        for s in db.q("SELECT team, pkey, bucket FROM nhl_injury_seen"):
            if (s["team"], s["pkey"], s["bucket"]) not in listed:
                db.x("DELETE FROM nhl_injury_seen WHERE team=? AND pkey=? AND bucket=?",
                     (s["team"], s["pkey"], s["bucket"]))
        db.x("DELETE FROM nhl_injuries")
        db.many("INSERT INTO nhl_injuries VALUES (?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def parse_goalies(html):
    """Daily Faceoff's starting goalies page -> [{date, start, team, goalie, status, posted}].
    status is 'Confirmed', 'Likely' and the like, or '' for their own projection."""
    m = NEXT_DATA.search(html or "")
    if not m:
        return []
    data = (((json.loads(m.group(1)).get("props") or {}).get("pageProps") or {}).get("data")) or []
    out = []
    for g in data if isinstance(data, list) else []:
        for side in ("home", "away"):
            name = g.get(f"{side}GoalieName")
            team = g.get(f"{side}TeamName")
            if not name or not team:
                continue
            out.append({"date": g.get("date"), "start": g.get("dateGmt"), "team": team_key(team),
                        "goalie": name, "status": g.get(f"{side}NewsStrengthName") or "",
                        "posted": g.get(f"{side}NewsCreatedAt")})
    return out


def refresh_goalies(up, days):
    n = 0
    for d in sorted(days):
        html = (up.http.get_raw(f"{DAILY_FACEOFF}/{d.isoformat()}") or b"").decode("utf-8", "replace")
        rows = parse_goalies(html)
        if not rows:
            continue
        up.db.x("DELETE FROM nhl_goalies WHERE game_date=?", (d.isoformat(),))
        up.db.many("INSERT OR REPLACE INTO nhl_goalies VALUES (?,?,?,?,?,?,?,?)",
                   [(up.now_iso, r["date"] or d.isoformat(), r["start"], r["team"], r["goalie"],
                     player_key(r["goalie"]), r["status"], r["posted"]) for r in rows])
        n += len(rows)
    return n


def refresh(up, hc, game_days):
    """Brings the news up to date, each part at most as often as hc says. Returns counts."""
    _setup(up.db)
    out = {}
    if _due(up.db, "box-checked", up.now, float(hc.get("games_every_minutes", 110))):
        try:
            out["box_added"] = refresh_games(up, hc)
            _mark(up.db, "box-checked", up.now_iso)
        except Exception as e:
            up.problems.append(f"NHL news: recent games unavailable ({str(e)[:140]})")
    if _due(up.db, "injuries", up.now, float(hc.get("injuries_every_minutes", 50))):
        try:
            out["injuries"] = refresh_injuries(up)
            _mark(up.db, "injuries", up.now_iso)
        except Exception as e:
            up.problems.append(f"NHL news: ESPN's injury list unavailable ({str(e)[:140]})")
    if game_days and _due(up.db, "goalies", up.now, float(hc.get("goalies_every_minutes", 25))):
        try:
            out["goalies"] = refresh_goalies(up, game_days)
            _mark(up.db, "goalies", up.now_iso)
        except Exception as e:
            up.problems.append(f"NHL news: starting goalies unavailable ({str(e)[:140]})")
    up.db.commit()
    out["games"] = up.db.q("SELECT COUNT(DISTINCT game_id) n FROM nhl_box")[0]["n"]
    return out


# ---------- reading it for one game ----------

class News:
    """What the app knows this run about NHL teams' goalies and injuries."""

    def __init__(self, db, hc, now):
        _setup(db)
        self.db, self.hc, self.now = db, hc, now
        old = (now - timedelta(hours=float(hc.get("news_max_age_hours", 6)))).isoformat(timespec="seconds")
        self.injuries = [dict(r) for r in db.q("SELECT * FROM nhl_injuries WHERE fetched_at>=?", (old,))]
        self.seen = {(r["team"], r["pkey"], r["bucket"]): r["first_seen"]
                     for r in db.q("SELECT * FROM nhl_injury_seen")}
        self.goalies = [dict(r) for r in db.q("SELECT * FROM nhl_goalies WHERE fetched_at>=?", (old,))]
        self._team = {}

    def team(self, tk):
        """The team's recent games: (game ids newest first, rows by player key)."""
        if tk not in self._team:
            games = [r["game_id"] for r in self.db.q(
                "SELECT DISTINCT game_id, game_date FROM nhl_box WHERE team=? ORDER BY game_date DESC LIMIT ?",
                (tk, int(self.hc.get("last_games", 10))))]
            rows = {}
            if games:
                marks = ",".join("?" * len(games))
                for r in self.db.q(f"SELECT * FROM nhl_box WHERE team=? AND game_id IN ({marks})", (tk, *games)):
                    rows.setdefault(r["pkey"], []).append(dict(r))
            self._team[tk] = (games, rows)
        return self._team[tk]

    def usual_goalie(self, tk):
        """(player key, name, starts, games) for the goalie with the most recent starts, or None."""
        games, rows = self.team(tk)
        best = None
        for k, rs in rows.items():
            starts = sum(r["started"] for r in rs if r["pos"] == "G")
            if starts and (best is None or starts > best[2]):
                best = (k, rs[0]["name"], starts, len(games))
        return best

    def key_players(self, tk):
        """{player key: role} for the players whose absence matters most: the usual
        goalie and the top forwards and defensemen by ice time, who played lately."""
        games, rows = self.team(tk)
        out = {}
        g = self.usual_goalie(tk)
        if g and g[2] >= max(2, 0.5 * g[3]):
            out[g[0]] = "starting goalie"
        recent = set(games[:int(self.hc.get("recent_games", 5))])
        avg = []
        for k, rs in rows.items():
            played = [r for r in rs if r["pos"] != "G" and (r["toi"] or 0) > 0]
            if played and any(r["game_id"] in recent for r in played):
                avg.append((sum(r["toi"] for r in played) / len(played), k, played[0]["pos"]))
        avg.sort(reverse=True)
        for pos, n, role in (("F", int(self.hc.get("key_forwards", 4)), "top forward"),
                             ("D", int(self.hc.get("key_defense", 2)), "top defenseman")):
            for _, k, _p in [a for a in avg if a[2] == pos][:n]:
                out[k] = role
        return out

    def goalie_for(self, tk, start):
        """Daily Faceoff's goalie for the team's game near this start time, or None."""
        best = None
        for g in self.goalies:
            if g["team"] != tk:
                continue
            st = _utc(g["start"])
            if st and start and abs((st - start).total_seconds()) > 6 * 3600:
                continue
            best = g
        return best

    def out_news(self, tk, pk):
        """(bucket, first seen) for a player on ESPN's list, or (None, None)."""
        for r in self.injuries:
            if r["team"] == tk and r["pkey"] == pk:
                b = bucket(r["status"])
                return b, _utc(self.seen.get((tk, pk, b)) or None)
        return None, None

    def game(self, home, away, start, odds_at):
        """News for one game. Returns {'late': [..], 'notes': [..]}: late is news that came
        out after the sportsbook odds were read (the game should wait for the next odds),
        notes is what's worth knowing either way. Each is a short phrase."""
        late, notes, goalie_words = [], [], []

        def after_odds(t):
            return bool(t and odds_at and t > odds_at)

        for team in (away, home):
            tk = team_key(team)
            nick = team.split()[-1] if team else team
            usual = self.usual_goalie(tk)
            g = self.goalie_for(tk, start)
            if g:
                status = (g["status"] or "").lower()
                said = status if status in ("confirmed", "likely") else "expected"
                goalie_words.append(f"{g['goalie']} ({said}) for {team}")
                if usual and usual[2] >= max(2, 0.6 * usual[3]) and g["pkey"] != usual[0]:
                    line = (f"{team} start {g['goalie']} in goal, not {usual[1]} "
                            f"({usual[2]} of their last {usual[3]} starts)")
                    hurt, hurt_seen = self.out_news(tk, usual[0])
                    # A starter already known to be hurt when the odds were read: the books expected the backup.
                    known = hurt == "out" and not after_odds(hurt_seen)
                    if said != "expected" and after_odds(_utc(g["posted"])) and not known:
                        late.append(line + f" ({said} after the odds were read)")
                    else:
                        notes.append(line + (", per Daily Faceoff's projection" if said == "expected" else ""))
            keys = self.key_players(tk)
            gone = []
            for r in self.injuries:
                if r["team"] != tk or r["pkey"] not in keys:
                    continue
                b = bucket(r["status"])
                if not b:
                    continue
                if keys[r["pkey"]] == "starting goalie" and g:
                    continue  # the goalie line above already says who's in net
                words = f"{r['player']} ({keys[r['pkey']]}, {r['status'].lower()})"
                if b == "out" and after_odds(_utc(self.seen.get((tk, r["pkey"], b)) or None)):
                    late.append(f"{nick}: {words}, news after the odds were read")
                else:
                    gone.append(words)
            if gone:
                notes.append(f"{team} injuries: " + ", ".join(gone))
        if goalie_words:
            notes.insert(0, "Goalies: " + "; ".join(goalie_words))
        return {"late": late, "notes": notes}
