"""Checks for sports and combos: sorting markets by kind, the sportsbook
comparison, combo pricing from legs, and the page."""
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from kweather.bets import grade_bets, summary
from kweather.combos import leg_chance, price_combo
from kweather.config import load_config
from kweather.demo import FakeHttp
from kweather.digest import write_digest
from kweather.kinds import Kinds
from kweather.pipeline import Updater
from kweather.sources.kalshi import KalshiClient, parse_market
from kweather.sources.odds import consensus, fetch_h2h
from kweather.sports import game_date, match_game, odds_interval, schedule_day, team_matches
from kweather.storage import DB

NOW = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
KEY = {"ODDS_API_KEY": "test-key-123"}


def setup(d, environ=KEY, days=3, game_days=False):
    cfg = load_config()
    cities = [dict(c, enabled=c["name"] in ("New York", "Chicago")) for c in cfg["cities"]]
    cfg = dict(cfg, cities=cities)
    if not game_days:
        # The demo's NFL game is on a Saturday and the tests run on a Friday, a day the
        # NFL game-day schedule skips. Most tests check odds the plain way.
        sc = cfg["sports"]
        leagues = [{k: v for k, v in lg.items() if k not in ("odds_by_day", "game_day_every_hours")}
                   for lg in sc["leagues"]]
        cfg = dict(cfg, sports=dict(sc, leagues=leagues))
    db = DB(os.path.join(d, "t.db"))
    http = None
    for when in [NOW - timedelta(days=i) for i in range(days - 1, -1, -1)]:
        http = FakeHttp(when, cities)
        Updater(cfg, http, db, now_utc=when, environ=environ).run()
    return cfg, cities, db, http


class Kinds_(unittest.TestCase):
    def test_kinds(self):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "k.db"))
            cfg = load_config()
            k = Kinds(db, KalshiClient(FakeHttp(NOW, cfg["cities"]), cfg["kalshi"]["base_urls"]),
                      cfg["cities"])
            self.assertEqual(k.kind("KXHIGHNY-26NOV20-B56.5"), "weather")
            self.assertEqual(k.kind("KXNFLGAME-26NOV21KCJAC-KC"), "sports")  # Kalshi says Sports
            self.assertEqual(k.kind("KXMVESPORTSMULTIGAME-S2026ABC-XYZ"), "combo")
            self.assertEqual(k.kind("ODDTICKER-26NOV20", {"legs": [{"market_ticker": "A"}]}), "combo")
            self.assertEqual(k.kind("KXFEDDECISION-26DEC-H0"), "other")  # unknown series: other
            # categories are remembered, so the next lookup asks nothing
            self.assertEqual(db.q("SELECT category FROM series_info WHERE series='KXNFLGAME'")[0][0], "Sports")

    def test_fallback_without_kalshi(self):
        with tempfile.TemporaryDirectory() as d:
            k = Kinds(DB(os.path.join(d, "k.db")))
            self.assertEqual(k.kind("KXNBAGAME-26NOV21ATLNYK-NYK"), "sports")
            self.assertEqual(k.kind("KXCPI-26NOV"), "other")


