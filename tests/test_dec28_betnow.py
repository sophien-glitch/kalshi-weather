"""Dec 28 (her 4-part plan, typed yes Dec 28): the frozen rule set's tag, strict Bet now with a Max
price, Watchlist / Practice on Game day, and the buy now vs post 2c lower test."""
import os
import re
import unittest
from datetime import date

from kweather import betnow, exec_test
from kweather.config import load_config
from kweather.digest import render_exec_test, render_picks
from kweather.learning import practice_reason
from kweather.storage import DB

CFG = load_config()
PTS = "KXNBAPTS-26DEC28CLEPHI-CLEJHARDEN1-10"
REC = "KXNFLRECYDS-26DEC28NYGDET-NYGCSKATTEBO44-15"


def prop(**kw):
    p = {"category": "props", "city": None, "ticker": PTS, "side": "yes", "prob": 0.9312, "price": 0.88,
         "ev_cents": 4.5, "market_date": "2026-12-28", "fee": 0.006, "contracts_available": 100,
         "label": "James Harden (Cleveland) 10+ points, Cleveland at Philadelphia, Mon 8:00 PM ET",
         "reason": "", "event_ticker": "KXNBAPTS-26DEC28CLEPHI", "run_id": 2, "tier": "likely",
         "created_at": "2026-12-28T17:16:00+00:00", "rule_set": "baseline_2026_12_27"}
    p.update(kw)
    return p


class Settings(unittest.TestCase):
    def test_the_agreed_settings(self):
        self.assertEqual(CFG["picks"]["rule_set"], "baseline_2026_12_27")
        self.assertEqual(CFG["picks"]["betnow"], {"min_gain_cents": 1.1, "max_price": True, "watchlist": True})
        self.assertIs(CFG["picks"]["smaller"]["on_bet_now"], False)
        self.assertEqual(CFG["exec_test"], {"enabled": True, "post_under_cents": 2, "verdict": "2027-01-17"})
        self.assertEqual(CFG["picks"]["hidden_kinds"], ["props-yes", "weather"])   # weather stays hidden


class MaxPrice(unittest.TestCase):
    def test_cards_from_the_dec28_page(self):
        # app's chance -> Max price; Porter and Queta stop at 92c (93c+ with the fee is practice only)
        for prob, want in ((0.9531, 92), (0.9653, 92), (0.9312, 91), (0.9249, 90), (0.913, 89), (0.6908, 66),
                           (0.9629, 92), (0.864, 84)):
            self.assertEqual(betnow.max_price_cents(prob, CFG), want, prob)

    def test_worked_examples(self):
        self.assertEqual(betnow.max_price_cents(0.86, CFG), 83)
        self.assertEqual(betnow.max_price_cents(0.92, CFG), 90)
        self.assertEqual(betnow.max_price_cents(0.70, CFG), 67)
        self.assertEqual(betnow.max_price_cents(0.99, CFG), 92)   # counted as 97%, then the 92c cap

    def test_at_the_max_price_it_still_clears_the_bar(self):
        for prob in (0.6, 0.75, 0.86, 0.9):
            mp = betnow.max_price_cents(prob, CFG)
            self.assertGreaterEqual(betnow.gain_cents(prob, mp / 100, CFG), 1.1 - 1e-9)
            self.assertLess(betnow.gain_cents(prob, (mp + 1) / 100, CFG), 1.1)

    def test_card_shows_max_price_in_place_of_pay_up_to(self):
        h = render_picks({"picks": [prop()], "likely": [], "vs_market": {}, "mine": {}}, CFG, date(2026, 12, 28))
        self.assertIn("<b class='plim pmax'>Max price 91¢</b>", h)
        self.assertIn("data-maxp='91'", h)
        self.assertNotIn("pay up to", h)
        self.assertIn("<b>Max price</b>: the most to pay", h)
        self.assertIn("<b>Moved past max price</b>", h)


