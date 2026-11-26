"""Checks for what's different about tonight's game (context.py), the median-centered
recent-games curve, and the closing price check (closing.py)."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from kweather import closing, context
from kweather.playerstats import LeagueInfo, model_over
from kweather.props import against, shift_for_news
from kweather.storage import DB

NOW = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)


def board(details=None, total=None, spread=None, home_fav=None, indoor=False, neutral=False):
    odds = {}
    if details is not None:
        odds["details"] = details
    if total is not None:
        odds["overUnder"] = total
    if spread is not None:
        odds["spread"] = spread
        odds["homeTeamOdds"] = {"favorite": bool(home_fav)}
        odds["awayTeamOdds"] = {"favorite": not home_fav}
    return {"events": [{"id": "1", "date": "2026-11-27T00:30Z", "competitions": [{
        "neutralSite": neutral, "venue": {"indoor": indoor}, "odds": [odds] if odds else [],
        "competitors": [{"homeAway": "home", "team": {"abbreviation": "BOS", "displayName": "Boston Celtics"}},
                        {"homeAway": "away", "team": {"abbreviation": "LAL", "displayName": "Los Angeles Lakers"}}]}]}]}


class Lines(unittest.TestCase):
    def test_spread_from_details(self):
        (g,) = context.game_lines(board("BOS -7.5", 228.5))
        self.assertEqual((g["home_spread"], g["total"]), (-7.5, 228.5))
        (g,) = context.game_lines(board("LAL -3", 220))
        self.assertEqual(g["home_spread"], 3.0)
        (g,) = context.game_lines(board("EVEN"))
        self.assertEqual(g["home_spread"], 0.0)

    def test_spread_from_favorite_flag(self):
        (g,) = context.game_lines(board(spread=6.5, home_fav=False))
        self.assertEqual(g["home_spread"], 6.5)

    def test_no_odds(self):
        (g,) = context.game_lines(board())
        self.assertIsNone(g["home_spread"])
        self.assertIsNone(g["total"])


class Factors(unittest.TestCase):
    def test_blowout_only_for_starters_in_big_spreads(self):
        sc = {}
        self.assertEqual(context.blowout_effect("NBA", -6, 34, sc), ({}, ""))
        self.assertEqual(context.blowout_effect("NBA", -12, 18, sc), ({}, ""))
        fs, words = context.blowout_effect("NBA", -12, 34, sc)
        self.assertAlmostEqual(fs["points"], 0.94)
        self.assertIn("favored by 12", words)
        fs, _ = context.blowout_effect("NBA", 20, 34, sc)
        self.assertAlmostEqual(fs["points"], 0.92)  # capped at 8%

    def test_nfl_game_script(self):
        fs, words = context.blowout_effect("NFL", 9.5, None, {})
        self.assertGreater(fs["passing_yards"], 1)
        self.assertLess(fs["rushing_yards"], 1)
        self.assertIn("underdog", words)

    def test_total(self):
        f, words = context.total_effect(121, 110, "points")
        self.assertAlmostEqual(f, 1.07, places=2)
        self.assertEqual(context.total_effect(111, 110, "points")[0], 1.0)  # too small to mention
        self.assertEqual(context.total_effect(150, 110, "points")[0], 1.08)  # capped
        self.assertLess(context.total_effect(121, 110, "rebounds")[0], f)

    def test_rest(self):
        self.assertEqual(context.rest_effect(True, 34, "points")[0], 0.95)
        self.assertEqual(context.rest_effect(True, 26, "points")[0], 0.98)
        self.assertEqual(context.rest_effect(True, 15, "points")[0], 1.0)
        self.assertEqual(context.rest_effect(False, 34, "points")[0], 1.0)

    def test_weather(self):
        calm = {"wind_mph": 5, "precip_in": 0, "snow_in": 0, "temp_f": 50}
        self.assertEqual(context.weather_effect(calm, "passing_yards"), (1.0, ""))
        windy = dict(calm, wind_mph=18)
        f, words = context.weather_effect(windy, "passing_yards")
        self.assertAlmostEqual(f, 0.92)
        self.assertIn("wind about 18 mph", words)
        self.assertGreater(context.weather_effect(windy, "rushing_yards")[0], 1)
        snowy = dict(windy, snow_in=1.0, temp_f=20)
        self.assertEqual(context.weather_effect(snowy, "passing_yards")[0], 0.85)  # floor

    def test_kickoff_window(self):
        start = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)
        t0 = int(start.timestamp())
        raw = {"hourly": {"time": [t0 - 7200 + 3600 * i for i in range(8)],
                          "wind_speed_10m": [30, 30, 10, 12, 14, 16, 30, 30],
                          "precipitation": [1, 1, 0.1, 0.1, 0, 0, 1, 1], "snowfall": [0] * 8,
                          "temperature_2m": [40, 40, 35, 34, 33, 32, 20, 20]}}
        w = context.kickoff_weather(raw, start)
        self.assertAlmostEqual(w["wind_mph"], 13)
        self.assertAlmostEqual(w["precip_in"], 0.2)
        self.assertEqual(w["temp_f"], 32)

    def test_median_center(self):
        # A few huge games lift the average; the curve follows the typical game instead.
        vals = [45, 50, 40, 55, 48, 52, 160, 150]
        self.assertLess(model_over(vals, 74.5, "receiving_yards", 4.0), 0.5)

    def test_against(self):
        self.assertTrue(against({"side": "yes"}, 0.95, 0.03))
        self.assertFalse(against({"side": "no"}, 0.95, 0.03))
        self.assertTrue(against({"side": "no"}, 1.06, 0.03))
        self.assertFalse(against({"side": "yes"}, 0.99, 0.03))

    def test_news_shift(self):
        p = shift_for_news(0.5, 20.5, 20.5, 1.45, 1.1, 0.08)
        self.assertAlmostEqual(p, 0.58)  # capped
        self.assertEqual(shift_for_news(0.5, 20.5, 20.5, 1.45, 1.0, 0.08), 0.5)


def save_games(db, team, rows):
    """rows: [(game_id, day, {player: (minutes, stats) or None})]"""
    for gid, day, players in rows:
        for name, got in players.items():
            mins, stats = got if got else (None, {})
            db.x("INSERT INTO player_games VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 ("NBA", gid, day, name, name.title(), name, team[:3].upper(), team, "F", mins,
                  1 if got else 0, json.dumps(stats)))


class Tonight(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        team = "Boston Celtics"
        rows = []
        for i in range(12):
            day = (date(2026, 11, 25) - timedelta(days=2 * i)).isoformat()
            star_out = i < 4  # the star missed the last 4 games
            rows.append((f"g{i}", day, {
                "jay star": None if star_out else (36, {"points": 30}),
                "sam wing": (32, {"points": 24 if star_out else 16}),
                "bo big": (30, {"points": 12}), "al guard": (30, {"points": 14}),
                "cy bench": (20, {"points": 10}), "ed bench": (18, {"points": 8})}))
        save_games(self.db, team, rows)
        self.db.x("INSERT INTO game_lines VALUES (?,?,?,?,?,?,?,?,?,?)",
                  ("NBA", "up1", "2026-11-26T23:30:00Z", team, "Los Angeles Lakers", -12, 230, 0, 0,
                   NOW.isoformat()))
        self.db.x("INSERT INTO injury_reports VALUES (?,?,?,?,?,?,?,?,?)",
                  (NOW.isoformat(), "NBA", "ESPN", None, "jay star", "Jay Star", team, "Out", ""))
        self.db.commit()
        self.sc = {"last_games": 12, "min_games": 8}

    def tearDown(self):
        self.d.cleanup()

    def test_factors_together(self):
        # The star played 12 days ago, so they still count as a key teammate out.
        self.db.x("UPDATE player_games SET played=1, minutes=36, stats='{\"points\": 30}' "
                  "WHERE norm='jay star' AND game_id='g4'")
        self.db.commit()
        info = LeagueInfo(self.db, "NBA", self.sc, NOW)
        tn = info.tonight("sam wing", "points", date(2026, 11, 26), NOW.isoformat())
        words = " ".join(tn["notes"])
        self.assertIn("favored by 12", words)
        self.assertIn("Second night of back-to-back", words)
        self.assertIn("Without Jay Star", words)
        self.assertEqual(tn["mates_measured"], ["Jay Star"])
        self.assertGreater(tn["scale"], 1.0)  # 4 games at 24 without the star outweigh the rest
        self.assertEqual(tn["late"], 1.0)     # nobody was ruled out after the odds were read

    def test_late_news_moves_the_price(self):
        self.db.x("UPDATE player_games SET played=1, minutes=36, stats='{\"points\": 30}' "
                  "WHERE norm='jay star' AND game_id='g4'")
        self.db.x("INSERT INTO injury_seen VALUES (?,?,?)", ("NBA", "jay star", "2026-11-26T14:30:00+00:00"))
        self.db.commit()
        info = LeagueInfo(self.db, "NBA", self.sc, NOW)
        tn = info.tonight("sam wing", "points", date(2026, 11, 26), "2026-11-26T09:00:00+00:00")
        self.assertGreater(tn["late"], 1.0)


class Closing(unittest.TestCase):
    def test_grade(self):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            start = "2026-11-26T00:30:00Z"
            for t, side, price, version in (("A", "yes", 0.40, "props-books-recent-games-v3"),
                                            ("B", "no", 0.60, "props-recent-games-kalshi-v3")):
                db.x("""INSERT INTO picks (created_at, category, ticker, side, price, model_version)
                        VALUES (?,?,?,?,?,?)""", ("2026-11-25T15:00:00+00:00", "props", t, side, price, version))
                closing.save_start(db, t, start)
            for t, side, at, price in (("A", "yes", "2026-11-25T23:00:00+00:00", 0.46),
                                       ("A", "yes", "2026-11-26T01:00:00+00:00", 0.95),  # in-game: ignored
                                       ("B", "yes", "2026-11-25T23:00:00+00:00", 0.45)):  # other side only
                db.x("INSERT INTO evaluations (evaluated_at, ticker, side, price) VALUES (?,?,?,?)",
                     (at, t, side, price))
            db.commit()
            self.assertAlmostEqual(closing.closing_price(db, "A", "yes"), 0.46)
            self.assertAlmostEqual(closing.closing_price(db, "B", "no"), 0.55)
            g = closing.grade(db, "2026-11-26T02:00:00+00:00")
            self.assertEqual((g["book"]["n"], g["book"]["beat"]), (1, 1))
            self.assertAlmostEqual(g["book"]["cents"], 6.0)
            self.assertAlmostEqual(g["recent"]["cents"], -5.0)
            # Before the game starts there's no close yet.
            self.assertEqual(closing.grade(db, "2026-11-25T20:00:00+00:00"), {})


if __name__ == "__main__":
    unittest.main()
