"""Dec 28 (her yes): the page scripts, run in Node with a tiny stand-in for the page (tests/js).
- Bet now: a card dims in place once Kalshi's price is past its Max price, leaves the count, and
  undims when the price comes back; a card you hold says don't add more; old prices change nothing.
- Game day: Watchlist / Practice is its own closed section below your bets, never in their counts,
  and once opened it stays open through live refreshes, a page rebuild and a trip to another tab."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from kweather.digest import LIVE_JS
from kweather.gameday_page import GD_JS

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "js")
DOM = os.path.join(HERE, "minidom.js")


def node(args):
    out = subprocess.run(["node"] + args, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr[-800:])
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Dimming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = LIVE_JS.strip()[len("<script>(function(){"):]
        s = s[:s.index("function refresh()")].replace("__RATE__", "0.07").replace("__HOLD__", "[30,3]").replace("__NEED__", "[0.8,1.5,5]")
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "live.js")
            open(f, "w").write(s)
            cls.out = node([os.path.join(HERE, "dim_harness.js"), DOM, f])

    def test_at_the_max_price_it_is_still_a_buy(self):
        a = self.out["atMax"]
        self.assertFalse(a["past"])
        self.assertTrue(a["buy"])
        self.assertEqual(a["plim"], "Max price 86¢")
        self.assertEqual(self.out["c0"], {"nowc": "2", "pmc": "0", "pmcShown": False})

    def test_one_cent_over_dims_in_place(self):
        o = self.out["over"]
        self.assertTrue(o["past"] and o["flag"] and o["inNow"])
        self.assertFalse(o["buy"])
        self.assertFalse(o["inSkip"])
        self.assertEqual(o["le"], "Kalshi now 87¢ · over the 86¢ max")
        self.assertEqual(o["note"], "Don’t buy at this price; it undims if the price comes back to 86¢ or under.")
        self.assertEqual(self.out["c1"], {"nowc": "1", "pmc": "1", "pmcShown": True})

    def test_back_under_undims(self):
        self.assertFalse(self.out["back"]["past"])
        self.assertTrue(self.out["back"]["buy"])
        self.assertEqual(self.out["c2"]["nowc"], "2")
        self.assertFalse(self.out["fell"]["past"])

    def test_held_card_says_dont_add_more(self):
        h = self.out["held"]
        self.assertFalse(h["past"])
        self.assertEqual(h["le"], "Past max price: don’t add more · you have 1 of 1")
        self.assertEqual(h["add"], "none")

    def test_old_prices_neither_dim_nor_undim(self):
        o = self.out["oldPrices"]
        self.assertTrue(o["past"])
        self.assertFalse(o["buy"])
        self.assertTrue(self.out["chk"].startswith("Price not checked since "))

    def test_no_seller_is_not_dimmed(self):
        n = self.out["noSeller"]
        self.assertFalse(n["past"])
        self.assertEqual(n["note"], "No one is selling this right now.")

    def test_card_without_a_max_price_keeps_the_old_rule(self):
        u = self.out["untagged"]
        self.assertTrue(u["inSkip"])
        self.assertIn("pay up to", u["plim"])


def team(i, name, ab):
    return {"id": str(i), "abbr": ab, "name": name, "short": name}


W = "basketball/womens-college-basketball"
NFL = "football/nfl"
G1 = {"key": f"{W}|1", "sport": W, "id": "1", "start": "2026-12-28T18:00:00Z", "date": "20261228",
      "league": "Women's college bball", "home": team(1, "Bowling Green", "BGSU"), "away": team(2, "Fresno St", "FRES")}
G2 = {"key": f"{NFL}|9", "sport": NFL, "id": "9", "start": "2026-12-29T01:15:00Z", "date": "20261228",
      "league": "NFL", "home": team(3, "Detroit", "DET"), "away": team(4, "New York G", "NYG")}
BET = {"tk": "KXNCAAWBGAME-26DEC28FRESBGSU-FRES", "side": "yes", "n": 1, "paid": 0.78, "bfee": 0.02, "wait": 0,
       "pick": 0, "kind": "winner", "game": G1["key"], "team": "Fresno St.", "mine": "away", "label": "Fresno St."}
SK = "KXNFLRECYDS-26DEC28NYGDET-NYGCSKATTEBO44-15"
WATCH = {"tk": SK, "side": "no", "n": 0, "paid": None, "wait": 0, "bfee": 0, "pick": 1, "watch": 1, "kind": "prop",
         "player": "Cam Skattebo", "stat": "receiving_yards", "stat_words": "receiving yards", "line": 15,
         "mine": "away", "avg": None, "game": G2["key"], "label": "Cam Skattebo", "price": 0.66, "prob": 0.6908}


def live_game(state, home, away):
    return {"state": state, "period": 2, "clock": "5:00", "secs": 300, "home": {"id": "3", "score": home},
            "away": {"id": "4", "score": away},
            "players": [{"n": "Cam Skattebo", "id": "77", "t": "4", "receiving_yards": 9}]}


@unittest.skipUnless(shutil.which("node"), "needs Node")
class WatchlistSection(unittest.TestCase):
    def run_page(self, data, now="2026-12-28T17:30:00Z", live=None, live2=None):
        with tempfile.TemporaryDirectory() as d:
            inp, src = os.path.join(d, "in.json"), os.path.join(d, "gd.js")
            json.dump({"data": data, "now": now, "live": live or {}, "live2": live2 or live or {},
                       "prices": {SK: {"na": 0.66, "status": "active"}}}, open(inp, "w"))
            open(src, "w").write(GD_JS.strip()[len("<script>"):-len("</script>")])
            return node([os.path.join(HERE, "watch_harness.js"), DOM, inp, src])

    def data(self, bets=None, watch=None):
        return {"built_at": "2026-12-28T17:16:00Z", "games": [G1], "bets": [BET] if bets is None else bets,
                "combos": [], "weather": [], "unmatched": [], "prices": {},
                "watch": [WATCH] if watch is None else watch, "wgames": [G2]}

    def test_closed_below_your_bets_and_apart_from_their_counts(self):
        out = self.run_page(self.data())
        self.assertTrue(out["closed"])
        self.assertEqual(out["head"], "Watchlist / Practice · 1Practice only. Not your bets, counts or totals.")
        self.assertIn("Cam Skattebo (New York G) 15+ receiving yards", out["body"])
        self.assertIn("Watchlist pick · 1 share at 66¢ when shown, practice only", out["body"])
        self.assertIn("Kalshi price for this side today: 66¢ first, 66¢ now", out["body"])
        self.assertIn("Not started", out["body"])
        self.assertEqual(out["summary"], "0 bets in play · 1 not started yet")   # your one real bet only
        without = self.run_page(self.data(watch=[]))
        self.assertEqual(without["summary"], out["summary"])
        self.assertIn("No Watchlist picks today.", without["body"])

    def test_once_opened_it_stays_open(self):
        out = self.run_page(self.data())
        self.assertEqual(out["stored"], "1")
        self.assertTrue(out["afterRefresh"])     # the 30-second live refresh redraws Game day
        self.assertTrue(out["afterRebuild"])     # the hourly page update rebuilds the page
        self.assertTrue(out["afterTab"])         # another tab and back
        self.assertIsNone(out["storedClosed"])   # closing it is remembered too

    def test_a_watchlist_pick_you_bet_shows_once_with_your_bets(self):
        mine = dict(WATCH, n=1, paid=0.66, pick=1, watch=None)
        out = self.run_page(self.data(bets=[BET, mine]))
        self.assertEqual(out["head"].split("Practice only")[0], "Watchlist / Practice · 0")
        self.assertIn("No Watchlist picks today.", out["body"])

    def test_live_game_follows_the_stat_and_asks_after_your_games(self):
        out = self.run_page(self.data(), now="2026-12-29T01:40:00Z",
                            live={f"{NFL}|9": live_game("in", 7, 3)})
        self.assertEqual(out["asked"][0][0].split("|")[0], W)          # your game first
        self.assertIn(f"{NFL}|9|20261228", out["asked"][0])            # then the Watchlist game
        self.assertIn("Has 9, wins if it stays under 15", out["bodyLive"])
        self.assertNotIn("in play", out["summary2"].split(" · ")[0].replace("0 bets in play", ""))


if __name__ == "__main__":
    unittest.main()
