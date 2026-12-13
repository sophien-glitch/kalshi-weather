"""Dec 13: a pick you hold fewer shares of than it suggests says "Add N more"."""
import re
import unittest
from datetime import date

from kweather.config import load_config
from kweather.digest import render_picks

PTS = "KXNBAPTS-26DEC01BKNCHA-CHACWHITE3-20"


def prop(**kw):
    p = {"category": "props", "city": None, "ticker": PTS, "side": "yes",
         "prob": 0.90, "price": 0.80, "ev_cents": 8.0, "market_date": "2026-12-01",
         "label": "Coby White (Charlotte) 20+ points, Brooklyn at Charlotte, Mon 7:00 PM ET",
         "reason": "", "event_ticker": "KXNBAPTS-26DEC01BKNCHA", "run_id": 2, "fee": 0.01,
         "contracts_available": 100, "tier": None}
    p.update(kw)
    return p


def held(n=1, waiting=0):
    return {"open": n, "paid": 0.8 * n, "done": False, "price": 0.8 if n else None,
            "waiting": waiting, "wprice": 0.8 if waiting else None}


class AddMore(unittest.TestCase):
    cfg = load_config()

    def page(self, mine, **kw):
        return render_picks({"picks": [prop(**kw)], "likely": [], "vs_market": {}, "mine": mine},
                            self.cfg, date(2026, 12, 1))

    def flag(self, h):
        m = re.search(r"<span class='flag flag-add'[^>]*>[^<]*</span>", h)
        return m.group(0) if m else None

    def test_one_held_of_two_says_add_one(self):
        f = self.flag(self.page({(PTS, "yes"): held(1)}))
        self.assertIsNotNone(f)
        self.assertIn("Add 1 more", f)
        self.assertNotIn("display:none", f)

    def test_waiting_order_counts(self):
        f = self.flag(self.page({(PTS, "yes"): held(1, waiting=1)}))
        self.assertIn("display:none", f)

    def test_full_holding_hides_it(self):
        f = self.flag(self.page({(PTS, "yes"): held(2)}))
        self.assertIn("display:none", f)

    def test_thin_market_keeps_points_yes_at_two(self):
        h = self.page({(PTS, "yes"): held(1)}, k_yes_ask=0.80, k_yes_bid=0.70, k_volume=20,
                      k_no_ask=0.30, k_no_bid=0.20)
        self.assertIn("Thin market", h)
        self.assertIn("Add 1 more", self.flag(h))

    def test_not_held_has_no_flag(self):
        self.assertIsNone(self.flag(self.page({})))
