"""What each pick tells her to enter on Kalshi: shares, limit price, expiration."""
import unittest

from kweather.config import load_config
from kweather.digest import order_plan, order_words


def pick(**kw):
    p = {"category": "props", "side": "no", "price": 0.84, "ev_cents": 6.0}
    p.update(kw)
    return p


class OrderPlan(unittest.TestCase):
    cfg = load_config()

    def test_no_prop_full_pick(self):
        self.assertEqual(order_plan(pick(), self.cfg, "pick"), (3, 84, "At the event start"))

    def test_thin_edge_pays_kalshis_price(self):
        # Nov 30: limits sit at Kalshi's price, so an order fills right away.
        self.assertEqual(order_plan(pick(ev_cents=3.2), self.cfg, "small")[1], 84)

    def test_under_cents_still_works_when_set(self):
        cfg = dict(self.cfg, picks=dict(self.cfg["picks"], order=dict(self.cfg["picks"]["order"], under_cents=1)))
        self.assertEqual(order_plan(pick(ev_cents=3.2), cfg, "small")[1], 83)

    def test_warning_means_one_share(self):
        self.assertEqual(order_plan(pick(), self.cfg, "pick", warn=True)[0], 1)

    def test_yes_props_games_and_weather_get_one(self):
        self.assertEqual(order_plan(pick(side="yes"), self.cfg, "pick")[0], 1)
        self.assertEqual(order_plan(pick(category="sports"), self.cfg, "pick")[0], 1)
        n, _, exp = order_plan(pick(category="weather"), self.cfg, "pick")
        self.assertEqual((n, exp), (1, None))

    def test_words(self):
        self.assertEqual(order_words(3, 84, "At the event start"),
                         "3 shares · limit 84¢ · expires at the event start")
        self.assertEqual(order_words(1, 40, None), "1 share · limit 40¢")
        self.assertEqual(order_words(3, 84), "3 shares · limit 84¢")


if __name__ == "__main__":
    unittest.main()


class PointsYesShares(unittest.TestCase):
    cfg = load_config()

    def test_points_yes_gets_two(self):
        p = pick(side="yes", ticker="KXNBAPTS-26DEC13HOUCHI-CHIX-20")
        self.assertEqual(order_plan(p, self.cfg, "pick")[0], 2)

    def test_points_yes_with_warning_gets_one(self):
        p = pick(side="yes", ticker="KXNBAPTS-26DEC13HOUCHI-CHIX-20")
        self.assertEqual(order_plan(p, self.cfg, "pick", warn=True)[0], 1)

    def test_threes_yes_stays_one(self):
        p = pick(side="yes", ticker="KXNBA3PT-26DEC13HOUCHI-CHIX-3")
        self.assertEqual(order_plan(p, self.cfg, "pick")[0], 1)


class ThinMarket(unittest.TestCase):
    """Dec 13: a thin market alone doesn't lower points Yes; it still counts as a warning elsewhere."""
    cfg = load_config()

    def test_thin_points_yes_keeps_two(self):
        p = pick(side="yes", ticker="KXNBAPTS-26DEC13TOROKC-OKCAMARA15-5")
        self.assertEqual(order_plan(p, self.cfg, "pick", thin=True)[0], 2)

    def test_thin_points_yes_with_other_warning_gets_one(self):
        p = pick(side="yes", ticker="KXNBAPTS-26DEC13TOROKC-OKCAMARA15-5")
        self.assertEqual(order_plan(p, self.cfg, "pick", warn=True, thin=True)[0], 1)

    def test_thin_no_prop_gets_one(self):
        p = pick(ticker="KXNBA3PT-26DEC13HOUCHI-CHIX-3")
        self.assertEqual(order_plan(p, self.cfg, "pick", thin=True)[0], 1)

    def test_thin_points_no_gets_one(self):
        p = pick(ticker="KXNBAPTS-26DEC13HOUCHI-CHIX-20")
        self.assertEqual(order_plan(p, self.cfg, "pick", thin=True)[0], 1)
