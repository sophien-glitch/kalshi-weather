import unittest

from kweather.digest import _mine_note, _nearby_bet


def held(n=1):
    return {"open": n, "paid": 0.8 * n, "done": False, "price": 0.8}


class NearbyBet(unittest.TestCase):
    def test_other_line_same_player(self):
        mine = {("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-25", "no"): held()}
        note = _mine_note("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-20", "no", mine)
        self.assertIn("You bet NO on 25+ for this player", note)

    def test_exact_market_still_says_you_bet_this(self):
        mine = {("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-25", "no"): held()}
        note = _mine_note("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-25", "no", mine)
        self.assertIn("You bet this", note)

    def test_other_player_not_matched(self):
        mine = {("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-25", "no"): held()}
        self.assertEqual(_mine_note("KXNFLRECYDS-26NOV22MINSF-MINJMASON27-15", "no", mine), "")

    def test_weather_range_and_game(self):
        mine = {("KXHIGHAUS-26NOV22-B75.5", "no"): held(),
                ("KXNFLGAME-26NOV22TBDET-DET", "yes"): held()}
        self.assertEqual(_nearby_bet("KXHIGHAUS-26NOV22-B73.5", mine), "You bet NO on 75-76° for this day")
        self.assertEqual(_nearby_bet("KXNFLGAME-26NOV22TBDET-TB", mine), "You bet YES on DET in this game")

    def test_closed_bets_ignored(self):
        mine = {("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-25", "no"): {"open": 0, "paid": 0, "done": True, "price": None}}
        self.assertEqual(_nearby_bet("KXNFLRECYDS-26NOV22MINSF-SFJWATKINS17-20", mine), "")


if __name__ == "__main__":
    unittest.main()
