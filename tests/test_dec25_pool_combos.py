"""Dec 25 (her yes to the drawings): women's college basketball, college football and NHL winners
are judged as one kind, the "short" group heading is true for rows with a far date, and every
combo the app priced is scored at Kalshi's real price, each game once a day."""
import sqlite3
import unittest
from datetime import datetime, timezone

from kweather import combo_test, digest, learning


class Pool(unittest.TestCase):
    def test_three_leagues_one_kind(self):
        for s in ("KXNCAAWBGAME", "KXNCAAFGAME", "KXNHLGAME"):
            self.assertEqual(learning.merge_key(f"sports|{s}"), "sports|KXSMGAME")
        self.assertEqual(learning.NAMES["KXSMGAME"], "Women's college basketball, college football and NHL winners")
        self.assertEqual(learning.span_of(learning.NAMES["KXSMGAME"]), "all")
        self.assertEqual(learning.merge_key("sports|KXNBAGAME"), "sports|KXBBGAME")

    def test_short_heading(self):
        self.assertEqual(digest._GROUP_HEADS["short"],
                         ("Not on pace for a verdict", "At last week's pace, 100 picks is more than 8 weeks away."))


class DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.execute("""CREATE TABLE combo_checks (run_id INT, checked_at TEXT, ticker TEXT, mine INT, legs INT,
                          legs_priced INT, same_game INT, legs_prob REAL, yes_ask REAL, yes_bid REAL, label TEXT)""")

    def x(self, sql, args=()):
        self.c.execute(sql, args)

    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchall()


class FakeKalshi:
    def __init__(self, markets):
        self.m = markets

    def markets_by_ticker(self, tickers):
        return {t: self.m[t] for t in tickers if t in self.m}

    def market(self, t):
        return {}


def mk(t, result, games):
    return {"ticker": t, "event_ticker": "KXMVE-X", "result": result, "status": "finalized",
            "mve_selected_legs": [{"event_ticker": g, "market_ticker": g + "-M", "side": "yes"} for g in games]}


class ComboTest(unittest.TestCase):
    def test_scores_each_game_once_a_day(self):
        db = DB()
        rows = [("A", "2026-12-20T18:00:00+00:00", 0, .40, .30), ("A", "2026-12-20T19:00:00+00:00", 0, .40, .10),
                ("B", "2026-12-20T18:30:00+00:00", 0, .20, .25), ("C", "2026-12-20T18:40:00+00:00", 0, .50, .60),
                ("D", "2026-12-20T18:50:00+00:00", 1, .50, .40)]
        for t, at, sg, p, ask in rows:
            db.x("INSERT INTO combo_checks VALUES (1,?,?,0,2,2,?,?,?,0,'')", (at, t, sg, p, ask))
        self.assertEqual(combo_test.collect(db), 3)          # D is same-game; A once, at its first price
        k = FakeKalshi({"A": mk("A", "yes", ["G1", "G2"]), "B": mk("B", "no", ["G2", "G3"]),
                        "C": mk("C", "no", ["G4", "G5"])})
        self.assertEqual(combo_test.settle(db, k, datetime(2026, 12, 21, 12, tzinfo=timezone.utc)), 3)
        st = combo_test.stats(db)
        self.assertEqual(st["all"]["priced"], 3)
        self.assertEqual(st["all"]["n"], 2)                  # B shares G2 with A that day
        self.assertEqual(st["low"]["priced"], 1)             # only A: 30c at a 40% chance
        self.assertEqual((st["low"]["n"], st["low"]["won"]), (1, 1))
        self.assertAlmostEqual(st["all"]["exp"], .9)
        self.assertEqual(st["high"]["won"], 0)

    def test_card_and_verdict(self):
        g = {"combot": {"low": {"priced": 16, "n": 0, "won": 0, "exp": 0, "pnl": 0},
                        "high": {"priced": 900, "n": 12, "won": 3, "exp": 3.1, "pnl": -0.43},
                        "all": {"priced": 916, "n": 12, "won": 3, "exp": 3.1, "pnl": -0.43}, "first": "2026-11-21"}}
        h = digest.render_combo_test(g, {})
        for words in ("Every combo since Nov 21", "Kalshi's price at or below the app's chance",
                      "16 priced · none finished yet", "won 3 of 12", "Verdict Jan 8, both rows together"):
            self.assertIn(words, h.replace("&#x27;", "'"))
        self.assertEqual(digest.VERDICT_DAYS["combos"], "Jan 8")
