"""Dec 15 build (her "7b is fine and then let's do all"): Still waiting without the fake 50c,
safer combos from Bet now legs only, the Practice area's numbers, plain grammar, and a
phone-size check of the whole page."""
import os
import re
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone

from kweather.config import load_config
from kweather.digest import _combo_legs, _pl, _waiting_now, render_practice_summary, render_waiting
from kweather.learning import practice_reason, practice_summary, rule_label
from kweather.storage import DB

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = date(2026, 12, 15)


def wpick(i, bid, ask, day="2026-12-14", result=None, price=0.6):
    return {"category": "weather", "city": "Chicago", "ticker": f"KXHIGHCHI-26DEC14-B4{i}", "side": "yes",
            "prob": 0.7, "price": price, "ev_cents": 10, "market_date": day, "label": "40-41°", "reason": "",
            "event_ticker": "KXHIGHCHI-26DEC14", "run_id": 1, "fee": 0.02, "contracts_available": 100,
            "logged_run": 1, "m_yes_bid": bid, "m_no_bid": None, "m_yes_ask": ask, "m_no_ask": None,
            "settles_at": None, "m_result": result, "tier": None}


class StillWaiting(unittest.TestCase):
    def test_nobody_quoting_is_not_a_50c_price(self):
        self.assertEqual(_waiting_now(wpick(1, 0.0, 1.0), {}), (None, None))
        self.assertEqual(_waiting_now(wpick(1, 0.7, 0.72), {}), (0.11, 0.71))

    def test_over_games_are_counted_apart_and_left_out_of_ahead_behind(self):
        cfg = load_config()
        g = {"waiting": [wpick(1, 0.0, 1.0), wpick(2, 0.0, 1.0), wpick(3, 0.7, 0.72, day="2026-12-16")],
             "mine": {}}
        html = render_waiting(g, cfg, TODAY)
        self.assertIn("2 are over and waiting for Kalshi to settle them", html)
        self.assertIn("Over, waiting for Kalshi", html)
        self.assertIn("Of the 1 still to play", html)
        self.assertIn("1 share", html)
        self.assertNotIn("−$0.10", html)   # the empty books no longer count as 50c


class SaferCombos(unittest.TestCase):
    def test_sure_legs_only_from_kinds_on_bet_now(self):
        cfg = load_config()
        base = {"category": "props", "side": "no", "prob": 0.92, "price": 0.80, "ev_cents": 0.5, "fee": 0.01,
                "evaluated_at": "2026-12-15T21:00:00+00:00", "logged_at": "2026-12-15T21:00:00+00:00",
                "tier": None, "reason": ""}
        reb = dict(base, ticker="KXNBAREB-26DEC15AAABBB-AAAP1-8")            # practice only (no_series)
        pts = dict(base, ticker="KXNBAPTS-26DEC15AAABBB-AAAP2-20")           # on Bet now
        nba = dict(base, category="sports", side="yes", ticker="KXNBAGAME-26DEC15AAABBB-AAA")   # practice
        g = {"picks": [], "likely": [], "likely_winners": [reb, pts, nba], "sure_things": []}
        legs = [l["ticker"] for l in _combo_legs(g, cfg)]
        self.assertNotIn(reb["ticker"], legs)
        self.assertNotIn(nba["ticker"], legs)


class Words(unittest.TestCase):
    def test_plurals(self):
        self.assertEqual(_pl(1, "check"), "1 check")
        self.assertEqual(_pl(3, "range"), "3 ranges")
        self.assertEqual(_pl(1200, "time"), "1,200 times")

    def test_labels_follow_her_rule(self):
        self.assertEqual(rule_label({"n": 99, "pnl": 5}, True), "Still collecting")
        self.assertEqual(rule_label({"n": 100, "pnl": 5}, True), "Ahead")
        self.assertEqual(rule_label({"n": 100, "pnl": -1}, True), "Losing: move to practice?")
        self.assertEqual(rule_label({"n": 100, "pnl": 5}, False), "Can come back")
        self.assertEqual(rule_label({"n": 100, "pnl": -1}, False), "Behind")


