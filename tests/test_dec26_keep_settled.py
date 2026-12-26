"""Dec 26 (her "Yes build the fix"): a bet that has settled keeps its result when Kalshi's
account lists stop including its payout, and it never counts twice."""
import tempfile
import unittest

from kweather.bets import grade_bets, summary
from tests.test_bets import NOW, FakeAccount, demo_setup


def fill(t, outcome, n, yes_price, fee, when):
    return {"ticker": t, "outcome_side": outcome, "count_fp": f"{n:.2f}",
            "yes_price_dollars": f"{yes_price:.4f}", "no_price_dollars": f"{1 - yes_price:.4f}",
            "fee_cost": f"{fee:.4f}", "created_time": when}


def settle(t, result, yes_n, no_n, when="2026-11-18T23:00:00Z"):
    return {"ticker": t, "market_result": result, "yes_count_fp": f"{yes_n:.2f}",
            "no_count_fp": f"{no_n:.2f}", "settled_time": when}


class KeepSettled(unittest.TestCase):
    def _two(self, db):
        rows = db.q("SELECT ticker, result FROM settlements WHERE result IN ('yes','no') ORDER BY ticker LIMIT 2")
        self.assertEqual(len(rows), 2)
        return rows

    def test_payout_dropped_from_list_still_counts(self):
        """Her trades are still listed but the payout isn't: the market's own saved result grades it."""
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            a, b = self._two(db)
            fills = [fill(a["ticker"], "yes", 5, 0.40, 0.08, "2026-11-18T15:00:00Z"),
                     fill(b["ticker"], "no", 3, 0.30, 0.05, "2026-11-18T16:00:00Z")]
            full = [settle(a["ticker"], a["result"], 5, 0), settle(b["ticker"], b["result"], 0, 3)]
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount(full, fills))
            before = {r["ticker"]: (r["status"], r["pnl"]) for r in db.q("SELECT * FROM bet_results")}
            total = summary(db)["all"]
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount([], fills))   # payouts gone
            after = {r["ticker"]: (r["status"], r["pnl"]) for r in db.q("SELECT * FROM bet_results")}
            self.assertEqual(after, before)
            self.assertNotIn("open", {s for s, _ in after.values()})
            self.assertEqual(summary(db)["all"]["n"], total["n"])
            self.assertAlmostEqual(summary(db)["all"]["pnl"], total["pnl"])

    def test_payout_dropped_before_ever_saved(self):
        """The Dec 26 case: the payout was already gone before the fix, so nothing was kept. The
        market's own saved result still grades it, the same as a listed payout would."""
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            a, _ = self._two(db)
            fills = [fill(a["ticker"], "yes", 4, 0.25, 0.05, "2026-11-18T15:00:00Z")]
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount([], fills))
            r = db.q("SELECT * FROM bet_results")[0]
            won = a["result"] == "yes"
            self.assertEqual(r["status"], "won" if won else "lost")
            self.assertAlmostEqual(r["pnl"], (4 if won else 0) - 1.00 - 0.05)

    def test_whole_bet_gone_from_kalshi_comes_back(self):
        """Neither the trades nor the payout are listed any more: the saved copy comes back."""
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            a, _ = self._two(db)
            fills = [fill(a["ticker"], "yes", 2, 0.60, 0.03, "2026-11-18T15:00:00Z")]
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount([settle(a["ticker"], a["result"], 2, 0)], fills))
            first = dict(db.q("SELECT * FROM bet_results")[0])
            res = grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount([], []))
            rows = db.q("SELECT * FROM bet_results")
            self.assertEqual(len(rows), 1)
            for k in ("ticker", "side", "status", "pnl", "contracts", "price", "day"):
                self.assertEqual(rows[0][k], first[k], k)
            self.assertEqual(res["kept"], 1)

    def test_never_counted_twice(self):
        """A bet that's both still listed and saved counts once, and reading three times changes nothing."""
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            a, b = self._two(db)
            fills = [fill(a["ticker"], "yes", 5, 0.40, 0.08, "2026-11-18T15:00:00Z"),
                     fill(b["ticker"], "no", 3, 0.30, 0.05, "2026-11-18T16:00:00Z")]
            full = [settle(a["ticker"], a["result"], 5, 0), settle(b["ticker"], b["result"], 0, 3)]
            for acct in (FakeAccount(full, fills), FakeAccount(full, fills), FakeAccount(full[:1], fills),
                         FakeAccount([], [])):
                grade_bets(db, kalshi, cfg, NOW, d, account=acct)
                rows = db.q("SELECT ticker FROM bet_results")
                self.assertEqual(sorted(r["ticker"] for r in rows), sorted([a["ticker"], b["ticker"]]))
                self.assertEqual(summary(db)["all"]["n"], 2)

    def test_open_bet_stays_open(self):
        """A market that hasn't settled is still open, and isn't saved."""
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            fills = [fill("KXFEDDECISION-26DEC31-H0", "yes", 3, 0.55, 0.05, "2026-11-19T15:00:00Z")]
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount([], fills))
            r = db.q("SELECT * FROM bet_results")[0]
            self.assertEqual(r["status"], "open")
            self.assertEqual(db.q("SELECT COUNT(*) n FROM bet_kept")[0]["n"], 0)


if __name__ == "__main__":
    unittest.main()
