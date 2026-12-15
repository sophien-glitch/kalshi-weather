"""Dec 15, on Sophie's "build the new layout" and her yes to new bets on Game day right away:
wrong-number fixes first (started games, drop-off reasons, the gain's sign, counts, Record's top
number), then the layout (Combos inside Picks, held picks lead with the action, Add more in My bets)."""
import os
import subprocess
import sys
import tempfile
import unittest

from kweather import gameday
from kweather.config import load_config
from kweather.digest import started_hold, _add_more_rows, _money
from kweather.storage import DB

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from test_gameday import Up  # noqa: E402


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()

    def test_started_rule_reaches_the_page(self):
        self.assertEqual(started_hold(load_config()), [5, 3])
        self.assertIn("HOLD=[5, 3]", self.page)
        self.assertIn("class='flags fstart' hidden", self.page)

    def test_no_plus_minus_sign(self):
        self.assertNotIn("+$-", self.page)
        self.assertEqual(_money(-0.3), "−$0.30")

    def test_game_headers_and_day_counts(self):
        self.assertIn("n===1?' pick':' picks'", self.page)
        self.assertIn("<span class='havec'>", self.page)

    def test_four_tabs(self):
        self.assertNotIn("data-tab='combos'", self.page)
        for t in ("picks", "gameday", "mine", "record"):
            self.assertIn(f"data-tab='{t}'", self.page)

    def test_record_opens_with_one_real_money_number(self):
        r = self.page[self.page.index("<section id='record'"):]
        if "class='card verdict'" in r:
            self.assertLess(r.index("Your real money since"), r.index("<table class='vtab'>"))
        self.assertIn("<b class='prac'>", r)


class AddMore(unittest.TestCase):
    def test_rows_for_held_picks_short_of_the_plan(self):
        g = {"_audit": {"cards": [
            {"pane": "have", "tk": "KXNBAPTS-X-Y-25", "side": "yes", "n_now": 2, "held": 1, "limit": 76, "title": "A: 25+"},
            {"pane": "have", "tk": "KXNBAPTS-X-Z-25", "side": "yes", "n_now": 2, "held": 2, "limit": 70, "title": "B: 25+"},
            {"pane": "now", "tk": "KXNBAPTS-X-W-25", "side": "no", "n_now": 3, "held": 0, "limit": 60, "title": "C"}]}}
        rows = _add_more_rows(g)
        self.assertEqual(len(rows), 1)
        self.assertIn("Add 1 more at 76¢ or less · you have 1 of 2", rows[0])


class Catalog(unittest.TestCase):
    def test_today_games_and_players_for_new_bets(self):
        d = tempfile.mkdtemp()
        db = DB(os.path.join(d, "t.db"))
        gameday.setup(db)
        for t, s, lab in (("KXNBAPTS-26NOV28BOSNYK-BOSJBROWN7-25", "KXNBAPTS", "Jaylen Brown: 25+"),
                          ("KXNBAPTS-26NOV28BOSNYK-BOSJBROWN7-30", "KXNBAPTS", "Jaylen Brown: 30+"),
                          ("KXNBAGAME-26NOV28BOSNYK-NYK", "KXNBAGAME", "New York"),
                          ("KXNBAGAME-26NOV28BOSNYK-BOS", "KXNBAGAME", "Boston")):
            db.x("INSERT INTO market_snapshots (run_id, ticker, series, label) VALUES (1,?,?,?)", (t, s, lab))
        gameday.refresh(Up(db))
        cat = gameday.load(db)["cat"]
        self.assertEqual(cat["e"]["KXNBAGAME-26NOV28BOSNYK"], {"g": "basketball/nba|402", "c": {"NYK": "home", "BOS": "away"}})
        self.assertEqual(cat["p"]["26NOV28BOSNYK|BOSJBROWN7"][:2], ["basketball/nba|402", "Jaylen Brown"])
        self.assertIn("basketball/nba|402", cat["g"])   # no bet on it yet, so it waits in the catalog
        self.assertEqual(gameday.load(db)["games"], [])  # and isn't on Game day until a bet arrives


if __name__ == "__main__":
    unittest.main()
