"""A pick whose Kalshi price fell 3¢ or more since the app first showed it gets a warning and
1 share; a pick no longer worth it at Kalshi's live price moves from Bet now to Skipped."""
import unittest
from datetime import date

from kweather.config import load_config
from kweather.digest import price_fall_cents, render_picks


def prop(**kw):
    p = {"category": "props", "city": None, "ticker": "KXNBAPTS-26NOV29BKNCHA-CHACWHITE3-25", "side": "no",
         "prob": 0.88, "price": 0.83, "logged_price": 0.87, "ev_cents": 3.2, "market_date": "2026-11-29",
         "label": "Coby White (Charlotte) 25+ points, Brooklyn at Charlotte, Sun 7:00 PM ET",
         "reason": "", "event_ticker": "KXNBAPTS-26NOV29BKNCHA", "run_id": 2, "logged_run": 1, "fee": 0.01,
         "contracts_available": 100, "tier": None, "logged_at": None}
    p.update(kw)
    return p


class PriceDrop(unittest.TestCase):
    cfg = load_config()

    def test_cents_fallen(self):
        self.assertEqual(price_fall_cents(prop(), self.cfg), 4)
        self.assertEqual(price_fall_cents(prop(price=0.85), self.cfg), 0)   # 2¢ is under the 3¢ line
        self.assertEqual(price_fall_cents(prop(price=0.90), self.cfg), 0)   # went up
        p = prop()
        del p["logged_price"]
        self.assertEqual(price_fall_cents(p, self.cfg), 0)                  # no first price known

    def page(self, p):
        return render_picks({"picks": [p], "likely": [], "vs_market": {}, "mine": {}}, self.cfg, date(2026, 11, 29))

    def test_card_warns_and_drops_to_one_share(self):
        h = self.page(prop())
        self.assertIn("Price fell 4¢", h)
        self.assertIn("1 share</span><b class='plim pmax'>Max price 86¢", h)
        self.assertIn("fell 4¢ since the app first showed it at 87¢", h)
        self.assertIn("data-n='3'", h)          # live prices can lift the warning if the price recovers
        self.assertIn("data-first='0.8700'", h)

    def test_drop_the_app_cannot_explain(self):
        h = self.page(prop(logged_prob=0.88))       # app's chance didn't move
        self.assertIn("the app's own chance didn't move (88%)", h)
        self.assertIn("may be news the app hasn't caught yet", h)
        self.assertIn("data-firstprob='0.8800'", h)

    def test_drop_the_books_explain(self):
        h = self.page(prop(logged_prob=0.91))       # app fell 91% -> 88% with the price
        self.assertIn("the app's own chance fell too, from 91% to 88%", h)
        self.assertIn("nothing looks hidden", h)
        self.assertIn("1 share</span><b class='plim pmax'>Max price 86¢", h)    # still 1 share for now

    def test_no_drop_no_warning(self):
        h = self.page(prop(price=0.86))
        self.assertIn("3 shares", h)
        self.assertIn("class='flags fdrop' hidden", h)
        self.assertNotIn("since the app first showed it at", h)


if __name__ == "__main__":
    unittest.main()


def test_nfl_receiving_yards_full_pick_gets_two_shares():
    from kweather.digest import order_plan
    cfg = {"picks": {"order": {"no_props_shares": 3, "no_props_smaller_shares": 2, "shares": 1,
                               "series_shares": {"KXNFLRECYDS": 2}}}}
    base = {"category": "props", "side": "no", "price": 0.80, "ev_cents": 6}
    rec = dict(base, ticker="KXNFLRECYDS-26NOV29-X")
    rush = dict(base, ticker="KXNFLRSHYDS-26NOV29-X")
    assert order_plan(rec, cfg, "pick")[0] == 2
    assert order_plan(rec, cfg, "small")[0] == 2
    assert order_plan(rush, cfg, "pick")[0] == 2      # Dec 17: one kind (NFL yards No), one cap
    pas = dict(base, ticker="KXNFLPASSYDS-26NOV29-X")
    assert order_plan(pas, cfg, "pick")[0] == 2      # Dec 21: pooled with NFL yards No, same cap
    cfg["picks"]["order"]["member_shares"] = {"KXNFLPASSYDS": 1}
    assert order_plan(pas, cfg, "pick")[0] == 1      # ...but it stays at its own 1 share
    del cfg["picks"]["order"]["member_shares"]
    assert order_plan(rec, cfg, "pick", warn=True)[0] == 1
