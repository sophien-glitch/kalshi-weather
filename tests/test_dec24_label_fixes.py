"""Dec 24 (her "Go ahead with all the recommended changes"): a bet Kalshi pays out at a set
price says Set price, not Won; verdict pills no longer use the retired "Your call", and when
both sides of a two-sided test lost the verdict is No change."""
import tempfile
import unittest

from kweather import digest
from kweather.bets import grade_bets, set_price, summary
from tests.test_bets import NOW, FakeAccount, demo_setup


def _g(day, **kw):
    g = {"run": {"started_at": f"{day}T15:00:00+00:00"}}
    g.update(kw)
    return g


class SetPrice(unittest.TestCase):
    def test_scalar_payout_is_set_price_not_won(self):
        t = "KXNBAPTS-26NOV18MINMIL-MILTHERRO11-25"
        fills = [{"ticker": t, "outcome_side": "no", "action": "buy", "count_fp": "1.00",
                  "yes_price_dollars": "0.2400", "no_price_dollars": "0.7600", "fee_cost": "0.0128",
                  "created_time": "2026-11-18T21:00:00Z"}]
        settlements = [{"ticker": t, "market_result": "scalar", "value": 29, "yes_count_fp": "0.00",
                        "no_count_fp": "1.00", "no_total_cost_dollars": "0.7600", "revenue": 71,
                        "fee_cost": "0.0128", "settled_time": "2026-11-19T02:00:00Z"}]
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount(settlements, fills))
            r = {x["ticker"]: x for x in db.q("SELECT * FROM bet_results")}[t]
            self.assertAlmostEqual(r["pnl"], -0.06)           # the money is unchanged
            self.assertAlmostEqual(set_price(r), 0.71)
            html = digest._finished_row(r)
            self.assertIn("Set price", html)
            self.assertIn("Paid out 71¢", html)
            self.assertNotIn(">Won<", html)
            sm = summary(db)
            self.assertEqual(sm["all"]["won"], 0)            # not counted as a win
            self.assertEqual(sm["all"]["ahead"], 0)
            self.assertAlmostEqual(sm["all"]["pnl"], -0.06)  # still in the totals

    def test_a_normal_win_still_says_won(self):
        self.assertIsNone(set_price({"settled_value": None}))
        self.assertIsNone(set_price({"settled_value": "63"}))


class Verdicts(unittest.TestCase):
    def test_both_lost_is_no_change(self):
        pill, words = digest._past_verdict("safer", _g("2026-12-24", safer={"n": 1267, "safer_pnl": -15.76,
                                                                            "pick_pnl": -37.20}))
        self.assertEqual(pill, "No change")
        self.assertEqual(words, "both lines lost after fees and the safer line lost less, so nothing changes")

    def test_one_side_ahead_waits_for_her_word(self):
        pill, words = digest._past_verdict("safer", _g("2026-12-24", safer={"n": 1267, "safer_pnl": 4.0,
                                                                            "pick_pnl": -3.0}))
        self.assertEqual(pill, "Waits for your word")
        self.assertIn("safer line came out ahead", words)

    def test_waiting_orders_follow_the_same_rule(self):
        g = _g("2026-12-29", waitp={"n": 2822, "through": {"pnl": -9.79}, "now_pnl": -22.16})
        pill, words = digest._past_verdict("waiting", g)
        self.assertEqual(pill, "No change")
        self.assertIn("both ways lost", words)

    def test_ahead_single_test_waits_and_behind_stays_practice(self):
        self.assertEqual(digest._past_verdict("hourly", _g("2027-01-05", hourly_live={"n": 300, "pnl": 2.0}))[0],
                         "Waits for your word")
        self.assertEqual(digest._past_verdict("hourly", _g("2027-01-05", hourly_live={"n": 300, "pnl": -2.0}))[0],
                         "Stays practice")

    def test_no_pill_says_your_call(self):
        cases = [("safer", {"safer": {"n": 200, "safer_pnl": 1, "pick_pnl": 2}}),
                 ("cut", {"cut": {}, "cut_back": {"x": 1}}),
                 ("polymarket", {}), ("pinnacle", {"pinnacle": {}})]
        for name, kw in cases:
            past = digest._past_verdict(name, _g("2027-02-01", **kw))
            if past:
                self.assertNotIn("your call", (past[0] + past[1]).lower(), name)


if __name__ == "__main__":
    unittest.main()
