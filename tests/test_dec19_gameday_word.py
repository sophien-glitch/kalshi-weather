"""Dec 19 (her "Both" to the Game day before and after): a player bet's word (Looking good, Close
call, Looking bad) follows Kalshi's price to buy your side, and the pace and practice chance use the
player's last-10 average. Murray 15+ points Yes, 0 points in 14 minutes at Q2 7:00, read Looking bad
with a 1% practice chance while Kalshi's price was 64c."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace

from kweather import ingame
from kweather.gameday import recent_average
from kweather.gameday_page import GD_JS
from kweather.storage import DB
from tests.test_gameday_live_js import HARNESS, walk

NBA = "basketball/nba"
TK = "KXNBAPTS-26DEC19LALDEN-DENJMURRAY27-15"


def page(avg, prices):
    g = {"key": f"{NBA}|401", "sport": NBA, "id": "401", "start": "2026-12-20T02:10Z", "date": "20261219",
         "league": "NBA", "home": {"id": "7", "abbr": "DEN", "name": "Denver Nuggets", "short": "Nuggets"},
         "away": {"id": "13", "abbr": "LAL", "name": "Los Angeles Lakers", "short": "Lakers"}}
    bet = {"tk": TK, "side": "yes", "n": 3, "paid": 0.7, "kind": "prop", "game": g["key"], "player": "Jamal Murray",
           "stat": "points", "stat_words": "points", "line": 15, "mine": "home", "label": "Jamal Murray: 15+",
           "avg": avg}
    live = {g["key"]: {"state": "in", "done": False, "period": 2, "clock": "7:00", "secs": 420,
                       "home": {"id": "7", "score": 42}, "away": {"id": "13", "score": 39},
                       "players": [{"n": "Jamal Murray", "id": "9", "t": "7", "points": 0, "min": 14, "pf": 1}]}}
    data = {"built_at": "2026-12-20T02:45:00Z", "games": [g], "bets": [bet], "combos": [], "weather": [],
            "unmatched": [], "prices": {}, "cat": {}}
    d = tempfile.mkdtemp()
    try:
        with open(os.path.join(d, "in.json"), "w") as f:
            json.dump({"data": data, "live": live, "add": [], "now": "2026-12-20T02:49:00Z"}, f)
        with open(os.path.join(d, "h.js"), "w") as f:
            f.write(HARNESS.replace("global.window=global;",
                                    "global.window=global;global.KW_PRICES=" + json.dumps(prices) + ";"))
        with open(os.path.join(d, "gd.js"), "w") as f:
            f.write(GD_JS.strip()[len("<script>"):-len("</script>")])
        out = subprocess.run(["node", os.path.join(d, "h.js"), os.path.join(d, "in.json"), os.path.join(d, "gd.js")],
                             capture_output=True, text=True, timeout=30)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    assert out.returncode == 0, out.stderr[-500:]
    tree = json.loads(out.stdout)["tree"]
    bet = [e for e in walk(tree) if e["cls"] == "gbet"][0]
    pick = lambda cls: [e["text"] for e in walk(bet) if e["cls"].split(" ")[0] == cls]
    return {"word": pick("gsw")[0], "plain": pick("gplain")[0], "pace": pick("paceout"),
            "chance": [e["text"] for e in walk(bet) if e["cls"] == "gt"][0]}


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Word(unittest.TestCase):
    def test_murray_reads_close_call_with_kalshi_and_the_average(self):
        out = page(27.4, {TK: {"ya": 0.64, "yb": 0.59, "na": 0.41, "nb": 0.36, "status": "active"}})
        self.assertEqual(out["word"], "Close call")
        self.assertIn("Averages 27 points over the last 10 games, so on pace for about 18.", out["plain"])
        self.assertIn("Kalshi’s price to buy Yes is 64¢, about a 64% chance.", out["plain"])
        self.assertEqual(out["pace"], ["pace ~18 ›"])          # past the line, not pinned at 15
        self.assertIn("70%", out["chance"])   # the drawing said 69%; 0.695 rounds to 70

    def test_no_live_price_falls_back_to_the_pace(self):
        out = page(None, {})
        self.assertEqual(out["word"], "Looking bad")
        self.assertIn("on pace for about 6.", out["plain"])
        self.assertNotIn("Kalshi", out["plain"])

    def test_bands(self):
        self.assertEqual(page(27.4, {TK: {"ya": 0.72, "yb": 0.7, "status": "active"}})["word"], "Looking good")
        self.assertEqual(page(27.4, {TK: {"ya": 0.25, "yb": 0.2, "status": "active"}})["word"], "Looking bad")


class Average(unittest.TestCase):
    def test_last_ten_and_the_practice_chance(self):
        db = DB(":memory:")
        for i, pts in enumerate([33, 20, 31, 17, 15, 39, 18, 36, 20, 45, 2]):
            db.x("""INSERT INTO player_games (league, game_id, game_date, player_id, player, norm, played, stats)
                    VALUES ('NBA', ?, ?, '9', 'Jamal Murray', 'jamal murray', 1, ?)""",
                 (str(i), f"2026-12-{18 - i:02d}", json.dumps({"points": pts})))
        self.assertEqual(recent_average(db, "NBA", "Jamal Murray", "points", "2026-12-19"), 27.4)
        self.assertIsNone(recent_average(db, "NBA", "Nobody", "points", "2026-12-19"))
        f = 17 / 48
        self.assertAlmostEqual(ingame.prop_chance("points", 0, 15, f, 27.4), 0.69, delta=0.02)
        self.assertLess(ingame.prop_chance("points", 0, 15, f), 0.02)   # the old pace, kept without an average


if __name__ == "__main__":
    unittest.main()
