"""Recent games and injury news for player props (NBA and NFL).

Two things the sportsbook lines alone can't tell the app:

1. How the player has actually played lately. Each finished game's box score is
   saved once (ESPN), and a prop like "Neemias Queta: 2+ assists" is checked
   against the last 12 games played: how often the player got there, and what a simple count
   model built from the average and swings says. Bench players often have no
   real sportsbook line, so this replaces guessing from a placeholder.

2. Who is out or limited. The NBA's official injury report (every 15 minutes on
   game days) and ESPN's injury lists for both leagues. Players listed Out or
   Doubtful are skipped; Questionable, a minutes limit, or just coming back
   from missed games raise the bar. A key teammate being out is noted too,
   since it can mean more shots or targets (bad for "under" bets).

All read-only and free. Nothing here needs a key.
"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

from .sources import espn
from .sources import nba_injury

N01 = NormalDist()
COUNT_STATS = {"rebounds", "assists", "threes", "receptions"}
OUT = {"out", "doubtful", "injured reserve", "suspended", "out for season", "pup", "nfi"}
SHAKY = {"questionable", "day-to-day", "gtd", "game-time decision"}
MINUTES_LIMIT = re.compile(r"minutes? (restriction|limit|cap)|limited minutes|restricted minutes", re.I)
SPORT = {"NBA": "basketball/nba", "NFL": "football/nfl"}
ET = timezone(timedelta(hours=-5))


def bucket(status):
    s = (status or "").strip().lower()
    if s in OUT:
        return "out"
    if s in SHAKY:
        return "questionable"
    if s == "probable":
        return "probable"
    return "ok"


# ---------- saving recent games ----------

def _known_games(db, league):
    return {r["key"][5:] for r in db.q("SELECT key FROM stats_fetched WHERE league=? AND key LIKE 'game:%'", (league,))}


def _save_game(db, league, game_id, game_date, rows, now_iso):
    db.many("INSERT OR REPLACE INTO player_games VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(league, game_id, game_date, r["player_id"], r["player"], r["norm"], r["team"], r["team_name"],
              r["position"], r["minutes"], r["played"], json.dumps(r["stats"])) for r in rows])
    db.x("INSERT OR REPLACE INTO stats_fetched VALUES (?,?,?,1)", (league, f"game:{game_id}", now_iso))


def refresh_games(up, league, sc):
    """Saves box scores of finished games not saved yet. Returns (added, more_left):
    more_left means the budget ran out with older games still to fill in.
    At most `max_box_scores_per_run` summaries per run, newest first, with a short
    pause between requests; the first few runs fill in the past weeks."""
    db, http, now_iso = up.db, up.http, up.now_iso
    sport = SPORT[league]
    budget = int(sc.get("max_box_scores_per_run", 40))
    pause = float(sc.get("pause_seconds", 0.3))
    known = _known_games(db, league)
    done_keys = {r["key"] for r in db.q("SELECT key FROM stats_fetched WHERE league=? AND done=1", (league,))}
    added, ran_out = 0, False

    def take(board, key, final):
        nonlocal budget, added, ran_out
        games = espn.finished_games(board)
        complete = all(c for _, c in espn.all_games(board))
        for gid, start, _, _ in games:
            if gid in known:
                continue
            if budget <= 0:
                ran_out = True
                return
            budget -= 1
            try:
                data = espn.summary(http, sport, gid)
            except Exception as e:
                up.problems.append(f"{league} stats: box score {gid} unavailable ({e})")
                continue
            rows = espn.box_rows(data, league)
            st = espn.utc(start)
            gday = (st.astimezone(ET).date() if st else up.now.date()).isoformat()
            _save_game(db, league, gid, gday, rows, now_iso)
            known.add(gid)
            added += 1
            if pause and hasattr(http, "pause"):
                http.pause(pause)
        if final and complete and all(g[0] in known for g in games):
            db.x("INSERT OR REPLACE INTO stats_fetched VALUES (?,?,?,1)", (league, key, now_iso))

    if league == "NBA":
        today = (up.now.astimezone(ET)).date()
        for back in range(1, int(sc.get("days_back", 45)) + 1):
            d = today - timedelta(days=back)
            key = d.isoformat()
            if key in done_keys:
                continue
            if budget <= 0:
                ran_out = True
                break
            board = espn.scoreboard(http, sport, dates=d.strftime("%Y%m%d"))
            take(board, key, final=True)
    else:
        board = espn.scoreboard(http, sport)
        week = int((board.get("week") or {}).get("number") or 0)
        season = board.get("season") or {}
        stype, year = int(season.get("type") or 2), season.get("year")
        take(board, f"{year}-{stype}-w{week}", final=False)  # this week: keep checking
        weeks = [(stype, w) for w in range(week - 1, 0, -1)]
        if stype == 3:
            weeks += [(2, w) for w in range(18, 0, -1)]
        for st, w in weeks:
            key = f"{year}-{st}-w{w}"
            if key in done_keys:
                continue
            if budget <= 0:
                ran_out = True
                break
            take(espn.scoreboard(http, sport, seasontype=st, week=w, dates=year) if year else
                 espn.scoreboard(http, sport, seasontype=st, week=w), key, final=True)
    db.commit()
    return added, ran_out


def refresh_upcoming(up, league):
    """Start times of the next games, so a prop priced only from recent games is
    never priced once its game has begun."""
    sport = SPORT[league]
    if league == "NBA":
        today = up.now.astimezone(ET).date()
        boards = [espn.scoreboard(up.http, sport, dates=d.strftime("%Y%m%d")) for d in (today, today + timedelta(days=1))]
    else:
        boards = [espn.scoreboard(up.http, sport)]
    rows = [(league, gid, start, home, away, up.now_iso) for b in boards for gid, start, home, away in espn.upcoming(b)]
    up.db.many("INSERT OR REPLACE INTO upcoming_games VALUES (?,?,?,?,?,?)", rows)
    return len(rows)


# ---------- injury news ----------

def refresh_injuries(up, league, sc):
    """Saves the newest injury news. NBA: the official report first (statuses),
    with ESPN's list for anything it misses and for minutes-limit notes. NFL: ESPN."""
    db, now_iso = up.db, up.now_iso
    rows, sources = {}, []
    if league == "NBA" and sc.get("official_nba_report", True):
        try:
            rep, posted, _ = nba_injury.fetch(up.http, up.now.astimezone(ET))
            for k, r in rep.items():
                rows[k] = (r["player"], None, r["status"], r["reason"], "NBA report", posted.isoformat())
            sources.append(f"NBA's official report ({posted.strftime('%I:%M %p').lstrip('0')} ET)")
        except Exception as e:
            up.problems.append(f"NBA injuries: official report unavailable, using ESPN's list ({str(e)[:120]})")
    try:
        for r in espn.injuries(up.http, SPORT[league]):
            limit = bool(MINUTES_LIMIT.search(r["comment"] or ""))
            if r["norm"] in rows:  # the official report already has him: keep its status
                p, _, status, note, src, posted = rows[r["norm"]]
                if limit and "minutes limit" not in note:
                    note = f"{note}; minutes limit" if note else "minutes limit"
                rows[r["norm"]] = (p, r["team_name"], status, note, src, posted)
            else:
                rows[r["norm"]] = (r["player"], r["team_name"], r["status"],
                                   "minutes limit" if limit else "", "ESPN", None)
        sources.append("ESPN")
    except Exception as e:
        up.problems.append(f"{league} injuries: ESPN's list unavailable ({str(e)[:120]})")
    if not rows:
        return {"players": 0, "sources": sources}
    db.x("DELETE FROM injury_reports WHERE league=?", (league,))
    db.many("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?)",
            [(now_iso, league, src, posted, k, p, team, status, note)
             for k, (p, team, status, note, src, posted) in rows.items()])
    db.x("INSERT OR REPLACE INTO stats_fetched VALUES (?,?,?,1)", (league, "injuries", now_iso))
    db.commit()
    return {"players": len(rows), "sources": sources}


