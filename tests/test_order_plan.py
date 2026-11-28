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

    def test_no_prop_smaller_thin_edge_asks_a_cent_less(self):
        self.assertEqual(order_plan(pick(ev_cents=3.2), self.cfg, "small"), (2, 83, "At the event start"))

    def test_warning_means_one_share(self):
        self.assertEqual(order_plan(pick(), self.cfg, "pick", warn=True)[0], 1)

    def test_yes_props_games_and_weather_get_one(self):
        self.assertEqual(order_plan(pick(side="yes"), self.cfg, "pick")[0], 1)
        self.assertEqual(order_plan(pick(category="sports"), self.cfg, "pick")[0], 1)
        n, _, exp = order_plan(pick(category="weather"), self.cfg, "pick")
        self.assertEqual((n, exp), (1, None))

    def test_words(self):
        self.assertEqual(order_words(3, 84, "At the event start"),
                         "Shares 3 · Limit 84¢ · Expires At the event start")
        self.assertEqual(order_words(1, 40, None), "Shares 1 · Limit 40¢")


if __name__ == "__main__":
    unittest.main()
