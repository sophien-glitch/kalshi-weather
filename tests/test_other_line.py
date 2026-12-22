"""A pick on a player you already bet the same way at another line (No on 5+ threes when the
pick is No on 3+) moves off Bet now to You have. It's still a pick, so practice still tracks it."""
import re
import unittest
from datetime import date

from kweather.config import load_config as _load_config


def load_config():
    """Dec 22: NBA threes No moved to practice only. These tests use it as a Bet now No series,
    so they keep it off the practice list."""
    import copy
    c = copy.deepcopy(_load_config())
    po = c["picks"]["practice_only"]
    po["no_series"] = [s for s in po.get("no_series") or [] if s != "KXNBA3PT"]
    return c
from kweather.digest import _have, _held_other_line, render_picks


def prop(**kw):
    p = {"category": "props", "city": None, "ticker": "KXNBA3PT-26DEC01BKNCHA-CHACWHITE3-3", "side": "no",
         "prob": 0.80, "price": 0.70, "ev_cents": 9.0, "market_date": "2026-12-01",
         "label": "Coby White (Charlotte) 3+ threes, Brooklyn at Charlotte, Mon 7:00 PM ET",
         "reason": "", "event_ticker": "KXNBA3PT-26DEC01BKNCHA", "run_id": 2, "fee": 0.01,
         "contracts_available": 100, "tier": None}
    p.update(kw)
    return p


def held(n=1, waiting=0):
    return {"open": n, "paid": 0.8 * n, "done": False, "price": 0.8 if n else None,
            "waiting": waiting, "wprice": 0.8 if waiting else None}


FIVE = "KXNBA3PT-26DEC01BKNCHA-CHACWHITE3-5"


def group_of(h, ticker):
    """Which list the card sits in: notbet (Bet now), bet (You have) or skip (Skipped)."""
    at = h.index(f"data-tk='{ticker}'")
    box = list(re.finditer(r"class='sortable (notbet|bet|skip)'", h[:at]))
    return box[-1].group(1)


class OtherLine(unittest.TestCase):
    cfg = load_config()

    def page(self, mine):
        return render_picks({"picks": [prop()], "likely": [], "vs_market": {}, "mine": mine},
                            self.cfg, date(2026, 12, 1))

    def test_same_player_stat_side_other_line_moves_to_you_have(self):
        h = self.page({(FIVE, "no"): held()})
        self.assertEqual(group_of(h, prop()["ticker"]), "bet")
        self.assertIn("You have this at another line", h)
        self.assertIn("You bet NO on 5+", h)

    def test_waiting_order_counts(self):
        h = self.page({(FIVE, "no"): held(0, waiting=2)})
        self.assertEqual(group_of(h, prop()["ticker"]), "bet")

    def test_stays_on_bet_now_otherwise(self):
        for mine in ({(FIVE, "yes"): held()},                                          # other side
                     {("KXNBAPTS-26DEC01BKNCHA-CHACWHITE3-25", "no"): held()},         # other stat
                     {("KXNBA3PT-26DEC01BKNCHA-CHAMBRIDGES1-3", "no"): held()},        # other player
                     {(FIVE, "no"): {"open": 0, "paid": 0, "done": True, "waiting": 0}},  # sold or settled
                     {}):
            h = self.page(mine)
            self.assertEqual(group_of(h, prop()["ticker"]), "notbet", mine)
            self.assertNotIn("You have this at another line", h)

    def test_only_player_lines(self):
        # Another weather range or the other team in a game is a different bet, not a safer line.
        w = prop(category="weather", ticker="KXHIGHAUS-26DEC01-B73.5")
        self.assertIsNone(_held_other_line({("KXHIGHAUS-26DEC01-B75.5", "no"): held()}, w))
        g = prop(category="sports", ticker="KXNBAGAME-26DEC01BKNCHA-CHA", side="yes")
        self.assertIsNone(_held_other_line({("KXNBAGAME-26DEC01BKNCHA-BKN", "yes"): held()}, g))

    def test_exact_bet_still_counts(self):
        self.assertTrue(_have({(prop()["ticker"], "no"): held()}, prop()))
        self.assertEqual(_held_other_line({(FIVE, "no"): held()}, prop()), FIVE)


if __name__ == "__main__":
    unittest.main()
