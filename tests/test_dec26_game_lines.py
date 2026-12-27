"""Dec 26 (her "Yes and yes and yes"): NBA and NFL spreads and totals at Kalshi's real price, a
practice test; and same-game combo legs saved at the first check."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from kweather import digest, game_lines
from kweather.config import load_config
from kweather.storage import DB

NOW = datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc)   # 5 PM ET
START = "2026-12-29T00:00:00Z"                              # 7 PM ET


def event(home_spread="-4", total="224"):
    return {"eventID": "E1", "status": {"startsAt": START},
            "teams": {"home": {"names": {"long": "Brooklyn Nets"}}, "away": {"names": {"long": "New Orleans Pelicans"}}},
            "odds": {"points-home-game-sp-home": {"fairSpread": home_spread, "bookSpread": "-4.5", "byBookmaker": {"a": 1, "b": 1}},
                     "points-all-game-ou-over": {"fairOverUnder": total, "byBookmaker": {"a": 1}}}}


def mk(t, sub, ask, bid, ev="KXNBASPREAD-26DEC28NOPBKN"):
    return {"ticker": t, "event_ticker": ev, "yes_sub_title": sub, "yes_ask_dollars": f"{ask:.4f}",
            "yes_bid_dollars": f"{bid:.4f}", "result": ""}


class K:
    def __init__(self, result=""):
        self.result = result
        self.spreads = [mk("S-BKN4", "Brooklyn wins by over 3.5 points", 0.50, 0.48),
                        mk("S-BKN8", "Brooklyn wins by over 7.5 points", 0.30, 0.28),
                        mk("S-NOP2", "New Orleans wins by over 1.5 points", 0.36, 0.34)]
        self.totals = [mk("T-224", "Over 223.5 points scored", 0.45, 0.43, "KXNBATOTAL-26DEC28NOPBKN"),
                       mk("T-230", "Over 229.5 points scored", 0.30, 0.28, "KXNBATOTAL-26DEC28NOPBKN")]

    def _paged_markets(self, p):
        return {"KXNBASPREAD": self.spreads, "KXNBATOTAL": self.totals}.get(p["series_ticker"], [])

    def market(self, t):
        return {"ticker": t, "result": self.result}


class Up:
    def __init__(self, db, cfg, now, k):
        self.db, self.cfg, self.now, self.kalshi = db, cfg, now, k
        self.now_iso = now.isoformat(timespec="seconds")
        self.problems = []


class GameLines(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        self.cfg = load_config()

    def tearDown(self):
        self.d.cleanup()

    def test_reads_the_sportsbook_line(self):
        x = game_lines.event_lines(event())
        self.assertEqual((x["home"], x["home_spread"], x["total"], x["spread_books"]), ("Brooklyn Nets", -4.0, 224.0, 2))

    def test_every_game_one_pick_per_kind_on_the_main_line(self):
        game_lines.save_lines(self.db, "NBA", [event()], (NOW - timedelta(hours=1)).isoformat(timespec="seconds"))
        out = game_lines.run(Up(self.db, self.cfg, NOW, K()))
        self.assertEqual(out["picks"], 2)
        rows = {r["kind"]: r for r in self.db.q("SELECT * FROM game_line_picks")}
        # Brooklyn by 4 (SD 12): over 3.5 is about 52%; Kalshi sells Yes at 50¢, so Yes.
        self.assertEqual((rows["spread"]["ticker"], rows["spread"]["side"], rows["spread"]["price"]), ("S-BKN4", "yes", 0.5))
        # Total 224, line 223.5: about 51% over, Kalshi's Yes 45¢: Yes.
        self.assertEqual((rows["total"]["ticker"], rows["total"]["side"]), ("T-224", "yes"))
        # A second update the same game adds nothing.
        self.assertEqual(game_lines.run(Up(self.db, self.cfg, NOW + timedelta(minutes=30), K()))["picks"], 0)

    def test_waits_for_the_start_date_and_old_lines(self):
        game_lines.save_lines(self.db, "NBA", [event()], (NOW - timedelta(hours=1)).isoformat(timespec="seconds"))
        early = NOW - timedelta(days=2)
        self.assertEqual(game_lines.run(Up(self.db, self.cfg, early, K()))["picks"], 0)
        self.db.x("DELETE FROM sgo_game_lines")
        game_lines.save_lines(self.db, "NBA", [event()], (NOW - timedelta(hours=5)).isoformat(timespec="seconds"))
        self.assertEqual(game_lines.run(Up(self.db, self.cfg, NOW, K()))["picks"], 0)

    def test_no_pick_when_kalshi_agrees(self):
        self.assertIsNone(game_lines.best_side(0.50, mk("x", "", 0.51, 0.49)))
        self.assertEqual(game_lines.best_side(0.40, mk("x", "", 0.51, 0.49))[:2], ("no", 0.51))

    def test_graded_and_shown_with_5c_picks_apart(self):
        game_lines.save_lines(self.db, "NBA", [event("-9")], (NOW - timedelta(hours=1)).isoformat(timespec="seconds"))
        game_lines.run(Up(self.db, self.cfg, NOW, K()))
        later = NOW + timedelta(hours=6)
        self.assertEqual(game_lines.grade(self.db, K("yes"), later), 2)
        st = game_lines.stats(self.db, self.cfg)
        sp = st["NBA"]["spread"]
        self.assertEqual(sp["n"], 1)
        g = {"glines": st, "today": "2026-12-29"}
        html = digest.render_game_lines_nba(g, self.cfg)
        self.assertIn("NBA spreads", html)
        self.assertIn("5¢ or more ahead", html)
        self.assertIn("Each kind at 100 finished picks and 3 weeks", html)
        nfl = digest.render_game_lines_nfl(g, self.cfg)
        self.assertIn("none this season", nfl)
        self.assertIn(("gamelinesnfl", digest.render_game_lines_nfl), digest._test_cards())
        self.assertEqual(digest.TEST_PILLS["gamelinesnfl"], "Saving results")

    def test_not_shown_line_is_short(self):
        g = {"run": {"started_at": "2026-12-27T16:34:00+00:00"}, "practice_sum": {"groups": {}}}
        self.assertIn("Game spreads and totals", digest._practice_rows(g, self.cfg))


class ComboLegs(unittest.TestCase):
    def test_saved_once_at_first_check(self):
        from kweather.combos import save_legs
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            combo = {"legs": [{"market_ticker": "A", "side": "yes"}, {"market_ticker": "B", "side": "no"}]}
            save_legs(db, "C1", combo, {"A": {"yes_bid": 0.4, "yes_ask": 0.42}, "B": {"yes_bid": 0.7, "yes_ask": 0.72}}, "t1")
            save_legs(db, "C1", combo, {"A": {"yes_bid": 0.9, "yes_ask": 0.92}}, "t2")
            rows = db.q("SELECT * FROM combo_leg_prices ORDER BY leg_ticker")
            self.assertEqual([(r["leg_ticker"], r["side"], r["leg_bid"], r["checked_at"]) for r in rows],
                             [("A", "yes", 0.4, "t1"), ("B", "no", 0.7, "t1")])


if __name__ == "__main__":
    unittest.main()
