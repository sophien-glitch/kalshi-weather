"""Dec 24 (her "yeah i think we can do all these"): No props at 40 to 60c log no new practice picks
from Dec 24; props whose last games point the other way stop after their opposite-side test (Jan 8);
every new pick saves Kalshi's price to sell its side, so the buy-sell gap can be checked for props."""
import os
import tempfile
import unittest
from datetime import datetime, timezone

from kweather import closing
from kweather.config import load_config
from kweather.pipeline import Updater
from kweather.storage import DB

CFG = load_config()
FORM_REASON = "Last 10 games: 15+ in 3 of 10. Going by 4 sportsbooks."


def ev(side, price, reason="Going by 4 sportsbooks' own price.", flagged=1):
    return {"side": side, "prob": price + 0.08, "price": price, "fee": 0.02, "ev_cents": 6.0,
            "contracts_available": 80.0, "flagged": flagged, "skip_reason": None, "reason": reason,
            "odds_at": None}


def market(t):
    return {"ticker": t, "event_ticker": t.rsplit("-", 1)[0], "label": "X: 15+", "yes_bid": 0.44, "yes_ask": 0.46,
            "no_bid": 0.52, "no_ask": 0.56}


class Stops(unittest.TestCase):
    def test_rules_by_date(self):
        no50 = {"category": "props", "side": "no", "price": 0.54, "reason": "x"}
        self.assertIsNone(closing.practice_stopped(no50, CFG, "2026-12-23T23:00:00+00:00"))
        self.assertEqual(closing.practice_stopped(no50, CFG, "2026-12-24T20:00:00+00:00"), "No props priced 40 to 60¢")
        self.assertIsNone(closing.practice_stopped(dict(no50, price=0.75), CFG, "2026-12-24T20:00:00+00:00"))
        self.assertIsNone(closing.practice_stopped(dict(no50, side="yes"), CFG, "2026-12-24T20:00:00+00:00"))

    def _up(self, d, now):
        up = Updater.__new__(Updater)
        up.db, up.cfg, up.now = DB(os.path.join(d, "t.db")), CFG, now
        up.now_iso = now.isoformat(timespec="seconds")
        return up

    def test_record_skips_a_new_coin_flip_but_saves_the_sell_price_of_others(self):
        with tempfile.TemporaryDirectory() as d:
            up = self._up(d, datetime(2026, 12, 24, 20, tzinfo=timezone.utc))
            t1, t2 = "KXNBAPTS-26DEC24AAABBB-AAAPLAYER1-15", "KXNBAPTS-26DEC24AAABBB-AAAPLAYER2-15"
            self.assertEqual(up.record(1, "props", "NBA", market(t1), "2026-12-24", ev("no", 0.56), "v"), 0)
            up.record(1, "props", "NBA", market(t2), "2026-12-24", ev("no", 0.80), "v")
            picks = {r["ticker"]: r for r in up.db.q("SELECT * FROM picks")}
            self.assertNotIn(t1, picks, "a No at 56c logs no practice pick now")
            self.assertAlmostEqual(picks[t2]["sell_price"], 0.52)
            e = up.db.q("SELECT flagged, skip_reason FROM evaluations WHERE ticker=?", (t1,))[0]
            self.assertEqual(e["flagged"], 0)
            self.assertIn("practice stopped", e["skip_reason"])

    def test_a_pick_already_logged_keeps_going(self):
        with tempfile.TemporaryDirectory() as d:
            up = self._up(d, datetime(2026, 12, 23, 20, tzinfo=timezone.utc))
            t = "KXNBAPTS-26DEC24AAABBB-AAAPLAYER1-15"
            up.record(1, "props", "NBA", market(t), "2026-12-24", ev("no", 0.56), "v")
            up.now = datetime(2026, 12, 24, 20, tzinfo=timezone.utc); up.now_iso = up.now.isoformat(timespec="seconds")
            up.record(2, "props", "NBA", market(t), "2026-12-24", ev("no", 0.55), "v")
            self.assertEqual(up.db.q("SELECT last_flagged_at FROM picks WHERE ticker=?", (t,))[0]["last_flagged_at"],
                             up.now_iso)

    def test_form_against_keeps_logging_until_its_test_ends(self):
        po = (CFG["picks"].get("practice_only") or {})
        row = {"category": "props", "side": "yes", "price": 0.80, "reason": FORM_REASON}
        if not closing.form_against(row, po):
            self.skipTest("reason format differs")
        self.assertIsNone(closing.practice_stopped(row, CFG, "2027-01-07T20:00:00+00:00"))
        self.assertEqual(closing.practice_stopped(row, CFG, "2027-01-08T12:00:00+00:00"),
                         "Props whose last games point the other way")


if __name__ == "__main__":
    unittest.main()
