"""Hourly weather practice: what buying the favorite 30 minutes before each hour would have made."""
import unittest
from types import SimpleNamespace

from kweather.digest import render_hourly_practice
from kweather.hourly_practice import favorite_result, hourly_stats, price_before, record_hourly
from kweather.storage import DB

CFG = {"picks": {"fee_rate": 0.07, "hourly_practice": {
    "enabled": True, "since": "2026-12-07T13:00:00Z", "series": ["KXTEMPMIAH"],
    "minutes_before": 30, "over_cents": 1, "max_per_run": 300}}}


class FakeKalshi:
    def __init__(self, markets, trades):
        self.markets, self.trades, self.calls = markets, trades, []

    def _paged_markets(self, params):
        return [m for m in self.markets if m["series"] == params["series_ticker"]]

    def _get(self, path, params):
        self.calls.append(params)
        return {"trades": [t for t in self.trades.get(params["ticker"], [])]}


class Hourly(unittest.TestCase):
    def test_last_trade_before_the_cutoff(self):
        trades = [{"created_time": "2026-12-07T14:20:00Z", "yes_price_dollars": "0.30"},
                  {"created_time": "2026-12-07T14:29:00Z", "yes_price_dollars": "0.20"},
                  {"created_time": "2026-12-07T14:45:00Z", "yes_price_dollars": "0.90"}]
        cut = 1796653800  # 2026-12-07T14:30:00Z
        self.assertAlmostEqual(price_before(trades, cut), 0.20)
        self.assertIsNone(price_before(trades[2:], cut))

    def test_favorite_is_no_under_50c(self):
        side, won, pnl = favorite_result(0.20, "no")
        self.assertEqual((side, won), ("no", True))
        self.assertAlmostEqual(pnl, 1 - 0.81 - 0.011, places=3)   # paid 81c, fee 1.1c a share at 10 contracts
        side, won, pnl = favorite_result(0.70, "no")
        self.assertEqual((side, won), ("yes", False))
        self.assertLess(pnl, -0.70)

    def test_records_settled_hours_once_and_grades_them(self):
        db = DB(":memory:")
        markets = [
            {"series": "KXTEMPMIAH", "ticker": "A", "event_ticker": "E", "close_time": "2026-12-07T15:00:00Z",
             "result": "no"},
            {"series": "KXTEMPMIAH", "ticker": "B", "event_ticker": "E", "close_time": "2026-12-07T15:00:00Z",
             "result": "yes"},
            {"series": "KXTEMPMIAH", "ticker": "OLD", "event_ticker": "E0", "close_time": "2026-12-07T12:00:00Z",
             "result": "yes"},
            {"series": "KXTEMPMIAH", "ticker": "C", "event_ticker": "E", "close_time": "2026-12-07T15:00:00Z",
             "result": "no"},
        ]
        trades = {"A": [{"created_time": "2026-12-07T14:10:00Z", "yes_price_dollars": "0.20"}],
                  "B": [{"created_time": "2026-12-07T14:10:00Z", "yes_price_dollars": "0.75"}]}
        k = FakeKalshi(markets, trades)
        up = SimpleNamespace(cfg=CFG, db=db, kalshi=k, now_iso="2026-12-07T15:10:00+00:00")
        self.assertEqual(record_hourly(up), 3)        # the 7 AM hour is before the start date
        self.assertEqual(record_hourly(up), 0)        # nothing logged twice
        d = hourly_stats(db, CFG)
        self.assertEqual((d["n"], d["won"], d["untraded"]), (2, 2, 1))
        page = render_hourly_practice({"hourlyp": d}, CFG)
        self.assertIn("Hourly weather, practice only", page)
        self.assertIn("Yes 15 to 35¢, buy No", page)
        self.assertIn("Yes 65 to 85¢, buy Yes", page)
        self.assertIn("1 had no trade before the cutoff", page)

    def test_card_off_and_empty(self):
        self.assertEqual(render_hourly_practice({}, {"picks": {}}), "")
        self.assertIn("Nothing finished yet", render_hourly_practice({"hourlyp": {}}, CFG))


if __name__ == "__main__":
    unittest.main()
