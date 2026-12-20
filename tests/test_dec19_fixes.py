"""Dec 19 (her "Fix all"): the after-start rule covers thin-day and likely picks, her in-game
bets on Kalshi's twin listing get a price saved, and the Five sure things test has ended."""
import unittest
from datetime import timedelta

from kweather import started_keep as sk
from kweather.config import load_config
from kweather.digest import render_sure5_practice
from kweather.ingame import _price
from kweather.storage import DB
from kweather.sure5 import settings as sure5_settings
from tests.test_dec18_tipoff import CFG, START, TK, ev, row


class LikelyAndThinDay(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.starts = {TK: START.isoformat()}

    def kept(self, mins, price):
        run = {"started_at": (START + timedelta(minutes=mins)).isoformat()}
        return sk.kept(self.db, CFG, run, [row(price)], self.starts)

    def test_likely_pick_is_kept_as_likely(self):
        ev(self.db, 1, START - timedelta(minutes=40), 0.90, prob=0.99, flagged=2)
        k = self.kept(15, 0.91)
        self.assertEqual(len(k), 1)
        self.assertEqual(k[0]["flagged"], 2)
        # the gain counts the chance as no more than 97%, like any likely pick
        self.assertLess(k[0]["ev_cents"], (0.99 - 0.91) * 100)

    def test_logs_thin_day_and_likely_cards(self):
        p = dict(row(0.73), prob=0.80, fee=0.02, ev_cents=5, tip_price=0.71, mins_in=8, started_keep=True,
                 flagged=1, tier="smaller")
        q = dict(p, ticker="KXNBAPTS-26DEC18ATLNYK-Z-10", flagged=2, tier="likely")
        g = {"picks": [p], "likely": [q],
             "_audit": {"cards": [{"pane": "now", "card": "small", "tk": TK, "side": "yes", "practice": False},
                                  {"pane": "now", "card": "likely", "tk": q["ticker"], "side": "yes",
                                   "practice": False}]}}
        self.assertEqual(sk.record(self.db, g), 2)

    def test_logs_kept_picks_she_already_holds(self):
        p = dict(row(0.73), prob=0.80, fee=0.02, ev_cents=5, tip_price=0.71, mins_in=13, started_keep=True)
        skip = dict(p, ticker="KXNBAPTS-26DEC18ATLNYK-S-10")
        g = {"picks": [p, skip],
             "_audit": {"cards": [{"pane": "have", "card": "pick", "tk": TK, "side": "yes", "practice": False},
                                  {"pane": "skip", "card": "pick", "tk": skip["ticker"], "side": "yes",
                                   "practice": False}]}}
        self.assertEqual(sk.record(self.db, g), 1)


class TwinPrice(unittest.TestCase):
    def test_twin_listing_uses_the_main_markets_price(self):
        db = DB(":memory:")
        now = START + timedelta(minutes=20)
        ev(db, 7, now - timedelta(minutes=10), 0.73)
        ev(db, 7, now - timedelta(minutes=10), 0.29, side="no", flagged=0)
        twin = TK.replace("KXNBAPTS-", "KXNBAPTSPROT-")
        self.assertEqual(_price(db, twin, now), (0.71, 0.73))


class SureThingsEnded(unittest.TestCase):
    def test_off_and_off_record(self):
        cfg = load_config()
        self.assertFalse(sure5_settings(cfg)["enabled"])
        self.assertEqual(render_sure5_practice({"sure5": {"n": 6}}, cfg), "")


if __name__ == "__main__":
    unittest.main()
