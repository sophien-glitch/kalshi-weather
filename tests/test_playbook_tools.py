import unittest

from kweather.digest import thin_market
from kweather.fees import break_even_sell

CFG = {"picks": {"thin": {"max_spread_cents": 5, "min_volume": 100}}}


def pick(side="yes", price=0.62, yb=0.60, ya=0.62, nb=0.38, na=0.40, vol=5000):
    return {"side": side, "price": price, "k_yes_bid": yb, "k_yes_ask": ya,
            "k_no_bid": nb, "k_no_ask": na, "k_volume": vol}


class BreakEven(unittest.TestCase):
    def test_taker_both_ways(self):
        # 50c with a 2c fee each way: 54c is the first price that covers it.
        self.assertEqual(break_even_sell(0.50, 1), 0.54)

    def test_free_limit_buy(self):
        self.assertEqual(break_even_sell(0.50, 10, fees_paid=0.0), 0.52)

    def test_penny_profit_loses(self):
        be = break_even_sell(0.70, 5, fees_paid=0.11)
        self.assertGreater(be, 0.71)

    def test_unknown_price(self):
        self.assertIsNone(break_even_sell(None, 3))


class ThinMarket(unittest.TestCase):
    def test_tight_and_busy_is_fine(self):
        self.assertEqual(thin_market(pick(), CFG), "")

    def test_wide_spread(self):
        w = thin_market(pick(yb=0.48), CFG)
        self.assertIn("pay 62¢ but could only sell for 48¢", w)

    def test_no_buyers(self):
        w = thin_market(pick(side="no", nb=None, na=0.40, price=0.40), CFG)
        self.assertIn("nobody is buying NO", w)

    def test_low_volume(self):
        self.assertIn("only 40 contracts", thin_market(pick(vol=40), CFG))

    def test_no_data(self):
        self.assertEqual(thin_market({"side": "yes", "price": 0.5}, CFG), "")


if __name__ == "__main__":
    unittest.main()
