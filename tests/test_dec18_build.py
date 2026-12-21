"""Dec 18 build (her yes): plainer labels, the NBA rebounds Yes 86-93c practice test, and the
phone alert for new Bet now picks."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from kweather import alerts, reb_yes, threes_one
from kweather.changes import CHANGES
from kweather.config import load_config
from kweather.digest import (VERDICT_DAYS, _ahead_amount_words, _practice_headline, _test_cards,
                             render_reb_yes_practice, render_threes_one_practice)
from kweather.learning import BACK, MOVE, ON_BET_NOW, PRACTICE_ONLY, STILL, rule_label
from kweather.page_check import RETIRED
from kweather.storage import DB

NOW = datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc)   # 4 PM ET
MS = NOW.timestamp() * 1000


def pick(db, ticker, price, result=None, side="yes", day="2026-12-18", pnl=None, label="x"):
    db.x("""INSERT INTO picks (created_at, category, ticker, market_date, label, side, prob, price, fee, ev_cents,
            stake, result, pnl_dollars) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         ("2026-12-18T15:00:00", "props", ticker, day, label, side, 0.95, price, 0.01, 3, 1, result, pnl))


class Labels(unittest.TestCase):
    def test_names(self):
        self.assertEqual((STILL, BACK, MOVE), ("Still collecting", "Can come back", "Losing: move to practice?"))
        self.assertEqual((ON_BET_NOW, PRACTICE_ONLY), ("On Bet now", "Practice only"))
        self.assertEqual(rule_label({"n": 99, "pnl": 5}, True), STILL)
        self.assertEqual(rule_label({"n": 100, "pnl": -1}, True), MOVE)
        self.assertEqual(rule_label({"n": 100, "pnl": 5}, False), BACK)

    def test_old_words_are_caught(self):
        for w in ("Your call", "Too new to judge", "Bet now kind", "practice kind"):
            self.assertIn(w, RETIRED)


