"""Dec 2: No player props priced 40 to 60¢ are close to coin flips and had lost money (28 of 62
won when their prices implied 31), so they stay off Bet now but keep their practice record.
And each No prop pick is also logged at its next safer line, practice only, to compare."""
import os
import re
import tempfile
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace

from kweather.closing import coin_flip, safer_stats
from kweather.config import load_config
from kweather.digest import render_picks, render_safer_practice
from kweather.props import SAFER_SCHEMA, record_safer_lines, safer_line
from kweather.settle import settle_pending
from kweather.storage import DB

from tests.test_other_line import group_of, held, prop


def mk(ticker, no_ask, event="KXNBA3PT-26DEC01BKNCHA"):
    return {"ticker": ticker, "event_ticker": event, "market_date": date(2026, 12, 1),
            "label": ticker, "no_ask": no_ask}


BASE = "KXNBA3PT-26DEC01BKNCHA-CHACWHITE3"


class CoinFlip(unittest.TestCase):
    cfg = load_config()

    def test_range(self):
        for price, want in ((0.39, False), (0.40, True), (0.5800000000000001, True), (0.599, False),
                            (0.60, False), (0.75, False)):
            self.assertEqual(coin_flip(prop(price=price), self.cfg), want, price)

    def test_only_no_player_props(self):
        self.assertFalse(coin_flip(prop(price=0.5, side="yes"), self.cfg))
        self.assertFalse(coin_flip(prop(price=0.5, category="sports", ticker="KXNBAGAME-26DEC01BKNCHA-CHA"),
                                   self.cfg))

    def test_off_when_not_set(self):
        cfg = dict(self.cfg, picks={k: v for k, v in self.cfg["picks"].items() if k != "coin_flip"})
        self.assertFalse(coin_flip(prop(price=0.5), cfg))

    def page(self, picks, mine=None):
        g = {"picks": picks, "likely": [], "vs_market": {}, "mine": mine or {}}
        return g, render_picks(g, self.cfg, date(2026, 12, 1))

    def test_kept_off_bet_now_and_listed_as_practice(self):
        flip = prop(price=0.55, ticker=f"{BASE}-3")
        keep = prop(price=0.72, ticker="KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-25")
        # Dec 28: small picks leave Bet now for Game day's Watchlist, so the one kept here is a regular pick.
        g, h = self.page([flip, dict(keep, tier="likely"), dict(flip, ticker=f"{BASE}-4", tier="smaller")])
        self.assertNotIn(f"data-tk='{BASE}-3'", h)
        self.assertNotIn(f"data-tk='{BASE}-4'", h)
        self.assertEqual(group_of(h, keep["ticker"]), "notbet")
        self.assertEqual(len(g["hidden_today"]), 2)   # shown on Record as hidden practice picks
        self.assertNotIn("No player props priced 40 to 60¢", h)   # Dec 27: the list names Record's own rows

    def test_one_you_hold_still_shows_under_you_have(self):
        flip = prop(price=0.55, ticker=f"{BASE}-3")
        _, h = self.page([flip], {(flip["ticker"], "no"): held()})
        self.assertEqual(group_of(h, flip["ticker"]), "bet")


