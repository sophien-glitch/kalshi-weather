"""College games: ESPN's own prediction as a second opinion.

ESPN's college football (FPI) and basketball (BPI) models give each team a
chance to win, shown on its game pages. A study of FPI on NFL games found it
didn't beat the sportsbooks by itself, so the app doesn't use it as the chance.
When ESPN's model gives the team the app would back at least `disagree_points`
less than the sportsbooks do, the pick needs a bigger edge, and the pick's
reason says what ESPN thinks. Free public data, read-only, no key.
"""
from datetime import datetime, timedelta

from .sources import espn

SPORTS = {"College football": ("football/college-football", "80"),
          "College basketball": ("basketball/mens-college-basketball", "50"),
          "Women's college basketball": ("basketball/womens-college-basketball", "50")}

SCHEMA = """CREATE TABLE IF NOT EXISTS espn_predictor (
  league TEXT, event_id TEXT, game_date TEXT, home TEXT, away TEXT, home_prob REAL, fetched_at TEXT,
  PRIMARY KEY (league, event_id)
)"""


def home_chance(summary):
    """ESPN's chance (0-1) for the home team from a game summary, or None."""
    pr = summary.get("predictor") or {}
    for side, flip in (("homeTeam", False), ("awayTeam", True)):
        v = (pr.get(side) or {}).get("gameProjection")
        try:
            p = float(v) / 100
        except (TypeError, ValueError):
            continue
        if 0 < p < 1:
            return 1 - p if flip else p
    return None


def _same(a, b):
    from .sports import _norm, team_matches
    return _norm(a) == _norm(b) or team_matches(a, b) or team_matches(b, a)


class Opinions:
    """Looks up ESPN's chance for the games one run needs, fetching each at most
    every `every_hours` and at most `max_fetches` game pages a run."""

    def __init__(self, up, league, cfg):
        self.up, self.league, self.cfg = up, league, cfg
        self.sport, self.group = SPORTS[league]
        self.boards = {}
        self.fetches = 0
        self.down = False  # after one failure, stop asking this run
        up.db.x(SCHEMA)

    def _board(self, day):
        if day not in self.boards:
            if self.down:
                return []
            try:
                self.boards[day] = espn.upcoming(espn.scoreboard(
                    self.up.http, self.sport, dates=day.strftime("%Y%m%d"), groups=self.group, limit=400))
            except Exception as e:
                self.up.problems.append(f"{self.league}: ESPN's game list unavailable ({str(e)[:120]})")
                self.boards[day] = []
                self.down = True
        return self.boards[day]

    def chance(self, home, away, day):
        """ESPN's chance for `home` (the sportsbooks' home team) to win, or None."""
        db = self.up.db
        for d in (day, day - timedelta(days=1), day + timedelta(days=1)):
            for r in db.q("SELECT * FROM espn_predictor WHERE league=? AND game_date=?", (self.league, d.isoformat())):
                if _same(r["home"], home) and _same(r["away"], away):
                    if self._fresh(r["fetched_at"]) or self.fetches >= int(self.cfg.get("max_fetches", 25)):
                        return r["home_prob"]
                    return self._fetch(r["event_id"], d, r["home"], r["away"])
        for eid, _start, h, a in self._board(day):
            if h and a and _same(h, home) and _same(a, away):
                if self.fetches >= int(self.cfg.get("max_fetches", 25)):
                    return None
                return self._fetch(eid, day, h, a)
        return None

    def _fresh(self, at):
        try:
            return self.up.now - datetime.fromisoformat(at) < timedelta(hours=float(self.cfg.get("every_hours", 6)))
        except (TypeError, ValueError):
            return False

    def _fetch(self, eid, day, h, a):
        if self.down:
            return None
        self.fetches += 1
        try:
            p = home_chance(espn.summary(self.up.http, self.sport, eid))
        except Exception as e:
            self.up.problems.append(f"{self.league}: ESPN's prediction unavailable ({str(e)[:120]})")
            self.down = True
            return None
        self.up.db.x("INSERT OR REPLACE INTO espn_predictor VALUES (?,?,?,?,?,?,?)",
                     (self.league, eid, day.isoformat(), h, a, p, self.up.now_iso))
        return p