class StrictBetNow(unittest.TestCase):
    def page(self, picks, mine=None):
        return render_picks({"picks": picks, "likely": [], "vs_market": {}, "mine": mine or {}}, CFG, date(2026, 12, 28))

    def test_small_pick_leaves_bet_now(self):
        small = prop(ticker=REC, side="no", prob=0.6908, price=0.66, ev_cents=2.5, tier="smaller",
                     label="Cam Skattebo (New York G) 15+ receiving yards, New York G at Detroit, Mon 8:15 PM ET",
                     event_ticker="KXNFLRECYDS-26DEC28NYGDET")
        h = self.page([prop(), small])
        self.assertIn("James Harden", h)
        self.assertNotIn("Skattebo", h)
        self.assertIn("<span class='nowc'>1</span> to bet", h)
        self.assertNotIn("thin-day picks the app expects", h)
        self.assertIn("Game day follows them under Watchlist / Practice", h)

    def test_small_pick_saved_before_go_live_also_leaves(self):
        small = prop(tier="smaller", rule_set=None)
        self.assertNotIn("James Harden", self.page([small]))

    def test_small_pick_you_hold_stays_with_your_bets(self):
        held = {(PTS, "yes"): {"open": 1, "paid": 0.88, "done": False, "price": 0.88, "waiting": 0, "wprice": None}}
        h = self.page([prop(tier="smaller")], held)
        self.assertIn("James Harden", h)
        self.assertIn("<span class='havec'>1</span> you have", h)

    def test_day_header_has_the_moved_past_max_count(self):
        self.assertIn("<span class='pmc'>0</span> moved past max", self.page([prop()]))


class Watchlist(unittest.TestCase):
    def test_tagged_small_pick_counts_as_watchlist_practice(self):
        self.assertEqual(practice_reason(prop(tier="smaller"), CFG), betnow.WATCH)
        self.assertIsNone(practice_reason(prop(), CFG))

    def test_untagged_picks_are_judged_as_before(self):
        self.assertNotEqual(practice_reason(prop(tier="smaller", rule_set=None), CFG), betnow.WATCH)
        self.assertIsNone(practice_reason(prop(tier="smaller", rule_set=None), CFG))

    def test_tagged_pick_under_the_bar_is_watchlist_too(self):
        self.assertEqual(practice_reason(prop(price=0.92), CFG), betnow.WATCH)   # 93% at 92c gains under 1.1c

    def test_practice_only_kinds_keep_their_own_row(self):
        wx = prop(category="weather", tier="edge", ticker="KXHIGHNY-26DEC28-B40.5")
        self.assertEqual(practice_reason(wx, CFG), "Weather")
        reb_no = prop(ticker="KXNBAREB-26DEC28CLEPHI-CLEJALLEN31-8", side="no", tier="smaller", price=0.5, prob=0.6)
        why = practice_reason(reb_no, CFG)   # rebounds No is practice only: its own row, not the Watchlist
        self.assertIsNotNone(why)
        self.assertNotEqual(why, betnow.WATCH)

    def test_strict_off_changes_nothing(self):
        off = dict(CFG, picks=dict(CFG["picks"], betnow={}))
        self.assertFalse(betnow.watch(prop(tier="smaller"), off))
        self.assertIsNone(practice_reason(prop(tier="smaller"), off))


