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
        self.assertEqual(started_hold(load_config()), [30, 3])  # Dec 18 (her yes): 30 minutes
        self.assertIn("HOLD=[30, 3]", self.page)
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
        # Dec 16 (her ask): practice gains and losses are green or red too, never gray.
        self.assertNotIn("<b class='prac'>", r)
        self.assertNotIn("are in gray", r)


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

    def test_props_from_the_run_as_the_props_step_saves_them(self):
        """Dec 15: the props step saves prop markets only as evaluations, never as snapshots, so a
        catalog read from snapshots alone had no players and a new prop bet waited for the next
        update. Here only the game is a snapshot (as the sports step saves it) and the prop goes in
        through the same Updater.record call the props step uses."""
        from kweather.pipeline import Updater
        d = tempfile.mkdtemp()
        db = DB(os.path.join(d, "t.db"))
        gameday.setup(db)
        for t, lab in (("KXNBAGAME-26NOV28BOSNYK-NYK", "New York"), ("KXNBAGAME-26NOV28BOSNYK-BOS", "Boston")):
            db.x("INSERT INTO market_snapshots (run_id, ticker, series, label, category) VALUES (7,?,?,?,'sports')",
                 (t, "KXNBAGAME", lab))
        up = Up(db)
        m = {"ticker": "KXNBAPTS-26NOV28BOSNYK-BOSJBROWN7-25", "event_ticker": "KXNBAPTS-26NOV28BOSNYK",
             "label": "Jaylen Brown (Boston) 25+ points, Boston at New York, Sat 7:00 PM ET"}
        ev = {"side": "yes", "prob": 0.5, "price": 0.5, "fee": 0.02, "ev_cents": -2.0, "contracts_available": 10,
              "flagged": 0, "skip_reason": "no edge", "reason": ""}
        Updater.record(up, 7, "props", "NBA", m, "2026-11-28", ev, "test")
        self.assertFalse(db.q("SELECT 1 FROM market_snapshots WHERE series='KXNBAPTS'"))
        gameday.refresh(up)
        cat = gameday.load(db)["cat"]
        self.assertEqual(cat["p"]["26NOV28BOSNYK|BOSJBROWN7"][:2], ["basketball/nba|402", "Jaylen Brown"])

    def test_live_run_catalog_has_players_when_props_were_priced(self):
        """The catalog is checked after every update too (page_check), so an empty player list on
        a night with priced props shows up as a problem instead of passing quietly."""
        from kweather import page_check
        self.assertTrue(hasattr(page_check, "catalog_problems"))
        self.assertEqual(page_check.catalog_problems({"p": {}}, props_priced=5),
                         ["Game day can't add new prop bets: 5 props priced but none in its list"])
        self.assertEqual(page_check.catalog_problems({"p": {"x": 1}}, props_priced=5), [])
        self.assertEqual(page_check.catalog_problems({"p": {}}, props_priced=0), [])


if __name__ == "__main__":
    unittest.main()
