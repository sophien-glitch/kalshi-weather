"""Checks for the NHL goalie and injury news: name matching, reading NHL.com,
Daily Faceoff and ESPN, deciding what's late news, and skipping an NHL game
pick when a backup goalie was confirmed after the sportsbook odds were read."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlparse

from kweather import demo, hockey
from kweather.config import load_config
from kweather.pipeline import Updater
from kweather.storage import DB

NOW = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
HC = {"last_games": 10, "recent_games": 5, "key_forwards": 2, "key_defense": 1, "news_max_age_hours": 6,
      "max_box_scores_per_run": 40}
GAME_IDS = [f"20250{200 + i}" for i in range(10)]
SKATERS = {"tor": [("Auston Matthews", "F", "21:30"), ("Mitch Marner", "F", "20:10"),
                   ("Fourth Liner", "F", "9:00"), ("Morgan Rielly", "D", "24:00")],
           "bos": [("David Pastrnak", "F", "20:40"), ("Brad Marchand", "F", "19:00"),
                   ("Charlie McAvoy", "D", "25:10")]}


def box(gid, i):
    """A finished Bruins at Maple Leafs game. Woll starts every Toronto game; Swayman
    starts 8 of 10 for Boston."""
    def side(team, starter, other):
        return {"forwards": [{"playerId": demo._seed(team, n) % 10**6, "name": {"default": n}, "toi": t}
                             for n, p, t in SKATERS[team] if p == "F"],
                "defense": [{"playerId": demo._seed(team, n) % 10**6, "name": {"default": n}, "toi": t}
                            for n, p, t in SKATERS[team] if p == "D"],
                "goalies": [{"playerId": demo._seed(team, g) % 10**6, "name": {"default": g},
                             "toi": "60:00" if g == starter else "00:00", "starter": g == starter}
                            for g in (starter, other)]}
    bos_starter = "J. Swayman" if i < 8 else "J. Korpisalo"
    return {"id": int(gid), "gameDate": f"2026-11-{19 - i:02d}",
            "homeTeam": {"placeName": {"default": "Toronto"}, "commonName": {"default": "Maple Leafs"}},
            "awayTeam": {"placeName": {"default": "Boston"}, "commonName": {"default": "Bruins"}},
            "playerByGameStats": {"homeTeam": side("tor", "J. Woll", "D. Hildeby"),
                                  "awayTeam": side("bos", bos_starter,
                                                   "J. Korpisalo" if i < 8 else "J. Swayman")}}


def faceoff_page(games):
    return ('<html><script id="__NEXT_DATA__" type="application/json">'
            + json.dumps({"props": {"pageProps": {"data": games}}}) + "</script></html>")


def faceoff_game(day, start, tor_goalie, tor_status, tor_posted, bos_goalie="Jeremy Swayman"):
    return {"date": day, "dateGmt": start, "homeTeamName": "Toronto Maple Leafs",
            "awayTeamName": "Boston Bruins", "homeGoalieName": tor_goalie,
            "homeNewsStrengthName": tor_status, "homeNewsCreatedAt": tor_posted,
            "awayGoalieName": bos_goalie, "awayNewsStrengthName": None, "awayNewsCreatedAt": None}


class NhlHttp:
    """Serves NHL.com, Daily Faceoff and ESPN's hockey injuries; everything else goes to inner."""

    def __init__(self, inner, goalies, injuries):
        self.inner, self.goalies, self.injuries = inner, goalies, injuries
        self.calls = []

    def get_json(self, url, params=None, headers=None):
        self.calls.append(url)
        path = urlparse(url).path
        if "nhle.com" in url:
            if "/schedule/" in path:
                return {"gameWeek": [{"games": [{"id": int(g), "gameType": 2, "gameState": "OFF"}
                                                for g in GAME_IDS]}]}
            gid = path.split("/")[-2]
            return box(gid, GAME_IDS.index(gid))
        if "espn.com" in url and "/hockey/nhl/" in path:
            return {"injuries": self.injuries}
        return self.inner.get_json(url, params=params, headers=headers)

    def get_raw(self, url, params=None, headers=None):
        self.calls.append(url)
        if "dailyfaceoff.com" in url:
            day = url.rstrip("/").split("/")[-1]
            return faceoff_page([g for g in self.goalies if g["date"] == day]).encode()
        return self.inner.get_raw(url, params=params, headers=headers)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def injury(team, player, status, date="2026-11-20T12:00Z", pos="F"):
    return {"displayName": team, "injuries": [{"status": status, "date": date, "shortComment": "",
                                               "athlete": {"displayName": player,
                                                           "position": {"abbreviation": pos}}}]}


