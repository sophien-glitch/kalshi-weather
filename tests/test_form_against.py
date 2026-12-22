"""Dec 13: NBA assists No and props whose recent games point the other way are practice only."""
import unittest

from kweather.closing import form_against, practice_only
from kweather.config import load_config

CFG = load_config()


def row(ticker, side, price, reason):
    return {"category": "props", "ticker": ticker, "side": side, "price": price, "reason": reason,
            "created_at": "2026-12-13T20:00:00+00:00", "market_date": "2026-12-13", "odds_at": None}


R = ("Going by 4 sportsbooks, X gets 5+ points 82% of the time. "
     "Last 12 games: 5+ in {h} of 12, averaging 6.1 in 31 minutes.")


class FormAgainst(unittest.TestCase):
    po = CFG["picks"]["practice_only"]

    def test_yes_with_recent_games_against_is_practice(self):
        self.assertTrue(form_against(row("KXNBAPTS-A", "yes", 0.80, R.format(h=8)), self.po))   # 67% vs 80c
        self.assertFalse(form_against(row("KXNBAPTS-A", "yes", 0.80, R.format(h=9)), self.po))  # 75% vs 80c
        self.assertTrue(practice_only(row("KXNBAPTS-A", "yes", 0.80, R.format(h=8)), CFG))

    def test_no_side_uses_misses(self):
        # 10 of 12 over means the No side hit 17% of the time
        self.assertTrue(form_against(row("KXNBA3PT-A", "no", 0.70, R.format(h=10)), self.po))
        self.assertFalse(form_against(row("KXNBA3PT-A", "no", 0.70, R.format(h=2)), self.po))

    def test_no_recent_games_is_left_alone(self):
        self.assertFalse(form_against(row("KXNBAPTS-A", "yes", 0.80, "Going by 4 sportsbooks."), self.po))

    def test_assists_no_is_practice(self):
        self.assertTrue(practice_only(row("KXNBAAST-A", "no", 0.75, None), CFG))
        self.assertTrue(practice_only(row("KXNBA3PT-A", "no", 0.75, None), CFG))   # Dec 22, her yes
        self.assertFalse(practice_only(row("KXNBAPTS-A", "no", 0.75, None), CFG))


if __name__ == "__main__":
    unittest.main()