class SportsMatching(unittest.TestCase):
    def test_game_date(self):
        self.assertEqual(game_date("KXNFLGAME-25OCT06KCJAC"), date(2025, 10, 6))

    def test_team_names(self):
        self.assertTrue(team_matches("Kansas City", "Kansas City Chiefs"))
        self.assertTrue(team_matches("Los Angeles L", "Los Angeles Lakers"))
        self.assertFalse(team_matches("Los Angeles L", "Los Angeles Clippers"))
        self.assertTrue(team_matches("Ohio St.", "Ohio State Buckeyes"))
        self.assertTrue(team_matches("Knicks", "New York Knicks"))
        # Hockey: accents and the two New York teams
        self.assertTrue(team_matches("Montreal", "Montréal Canadiens"))
        self.assertTrue(team_matches("New York R", "New York Rangers"))
        self.assertFalse(team_matches("New York R", "New York Islanders"))
        self.assertTrue(team_matches("St. Louis", "St Louis Blues"))
        self.assertTrue(team_matches("Vegas", "Vegas Golden Knights"))
        # College: Kalshi's "Miami (FL)" is the books' Miami Hurricanes, and "(OH)" stays apart
        self.assertTrue(team_matches("Miami (FL)", "Miami Hurricanes"))
        self.assertTrue(team_matches("Miami (OH)", "Miami (OH) RedHawks"))
        self.assertFalse(team_matches("Miami (OH)", "Miami Hurricanes"))

    def test_both_teams_must_match(self):
        evs = [{"commence_time": "2026-11-22T00:20:00Z", "home_team": "New York Knicks",
                "away_team": "Atlanta Hawks"},
               {"commence_time": "2026-11-22T00:20:00Z", "home_team": "Brooklyn Nets",
                "away_team": "Miami Heat"}]
        ev, mapping = match_game(["Atlanta", "New York"], date(2026, 11, 21), evs)
        self.assertEqual(ev["home_team"], "New York Knicks")
        self.assertEqual(mapping["New York"], "New York Knicks")
        ev, why = match_game(["Atlanta", "New York"], date(2026, 11, 25), evs)
        self.assertIsNone(ev)  # wrong day

    def test_consensus_removes_the_cut(self):
        ev = {"home_team": "H", "away_team": "A", "bookmakers": [
            {"markets": [{"key": "h2h", "outcomes": [{"name": "H", "price": 1.5}, {"name": "A", "price": 2.6}]}]},
            {"markets": [{"key": "h2h", "outcomes": [{"name": "H", "price": 1.55}, {"name": "A", "price": 2.5}]}]},
            {"markets": [{"key": "h2h", "outcomes": [{"name": "H", "price": 1.52}, {"name": "A", "price": 2.55}]}]},
            {"markets": [{"key": "h2h", "outcomes": [{"name": "H", "price": 2.0}, {"name": "A", "price": 4.0},
                                                      {"name": "Draw", "price": 3.0}]}]}]}
        probs, n = consensus(ev, min_books=3)
        self.assertEqual(n, 3)  # the book with a draw is skipped
        self.assertAlmostEqual(probs["H"] + probs["A"], 1.0)
        self.assertTrue(0.6 < probs["H"] < 0.66)
        self.assertEqual(consensus(ev, min_books=4), (None, 3))

    def test_key_goes_in_a_header_not_the_address(self):
        class Spy:
            last_headers = {"x-requests-remaining": "497"}

            def get_json(self, url, params=None, headers=None):
                self.url, self.params, self.headers = url, params, headers
                return []
        s = Spy()
        _, left = fetch_h2h(s, "secret-abc", "americanfootball_nfl")
        self.assertNotIn("secret-abc", s.url)
        self.assertNotIn("secret-abc", str(s.params))
        self.assertEqual(s.headers, {"x-api-key": "secret-abc"})
        self.assertEqual(left, "497")


class NflGameDays(unittest.TestCase):
    LG = {"name": "NFL", "odds_every_hours": 8, "game_day_every_hours": 4,
          "odds_by_day": {"sun": 3, "mon": 4, "thu": 4, "sat": 24, "wed": 24}}

    def at(self, y, m, d, h, mi=5):   # Eastern time (EST)
        return datetime(y, m, d, h, mi, tzinfo=timezone(timedelta(hours=-5)))

    def test_days(self):
        f = lambda when, games=(): odds_interval(self.LG, 8, set(games), when)
        self.assertEqual(f(self.at(2026, 11, 29, 9)), 3)        # Sunday
        self.assertEqual(f(self.at(2026, 11, 30, 20)), 4)       # Monday night
        self.assertEqual(f(self.at(2026, 11, 26, 9)), 4)        # Thanksgiving Thursday
        self.assertEqual(f(self.at(2026, 11, 28, 9)), 24)       # Saturday: once
        self.assertEqual(f(self.at(2026, 11, 25, 9)), 24)       # Wednesday: once
        self.assertIsNone(f(self.at(2026, 11, 24, 9)))          # Tuesday: no check
        self.assertIsNone(f(self.at(2026, 11, 20, 9)))          # a Friday with no game
        bf = date(2026, 11, 27)
        self.assertEqual(f(self.at(2026, 11, 27, 9), [bf]), 4)  # Black Friday game
        sat = date(2026, 12, 19)
        self.assertEqual(f(self.at(2026, 12, 19, 9), [sat]), 4) # a December Saturday game

    def test_after_midnight_counts_as_the_night_before(self):
        mon_night = self.at(2026, 12, 1, 0, 35)                 # 12:35 AM Tuesday
        self.assertEqual(schedule_day(mon_night), date(2026, 11, 30))
        self.assertEqual(odds_interval(self.LG, 8, set(), mon_night), 4)

    def test_other_leagues_unchanged(self):
        self.assertEqual(odds_interval({"name": "NBA"}, 6, set(), self.at(2026, 11, 24, 9)), 6)


