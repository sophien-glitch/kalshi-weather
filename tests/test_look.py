import unittest
from datetime import date

from kweather.look import day_word, describe, game_codes, league_chip, logo, nice_day


def row(**k):
    base = {"category": "weather", "city": "Chicago", "side": "no", "label": "68° to 69°",
            "market_date": "2026-11-21", "ticker": "KXHIGHCHI-26NOV21-B68.5"}
    base.update(k)
    return base


class Look(unittest.TestCase):
    def test_weather_says_which_high_and_where(self):
        d = describe(row(), {"Chicago": "Midway"})
        self.assertEqual(d["title"], "Chicago's high: 68° to 69°")
        self.assertIn("highest temperature in Chicago (Midway) on Sat, Nov 21 is anything except 68° or 69°",
                      d["win"])
        self.assertIn("is 68° to 69°.", describe(row(side="yes"))["win"])
        self.assertIn("stays below 70°.", describe(row(label="70° or above"))["win"])
        self.assertIn("is above 79°.", describe(row(label="79° or below"))["win"])

    def test_game_names_the_winner_and_both_logos(self):
        d = describe(row(category="sports", city="NBA", side="yes", ticker="KXNBAGAME-26NOV21NYKPOR-NYK",
                         label="New York to beat Portland, Sat 7:40 PM ET"))
        self.assertEqual(d["win"], "You win if New York beats Portland.")
        self.assertEqual(d["time"], "Sat 7:40 PM ET")
        self.assertIn("teamlogos/nba/500/ny.png", d["matchup"])   # Kalshi NYK is ESPN ny
        self.assertIn("teamlogos/nba/500/por.png", d["matchup"])
        # Away team first: NYK is listed first in the ticker.
        self.assertLess(d["matchup"].index("New York"), d["matchup"].index("Portland"))

    def test_player_bet_in_plain_words(self):
        d = describe(row(category="props", city="NFL", side="no",
                         ticker="KXNFLRECYDS-26NOV22NOCHI-CHIKMONANGAI20-20",
                         label="Kyle Monangai (Chicago) 20+ receiving yards, New Orleans at Chicago, Sun 1:00 PM ET"))
        self.assertEqual(d["title"], "Kyle Monangai (Chicago): 20+ receiving yards")
        self.assertEqual(d["win"], "You win if Kyle Monangai ends with fewer than 20 receiving yards.")
        self.assertIn("New Orleans", d["matchup"])

    def test_codes_and_fallbacks(self):
        self.assertEqual(game_codes("KXNFLGAME-26NOV22NYGPHI-PHI"), ("NYG", "PHI"))
        self.assertEqual(game_codes("KXNFLGAME-25OCT06KCJAC-KC"), ("KC", "JAC"))
        self.assertIn("nfl/500/jax.png", logo("NFL", "JAC", "Jacksonville"))
        college = logo("College football", "OSU", "Ohio State")
        self.assertNotIn("<img", college)
        self.assertIn(">OS<", college)

    def test_dates_and_chips(self):
        self.assertEqual(nice_day("2026-11-22"), "Sun, Nov 22")
        self.assertEqual(day_word("2026-11-22", date(2026, 11, 21)), "Tomorrow")
        self.assertIn("Daily high temp", league_chip("weather", "Chicago"))
        self.assertIn("🏈", league_chip("sports", "NFL"))
        self.assertIn("player", league_chip("props", "NBA"))


if __name__ == "__main__":
    unittest.main()