class SaferLine(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        self.cfg = dict(cfg, picks=dict(cfg["picks"], safer_practice={"enabled": True}))

    def tearDown(self):
        self.d.cleanup()

    def add_pick(self, ticker, price=0.55, side="no", category="props", result=None):
        self.db.x("""INSERT INTO picks (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                     market_date, label, side, prob, price, fee, ev_cents, contracts_available, stake,
                     model_version, reason, tier, result) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  ("2026-12-01T16:00:00+00:00", "2026-12-01T16:00:00+00:00", 1, category, None, ticker,
                   ticker.rsplit("-", 2)[0], "2026-12-01", "Coby White (Charlotte) 3+ threes, Brooklyn at Charlotte",
                   side, 0.6, price, 0.018, 3.0, 100, 10, "m", "", "smaller", result))

    def test_next_line_up(self):
        ms = {t: mk(t, a) for t, a in ((f"{BASE}-2", 0.30), (f"{BASE}-3", 0.55), (f"{BASE}-5", 0.86),
                                       (f"{BASE}-4", 0.74), ("KXNBA3PT-26DEC01BKNCHA-CHAMBRIDGES1-4", 0.70))}
        self.assertEqual(safer_line(f"{BASE}-3", ms)["ticker"], f"{BASE}-4")
        self.assertIsNone(safer_line(f"{BASE}-5", ms))   # nothing safer listed
        ms[f"{BASE}-4"]["no_ask"] = None                  # no price: skip to the next one
        self.assertEqual(safer_line(f"{BASE}-3", ms)["ticker"], f"{BASE}-5")

    def test_logged_once_graded_and_compared(self):
        self.add_pick(f"{BASE}-3")
        self.add_pick("KXNBAGAME-26DEC01BKNCHA-CHA", side="yes", category="sports")
        up = SimpleNamespace(db=self.db, cfg=self.cfg, now_iso="2026-12-01T16:00:00+00:00",
                             prop_markets={t: mk(t, a) for t, a in ((f"{BASE}-3", 0.55), (f"{BASE}-4", 0.74))})
        self.assertEqual(record_safer_lines(up), 1)
        self.assertEqual(record_safer_lines(up), 0)        # once per pick
        r = self.db.q("SELECT * FROM safer_practice")[0]
        self.assertEqual((r["ticker"], r["price"]), (f"{BASE}-4", 0.74))
        self.assertIn(" 4+ threes", r["label"])
        self.assertEqual(safer_stats(self.db)["open"], 1)
        # White hits exactly 3: the 3+ No loses, the 4+ No wins.
        self.db.x("UPDATE picks SET result='lost'")
        self.db.x("UPDATE safer_practice SET result='won'")
        s = safer_stats(self.db)
        self.assertEqual((s["n"], s["pick_won"], s["safer_won"]), (1, 0, 1))
        self.assertAlmostEqual(s["pick_pnl"], -0.568)
        self.assertAlmostEqual(s["safer_pnl"], 1 - 0.74 - r["fee"])
        h = render_safer_practice({"safer": s}, self.cfg)
        self.assertIn("Next safer line", h)
        self.assertIn("Won 1 of 1", h)

    def test_settled_with_the_picks(self):
        self.add_pick(f"{BASE}-3")
        up = SimpleNamespace(db=self.db, cfg=self.cfg, now_iso="2026-12-01T16:00:00+00:00",
                             prop_markets={f"{BASE}-4": mk(f"{BASE}-4", 0.74)})
        record_safer_lines(up)
        for tk, res in ((f"{BASE}-3", "yes"), (f"{BASE}-4", "no")):
            self.db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (tk, tk.rsplit("-", 1)[0], res, "", ""))

        class K:
            def event_markets(self, ev):
                return []
        settle_pending(self.db, K(), datetime(2026, 12, 2, 12, tzinfo=timezone.utc), self.cfg)
        self.assertEqual(self.db.q("SELECT result FROM safer_practice")[0]["result"], "won")
        s = safer_stats(self.db)
        self.assertEqual((s["n"], s["pick_won"], s["safer_won"]), (1, 0, 1))

    def test_missing_market_date_doesnt_break_the_page(self):
        # Dec 3: a safer line logged with no market date crashed every update once it settled.
        self.add_pick(f"{BASE}-3", result="lost")
        self.db.x(SAFER_SCHEMA)
        self.db.x("""INSERT INTO safer_practice (created_at, pick_ticker, pick_price, pick_fee, ticker,
                     event_ticker, market_date, label, side, price, fee, result)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                  ("x", f"{BASE}-3", 0.55, 0.018, f"{BASE}-4", "e", None, "l", "no", 0.74, 0.014, "won"))
        s = safer_stats(self.db)
        self.assertEqual((s["n"], s["first"]), (1, "2026-12-01"))   # falls back to the pick's date
        self.assertIn("Won 1 of 1", render_safer_practice({"safer": dict(s, first=None, last=None)}, self.cfg))

    def test_off_or_nothing_seen(self):
        self.add_pick(f"{BASE}-3")
        up = SimpleNamespace(db=self.db, cfg=self.cfg, now_iso="x", prop_markets={})
        self.assertEqual(record_safer_lines(up), 0)
        cfg = dict(self.cfg, picks=dict(self.cfg["picks"], safer_practice={"enabled": False}))
        up = SimpleNamespace(db=self.db, cfg=cfg, now_iso="x",
                             prop_markets={f"{BASE}-4": mk(f"{BASE}-4", 0.74)})
        self.assertEqual(record_safer_lines(up), 0)


if __name__ == "__main__":
    unittest.main()