class Combos(unittest.TestCase):
    def test_leg_chance(self):
        m = {"yes_bid": 0.40, "yes_ask": 0.44, "result": None}
        self.assertAlmostEqual(leg_chance(m, "yes", 0.06)[0], 0.42)
        self.assertAlmostEqual(leg_chance(m, "no", 0.06)[0], 0.58)
        self.assertIsNone(leg_chance({"yes_bid": 0.2, "yes_ask": 0.5, "result": None}, "yes", 0.06)[0])
        self.assertEqual(leg_chance({"result": "yes"}, "yes", 0.06)[0], 1.0)  # a leg already won
        self.assertEqual(leg_chance({"result": "yes"}, "no", 0.06)[0], 0.0)

    def test_price_and_same_game(self):
        legs = {"A": {"label": "Kansas City", "yes_bid": 0.5, "yes_ask": 0.52, "result": None},
                "B": {"label": "Atlanta", "yes_bid": 0.3, "yes_ask": 0.32, "result": None},
                "C": {"label": "Over 45.5", "yes_bid": 0.5, "yes_ask": 0.54, "result": None}}
        combo = {"legs": [{"event_ticker": "G1", "market_ticker": "A", "side": "yes"},
                          {"event_ticker": "G2", "market_ticker": "B", "side": "no"}]}
        p = price_combo(combo, legs, 0.06)
        self.assertAlmostEqual(p["chance"], 0.51 * 0.69)
        self.assertFalse(p["same_game"])
        self.assertEqual(p["label"], "Kansas City + not Atlanta")
        combo["legs"].append({"event_ticker": "G1", "market_ticker": "C", "side": "yes"})
        self.assertTrue(price_combo(combo, legs, 0.06)["same_game"])