def up_for(db, http, now):
    return SimpleNamespace(db=db, http=http, now=now, now_iso=now.isoformat(timespec="seconds"), problems=[])


class Names(unittest.TestCase):
    def test_team_key(self):
        self.assertEqual(hockey.team_key("Toronto Maple Leafs"), "leafs")
        self.assertEqual(hockey.team_key("Montréal Canadiens"), hockey.team_key("Montreal Canadiens"))
        self.assertEqual(hockey.team_key("St. Louis Blues"), "blues")

    def test_player_key(self):
        self.assertEqual(hockey.player_key("Jeremy Swayman"), hockey.player_key("J. Swayman"))
        self.assertNotEqual(hockey.player_key("Jeremy Swayman"), hockey.player_key("Joonas Korpisalo"))

    def test_bucket(self):
        self.assertEqual(hockey.bucket("Injured Reserve"), "out")
        self.assertEqual(hockey.bucket("Out"), "out")
        self.assertEqual(hockey.bucket("Day-To-Day"), "dtd")
        self.assertIsNone(hockey.bucket("Active"))


class Parsing(unittest.TestCase):
    def test_box(self):
        rows = hockey.parse_box(box(GAME_IDS[0], 0))
        woll = [r for r in rows if r[4] == "J. Woll"][0]
        self.assertEqual((woll[2], woll[6], woll[8]), ("leafs", "G", 1))
        mat = [r for r in rows if r[4] == "Auston Matthews"][0]
        self.assertAlmostEqual(mat[7], 21.5)
        self.assertEqual(mat[2], "leafs")

    def test_goalies(self):
        html = faceoff_page([faceoff_game("2026-11-21", "2026-11-22T00:00:00Z", "Dennis Hildeby",
                                          "Confirmed", "2026-11-21T17:00:00Z")])
        rows = hockey.parse_goalies(html)
        tor = [r for r in rows if r["team"] == "leafs"][0]
        self.assertEqual((tor["goalie"], tor["status"]), ("Dennis Hildeby", "Confirmed"))
        bos = [r for r in rows if r["team"] == "bruins"][0]
        self.assertEqual(bos["status"], "")
        self.assertEqual(hockey.parse_goalies("<html>nothing here</html>"), [])


