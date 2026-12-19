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
