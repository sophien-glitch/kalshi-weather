"""In-game practice (Dec 14, on her yes): the Game day chance saved during live games next to
Kalshi's price, graded once Kalshi settles. Practice only."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from kweather import ingame
from kweather.digest import render_ingame_practice
from kweather.storage import DB

NOW = datetime(2026, 12, 15, 1, 30, tzinfo=timezone.utc)   # 8:30 PM ET Dec 14
TK = "KXNBAPTS-26DEC14ATLNYK-NYKJBRUNSON11-20"
WIN = "KXNBAGAME-26DEC14ATLNYK-NYK"


def board():
    return {"events": [{"id": "401", "date": "2026-12-15T00:30Z",
                        "status": {"type": {"state": "in"}},
                        "competitions": [{"competitors": [
                            {"homeAway": "home", "team": {"id": "18", "abbreviation": "NY", "displayName": "New York Knicks",
                                                          "shortDisplayName": "Knicks", "location": "New York"}},
                            {"homeAway": "away", "team": {"id": "1", "abbreviation": "ATL", "displayName": "Atlanta Hawks",
                                                          "shortDisplayName": "Hawks", "location": "Atlanta"}}]}]}]}


def summary():
    return {"header": {"competitions": [{"status": {"period": 3, "clock": 240.0, "type": {"state": "in"}},
                                         "competitors": [{"homeAway": "home", "score": "80"},
                                                         {"homeAway": "away", "score": "70"}]}]},
            "winprobability": [{"homeWinPercentage": 0.8}],
            "boxscore": {"players": [{"team": {"id": "18"}, "statistics": [{
                "keys": ["minutes", "points", "rebounds", "assists"],
                "athletes": [{"athlete": {"id": "9", "displayName": "Jalen Brunson"}, "stats": ["28", "14", "2", "5"]}]}]}]}}


class Http:
    def __init__(self):
        self.calls = []

    def get_json(self, url, params=None, headers=None):
        self.calls.append(url)
        return board() if url.endswith("/scoreboard") else summary()


class Model(unittest.TestCase):
    def test_same_numbers_as_the_page(self):
        self.assertEqual(ingame.pace_chance("points", 20, 20, 0), 1.0)
        self.assertEqual(ingame.pace_chance("rebounds", 3, 8, 0), 0.0)
        self.assertIsNone(ingame.pace_chance("passing_yards", 100, 250, 80))
        self.assertAlmostEqual(ingame.frac("basketball/nba", 3, 240), (24 + 8) / 48, places=3)
        c = ingame.prop_chance("points", 14, 20, 0.667)
        self.assertTrue(0.55 < c < 0.75)

    def test_winner_uses_espn_when_it_has_one(self):
        self.assertAlmostEqual(ingame.winner_chance("basketball/nba", "away", 80, 70, 0.7, 0.8), 0.2)
        self.assertGreater(ingame.winner_chance("basketball/nba", "home", 80, 70, 0.75, None), 0.9)


class Record(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.db.x("""INSERT INTO picks (created_at, category, ticker, side, label, prob, price)
                     VALUES (?,?,?,?,?,?,?)""", ("2026-12-14T20:00:00+00:00", "props", TK, "yes",
                                                  "Jalen Brunson: 20+", 0.6, 0.5))
        self.db.x("""INSERT INTO picks (created_at, category, ticker, side, label, prob, price)
                     VALUES (?,?,?,?,?,?,?)""", ("2026-12-14T20:00:00+00:00", "sports", WIN, "yes",
                                                  "New York", 0.6, 0.5))
        self.db.x("""INSERT INTO market_snapshots (fetched_at, ticker, yes_bid, yes_ask)
                     VALUES (?,?,?,?)""", ("2026-12-15T01:20:00+00:00", TK, 0.45, 0.47))
        self.db.commit()
        self.up = SimpleNamespace(db=self.db, cfg={}, http=Http(), problems=[], now=NOW)

    def test_saves_live_chances_and_grades_after_settling(self):
        got = ingame.record(self.up)
        self.assertEqual(got["saved"], 2, self.up.problems)
        rows = {r["ticker"]: r for r in self.db.q("SELECT * FROM ingame_snaps")}
        self.assertEqual(rows[TK]["have"], 14)
        self.assertAlmostEqual(rows[TK]["yes_ask"], 0.47)
        self.assertAlmostEqual(rows[WIN]["chance_yes"], 0.8)
        self.assertEqual(sum(u.endswith("/summary") for u in self.up.http.calls), 1)   # one look per game
        self.assertEqual(ingame.stats(self.db)["n"], 0)
        self.db.x("INSERT INTO settlements (ticker, result) VALUES (?,?)", (TK, "yes"))
        self.db.commit()
        st = ingame.stats(self.db)
        self.assertEqual((st["n"], st["w"]), (1, 1))      # Yes at 47c when the app said about 64%
        self.assertGreater(st["pnl"], 0.4)
        html = render_ingame_practice({"ingame": st}, {})
        self.assertIn("In-game chances, practice only", html)
        self.assertIn("won 1 of 1", html)

    def test_nothing_before_tip_off(self):
        self.up.http.get_json = lambda url, params=None, headers=None: (
            {"events": [dict(board()["events"][0], status={"type": {"state": "pre"}})]})
        self.assertEqual(ingame.record(self.up)["saved"], 0)
        self.assertIn("Nothing saved yet", render_ingame_practice({"ingame": {}}, {}))


if __name__ == "__main__":
    unittest.main()