def _due(db, league, key, now, minutes):
    r = db.q("SELECT fetched_at FROM stats_fetched WHERE league=? AND key=?", (league, key))
    if not r:
        return True
    try:
        return now - datetime.fromisoformat(r[0]["fetched_at"]) >= timedelta(minutes=minutes)
    except ValueError:
        return True


def refresh(up, league, sc):
    """Both refreshes, each only when due. Returns counts for the run log."""
    out = {"added": 0, "injuries": None}
    if _due(up.db, league, "games-checked", up.now, float(sc.get("games_every_minutes", 110))):
        try:
            out["added"], more_left = refresh_games(up, league, sc)
            out["upcoming"] = refresh_upcoming(up, league)
            # Still filling in past games: look again next run instead of waiting.
            if not more_left:
                up.db.x("INSERT OR REPLACE INTO stats_fetched VALUES (?,?,?,1)", (league, "games-checked", up.now_iso))
        except Exception as e:
            up.problems.append(f"{league} stats: recent games unavailable ({str(e)[:160]})")
    if _due(up.db, league, "injuries", up.now, float(sc.get("injuries_every_minutes", 50))):
        out["injuries"] = refresh_injuries(up, league, sc)
    out["games"] = up.db.q("SELECT COUNT(DISTINCT game_id) n FROM player_games WHERE league=?", (league,))[0]["n"]
    up.db.commit()
    return out