class EndToEnd(unittest.TestCase):
    def test_sports_and_combo_picks_with_a_key(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, http = setup(d)
            cats = {r[0] for r in db.q("SELECT DISTINCT category FROM picks")}
            self.assertIn("sports", cats)   # the demo's mispriced game
            self.assertIn("combo", cats)    # the demo's cheap combo
            sp = db.q("SELECT * FROM picks WHERE category='sports' ORDER BY id DESC LIMIT 1")[0]
            self.assertEqual(sp["side"], "yes")
            self.assertIn("Philadelphia", sp["label"])
            # never a pick on a combo whose legs are from one game
            same = {r[0] for r in db.q("SELECT ticker FROM combo_checks WHERE same_game=1")}
            self.assertFalse(same & {r[0] for r in db.q("SELECT ticker FROM picks")})
            # yesterday's sports pick was graded from Kalshi's result
            self.assertTrue(db.q("SELECT 1 FROM picks WHERE category='sports' AND result IS NOT NULL"))
            # odds were asked for at most once per league per 4 hours
            # (plus one Pinnacle check each, practice only)
            odds_calls = [u for u in http.calls if "the-odds-api" in u]
            self.assertLessEqual(len(odds_calls), 4)
            path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
            page = open(path).read()
            self.assertIn("You win if Philadelphia beats", page)
            # The debugging views were cut from the page; the checks are still logged.
            self.assertNotIn("What the app checked in sports", page)
            self.assertNotIn("Closest combos", page)
            self.assertNotIn("test-key-123", page)

    def test_nfl_odds_skip_a_quiet_friday(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, http = setup(d, days=1, game_days=True)   # Friday, no NFL game today
            odds_calls = [u for u in http.calls if "the-odds-api" in u]
            self.assertFalse([u for u in odds_calls if "americanfootball_nfl" in u])
            self.assertTrue([u for u in odds_calls if "basketball_nba" in u])
            self.assertTrue(db.q("SELECT 1 FROM market_snapshots WHERE series='KXNFLGAME'"))  # prices saved

    def test_no_key_no_sports_picks(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, http = setup(d, environ={}, days=1)
            self.assertFalse(db.q("SELECT 1 FROM picks WHERE category='sports'"))
            self.assertTrue(db.q("SELECT 1 FROM market_snapshots WHERE category='sports'"))  # prices saved
            self.assertFalse([u for u in http.calls if "the-odds-api" in u])
            path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
            self.assertIn("Sports picks are off", open(path).read())
            self.assertNotIn("Closest games", open(path).read())  # nothing compared without a key

    def test_bets_split_by_kind(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, http = setup(d)
            game = db.q("""SELECT ticker, yes_ask FROM market_snapshots WHERE category='sports'
                           AND market_date='2026-11-19' LIMIT 1""")[0]
            combo = db.q("SELECT ticker FROM combo_checks ORDER BY run_id DESC LIMIT 1")[0]
            w = db.q("""SELECT e.ticker FROM evaluations e JOIN settlements s ON s.ticker=e.ticker
                        WHERE e.category='weather' LIMIT 1""")[0]
            path = os.path.join(d, "bets.csv")
            with open(path, "w") as f:
                f.write("day,city,range,side,price,contracts,fees,sold_price,ticker,note\n"
                        f",,,yes,40,10,,,{w['ticker']},\n"
                        f",,,yes,{round(game['yes_ask'] * 100)},10,,,{game['ticker']},\n"
                        f",,,yes,20,10,,,{combo['ticker']},\n")
            kalshi = KalshiClient(FakeHttp(NOW, cities), cfg["kalshi"]["base_urls"])
            grade_bets(db, kalshi, cfg, NOW, d, path)
            kinds = {r["ticker"]: (r["kind"], r["legs"]) for r in db.q("SELECT * FROM bet_results")}
            self.assertEqual(kinds[w["ticker"]][0], "weather")
            self.assertEqual(kinds[game["ticker"]][0], "sports")
            self.assertEqual(kinds[combo["ticker"]], ("combo", 2))
            by = {k["kind"]: k for k in summary(db)["by_kind"]}
            self.assertEqual(set(by), {"weather", "sports"})  # the combo is still open
            self.assertAlmostEqual(by["weather"]["avg_price"], 0.40)
            self.assertIn(by["sports"]["win_rate"], (0.0, 1.0))

    def test_old_database_gets_new_columns(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "old.db")
            con = sqlite3.connect(p)
            con.execute("""CREATE TABLE bet_results (key TEXT PRIMARY KEY, source TEXT, line INTEGER,
                day TEXT, city TEXT, label TEXT, ticker TEXT, side TEXT, price REAL, contracts INTEGER,
                fees REAL, sold_price REAL, status TEXT, pnl REAL, settled_value TEXT,
                followed_pick INTEGER, note TEXT, problem TEXT, graded_at TEXT)""")
            con.execute("""CREATE TABLE bet_markets (ticker TEXT PRIMARY KEY, event_ticker TEXT, label TEXT,
                strike_type TEXT, floor REAL, cap REAL, status TEXT, result TEXT, expiration_value TEXT,
                fetched_at TEXT, market_date TEXT)""")
            con.commit()
            con.close()
            db = DB(p)
            cols = {r["name"] for r in db.q("PRAGMA table_info(bet_results)")}
            self.assertTrue({"kind", "legs"} <= cols)


if __name__ == "__main__":
    unittest.main()
