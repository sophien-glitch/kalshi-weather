"""Dec 18 (her yes to both): Bet now picks stay for the first 30 minutes of their game while
Kalshi's price holds within 3 cents of the last price before the game, with their own Record row;
and in-game practice tracking now saves app player picks with Kalshi's price."""
import unittest
from datetime import datetime, timedelta, timezone

from kweather import started_keep as sk
from kweather.config import load_config
from kweather.digest import VERDICT_DAYS, _live_attrs, render_started_keep, started_hold
from kweather.gameday import _label_player
from kweather.ingame import MAX_GAMES, _price
from kweather.storage import DB

START = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)   # 7 PM ET tip-off
TK = "KXNBAPTS-26DEC18ATLNYK-NYKJBRUNSON11-20"
CFG = {"picks": {"started_keep_minutes": 30, "started_keep_cents": 3, "fee_rate": 0.07}}


def ev(db, run, at, price, prob=0.80, flagged=1, skip=None, side="yes", tk=TK):
    db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, market_date, label, side, prob,
            price, fee, ev_cents, flagged, skip_reason, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         (run, at.isoformat(timespec="seconds"), "props", tk, "2026-12-18", "Jalen Brunson (New York) 20+ points",
          side, prob, price, 0.01, (prob - price - 0.01) * 100, flagged, skip, "why" if flagged else None))


def row(price, skip=sk.STARTED, tk=TK):
    return {"ticker": tk, "side": "yes", "price": price, "prob": 0.79, "skip_reason": skip, "category": "props",
            "label": "Jalen Brunson (New York) 20+ points", "market_date": "2026-12-18", "reason": None,
            "held": False, "tier": None}