class News(unittest.TestCase):
    """Fills a database with ten finished games, then asks about Bruins at Maple Leafs."""

    START = NOW + timedelta(hours=10)
    ODDS_AT = NOW - timedelta(hours=3)

    def make(self, d, goalies=(), injuries=(), seed_injuries=()):
        db = DB(os.path.join(d, "h.db"))
        if seed_injuries:  # an earlier fetch, so the app knows what it had already seen
            up0 = up_for(db, NhlHttp(None, [], list(seed_injuries)), NOW - timedelta(days=1))
            hockey.refresh(up0, HC, set())
        http = NhlHttp(None, list(goalies), list(injuries))
        up = up_for(db, http, NOW)
        counts = hockey.refresh(up, HC, {self.START.date()})
        self.assertEqual(up.problems, [])
        self.assertEqual(counts["games"], 10)
        return hockey.News(db, HC, NOW), db, up

    def test_usual_goalie_and_key_players(self):
        with tempfile.TemporaryDirectory() as d:
            news, _, _ = self.make(d)
            g = news.usual_goalie("leafs")
            self.assertEqual((g[1], g[2], g[3]), ("J. Woll", 10, 10))
            keys = news.key_players("leafs")
            self.assertEqual(keys[hockey.player_key("Joseph Woll")], "starting goalie")
            self.assertIn(hockey.player_key("Auston Matthews"), keys)
            self.assertIn(hockey.player_key("Morgan Rielly"), keys)
            self.assertNotIn(hockey.player_key("Fourth Liner"), keys)

    def game(self, d, **kw):
        news, _, _ = self.make(d, **kw)
        return news.game("Toronto Maple Leafs", "Boston Bruins", self.START, self.ODDS_AT)

    def test_backup_confirmed_after_odds_is_late(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, goalies=[faceoff_game(self.START.date().isoformat(), self.START.isoformat(),
                                                   "Dennis Hildeby", "Confirmed", (NOW - timedelta(hours=1)).isoformat())])
            self.assertEqual(len(g["late"]), 1)
            self.assertIn("Dennis Hildeby", g["late"][0])
            self.assertIn("J. Woll", g["late"][0])
            self.assertTrue(g["notes"][0].startswith("Goalies: Jeremy Swayman (expected) for Boston Bruins"))

    def test_backup_known_before_odds_is_only_a_note(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, goalies=[faceoff_game(self.START.date().isoformat(), self.START.isoformat(),
                                                   "Dennis Hildeby", "Confirmed", (NOW - timedelta(hours=5)).isoformat())])
            self.assertEqual(g["late"], [])
            self.assertTrue(any("Dennis Hildeby in goal, not J. Woll" in n for n in g["notes"]))

    def test_projection_is_never_late(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, goalies=[faceoff_game(self.START.date().isoformat(), self.START.isoformat(),
                                                   "Dennis Hildeby", None, (NOW - timedelta(hours=1)).isoformat())])
            self.assertEqual(g["late"], [])
            self.assertTrue(any("projection" in n for n in g["notes"]))

    def test_usual_starter_in_goal_is_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, goalies=[faceoff_game(self.START.date().isoformat(), self.START.isoformat(),
                                                   "Joseph Woll", "Confirmed", (NOW - timedelta(hours=1)).isoformat())])
            self.assertEqual(g["late"], [])
            self.assertEqual(g["notes"], ["Goalies: Jeremy Swayman (expected) for Boston Bruins; "
                                          "Joseph Woll (confirmed) for Toronto Maple Leafs"])

    def test_starter_out_before_odds_makes_backup_a_note(self):
        """The books knew Woll was hurt, so a confirmed backup isn't news."""
        with tempfile.TemporaryDirectory() as d:
            hurt = injury("Toronto Maple Leafs", "Joseph Woll", "Injured Reserve", pos="G")
            g = self.game(d, seed_injuries=[hurt], injuries=[hurt],
                          goalies=[faceoff_game(self.START.date().isoformat(), self.START.isoformat(),
                                                "Dennis Hildeby", "Confirmed", (NOW - timedelta(hours=1)).isoformat())])
            self.assertEqual(g["late"], [])

    def test_key_skater_newly_out_is_late(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, seed_injuries=[injury("Boston Bruins", "Someone Else", "Out")],
                          injuries=[injury("Toronto Maple Leafs", "Auston Matthews", "Out",
                                           date=(NOW - timedelta(hours=1)).isoformat())])
            self.assertEqual(len(g["late"]), 1)
            self.assertIn("Auston Matthews (top forward, out)", g["late"][0])

    def test_first_fetch_is_old_news(self):
        """On the very first fetch the app can't tell when a player went out, so it doesn't skip."""
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, injuries=[injury("Toronto Maple Leafs", "Auston Matthews", "Out",
                                              date=(NOW - timedelta(hours=1)).isoformat())])
            self.assertEqual(g["late"], [])
            self.assertIn("Toronto Maple Leafs injuries: Auston Matthews (top forward, out)", g["notes"])

    def test_day_to_day_and_depth_players_are_notes_only(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.game(d, seed_injuries=[injury("Boston Bruins", "Someone Else", "Out")],
                          injuries=[injury("Boston Bruins", "David Pastrnak", "Day-To-Day"),
                                    injury("Toronto Maple Leafs", "Fourth Liner", "Out")])
            self.assertEqual(g["late"], [])
            self.assertIn("Boston Bruins injuries: David Pastrnak (top forward, day-to-day)", g["notes"])
            self.assertFalse(any("Fourth Liner" in n for n in g["notes"]))

    def test_old_fetch_is_ignored(self):
        """News older than news_max_age_hours isn't used."""
        with tempfile.TemporaryDirectory() as d:
            _, db, _ = self.make(d, injuries=[injury("Toronto Maple Leafs", "Auston Matthews", "Out")])
            later = hockey.News(db, HC, NOW + timedelta(hours=7))
            self.assertEqual(later.injuries, [])

    def test_sources_down_is_a_problem_not_a_crash(self):
        class Down:
            def get_json(self, *a, **k):
                raise RuntimeError("down")

            def get_raw(self, *a, **k):
                raise RuntimeError("down")

        with tempfile.TemporaryDirectory() as d:
            up = up_for(DB(os.path.join(d, "h.db")), Down(), NOW)
            counts = hockey.refresh(up, HC, {NOW.date()})
            self.assertEqual(counts["games"], 0)
            self.assertEqual(len(up.problems), 3)
            g = hockey.News(up.db, HC, NOW).game("Toronto Maple Leafs", "Boston Bruins", NOW, NOW)
            self.assertEqual(g, {"late": [], "notes": []})


NHL_GAME = ("KXNHLGAME", "BOS", "TOR", "Boston", "Toronto", "Boston Bruins", "Toronto Maple Leafs", 0.62, -0.10)


class NhlPicks(unittest.TestCase):
    """The whole app, with a made-up NHL game where Kalshi is too low on Toronto."""

    def run_app(self, d, posted_hours_ago):
        cfg = load_config()
        cities = [dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]]
        sc = cfg["sports"]
        leagues = [{k: v for k, v in lg.items() if k not in ("odds_by_day", "game_day_every_hours")}
                   for lg in sc["leagues"]]
        cfg = dict(cfg, cities=cities, sports=dict(sc, leagues=leagues))
        db = DB(os.path.join(d, "t.db"))
        games = demo.GAMES + [NHL_GAME]
        sports = dict(demo.ODDS_SPORT, icehockey_nhl="KXNHLGAME")
        # The demo's games are on game day + 1 and start at 00:20 UTC the day after.
        game_day = (NOW - timedelta(hours=5)).date() + timedelta(days=1)
        start = f"{(game_day + timedelta(days=1)).isoformat()}T00:20:00Z"
        goalies = [faceoff_game(game_day.isoformat(), start, "Dennis Hildeby", "Confirmed",
                                (NOW - timedelta(hours=posted_hours_ago)).isoformat())]
        with mock.patch.object(demo, "GAMES", games), mock.patch.object(demo, "ODDS_SPORT", sports):
            # Odds are read at the second run; the last run, two hours later, reuses them.
            for when in (NOW - timedelta(days=1), NOW - timedelta(hours=2), NOW):
                http = NhlHttp(demo.FakeHttp(when, cities), goalies, [])
                Updater(cfg, http, db, now_utc=when, environ={"ODDS_API_KEY": "k"}).run()
        last = db.q("SELECT MAX(run_id) r FROM evaluations")[0]["r"]
        rows = db.q("SELECT * FROM evaluations WHERE run_id=? AND ticker LIKE 'KXNHLGAME%' AND side='yes' "
                    "AND ticker LIKE '%-TOR'", (last,))
        self.assertTrue(rows, "the NHL game was evaluated")
        return rows[0]

    def test_backup_confirmed_after_odds_skips_the_pick(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_app(d, posted_hours_ago=1)
            self.assertEqual(r["flagged"], 0)
            self.assertIn("news since the sportsbook odds were read", r["skip_reason"])
            self.assertIn("Dennis Hildeby", r["skip_reason"])

    def test_news_before_odds_keeps_the_pick_and_explains(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_app(d, posted_hours_ago=5)
            self.assertEqual(r["flagged"], 1, r["skip_reason"])
            self.assertIn("Dennis Hildeby (confirmed) for Toronto Maple Leafs", r["reason"])
            self.assertIn("start Dennis Hildeby in goal, not J. Woll", r["reason"])
            self.assertIn("Nothing important came out after the odds were read", r["reason"])


if __name__ == "__main__":
    unittest.main()
