"""Dec 23 (her report: tapping a game on Game day does nothing). Before a game starts there's no
stat line, and player bets have no Kalshi price trail, so each bet's row opened to an empty body.
Every row that opens must have something in it."""
import shutil
import unittest

from tests.test_gameday_live_js import LiveCounts, M, game, walk

NBA = "basketball/nba"


@unittest.skipUnless(shutil.which("node"), "needs Node")
class EveryRowOpensToSomething(LiveCounts):
    def page(self):
        later = game(NBA, "31", "2026-12-16T03:00Z")    # starts after "now" (00:32Z)
        done = game(M, "13", "2026-12-15T22:00Z")
        bets = [{"tk": "KXNBAPTS-26DEC15AWAHOM-HOMXPLAYER1-20", "side": "no", "n": 1, "paid": 0.8, "kind": "prop",
                 "game": later["key"], "mine": "home", "player": "X Player", "stat": "points",
                 "stat_words": "points", "line": 20, "label": "X Player: 20+"},
                {"tk": "KXNBAGAME-26DEC15AWAHOM-HOM", "side": "yes", "n": 1, "paid": 0.6, "kind": "winner",
                 "game": later["key"], "mine": "home", "team": "Home", "label": "Home"},
                {"tk": "KXNCAAMBGAME-26DEC15SIEMONM-SIE", "side": "yes", "n": 1, "paid": 0.7, "kind": "winner",
                 "game": done["key"], "mine": "away", "team": "Siena", "label": "Siena"}]
        data = {"built_at": "2026-12-16T00:08:12Z", "games": [later, done], "bets": bets, "combos": [],
                "weather": [], "unmatched": [], "prices": {}, "cat": {}}
        return data, {}, []

    def test_each_bet_row_has_a_body_with_words(self):
        out = self.run_page(*self.page())
        bets = [e for e in walk(out["tree"]) if e.get("tag") == "details" and "gbet" in e.get("cls", "")]
        self.assertEqual(len(bets), 3)
        for b in bets:
            body = [k for k in b["kids"] if k.get("tag") == "div" and "gbody" in k.get("cls", "")]
            self.assertTrue(body and body[0]["text"].strip(), b["text"][:80])

    def test_pre_game_player_row_says_when_stats_show(self):
        out = self.run_page(*self.page())
        texts = [e["text"] for e in walk(out["tree"]) if "gempty" in e.get("cls", "")]
        self.assertTrue(any("stats show here once the game starts" in t for t in texts), texts)