class RebYes(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        pick(self.db, "KXNBAREB-26DEC18ATLNYK-A-5", 0.88, "won", pnl=0.11)
        pick(self.db, "KXNBAREB-26DEC18ATLNYK-B-5", 0.90, "lost", pnl=-0.91)
        pick(self.db, "KXNBAREB-26DEC18ATLNYK-C-5", 0.86)                       # waiting
        pick(self.db, "KXNBAREB-26DEC18ATLNYK-D-5", 0.93, "won", pnl=0.06)       # 93c: outside
        pick(self.db, "KXNBAREB-26DEC18ATLNYK-E-5", 0.85, "won", pnl=0.14)       # under 86c
        pick(self.db, "KXNBAREB-26DEC17ATLNYK-F-5", 0.88, "won", pnl=0.11, day="2026-12-17")   # before the test
        pick(self.db, "KXNBAREB-26DEC18ATLNYK-G-5", 0.88, "won", side="no", pnl=0.11)          # No side
        pick(self.db, "KXNBAPTS-26DEC18ATLNYK-H-5", 0.88, "won", pnl=0.11)       # other stat

    def test_counts_only_the_band_from_dec_18(self):
        d = reb_yes.stats(self.db)
        self.assertEqual((d["n"], d["won"], d["open"], d["logged"]), (2, 1, 1, 3))
        self.assertAlmostEqual(d["pnl"], -0.80)

    def test_record_card_and_headline(self):
        g = {"reb_yes": reb_yes.stats(self.db)}
        html = render_reb_yes_practice(g, {})
        self.assertIn("NBA rebounds Yes at 86 to 93¢, practice only", html)
        self.assertIn("won 1 of 2 at 1 share", html)
        self.assertIn("3 picks counted so far. 1 not settled yet.", html)
        self.assertEqual(_practice_headline("rebyes", g), "2 finished · won 1 · −$0.80 total after fees at 1 share")
        self.assertEqual(VERDICT_DAYS["rebyes"], "Jan 8")
        self.assertIn("rebyes", [k for k, _ in _test_cards()])

    def test_empty(self):
        self.assertIn("Nothing counted yet", render_reb_yes_practice({"reb_yes": {}}, {}))
        self.assertEqual(render_reb_yes_practice({}, {"picks": {"reb_yes_band": {"enabled": False}}}), "")


class ThreesOne(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        pick(self.db, "KXNBA3PT-26DEC18ATLNYK-A-1", 0.80, "won", pnl=0.18, label="Trae Young (ATL) 1+ threes")
        pick(self.db, "KXNBA3PT-26DEC18ATLNYK-B-1", 0.90, "lost", pnl=-0.91, label="Jalen Brunson: 1+")
        pick(self.db, "KXNBA3PT-26DEC18ATLNYK-C-1", 0.70, label="Josh Hart (NYK) 1+ threes")          # waiting
        pick(self.db, "KXNBA3PT-26DEC18ATLNYK-D-2", 0.75, "won", pnl=0.23, label="Trae Young (ATL) 2+ threes")
        pick(self.db, "KXNBA3PT-26DEC17ATLNYK-E-1", 0.80, "won", pnl=0.18, label="Trae Young (ATL) 1+ threes",
             day="2026-12-17")
        pick(self.db, "KXNBA3PT-26DEC18ATLNYK-F-1", 0.80, "won", side="no", pnl=0.18, label="Trae Young (ATL) 1+ threes")

    def test_counts_only_the_1_line_from_dec_18(self):
        d = threes_one.stats(self.db)
        self.assertEqual((d["n"], d["won"], d["open"], d["logged"]), (2, 1, 1, 3))
        self.assertAlmostEqual(d["pnl"], -0.73)
        self.assertEqual(threes_one.line_of("Michael Porter Jr.: 3+"), 3)

    def test_record_card(self):
        g = {"threes_one": threes_one.stats(self.db)}
        html = render_threes_one_practice(g, {})
        self.assertIn("NBA threes Yes on the 1+ line, practice only", html)
        self.assertIn("3 picks counted so far. 1 not settled yet.", html)
        self.assertEqual(VERDICT_DAYS["threes1"], "Jan 8")
        self.assertIn("threes1", [k for k, _ in _test_cards()])
        self.assertTrue(_practice_headline("threes1", g).startswith("2 finished · won 1 · "))


class Shares(unittest.TestCase):
    def test_ahead_amounts_from_the_settings(self):
        self.assertEqual(_ahead_amount_words(load_config()),
                         "Once Ahead, NBA points Yes gets 2, a No player prop gets 3 (NFL yards and catches No at most 2), "
                         "and other kinds stay at 1.")


def card(tk, **kw):
    c = {"pane": "now", "card": "pick", "practice": False, "held": 0, "tk": tk, "side": "yes",
         "title": "Jalen Brunson 25+ points", "n_now": 1, "limit": 82, "start": MS + 3600e3, "until": 0}
    c.update(kw)
    return c


class Alerts(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.d.name, "pending.json")
        self.db = DB(":memory:")

    def tearDown(self):
        self.d.cleanup()

    def test_only_new_unheld_bet_now_picks_once(self):
        cards = [card("A"), card("B", held=2), card("C", practice=True), card("D", pane="have"),
                 card("E", card="was"), card("F", start=MS - 60e3), card("A"),
                 card("G", card="likely", n_now=2, limit=91, until=MS + 7200e3)]
        g = {"_audit": {"cards": cards}}
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 2)
        lines = json.load(open(self.path))["lines"]
        self.assertEqual(lines[0], "Buy Yes · Jalen Brunson 25+ points · 1 share, pay up to 82¢")
        self.assertEqual(lines[1], "Buy Yes · Jalen Brunson 25+ points · 2 shares, pay up to 91¢ · place after 6:00 PM")
        ok = lambda *a: 200
        self.assertEqual(alerts.send(self.path, "t", post=ok, db=self.db, now=NOW), "Bet now alerts: sent")
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 0)   # told once only

    def test_queue_alone_marks_nothing(self):
        # Dec 18 fix: a pick counts as told only once ntfy accepts the message.
        g = {"_audit": {"cards": [card("A")]}}
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 1)
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 1)
        self.assertEqual(self.db.q("SELECT COUNT(*) n FROM alert_sent")[0]["n"], 0)

    def test_send(self):
        alerts.queue(self.db, {"_audit": {"cards": [card("A")]}}, self.path, NOW)
        sent = []
        out = alerts.send(self.path, "my-topic", post=lambda t, title, body: sent.append((t, title, body)) or 200,
                          db=self.db, now=NOW)
        self.assertEqual(out, "Bet now alerts: sent")
        self.assertEqual(sent[0][:2], ("my-topic", "1 new Bet now pick"))
        self.assertFalse(os.path.exists(self.path))
        self.assertNotIn("my-topic", out)
        self.assertEqual([tuple(r) for r in self.db.q("SELECT ticker, side FROM alert_sent")], [("A", "yes")])

    def test_no_topic_sends_nothing_and_tries_again(self):
        g = {"_audit": {"cards": [card("A")]}}
        alerts.queue(self.db, g, self.path, NOW)
        out = alerts.send(self.path, "", post=lambda *a: self.fail("posted"), db=self.db, now=NOW)
        self.assertEqual(out, "Bet now alerts: off (no NTFY_TOPIC secret yet)")
        self.assertEqual(alerts.send(self.path, "t", post=lambda *a: self.fail("posted")), "Bet now alerts: nothing new")
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 1)   # not marked, so it alerts next time

    def test_failed_send_tries_again(self):
        g = {"_audit": {"cards": [card("A")]}}
        alerts.queue(self.db, g, self.path, NOW)
        self.assertEqual(alerts.send(self.path, "t", post=lambda *a: 502, db=self.db, now=NOW),
                         "Bet now alerts: ntfy answered 502, will try again next update")
        alerts.queue(self.db, g, self.path, NOW)

        def boom(*a):
            raise OSError("down")
        self.assertEqual(alerts.send(self.path, "t", post=boom, db=self.db, now=NOW),
                         "Bet now alerts: not sent (OSError), will try again next update")
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 1)

    def test_marks_made_before_the_topic_existed_are_cleared(self):
        alerts.queue(self.db, {}, self.path, NOW)
        self.db.x("INSERT INTO alert_sent VALUES ('OLD', 'yes', '2026-12-18T04:04:48+00:00')")
        self.db.x("INSERT INTO alert_sent VALUES ('A', 'yes', '2026-12-18T05:00:00+00:00')")
        g = {"_audit": {"cards": [card("OLD"), card("A")]}}
        self.assertEqual(alerts.queue(self.db, g, self.path, NOW), 1)
        self.assertEqual(json.load(open(self.path))["keys"], [["OLD", "yes"]])

    def test_workflow_saves_the_database_after_the_alert(self):
        wf = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "kalshi.yml")).read()
        self.assertLess(wf.index("name: Publish to Cloudflare Pages"), wf.index("name: Phone alert for new Bet now picks"))
        self.assertLess(wf.index("name: Phone alert for new Bet now picks"), wf.index("name: Save the database"))

    def test_test_alert(self):
        sent = []
        self.assertEqual(alerts.test("t", post=lambda *a: sent.append(a) or 200), "Test alert: sent")
        self.assertEqual(sent[0][1], "Edge Piece alerts are working")
        self.assertEqual(alerts.test("", post=lambda *a: self.fail("posted")),
                         "Test alert: not sent (no NTFY_TOPIC secret found)")

    def test_long_list_is_cut(self):
        title, body = alerts.message([f"line {i}" for i in range(11)])
        self.assertEqual(title, "11 new Bet now picks")
        self.assertTrue(body.endswith("...and 3 more on the page"))


class Notes(unittest.TestCase):
    def test_release_lines(self):
        today = [t for d, _, t in CHANGES if d == "2026-12-18"]
        self.assertEqual(len(today), 8)   # +2 from the Dec 18 tip-off build


if __name__ == "__main__":
    unittest.main()
