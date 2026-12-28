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

from . import context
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
    # The same scoreboards carry the point spread and total, and whether the stadium is covered.
    for b in boards:
        context.save_lines(up.db, league, b, up.now_iso)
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
    # When each Out first showed up, so a teammate ruled out after the sportsbook odds were
    # read can be told apart from one the books already knew about.
    out_now = [k for k, (_, _, status, _, _, _) in rows.items() if bucket(status) == "out"]
    db.many("INSERT OR IGNORE INTO injury_seen VALUES (?,?,?)", [(league, k, now_iso) for k in out_now])
    keep = set(out_now)
    for r in db.q("SELECT norm FROM injury_seen WHERE league=?", (league,)):
        if r["norm"] not in keep:
            db.x("DELETE FROM injury_seen WHERE league=? AND norm=?", (league, r["norm"]))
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
            try:
                out["weather"] = context.refresh_weather(up, league)
            except Exception as e:
                up.problems.append(f"{league} stats: kickoff weather unavailable ({str(e)[:120]})")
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
    # Centered on the middle game, not the average: points and yards run high now and
    # then (a 40-point night, an 80-yard catch), which lifts the average above what a
    # typical game looks like. Sportsbooks set lines at the middle, so an average-based
    # curve would lean toward overs.
    mid = sorted(values)[n // 2] if n % 2 else sum(sorted(values)[n // 2 - 1:n // 2 + 1]) / 2
    return 1 - N01.cdf((floor - mid) / sd)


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

    def start_for(self, team_name, day=None):
        """When the team's game starts (UTC datetime), from ESPN's schedule, or None.
        Dec 28 (her yes, "Started" fix): with `day` (the market's own date, Eastern), the game
        on that date. Before, it took the team's next game after 5 hours ago, so a market for
        Sunday's game read late Friday night got Friday's start and showed Started too early."""
        if not team_name:
            return None
        rows = self.db.q("""SELECT start FROM upcoming_games WHERE league=? AND (home=? OR away=?)
                            ORDER BY start""", (self.league, team_name, team_name))
        if day is not None:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
            want = day.isoformat() if hasattr(day, "isoformat") else str(day)[:10]
            for r in rows:
                st = espn.utc(r["start"])
                if st and st.astimezone(et).date().isoformat() == want:
                    return st
            return None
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

    def form(self, norm, stat, floor, spread_k=1.0, scale=1.0):
        """The player's last games for one stat: dict(n, hits, avg, minutes, p) or None.
        `scale` adjusts every game for what's different tonight (1.05 = 5% more)."""
        games = [g for g in self.recent(norm) if g["played"] and stat in g["stats"]][:self.last_n]
        if len(games) < int(self.sc.get("min_games", 8)):
            return None
        raw = [g["stats"][stat] for g in games]
        vals = [v * scale for v in raw]
        hits = sum(1 for v in vals if v > floor)
        p_model = model_over(vals, floor, stat, spread_k)
        prior = float(self.sc.get("prior_games", 6))
        p = (hits + prior * p_model) / (len(vals) + prior)
        mins = [g["minutes"] for g in games if g["minutes"] is not None]
        return {"n": len(vals), "hits": sum(1 for v in raw if v > floor), "avg": sum(raw) / len(raw),
                "p_model": p_model, "scale": scale,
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
        return [name for name, _ in self.key_mates_out(norm, stat)]

    def key_mates_out(self, norm, stat):
        """Same as key_teammates_out, as (name, norm) pairs."""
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
                out.append((r["player"], k))
        return out

    def late_mates_out(self, norm, stat, lines_read):
        """Key teammates (see key_mates_out) first listed Out after the sportsbook odds were read at
        `lines_read`, by name. Dec 26 (her "Yes to all"): the books may not have caught up with that
        news, so a No pick on those odds waits for the next read."""
        if not lines_read:
            return []
        names = []
        for name, mate in self.key_mates_out(norm, stat):
            seen = self.db.q("SELECT first_seen FROM injury_seen WHERE league=? AND norm=?", (self.league, mate))
            if seen and seen[0]["first_seen"] > lines_read:
                names.append(name)
        return names

    # ---------- what's different tonight (see context.py) ----------

    def team_games(self, team, limit=25):
        """The team's recent games, newest first: [(game_id, game_date)]."""
        return [(r["game_id"], r["game_date"]) for r in self.db.q(
            """SELECT DISTINCT game_id, game_date FROM player_games WHERE league=? AND team_name=?
               ORDER BY game_date DESC LIMIT ?""", (self.league, team, limit))]

    def without(self, norm, mate, stat):
        """How the player has done in recent games the teammate missed, next to games they
        both played: (multiplier, words) or None when there are too few games of either."""
        team = self.team(norm)
        if not team:
            return None
        ids = {g for g, _ in self.team_games(team)}
        mine = {g["game_id"]: g for g in self.recent(norm) if g["played"] and stat in g["stats"]
                and g["game_id"] in ids}
        theirs = {g["game_id"] for g in self.recent(mate) if g["played"]}
        w = [g["stats"][stat] for gid, g in mine.items() if gid in theirs]
        wo = [g["stats"][stat] for gid, g in mine.items() if gid not in theirs]
        need = int(self.sc.get("without_min_games", 3 if self.league == "NBA" else 2))
        if len(wo) < need or len(w) < 3:
            return None
        aw, awo = sum(w) / len(w), sum(wo) / len(wo)
        if aw <= 0:
            return None
        # Fewer games without the teammate count for less.
        ratio = 1 + (awo / aw - 1) * len(wo) / (len(wo) + 3)
        return max(0.85, min(1.35, ratio)), (len(wo), awo, len(w), aw)

    def share_of(self, norm, mate, stat):
        """NBA, when there aren't enough games without the teammate: a share of the
        teammate's usual numbers. About 60% of them get picked up by others, split by
        time on court. Returns a multiplier (at most 1.2) or None."""
        if self.league != "NBA":
            return None
        me = [g for g in self.recent(norm) if g["played"] and stat in g["stats"]][:10]
        them = [g for g in self.recent(mate) if g["played"] and stat in g["stats"]][:10]
        if len(me) < 5 or len(them) < 5:
            return None
        my_avg = sum(g["stats"][stat] for g in me) / len(me)
        my_min = sum(g["minutes"] or 0 for g in me) / len(me)
        their_avg = sum(g["stats"][stat] for g in them) / len(them)
        if my_avg <= 0:
            return None
        gained = their_avg * float(self.sc.get("pickup_share", 0.6)) * (my_min / 48) / 4
        return min(1.2, 1 + gained / my_avg)

    def back_to_back(self, team, game_day):
        """True when the team also played the day before `game_day` (a date)."""
        if not team or game_day is None:
            return False
        prev = (game_day - timedelta(days=1)).isoformat()
        return bool(self.db.q("""SELECT 1 FROM player_games WHERE league=? AND team_name=? AND game_date=?
                                 LIMIT 1""", (self.league, team, prev)))

    def game_line(self, team):
        """The team's next game from ESPN's scoreboard: the saved row, or None."""
        if not team:
            return None
        best = None
        for r in self.db.q("SELECT * FROM game_lines WHERE league=? AND (home=? OR away=?)",
                           (self.league, team, team)):
            st = espn.utc(r["start"])
            if st and st >= self.now - timedelta(hours=5) and (best is None or st < espn.utc(best["start"])):
                best = r
        return best

    def team_points(self, team, games=10):
        """The team's average points over its recent games (NBA), from saved box scores."""
        if not team:
            return None
        ids = [g for g, _ in self.team_games(team, games)]
        if len(ids) < 5:
            return None
        tot = []
        for gid in ids:
            rows = self.db.q("SELECT stats FROM player_games WHERE league=? AND game_id=? AND team_name=?",
                             (self.league, gid, team))
            tot.append(sum(json.loads(r["stats"] or "{}").get("points", 0) for r in rows))
        avg = sum(tot) / len(tot)
        # A box score missing most of a team's players would make tonight look like a shootout.
        return avg if avg >= float(self.sc.get("min_team_points", 80)) else None

    def tonight(self, norm, stat, game_day=None, lines_read=None):
        """What's different about tonight's game for this player and stat:
        {scale, priced, late, notes, mates_measured, mates_unmeasured}.
        scale: every factor multiplied (for the app's own estimates);
        priced: the factors sportsbooks already know (for a note and the bar);
        late: a teammate ruled out after `lines_read`, which books may not have caught up with."""
        out = {"scale": 1.0, "priced": 1.0, "late": 1.0, "notes": [], "mates_measured": [],
               "mates_unmeasured": []}
        team = self.team(norm)
        if not team:
            return out
        games = [g for g in self.recent(norm) if g["played"]][:self.last_n]
        mins = [g["minutes"] for g in games if g["minutes"] is not None]
        minutes = sum(mins) / len(mins) if mins else None

        def add(f, words, late=False):
            if f == 1.0:
                return
            out["scale"] *= f
            if late:
                out["late"] *= f
            else:
                out["priced"] *= f
            if words:
                out["notes"].append(words)

        line = self.game_line(team)
        if line is not None:
            spread = line["home_spread"]
            mine = None if spread is None else (spread if line["home"] == team else -spread)
            fs, words = context.blowout_effect(self.league, mine, minutes if self.league == "NBA" else 99, self.sc)
            add(fs.get(stat, 1.0), words if fs.get(stat, 1.0) != 1.0 else "")
            if self.league == "NBA" and line["total"] and mine is not None:
                implied = line["total"] / 2 - mine / 2
                f, words = context.total_effect(implied, self.team_points(team), stat)
                add(f, words)
            if self.league == "NFL":
                w = self.db.q("SELECT * FROM game_weather WHERE league=? AND game_id=?",
                              (self.league, line["game_id"]))
                f, words = context.weather_effect(dict(w[0]) if w else None, stat)
                add(f, words)
            if game_day is None:
                st = espn.utc(line["start"])
                game_day = st.astimezone(ET).date() if st else None
        if self.league == "NBA":
            f, words = context.rest_effect(self.back_to_back(team, game_day), minutes, stat)
            add(f, words)
        for name, mate in self.key_mates_out(norm, stat):
            seen = self.db.q("SELECT first_seen FROM injury_seen WHERE league=? AND norm=?", (self.league, mate))
            late = bool(seen and lines_read and seen[0]["first_seen"] > lines_read)
            got = self.without(norm, mate, stat)
            if got is not None:
                f, (nwo, awo, nw, aw) = got
                add(f, f"Without {name}: {awo:.1f} a game in {nwo} games, vs {aw:.1f} with them "
                       f"({nw} games)", late)
                out["mates_measured"].append(name)
                continue
            f = self.share_of(norm, mate, stat)
            if f is not None and f > 1.0:
                add(f, f"{name} is out; picking up a share of their numbers is {context._pct_words(f)}", late)
                out["mates_measured"].append(name)
            else:
                out["mates_unmeasured"].append(name)
        cap_lo, cap_hi = float(self.sc.get("tonight_min", 0.8)), float(self.sc.get("tonight_max", 1.3))
        out["scale"] = max(cap_lo, min(cap_hi, out["scale"]))
        return out
