"""Dec 27 (audit fix 1): a waiting order is a posted order; Kalshi charges none on player props."""
import os
import tempfile
import unittest

from kweather import waiting_practice as wp
from kweather.fees import fee_per_contract
from kweather.storage import DB


class K:
    def series(self, s):
        return {"KXNBAPTS": {"fee_type": "quadratic", "fee_multiplier": 1},
                "KXNBAGAME": {"fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1}}.get(s, {})


class WaitingFee(unittest.TestCase):
    def test_fee_by_series_type(self):
        self.assertEqual(wp.wait_fee(0.85, "quadratic"), 0.0)
        self.assertGreater(wp.wait_fee(0.5, "quadratic_with_maker_fees"), 0)
        self.assertLess(wp.wait_fee(0.5, "quadratic_with_maker_fees"), fee_per_contract(0.5, 10))
        self.assertEqual(wp.wait_fee(0.85, None), fee_per_contract(0.85, 10))   # unknown: cautious

    def test_stats_use_no_fee_on_props(self):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            db.x(wp.SCHEMA)
            db.x("INSERT INTO picks (id, ticker, side, price, result, category) VALUES (1,'KXNBAPTS-26DEC20A-B-10','yes',0.88,'won','props')")
            db.x("INSERT INTO waiting_practice VALUES (1,'KXNBAPTS-26DEC20A-B-10','yes',0.88,0.86,'t','2026-12-20T00:00:00Z',3,1,1,'t')")
            before = wp.waiting_stats(db)["through"]["pnl"]
            self.assertEqual(wp.save_series_fees(db, K(), "now"), 1)
            after = wp.waiting_stats(db)["through"]["pnl"]
            self.assertAlmostEqual(after, 1 - 0.86, places=6)
            self.assertGreater(after, before)


if __name__ == "__main__":
    unittest.main()
