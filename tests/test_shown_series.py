"""Dec 6: NBA points Yes props go on Bet now as 1-share bets; other Yes props stay hidden."""
import unittest

from kweather.config import load_config
from kweather.digest import is_hidden, order_plan


class ShownSeries(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def pick(self, ticker, side="yes", category="props"):
        return {"category": category, "side": side, "tier": "edge", "ticker": ticker,
                "price": 0.8, "fee": 0.01, "ev_cents": 6.0}

    def test_points_yes_shown(self):
        self.assertFalse(is_hidden(self.pick("KXNBAPTS-26DEC06SASSAC-SASCASTLE5-20"), self.cfg))

    def test_other_yes_props_still_hidden(self):
        for t in ("KXNBAAST-26DEC06SASSAC-SASCASTLE5-4",
                  "KXNFLRECYDS-26DEC06KCLAR-KCKELCE87-50"):
            self.assertTrue(is_hidden(self.pick(t), self.cfg), t)

    def test_threes_yes_75_and_up_practice_since_dec_15(self):
        # Dec 15, her yes: won 150 of 178 over 3 weeks, -1.6c a share after the fee.
        p = self.pick("KXNBA3PT-26DEC06SASSAC-SASCASTLE5-2")
        for price in (0.75, 0.82, 0.95):
            p["price"] = price
            self.assertTrue(is_hidden(p, self.cfg), price)

    def test_threes_yes_under_75_hidden(self):
        p = self.pick("KXNBA3PT-26DEC06SASSAC-SASCASTLE5-2")
        for price in (0.74, 0.6, 0.4):
            p["price"] = price
            self.assertTrue(is_hidden(p, self.cfg), price)

    def test_list_form_still_works(self):
        cfg = dict(self.cfg, picks=dict(self.cfg["picks"], shown_series={"props-yes": ["KXNBAPTS"]}))
        self.assertFalse(is_hidden(self.pick("KXNBAPTS-26DEC06SASSAC-SASCASTLE5-20"), cfg))
        self.assertTrue(is_hidden(self.pick("KXNBA3PT-26DEC06SASSAC-SASCASTLE5-2"), cfg))

    def test_weather_still_hidden(self):
        self.assertTrue(is_hidden(self.pick("KXHIGHNY-26DEC06-B50", category="weather"), self.cfg))

    def test_no_side_unchanged(self):
        self.assertFalse(is_hidden(self.pick("KXNBAPTS-26DEC06SASSAC-SASCASTLE5-20", side="no"), self.cfg))

    def test_shares(self):
        # Dec 13: points Yes gets 2 shares (picks.order.yes_series_shares); threes Yes stays at 1
        n, _limit, _exp = order_plan(self.pick("KXNBAPTS-26DEC06SASSAC-SASCASTLE5-20"), self.cfg, "pick")
        self.assertEqual(n, 2)
        n, _limit, _exp = order_plan(self.pick("KXNBA3PT-26DEC06SASSAC-SASCASTLE5-3"), self.cfg, "pick")
        self.assertEqual(n, 1)

    def test_off_without_setting(self):
        cfg = dict(self.cfg, picks=dict(self.cfg["picks"], shown_series={}))
        self.assertTrue(is_hidden(self.pick("KXNBAPTS-26DEC06SASSAC-SASCASTLE5-20"), cfg))


if __name__ == "__main__":
    unittest.main()


class ReboundsYesBack(unittest.TestCase):
    def test_rebounds_yes_shows_at_one_share_since_dec_25(self):
        # Dec 25, her yes: practice won 370 of 424 over 3 weeks, +$5.27 at 1 share after fees.
        from kweather.config import load_config
        from kweather.digest import kind_shares
        from kweather.learning import kind_live
        cfg = load_config()
        self.assertTrue(kind_live("props|KXNBAREB|yes", cfg))
        self.assertEqual(kind_shares(cfg, "props", "KXNBAREB", "yes"), (1, True))
        self.assertFalse(kind_live("props|KXNBAAST|yes", cfg))