class Tag(unittest.TestCase):
    def test_only_the_first_save_writes_the_tag(self):
        root = os.path.join(os.path.dirname(__file__), "..", "kweather")
        for name in os.listdir(root):
            if not name.endswith(".py"):
                continue
            src = open(os.path.join(root, name), encoding="utf-8").read()
            for m in re.finditer(r"UPDATE\s+picks\s+SET([^\"']*)", src):
                self.assertNotIn("rule_set", m.group(1), name)
        pl = open(os.path.join(root, "pipeline.py"), encoding="utf-8").read()
        tu = open(os.path.join(root, "topup.py"), encoding="utf-8").read()
        self.assertEqual(pl.count("rule_set(self.cfg)"), 1)
        self.assertEqual(tu.count("rule_set(up.cfg)"), 2)

    def test_tag_survives_a_tier_upgrade_and_settling(self):
        db = DB(":memory:")
        db.x("""INSERT INTO picks (created_at, ticker, side, category, tier, price, prob, rule_set)
                VALUES ('2026-12-28T17:00:00+00:00', ?, 'yes', 'props', 'smaller', 0.8, 0.85, 'baseline_2026_12_27')""",
             (PTS,))
        db.x("UPDATE picks SET tier='edge' WHERE ticker=? AND side=? AND tier IN ('smaller','eight','paused')", (PTS, "yes"))
        db.x("UPDATE picks SET result='won', settled_at='x', pnl_dollars=1 WHERE ticker=?", (PTS,))
        self.assertEqual(db.q("SELECT rule_set FROM picks")[0]["rule_set"], "baseline_2026_12_27")

    def test_old_databases_get_the_column(self):
        db = DB(":memory:")
        cols = {r["name"] for r in db.q("PRAGMA table_info(picks)")}
        self.assertIn("rule_set", cols)
        self.assertIn("exec_test", {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")})


class GameDayList(unittest.TestCase):
    def test_watch_rows_take_todays_small_picks_only(self):
        from kweather import gameday
        db = DB(":memory:")
        rows = [(REC, "no", "smaller", "props", "Cam Skattebo (New York G) 15+ receiving yards, New York G at Detroit"),
                (PTS, "yes", "likely", "props", "James Harden (Cleveland) 10+ points, Cleveland at Philadelphia"),
                ("KXNBAREB-26DEC28CLEPHI-CLEJALLEN31-8", "no", "smaller", "props", "Jarrett Allen (Cleveland) 8+ rebounds"),
                ("KXNFLRECYDS-26DEC29NYGDET-NYGXX1-15", "no", "smaller", "props", "X Y (New York G) 15+ receiving yards")]
        for t, side, tier, cat, label in rows:
            db.x("""INSERT INTO picks (created_at, ticker, side, tier, category, label, price, prob, rule_set)
                    VALUES ('2026-12-28T17:16:00+00:00', ?, ?, ?, ?, ?, 0.66, 0.69, 'baseline_2026_12_27')""",
                 (t, side, tier, cat, label))
        placed = []

        def place(info, into=None):
            placed.append(info["player"])
            into["k"] = {"key": "k"}
            return "k", "away"

        def bet_row(b, info, key, side):
            return {"tk": b["tk"], "side": b["side"], "game": key, "kind": info["kind"]}

        out = gameday.watch_rows(db, CFG, date(2026, 12, 28), {}, place, bet_row, {})
        self.assertEqual([r["tk"] for r in out], [REC])            # not the likely pick, practice-only rebounds No, or tomorrow
        self.assertEqual((out[0]["price"], out[0]["n"], out[0]["watch"]), (0.66, 0, 1))
        held = gameday.watch_rows(db, CFG, date(2026, 12, 28), {(REC, "no"): {}}, place, bet_row, {})
        self.assertEqual(held, [])                                  # a pick you hold shows only with your bets

    def test_a_pick_that_dropped_off_before_its_game_is_not_followed(self):
        from datetime import datetime, timezone
        from kweather.gameday import _still_listed
        now = datetime(2026, 12, 28, 18, 45, tzinfo=timezone.utc)
        start = "2026-12-29T01:15:00Z"
        self.assertTrue(_still_listed({"last_flagged_at": "2026-12-28T18:44:00+00:00"}, start, now))
        self.assertFalse(_still_listed({"last_flagged_at": "2026-12-28T17:16:00+00:00"}, start, now))  # dropped off
        later = datetime(2026, 12, 29, 2, 0, tzinfo=timezone.utc)   # game under way
        self.assertTrue(_still_listed({"last_flagged_at": "2026-12-29T00:45:00+00:00"}, start, later))
        self.assertFalse(_still_listed({"last_flagged_at": "2026-12-28T20:00:00+00:00"}, start, later))


class FakeUp:
    def __init__(self, db, now_iso, trades=None):
        self.db, self.cfg, self.now_iso = db, CFG, now_iso
        self.kalshi = self
        self._trades = trades or []

    def series(self, s):
        return {"fee_type": "quadratic"}

    def _get(self, path, params):
        return {"trades": self._trades}


class ExecTest(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.db.x("""INSERT INTO picks (created_at, last_flagged_at, run_id, category, ticker, side, label, tier, price,
                     prob, fee, ev_cents, market_date, rule_set)
                     VALUES ('2026-12-28T17:16:00+00:00','2026-12-28T17:16:00+00:00',5,'props',?,'yes','x','likely',
                     0.88,0.9312,0.006,4.5,'2026-12-28','baseline_2026_12_27')""", (PTS,))
        self.db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, fee, ev_cents,
                     flagged, odds_at) VALUES (5,'2026-12-28T17:16:00+00:00','props',?,'yes',0.9312,0.88,0.006,4.5,2,
                     '2026-12-28T17:00:00+00:00')""", (PTS,))
        self.db.x("INSERT INTO market_starts VALUES (?, '2026-12-29T01:00:00+00:00')", (PTS,))

    def test_enrolls_once_and_never_rewrites(self):
        up = FakeUp(self.db, "2026-12-28T17:16:30+00:00")
        self.assertEqual(exec_test.enroll(up, 5), 1)
        first = dict(self.db.q("SELECT * FROM exec_test")[0])
        self.assertEqual((first["ask"], first["post_price"], first["post_fee"]), (0.88, 0.86, 0.0))
        self.assertEqual(first["ask_fee"], 0.01)
        self.db.x("UPDATE picks SET price=0.80, prob=0.95")   # the promote step rewrites picks
        self.db.x("UPDATE evaluations SET price=0.80")
        up2 = FakeUp(self.db, "2026-12-28T18:16:30+00:00")
        self.assertEqual(exec_test.enroll(up2, 5), 0)
        again = dict(self.db.q("SELECT * FROM exec_test")[0])
        for col in exec_test.ENROLL_COLS:
            self.assertEqual(first[col], again[col], col)

    def test_small_picks_and_untagged_picks_stay_out(self):
        self.db.x("UPDATE picks SET tier='smaller'")
        self.assertEqual(exec_test.enroll(FakeUp(self.db, "2026-12-28T17:16:30+00:00"), 5), 0)
        self.db.x("UPDATE picks SET tier='likely', rule_set=NULL")
        self.assertEqual(exec_test.enroll(FakeUp(self.db, "2026-12-28T17:16:30+00:00"), 5), 0)

    def test_graded_once_with_both_ways(self):
        exec_test.enroll(FakeUp(self.db, "2026-12-28T17:16:30+00:00"), 5)
        self.db.x("UPDATE picks SET result='won'")
        trades = [{"yes_price_dollars": "0.85", "taker_outcome_side": "no",
                   "created_time": "2026-12-28T20:00:00Z"}]
        self.assertEqual(exec_test.grade(FakeUp(self.db, "2026-12-29T05:00:00+00:00", trades)), 1)
        r = dict(self.db.q("SELECT * FROM exec_test")[0])
        self.assertEqual((r["result"], r["way2_touched"], r["way2_through"]), ("won", 1, 1))
        self.assertAlmostEqual(r["way1_pnl"], 1 - 0.88 - 0.01)
        self.assertAlmostEqual(r["way2_pnl"], 1 - 0.86)
        self.db.x("UPDATE picks SET result='lost'")
        self.assertEqual(exec_test.grade(FakeUp(self.db, "2026-12-29T06:00:00+00:00", [])), 0)
        self.assertEqual(self.db.q("SELECT result FROM exec_test")[0]["result"], "won")
        s = exec_test.summary(self.db, CFG)
        self.assertEqual((s["n"], s["filled"], s["missed"]), (1, 1, 0))

    def test_unfilled_winner_is_a_missed_winner(self):
        exec_test.enroll(FakeUp(self.db, "2026-12-28T17:16:30+00:00"), 5)
        self.db.x("UPDATE picks SET result='won'")
        exec_test.grade(FakeUp(self.db, "2026-12-29T05:00:00+00:00", []))
        s = exec_test.summary(self.db, CFG)
        self.assertEqual((s["filled"], s["missed"], round(s["way2"], 2)), (0, 1, 0.0))

    def test_record_card_before_anything_finishes(self):
        h = render_exec_test({"exect": {"enrolled": 3, "open": 3, "n": 0}}, CFG)
        self.assertIn("Buy now vs post 2¢ lower, practice only", h)
        self.assertIn("none finished yet", h)
        self.assertIn("Practice only; nothing is placed.", h)
        self.assertIn("Verdict Jan 17", h)
        for bad in ("pretend", "Pretend", "thin-day", "—"):
            self.assertNotIn(bad, h)


if __name__ == "__main__":
    unittest.main()