# ---------- using them ----------

def _pois_ge(k, m):
    if k <= 0:
        return 1.0
    term, cdf = math.exp(-m), 0.0
    for i in range(k):
        cdf += term
        term *= m / (i + 1)
    return max(0.0, 1 - cdf)


def _nb_ge(k, m, var):
    """P(X >= k) for a negative binomial with mean m and variance var > m."""
    if k <= 0:
        return 1.0
    r = m * m / (var - m)
    p = r / (r + m)
    term = p ** r
    cdf = 0.0
    for i in range(k):
        cdf += term
        term *= (i + r) / (i + 1) * (1 - p)
    return max(0.0, 1 - cdf)


def model_over(values, floor, stat, spread_k=1.0):
    """The chance of going over `floor` from a simple model of the player's recent
    games: counts (rebounds, assists, threes, catches) as a Poisson or, when they
    swing more than that, a negative binomial; points and yards as a bell curve."""
    n = len(values)
    m = sum(values) / n
    var = sum((v - m) ** 2 for v in values) / max(n - 1, 1)
    if stat in COUNT_STATS:
        k = int(math.floor(floor)) + 1
        if m <= 0:
            return 0.02
        return _nb_ge(k, m, var) if var > m * 1.05 else _pois_ge(k, m)
    sd = max(math.sqrt(var), 0.6 * spread_k * math.sqrt(max(m, 0.5)), 1.0)
    return 1 - N01.cdf((floor - m) / sd)


