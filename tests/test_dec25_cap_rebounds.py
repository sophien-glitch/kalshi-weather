"""Dec 25 (her yes to the drawings): Bet now's 8 likeliest small-gain picks are counted after
practice, hidden and held picks drop, with a line for how many more passed; NBA rebounds Yes shows
only at 86c and up, and its cheaper picks get their own practice row without taking in picks other
rules keep off."""
import unittest

from kweather.config import load_config
from kweather import digest, learning


def row(ticker, price, prob, side="yes", cat="props", tier="likely"):
    return {"ticker": ticker, "side": side, "price": price, "prob": prob, "category": cat, "tier": tier,
            "flagged": 2, "ev_cents": 3.0, "market_date": "2026-12-25", "created_at": "2026-12-25T14:00:00+00:00"}


class CapAfterFilters(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_practice_and_held_do_not_fill_the_cap(self):
        rows = ([row(f"KXNBA3PT-26DEC25MIABOS-BOSX{i}-1", .91, .95 - i / 1000) for i in range(3)]
                + [row(f"KXNBAPTS-26DEC25MIABOS-BOSP{i}-10", .90, .94 - i / 1000) for i in range(12)])
        orig = digest._have
        digest._have = lambda mine, p: p["ticker"].endswith("P0-10")
        try:
            kept, more = digest.cap_likely(rows, self.cfg, {}, 8)
        finally:
            digest._have = orig
        tick = [r["ticker"] for r in kept]
        self.assertFalse(any("3PT" in t for t in tick))            # threes Yes is practice only
        self.assertIn("KXNBAPTS-26DEC25MIABOS-BOSP0-10", tick)      # held stays, for You have
        bet = [t for t in tick if not t.endswith("P0-10")]
        self.assertEqual(len(bet), 8)
        self.assertEqual(bet[0], "KXNBAPTS-26DEC25MIABOS-BOSP1-10")
        self.assertEqual(more, 3)                                   # 11 bettable, 8 shown

    def test_fewer_than_cap(self):
        rows = [row(f"KXNBAPTS-26DEC25MIABOS-BOSP{i}-10", .90, .94) for i in range(3)]
        kept, more = digest.cap_likely(rows, self.cfg, {}, 8)
        self.assertEqual((len(kept), more), (3, 0))


class ReboundsFloor(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_config_floor(self):
        self.assertEqual(self.cfg["picks"]["shown_series"]["props-yes"]["KXNBAREB"], 0.86)

    def test_cheap_pick_hidden(self):
        self.assertTrue(digest.is_hidden(row("KXNBAREB-26DEC25MIABOS-BOSNQ88-4", .80, .86), self.cfg))
        self.assertFalse(digest.is_hidden(row("KXNBAREB-26DEC25MIABOS-BOSNQ88-4", .88, .93), self.cfg))

    def test_floor_row_only_when_no_other_rule(self):
        cfg = self.cfg
        po = cfg["picks"]["practice_only"]
        cheap = row("KXNBAREB-26DEC25MIABOS-BOSNQ88-4", .80, .86)
        pricey = row("KXNBAREB-26DEC25MIABOS-BOSNQ88-4", .93, .97)
        self.assertEqual(learning.practice_reason(cheap, cfg), "NBA rebounds Yes under 86¢")
        self.assertNotEqual(learning.practice_reason(pricey, cfg), "NBA rebounds Yes under 86¢")


class RecordName(unittest.TestCase):
    def test_rebounds_row_names_its_range(self):
        cfg = load_config()
        g = {"kind_health": {"props|KXNBAREB|yes": {"name": "NBA rebounds Yes", "live": True},
                             "props|KXNBAPTS|yes": {"name": "NBA points Yes", "live": True}}}
        names = {k: v["name"] for k, v in digest._live_kinds(g, cfg).items()}
        self.assertEqual(names["props|KXNBAREB|yes"], "NBA rebounds Yes, 86 to 92¢")
        self.assertEqual(names["props|KXNBAPTS|yes"], "NBA points Yes")
