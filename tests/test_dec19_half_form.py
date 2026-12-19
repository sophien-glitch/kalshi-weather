"""Dec 19 (her "Both"): second-half practice logging and saved college results. Background only:
nothing on the page changes until she says yes to the mockup."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from kweather import college_form, ingame_half
from kweather.settle import PRACTICE_TABLES
from kweather.storage import DB
from tests.test_ingame import board, summary

NOW = datetime(2026, 12, 15, 1, 30, tzinfo=timezone.utc)   # 8:30 PM ET Dec 14
WIN = "KXNBAGAME-26DEC14ATLNYK-NYK"


def live_board(period=3):
    b = board()
    b["events"][0]["status"] = {"type": {"state": "in"}, "period": period, "displayClock": "4:00"}
    return b


class Http:
    def __init__(self, period=3):
        self.period, self.calls = period, []

    def get_json(self, url, params=None, headers=None):
        self.calls.append(url)
        return live_board(self.period) if url.endswith("/scoreboard") else summary()


class Kalshi:
    def __init__(self, ask):
        self.ask = ask

    def markets_by_ticker(self, tickers):
        return {t: {"ticker": t, "yes_ask_dollars": str(self.ask)} for t in tickers}


class SecondHalf(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")

    def up(self, ask=0.70, period=3):
        return SimpleNamespace(db=self.db, cfg={}, http=Http(period), kalshi=Kalshi(ask), problems=[], now=NOW)

    def snap(self, ask=0.60, at="2026-12-15T01:25:00+00:00"):
        self.db.x("""INSERT INTO market_snapshots (fetched_at, category, series, ticker, market_date, label, yes_ask)
                     VALUES (?,?,?,?,?,?,?)""", (at, "sports", "KXNBAGAME", WIN, "2026-12-14", "New York", ask))
        self.db.commit()

    def test_logs_first_second_half_moment_at_the_fresh_price(self):
        self.snap()
        up = self.up(0.70)
        self.assertEqual(ingame_half.record(up)["logged"], 1, up.problems)
        r = self.db.q("SELECT * FROM ingame_half")[0]
        self.assertEqual((r["price"], r["espn_chance"], r["period"]), (0.70, 0.8, 3))   # Kalshi read after ESPN
        self.assertEqual(ingame_half.record(self.up(0.60))["logged"], 0)               # first moment only

    def test_needs_five_points_after_the_fee(self):
        self.snap()
        self.assertEqual(ingame_half.record(self.up(0.75))["logged"], 0)   # 80% - 75c - 2c fee = 3 points

    def test_first_half_is_skipped(self):
        self.snap()
        up = self.up(0.60, period=2)
        self.assertEqual(ingame_half.record(up)["logged"], 0)
        self.assertFalse([u for u in up.http.calls if u.endswith("/summary")])   # no ESPN game read

    def test_half_starts(self):
        self.assertTrue(ingame_half.second_half("KXNCAAMBGAME", 2))
        self.assertFalse(ingame_half.second_half("KXNCAAWBGAME", 2))   # women's college plays quarters
        self.assertTrue(ingame_half.second_half("KXNBAGAME", 5))       # overtime

    def test_graded_after_the_fee(self):
        from kweather.settle import settle_pending
        self.snap()
        ingame_half.record(self.up(0.70))
        self.db.x("INSERT INTO settlements (ticker, result, settled_value, recorded_at) VALUES (?,?,?,?)",
                  (WIN, "yes", 1.0, NOW.isoformat()))
        self.db.commit()
        self.assertIn("ingame_half", PRACTICE_TABLES)
        settle_pending(self.db, SimpleNamespace(open_events=lambda *a, **k: [], event_markets=lambda e: [],
                                                market=lambda t: {}), NOW, {"picks": {"fee_rate": 0.07}})
        s = ingame_half.stats(self.db)
        self.assertEqual((s["n"], s["won"]), (1, 1))
        self.assertAlmostEqual(s["pnl"], 1 - 0.70 - 0.02, places=4)


def college_board(day):
    return {"events": [{"id": f"9{day}", "date": "2026-12-01T00:00Z",
                        "status": {"type": {"completed": True}},
                        "competitions": [{"competitors": [
                            {"homeAway": "home", "team": {"id": "5", "displayName": "Duke Blue Devils"}, "score": "80"},
                            {"homeAway": "away", "team": {"id": "7", "displayName": "UNC Tar Heels"}, "score": "70"}]}]},
                       {"id": "8", "status": {"type": {"completed": False}}, "competitions": [{}]}]}


class CollegeForm(unittest.TestCase):
    def test_fills_the_season_once_then_two_days(self):
        db = DB(":memory:")
        calls = []

        def get_json(url, params=None, headers=None):
            calls.append(params["dates"])
            return college_board(params["dates"])
        now = datetime(2026, 11, 6, 17, 0, tzinfo=timezone.utc)
        up = SimpleNamespace(db=db, http=SimpleNamespace(get_json=get_json), problems=[], now=now)
        first = college_form.record(up)
        self.assertEqual(first["calls"], 2 * 5)    # Nov 2-4, then Nov 5 and 6, both leagues
        self.assertEqual(first["saved"], 2 * 5)    # unfinished games are left out
        calls.clear()
        self.assertEqual(college_form.record(up)["calls"], 4)
        f = college_form.form(db, "KXNCAAMBGAME", "7", "2026-11-07")
        self.assertEqual((f["games"], f["wins"], f["margin"]), (5, 0, -10.0))
        self.assertEqual(college_form.form(db, "KXNCAAMBGAME", "5", "2026-11-04")["games"], 2)


if __name__ == "__main__":
    unittest.main()


class FormPractice(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.db.x(college_form.SCHEMA)
        # Duke (5) won its last 6 by 10; UNC (7) lost its last 6 by 10.
        for i in range(6):
            self.db.x("INSERT INTO college_games VALUES (?,?,?,?,?,?,?,?,?,?)",
                      ("KXNCAAMBGAME", f"g{i}", f"2026-12-0{i + 1}", "5", "Duke", 80, "7", "UNC", 70, "x"))
        self.db.commit()

    def up(self, hour_utc=14, state="pre"):
        def get_json(url, params=None, headers=None):
            return {"events": [{"id": "77", "date": "2026-12-20T00:00Z", "status": {"type": {"state": state}},
                                "competitions": [{"competitors": [
                                    {"homeAway": "home", "team": {"id": "5", "abbreviation": "DUKE", "displayName": "Duke Blue Devils",
                                                                  "shortDisplayName": "Duke", "location": "Duke"}},
                                    {"homeAway": "away", "team": {"id": "7", "abbreviation": "UNC", "displayName": "North Carolina Tar Heels",
                                                                  "shortDisplayName": "North Carolina", "location": "North Carolina"}}]}]}]}
        now = datetime(2026, 12, 19, hour_utc, 0, tzinfo=timezone.utc)
        return SimpleNamespace(db=self.db, cfg={}, http=SimpleNamespace(get_json=get_json), problems=[], now=now)

    def snap(self, ticker, label, ask, at="2026-12-19T13:50:00+00:00"):
        self.db.x("""INSERT INTO market_snapshots (fetched_at, category, series, ticker, market_date, label, yes_ask)
                     VALUES (?,?,?,?,?,?,?)""", (at, "sports", "KXNCAAMBGAME", ticker, "2026-12-19", label, ask))
        self.db.commit()

    def test_logs_the_better_form_side_on_game_day_mornings(self):
        self.snap("KXNCAAMBGAME-26DEC19UNCDUKE-DUKE", "Duke", 0.60)
        self.snap("KXNCAAMBGAME-26DEC19UNCDUKE-UNC", "North Carolina", 0.42)
        up = self.up()
        self.assertEqual(college_form.record_practice(up)["logged"], 1, up.problems)
        r = self.db.q("SELECT * FROM college_form_practice")[0]
        self.assertEqual((r["ticker"].rsplit("-", 1)[1], r["price"], r["my_margin"], r["their_margin"]),
                         ("DUKE", 0.6, 10.0, -10.0))
        self.assertEqual(college_form.record_practice(up)["logged"], 0)   # once per market

    def test_waits_for_mornings_and_skips_started_games(self):
        self.snap("KXNCAAMBGAME-26DEC19UNCDUKE-DUKE", "Duke", 0.60)
        self.assertEqual(college_form.record_practice(self.up(hour_utc=17)), {"later": 1})   # noon ET
        self.assertEqual(college_form.record_practice(self.up(state="in"))["logged"], 0)


class RecordRows(unittest.TestCase):
    def test_rows_fold_last_with_their_verdict_and_plain_words(self):
        from kweather.digest import (VERDICT_DAYS, _fold_practice, _practice_headline, _test_cards,
                                     render_college_form_practice, render_ingame_half_practice)
        g = {"ingame_half": {}, "college_form": {}}
        keys = [k for k, _ in _test_cards()]
        self.assertLess(keys.index("threes1"), keys.index("halves"))
        self.assertEqual((VERDICT_DAYS["halves"], VERDICT_DAYS["form"]), ("Jan 9", "Jan 9"))
        half = render_ingame_half_practice(g, {})
        self.assertIn("Basketball second halves when ESPN&#x27;s chance beats the price, practice only", half)
        self.assertIn("<h3>How it's measured</h3>", half)
        self.assertEqual(_practice_headline("halves", g), "Starts with the next live game")
        self.assertEqual(_practice_headline("form", g), "Starts tomorrow morning")
        folded = _fold_practice(render_college_form_practice(g, {}), _practice_headline("form", g), "Jan 9")
        self.assertIn("College basketball teams in better recent form <i class='vdue'>Verdict Jan 9</i>", folded)
        for bad in ("BPI", "EV", "Elo", "—"):
            self.assertNotIn(bad, half + folded)
        g = {"ingame_half": {"logged": 3, "open": 1, "n": 2, "won": 1, "pnl": 0.25,
                             "by": {"KXNBAGAME": {"n": 2, "won": 1, "pnl": 0.25, "open": 1}}}}
        html = render_ingame_half_practice(g, {})
        self.assertIn("3 picks saved since Dec 19. 1 not settled yet.", html)
        self.assertIn("NBA<small>won 1 of 2 at 1 share</small>", html)
        self.assertEqual(_practice_headline("halves", g), "2 finished · won 1 · +$0.25 total after fees at 1 share")
