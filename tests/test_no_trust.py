"""The No-props trim: a No's chance is pulled part of the way back to Kalshi's price."""
import unittest

from kweather.flag import evaluate


class NoTrust(unittest.TestCase):
    cfg = {"paper_stake": 10, "fee_rate": 0.07, "min_ev_cents": 5, "min_contracts_available": 20,
           "min_price_cents": 3, "max_price_cents": 97, "likely": {"enabled": False}}
    ctx = {"city": "x", "date_str": "x", "fresh": True}
    # App says No wins 80%; Kalshi sells No at 70¢.
    mkt = {"label": "x", "yes_ask": 0.32, "yes_bid": 0.30, "no_ask": 0.70,
           "yes_ask_size": 50, "no_ask_size": 50}

    def test_none_leaves_it_alone(self):
        _, no = evaluate(self.mkt, 0.20, self.ctx, self.cfg, describe_fn=lambda *a: "r")
        self.assertAlmostEqual(no["prob"], 0.80)
        self.assertEqual(no["flagged"], 1)

    def test_trim_halves_the_gap(self):
        _, no = evaluate(self.mkt, 0.20, self.ctx, self.cfg, describe_fn=lambda *a: "r", no_trust=0.5)
        self.assertAlmostEqual(no["prob"], 0.75)
        # 75 - 70 - fee (about 1.5¢) is under the 5¢ bar, so it's no longer a pick.
        self.assertEqual(no["flagged"], 0)

    def test_yes_side_untouched(self):
        yes, _ = evaluate(self.mkt, 0.45, self.ctx, self.cfg, describe_fn=lambda *a: "r", no_trust=0.5)
        self.assertAlmostEqual(yes["prob"], 0.45)
        self.assertEqual(yes["flagged"], 1)

    def test_trim_can_also_lower_a_no_the_app_dislikes(self):
        # App gives No 60% at a 70¢ price: trimming moves it toward 70, never past it.
        _, no = evaluate(self.mkt, 0.40, self.ctx, self.cfg, describe_fn=lambda *a: "r", no_trust=0.5)
        self.assertAlmostEqual(no["prob"], 0.65)


if __name__ == "__main__":
    unittest.main()
