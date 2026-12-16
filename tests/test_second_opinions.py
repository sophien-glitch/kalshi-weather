"""NHL back-to-backs, ESPN's college prediction and fewer combo legs: second
opinions that never change a chance, only ask a bigger edge."""
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from urllib.parse import urlparse

from kweather import college, demo, rest
from kweather.config import load_config
from kweather.demo import FakeHttp
from kweather.pipeline import Updater
from kweather.storage import DB

NOW = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
KEY = {"ODDS_API_KEY": "test-key-123"}
GAME_DAY = date(2026, 11, 21)   # the demo's open games (Kalshi's date, Eastern)
GAMES = demo.GAMES + [
    # Kalshi 9 points low on Boston at home: a pick on the books' line alone.
    ("KXNHLGAME", "TOR", "BOS", "Toronto", "Boston", "Toronto Maple Leafs", "Boston Bruins", 0.55, -0.09),
    ("KXNCAAMBGAME", "DUKE", "UNC", "Duke", "North Carolina", "Duke Blue Devils",
     "North Carolina Tar Heels", 0.60, -0.09),
]
ODDS = dict(demo.ODDS_SPORT, icehockey_nhl="KXNHLGAME", basketball_ncaab="KXNCAAMBGAME")


def nhl_side(place, name):
    return {"placeName": {"default": place}, "commonName": {"default": name}}


class Http(FakeHttp):
    """The demo plus NHL.com's schedule and ESPN's college game pages."""
    boston_last_night = True
    espn_home = 45.0

    def get_json(self, url, params=None, headers=None):
        host, path = urlparse(url).netloc, urlparse(url).path
        if "nhle.com" in host and "/schedule/" in path:
            self.calls.append(url)
            yday = GAME_DAY - timedelta(days=1)
            last = [{"id": 1, "gameType": 2, "gameState": "FUT", "homeTeam": nhl_side("Montréal", "Canadiens"),
                     "awayTeam": nhl_side("Boston", "Bruins")}] if self.boston_last_night else []
            return {"gameWeek": [
                {"date": yday.isoformat(), "games": last},
                {"date": GAME_DAY.isoformat(), "games": [
                    {"id": 2, "gameType": 2, "gameState": "FUT", "homeTeam": nhl_side("Boston", "Bruins"),
                     "awayTeam": nhl_side("Toronto", "Maple Leafs")}]}]}
        if "mens-college-basketball" in path:
            self.calls.append(url)
            if path.endswith("/summary"):
                return {"predictor": {"homeTeam": {"gameProjection": str(self.espn_home)},
                                      "awayTeam": {"gameProjection": str(100 - self.espn_home)}}}
            return {"events": [FakeHttp._espn_event("401", f"{GAME_DAY.isoformat()}T23:00:00Z",
                                                    "North Carolina Tar Heels", "Duke Blue Devils",
                                                    "UNC", "DUKE", False, 2)]}
        return super().get_json(url, params, headers)


def run(cfg_change=None, **http_attrs):
    cfg = load_config()
    cities = [dict(c, enabled=False) for c in cfg["cities"]]
    sc = cfg["sports"]
    leagues = []
    for lg in sc["leagues"]:
        lg = {k: v for k, v in lg.items() if k not in ("odds_by_day", "game_day_every_hours", "news")}
        if cfg_change:
            lg = cfg_change(lg)
        leagues.append(lg)
    # These checks were written for a 4¢ game bar (the edge numbers below assume it).
    cfg = dict(cfg, cities=cities, sports=dict(sc, leagues=leagues, min_ev_cents=4))
    d = tempfile.mkdtemp()
    db = DB(os.path.join(d, "t.db"))
    with mock.patch.object(demo, "GAMES", GAMES), mock.patch.object(demo, "ODDS_SPORT", ODDS):
        http = Http(NOW, cities)
        for k, v in http_attrs.items():
            setattr(http, k, v)
        up = Updater(cfg, http, db, now_utc=NOW, environ=KEY)
        up.run()
    return db, up


def pick(db, team):
    r = db.q("""SELECT flagged, reason FROM evaluations WHERE category='sports' AND label LIKE ?""",
             (f"{team}%",))
    return r[0] if r else None


class BackToBacks(unittest.TestCase):
    def test_parse_and_status(self):
        db = DB(":memory:")
        db.x(rest.SCHEMA)
        rows = rest.parse_schedule(Http.get_json(Http(NOW, []), "https://api-web.nhle.com/v1/schedule/x"))
        self.assertIn(("2", GAME_DAY.isoformat(), "bruins", "leafs"), rows)
        db.many("INSERT INTO nhl_schedule VALUES (?,?,?,?,?)", [r + ("x",) for r in rows])
        self.assertEqual(rest.status(db, "Boston Bruins", GAME_DAY), {"travel": True})
        self.assertIsNone(rest.status(db, "Toronto Maple Leafs", GAME_DAY))

    def test_tired_team_needs_a_bigger_edge(self):
        off = lambda lg: {k: v for k, v in lg.items() if k != "rest"}
        db, _ = run(off)
        p = pick(db, "Boston to beat Toronto")
        self.assertTrue(p["reason"].startswith("Sportsbooks"))    # a full pick on the books' line alone
        db, up = run()
        p = pick(db, "Boston to beat Toronto")
        # 5.8¢ is under the 4¢ + 3¢ needed after travel: only a smaller bet now, with the reason.
        self.assertTrue(p["reason"].startswith("Thin-day pick"))
        self.assertIn("Boston played last night in another city and Toronto didn't", p["reason"])
        self.assertEqual([x for x in up.problems if "NHL" in x], [])
        notes = {r["ticker"][-3:]: r["note"] for r in db.q("SELECT * FROM second_opinions")}
        self.assertIn("Boston played last night and Toronto didn't", notes["TOR"])

    def test_rested_team_unchanged(self):
        db, _ = run(boston_last_night=False)
        self.assertTrue(pick(db, "Boston to beat Toronto")["reason"].startswith("Sportsbooks"))


class EspnSecondOpinion(unittest.TestCase):
    def test_home_chance(self):
        self.assertAlmostEqual(college.home_chance({"predictor": {"homeTeam": {"gameProjection": "62.5"}}}), 0.625)
        self.assertAlmostEqual(college.home_chance({"predictor": {"awayTeam": {"gameProjection": "30"}}}), 0.70)
        self.assertIsNone(college.home_chance({}))

    def test_disagreeing_espn_needs_a_bigger_edge(self):
        db, _ = run(espn_home=58.0)
        p = pick(db, "North Carolina")
        self.assertTrue(p["reason"].startswith("Sportsbooks"))
        self.assertIn("ESPN's model gives North Carolina 58%", p["reason"])
        db, up = run(espn_home=45.0)
        p = pick(db, "North Carolina")
        self.assertTrue(p["reason"].startswith("Thin-day pick"))
        self.assertIn("ESPN's model gives North Carolina only 45%", p["reason"])
        self.assertEqual(db.q("SELECT home_prob FROM espn_predictor")[0][0], 0.45)
        self.assertEqual([x for x in up.problems if "ESPN" in x], [])


if __name__ == "__main__":
    unittest.main()