class LeagueInfo:
    """What the app knows about one league's players this run."""

    def __init__(self, db, league, sc, now):
        self.db, self.league, self.sc, self.now = db, league, sc, now
        self.last_n = int(sc.get("last_games", 12))
        # Injury news older than a few hours (both sources down since) isn't trusted.
        fresh = (now - timedelta(hours=float(sc.get("injuries_max_age_hours", 6)))).isoformat(timespec="seconds")
        self.injuries = {r["norm"]: r for r in db.q(
            "SELECT * FROM injury_reports WHERE league=? AND fetched_at>=?", (league, fresh))}
        self._recent = {}

    def recent(self, norm):
        """The player's games, newest first: [(date, minutes, played, stats, team_name)]."""
        if norm not in self._recent:
            rows = self.db.q("""SELECT game_id, game_date, minutes, played, stats, team_name FROM player_games
                                WHERE league=? AND norm=? ORDER BY game_date DESC LIMIT 40""", (self.league, norm))
            self._recent[norm] = [dict(r, stats=json.loads(r["stats"] or "{}")) for r in rows]
        return self._recent[norm]

    def team(self, norm):
        r = self.recent(norm)
        return r[0]["team_name"] if r else None

    def start_for(self, team_name):
        """When the team's next game starts (UTC datetime), from ESPN's schedule, or None."""
        if not team_name:
            return None
        rows = self.db.q("""SELECT start FROM upcoming_games WHERE league=? AND (home=? OR away=?)
                            ORDER BY start""", (self.league, team_name, team_name))
        soon = None
        for r in rows:
            st = espn.utc(r["start"])
            if st and st >= self.now - timedelta(hours=5) and (soon is None or st < soon):
                soon = st
        return soon

    def missed_lately(self, norm):
        """How many of the team's last 3 games the player sat out (injury, rest), or None."""
        team = self.team(norm)
        if not team:
            return None
        games = [r["game_id"] for r in self.db.q(
            """SELECT DISTINCT game_id, game_date FROM player_games WHERE league=? AND team_name=?
               ORDER BY game_date DESC LIMIT 3""", (self.league, team))]
        played = {r["game_id"] for r in self.recent(norm) if r["played"]}
        return sum(1 for g in games if g not in played)

    def form(self, norm, stat, floor, spread_k=1.0):
        """His last games for one stat: dict(n, hits, avg, minutes, p) or None."""
        games = [g for g in self.recent(norm) if g["played"] and stat in g["stats"]][:self.last_n]
        if len(games) < int(self.sc.get("min_games", 8)):
            return None
        vals = [g["stats"][stat] for g in games]
        hits = sum(1 for v in vals if v > floor)
        p_model = model_over(vals, floor, stat, spread_k)
        prior = float(self.sc.get("prior_games", 6))
        p = (hits + prior * p_model) / (len(vals) + prior)
        mins = [g["minutes"] for g in games if g["minutes"] is not None]
        return {"n": len(vals), "hits": hits, "avg": sum(vals) / len(vals), "p_model": p_model,
                "p": min(max(p, 0.02), 0.98), "minutes": (sum(mins) / len(mins)) if mins else None}

    def status(self, norm):
        """Injury news: (bucket, words for the page) or (None, '')."""
        r = self.injuries.get(norm)
        if not r:
            return None, ""
        b = bucket(r["status"])
        limit = "minutes limit" in (r["note"] or "")
        if b == "ok" and limit:
            b = "questionable"
        words = f"listed {r['status']}" + (f" ({r['note']})" if r["note"] else "") + \
                (f" on {'the NBA official report' if r['source'] == 'NBA report' else 'ESPN'}")
        return b, words

    def key_teammates_out(self, norm, stat):
        """Teammates listed Out/Doubtful who play a big role, by name. Their absence can
        mean more shots or targets for this player."""
        team = self.team(norm)
        if not team:
            return []
        out = []
        for k, r in self.injuries.items():
            if k == norm or bucket(r["status"]) != "out" or self.team(k) != team:
                continue
            games = [g for g in self.recent(k) if g["played"]][:10]
            if not games:
                continue
            if self.league == "NBA":
                mins = [g["minutes"] or 0 for g in games]
                big = sum(mins) / len(mins) >= float(self.sc.get("key_minutes", 24))
            else:
                tg = sum(g["stats"].get("targets", 0) for g in games) / len(games)
                ra = sum(g["stats"].get("rush_attempts", 0) for g in games) / len(games)
                # A receiver out frees targets for other receivers and a back out frees carries.
                # (For a quarterback a receiver out means fewer yards, so passing isn't counted.)
                big = (tg >= 4 and stat in ("receiving_yards", "receptions")) or \
                      (ra >= 8 and stat == "rushing_yards")
            # A player out for weeks is already baked into the teammates' recent games.
            if big and games[0]["game_date"] >= (self.now.date() - timedelta(days=12)).isoformat():
                out.append(r["player"])
        return out