class Keep(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        ev(self.db, 1, START - timedelta(minutes=40), 0.70)                       # last pick before the game
        ev(self.db, 2, START - timedelta(minutes=5), 0.71, flagged=0, skip=sk.STARTED)   # the tip price
        self.starts = {TK: START.isoformat()}

    def kept(self, mins, price, earlier=None):
        run = {"started_at": (START + timedelta(minutes=mins)).isoformat()}
        return sk.kept(self.db, CFG, run, earlier or [row(price)], self.starts)

    def test_kept_while_price_holds(self):
        k = self.kept(20, 0.73)
        self.assertEqual(len(k), 1)
        self.assertEqual((k[0]["tip_price"], k[0]["prob"], k[0]["mins_in"], k[0]["flagged"]), (0.71, 0.80, 20, 1))
        self.assertTrue(k[0]["ev_cents"] > 0)
        self.assertEqual(k[0]["reason"], "why")

    def test_off_when_price_moves_more_than_3c(self):
        self.assertEqual(self.kept(20, 0.67), [])   # fell 4c: the game has likely moved against it
        self.assertEqual(self.kept(20, 0.75), [])   # rose 4c

    def test_off_after_30_minutes(self):
        self.assertEqual(len(self.kept(29, 0.71)), 1)
        self.assertEqual(self.kept(30, 0.71), [])

    def test_kept_in_the_10_minutes_before_the_start(self):
        k = self.kept(-8, 0.71)
        self.assertEqual(len(k), 1)
        self.assertLess(k[0]["mins_in"], 0)

    def test_only_picks_that_were_on_the_list_before_the_game(self):
        db = DB(":memory:")
        ev(db, 1, START - timedelta(minutes=40), 0.70, flagged=0, skip="expected gain 2.0¢ is under 5¢")
        run = {"started_at": (START + timedelta(minutes=10)).isoformat()}
        self.assertEqual(sk.kept(db, CFG, run, [row(0.70)], self.starts), [])

    def test_no_gain_left(self):
        db = DB(":memory:")
        ev(db, 1, START - timedelta(minutes=40), 0.70, prob=0.72)
        run = {"started_at": (START + timedelta(minutes=10)).isoformat()}
        self.assertEqual(sk.kept(db, CFG, run, [row(0.72)], self.starts), [])   # 72% at 72c: nothing left

    def test_other_dropped_picks_stay_dropped(self):
        self.assertEqual(self.kept(10, 0.70, [row(0.70, skip="expected gain 2.0¢ is under 5¢")]), [])

    def test_start_from_the_same_game(self):
        self.starts = {"KXNBAGAME-26DEC18ATLNYK-NYK": START.isoformat()}
        self.assertEqual(len(self.kept(15, 0.71)), 1)

    def test_page_gets_the_tip_price(self):
        k = self.kept(20, 0.73)[0]
        k.update(logged_price=0.70, logged_prob=0.80)
        self.assertIn("data-tip='0.7100'", _live_attrs(k, "pick"))

    def test_rule_is_30_minutes_and_3_cents(self):
        self.assertEqual(started_hold(load_config()), [30, 3])


class Record(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        p = dict(row(0.73), prob=0.80, fee=0.02, ev_cents=5, tip_price=0.71, mins_in=20, started_keep=True)
        early = dict(p, ticker="KXNBAPTS-26DEC18ATLNYK-X-10", mins_in=-5)
        prac = dict(p, ticker="KXNBAPTS-26DEC18ATLNYK-Y-10")
        self.g = {"picks": [p, early, prac],
                  "_audit": {"cards": [{"pane": "now", "card": "pick", "tk": TK, "side": "yes", "practice": False},
                                       {"pane": "now", "card": "pick", "tk": early["ticker"], "side": "yes",
                                        "practice": False},
                                       {"pane": "now", "card": "pick", "tk": prac["ticker"], "side": "yes",
                                        "practice": True}]}}

    def test_logs_once_at_the_price_after_the_start(self):
        self.assertEqual(sk.record(self.db, self.g), 1)
        self.assertEqual(sk.record(self.db, self.g), 0)
        r = self.db.q("SELECT price, tip_price, mins_in FROM started_keep")
        self.assertEqual([tuple(x) for x in r], [(0.73, 0.71, 20)])

    def test_row_on_record(self):
        sk.record(self.db, self.g)
        self.db.x("UPDATE started_keep SET result='won', pnl_dollars=0.25")
        d = sk.stats(self.db)
        self.assertEqual((d["n"], d["won"], d["exp"], d["pnl"]), (1, 1, 0.8, 0.25))
        html = render_started_keep({"startk": d}, load_config())
        self.assertIn(sk.NAME, html)
        self.assertIn("1 of 100 finished", html)                           # Dec 21: dollars first
        self.assertIn("won 1 where the app expected 1", html)
        self.assertIn("+$0.25 total, 1 share each", html)
        self.assertIn("up to 30 minutes into the game", html)
        self.assertIn("within 3¢", html)
        empty = render_started_keep({"startk": {}}, load_config())
        self.assertIn("None yet", empty)


class InGame(unittest.TestCase):
    def test_app_pick_labels_name_the_player(self):
        self.assertEqual(_label_player("Norman Powell (Chicago) 10+ points, Chicago at San Antonio, Fri 8:00 PM ET"),
                         "Norman Powell")
        self.assertEqual(_label_player("Josh Allen 250+ passing yards, Buffalo at New England, Sun 1:00 PM ET"),
                         "Josh Allen")
        self.assertEqual(_label_player("Jalen Brunson: 20+"), "Jalen Brunson")
        self.assertEqual(_label_player("Buy (Jalen Brunson: 20+)"), "Jalen Brunson")
        self.assertEqual(_label_player("New York"), "")

    def test_player_markets_get_a_price(self):
        db = DB(":memory:")
        now = START + timedelta(minutes=20)
        ev(db, 7, now - timedelta(minutes=10), 0.73)
        ev(db, 7, now - timedelta(minutes=10), 0.29, side="no", flagged=0)
        self.assertEqual(_price(db, TK, now), (0.71, 0.73))
        self.assertEqual(_price(db, TK, now + timedelta(hours=2)), (None, None))   # too old
        db.x("""INSERT INTO pick_marks (ticker, fetched_at, yes_bid, yes_ask) VALUES (?,?,?,?)""",
             (TK, now.isoformat(timespec="seconds"), 0.70, 0.72))
        self.assertEqual(_price(db, TK, now), (0.70, 0.72))

    def test_more_games_and_later_grade(self):
        self.assertEqual(MAX_GAMES, 15)
        self.assertEqual(VERDICT_DAYS["ingame"], "Jan 8")


if __name__ == "__main__":
    unittest.main()