def add(db, ticker, side, price, result, created, md, cat="props", tier=None):
    db.x("""INSERT INTO picks (created_at, category, ticker, side, price, fee, ev_cents, tier, result,
            pnl_dollars, market_date, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
         (created, cat, ticker, side, price, 0.01, 6.0, tier, result,
          (1 - price - 0.01) * 10 if result == "won" else -(price + 0.01) * 10, md, ""))


class PracticeSummary(unittest.TestCase):
    def test_splits_each_pick_once_and_adds_up(self, tmp=None):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "p.db"))
            now = datetime(2026, 12, 15, 21, tzinfo=timezone.utc)
            at = (now - timedelta(days=2)).replace(hour=21).isoformat()
            for i in range(6):
                add(db, f"KXNBAPTS-26DEC13AAABBB-P{i}-20", "yes", 0.8, "won" if i else "lost", at, "2026-12-13")
                add(db, f"KXNBAREB-26DEC13AAABBB-R{i}-8", "no", 0.7, "lost" if i else "won", at, "2026-12-13")
                add(db, f"KXHIGHCHI-26DEC13-B4{i}", "yes", 0.5, "won", at, "2026-12-13", cat="weather")
            db.commit()
            cfg = load_config()
            ps = practice_summary(db, cfg, now)
            self.assertEqual(ps["all"]["n"], 18)
            self.assertEqual(ps["live"]["n"] + ps["practice"]["n"], ps["all"]["n"])
            self.assertAlmostEqual(ps["live"]["pnl"] + ps["practice"]["pnl"], ps["all"]["pnl"])
            self.assertEqual(ps["live"]["n"], 6)
            self.assertEqual(set(ps["groups"]), {"Weather", "NBA rebounds and assists No"})
            self.assertEqual(ps["last_day"], "2026-12-13")
            self.assertEqual(sum(v["week"]["n"] for v in ps["lately"].values()), 18)
            html = render_practice_summary({"practice_sum": ps, "open": 0}, cfg)
            self.assertIn("Would show on Bet now under today&#x27;s rules · won 5 of 6", html)
            self.assertIn("What the labels mean", html)


class WholePage(unittest.TestCase):
    """The demo page, checked at phone size without a browser: nothing wider than a phone,
    four text sizes, tables of four short columns at most, row names that can't break mid-word,
    and no practice wording left over from before."""

    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT, check=True,
                       capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()
        cls.rec = cls.page[cls.page.index("<section id='record'>"):]

    def test_phone_width(self):
        self.assertIn("width=device-width", self.page)
        for m in re.finditer(r"(?<![-\w])(min-width|width)\s*:\s*(\d+)px", self.page):
            self.assertLessEqual(int(m.group(2)), 360, m.group(0))
        for t in re.findall(r"<table.*?</table>", self.page, re.S):
            for row in re.findall(r"<tr.*?</tr>", t, re.S):
                self.assertLessEqual(len(re.findall(r"<t[hd][ >]", row)), 4, row[:120])

    def test_four_text_sizes(self):
        sizes = {int(x) for x in re.findall(r"font-size:\s*(\d+)px", self.page)} - {0}
        self.assertLessEqual(len(sizes), 4, sorted(sizes))

    def test_row_names_never_break_mid_word(self):
        self.assertIn(".vrow>.prm{display:flex;flex-direction:column", self.page)
        for name in re.findall(r"<span class='prt'>([^<]+)", self.page):
            for word in name.split():
                self.assertLessEqual(len(word), 22, name)

    def test_one_unit_and_plain_words(self):
        for bad in ("on $10", "10 contracts", "(1 ranges)", "1 checks", "Behind the scenes", "What to trust",
                    "Behind lately", "pick At the event start", "every hour, 6 AM to 9 PM", "(under 30)",
                    "1 on NBA rebounds", "on the other tab", "Back on Bet now"):
            self.assertNotIn(bad, self.page, bad)
        self.assertNotRegex(self.page, r"\d\.00°")

    def test_practice_numbers_say_their_span(self):
        r = self.rec
        self.assertIn("A practice bet on every pick, 1 share each at Kalshi's real price, after Kalshi's fee. No real money.", r)
        self.assertIn("Your rule has three parts: 100 or more finished picks, 3 weeks of tracking", r)
        self.assertIn("Most kinds count only their last 3 weeks of picks", r)
        for m in re.finditer(r"<div class='lbl2'>([^<]+)</div>", r):
            if "Last" in m.group(1):
                self.assertRegex(m.group(1), r"Last 3 weeks · picks made")
        self.assertRegex(r, r"Verdict (Dec|Jan)")   # Dec 29: the last Dec verdict passed


if __name__ == "__main__":
    unittest.main()
