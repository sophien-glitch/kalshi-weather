"""Dec 24 (her "Yes" to the drawings): a Stopped group on Record for practice kinds that log no
new picks, and two new practice tests, weather where 50+ shares are on offer and NBA Yes props
with 4+ sportsbooks, each from Dec 24 with Nov 20 to Dec 23 shown as what it checks."""
import os
import tempfile
import unittest
from datetime import date

from kweather import closing, digest, page_check, split_tests
from kweather.config import load_config
from kweather.storage import DB

CFG = load_config()


def pick(db, ticker, cat, side, price, result, created, shares=None, reason=""):
    db.x("""INSERT INTO picks (category, ticker, side, price, fee, result, created_at, contracts_available, reason,
            label, market_date) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
         (cat, ticker, side, price, 0.02, result, created, shares, reason, "X: 8+", created[:10]))


class Sides(unittest.TestCase):
    def test_depth(self):
        r = {"category": "weather", "contracts_available": 50}
        self.assertEqual(split_tests.depth_side(r), "deep")
        self.assertEqual(split_tests.depth_side(dict(r, contracts_available=49)), "thin")
        self.assertIsNone(split_tests.depth_side(dict(r, contracts_available=None)))
        self.assertIsNone(split_tests.depth_side(dict(r, category="props")))

    def test_books(self):
        r = {"category": "props", "side": "yes", "ticker": "KXNBAREB-26DEC24AAABBB-AAAP1-8", "price": 0.7,
             "reason": "Going by 5 sportsbooks (odds read 3:50 PM ET)", "created_at": "2026-12-24T18:00:00+00:00",
             "label": "X: 8+", "market_date": "2026-12-24", "tier": None}
        self.assertEqual(split_tests.books_side(r, CFG), "many")
        self.assertEqual(split_tests.books_side(dict(r, reason="Going by 3 sportsbooks' own price"), CFG), "few")
        self.assertIsNone(split_tests.books_side(dict(r, reason="Going by 1 sportsbook's own price"), CFG))
        self.assertIsNone(split_tests.books_side(dict(r, reason="Estimated from the sportsbooks' line"), CFG))
        self.assertIsNone(split_tests.books_side(dict(r, side="no"), CFG))
        # Points Yes shows on Bet now, so it isn't a practice pick.
        self.assertIsNone(split_tests.books_side(dict(r, ticker="KXNBAPTS-26DEC24AAABBB-AAAP1-15"), CFG))


class Stats(unittest.TestCase):
    def test_new_and_old_by_eastern_day(self):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            pick(db, "KXHIGHNY-26DEC10-T40", "weather", "yes", 0.60, "won", "2026-12-10T15:00:00+00:00", 80)
            pick(db, "KXHIGHNY-26DEC11-T40", "weather", "yes", 0.60, "lost", "2026-12-11T15:00:00+00:00", 10)
            # 9 PM Eastern Dec 23 is Dec 24 in UTC: still the history.
            pick(db, "KXHIGHNY-26DEC24-T40", "weather", "yes", 0.50, "won", "2026-12-24T02:00:00+00:00", 70)
            pick(db, "KXHIGHNY-26DEC25-T40", "weather", "yes", 0.50, None, "2026-12-24T18:00:00+00:00", 70)
            pick(db, "KXHIGHNY-26NOV19-T40", "weather", "yes", 0.50, "won", "2026-11-19T18:00:00+00:00", 70)
            pick(db, "KXNBAREB-26DEC24AAABBB-AAAP1-8", "props", "yes", 0.70, "won", "2026-12-24T18:00:00+00:00",
                 reason="Going by 5 sportsbooks")
            pick(db, "KXNBAREB-26DEC20AAABBB-AAAP2-8", "props", "yes", 0.70, "lost", "2026-12-20T18:00:00+00:00",
                 reason="Going by 2 sportsbooks")
            s = split_tests.stats(db, CFG)
        old, new = s["depth"]["old"], s["depth"]["new"]
        self.assertEqual((old["deep"]["n"], old["deep"]["won"]), (2, 2))
        self.assertAlmostEqual(old["deep"]["pnl"], 0.38 + 0.48)
        self.assertEqual((old["thin"]["n"], old["thin"]["won"]), (1, 0))
        self.assertAlmostEqual(old["thin"]["pnl"], -0.62)
        self.assertEqual((new["deep"]["n"], new["deep"]["open"]), (0, 1))
        self.assertEqual(s["books"]["new"]["many"]["n"], 1)
        self.assertEqual(s["books"]["old"]["few"]["n"], 1)


G = {"splitt": {"depth": {"new": {"deep": {"n": 0, "open": 4}, "thin": {}},
                          "old": {"deep": {"n": 86, "won": 43, "pnl": 4.15}, "thin": {"n": 185, "won": 69, "pnl": -15.25}}},
                "books": {"new": {}, "old": {"many": {"n": 528, "won": 433, "pnl": 0.40},
                                             "few": {"n": 528, "won": 440, "pnl": -7.45}}}}}


class Cards(unittest.TestCase):
    def test_weather_card_as_drawn(self):
        h = digest.render_depth_practice(G, CFG)
        text = page_check.page_text(h)
        for want in ("Weather where 50+ shares are on offer", "From Dec 24", "Before the test, Nov 20 to Dec 23",
                     "50+ shares on offer", "Under 50 shares", "none finished yet", "won 43 of 86", "+$4.15",
                     "+4.8¢ a share", "won 69 of 185", "−$15.25", "−8.2¢ a share",
                     "Weather practice picks split by how many shares Kalshi had on offer at the price."):
            self.assertIn(want, text)
        f = digest._fold_practice(h, digest._practice_headline("depth", G), "Jan 14")
        self.assertIn("Verdict Jan 14", f)
        body = f[f.index("</summary>"):]
        self.assertLess(body.index("split by how many shares"), body.index("From Dec 24"), "the note stays on top")
        self.assertNotIn("How it's measured", f)

    def test_nba_card_and_headlines(self):
        text = page_check.page_text(digest.render_books_practice(G, CFG))
        for want in ("NBA Yes props with 4+ sportsbooks", "4+ sportsbooks", "2 or 3 sportsbooks", "won 433 of 528",
                     "+$0.40", "+0.1¢ a share", "won 440 of 528", "−$7.45", "−1.4¢ a share"):
            self.assertIn(want, text)
        self.assertEqual(digest._split_headline(G, "books", date(2026, 12, 24)), "Starts Dec 24 · none finished yet")
        self.assertEqual(digest._split_headline(G, "books", date(2026, 12, 26)), "From Dec 24 · none finished yet")
        g2 = {"splitt": {"depth": {"new": {"deep": {"n": 3, "pnl": 0.4}, "thin": {"n": 5, "pnl": -1.1}}}}}
        self.assertEqual(digest._split_headline(g2, "depth"), "8 finished · 50+ shares +$0.40, under 50 −$1.10")

    def test_listed_with_a_verdict_day(self):
        keys = [k for k, _ in digest._test_cards()]
        for k in ("depth", "books"):
            self.assertIn(k, keys)
            self.assertEqual(digest.VERDICT_DAYS[k], "Jan 14")


def kind(name, label, n=315, won=152, pnl=-17.34):
    return {"name": name, "label": label, "n": n, "won": won, "pnl": pnl, "avg_cents": pnl / n * 100, "days": 21,
            "need_days": 21, "next": n, "add7": 126, "drop1": 5, "drop7": 100}


class Stopped(unittest.TestCase):
    def test_stop_days(self):
        self.assertEqual(closing.stopped_kinds(CFG, "2026-12-23"), {})
        self.assertEqual(closing.stopped_kinds(CFG, date(2026, 12, 24)), {"No props priced 40 to 60¢": "2026-12-24"})
        self.assertIn("Props whose last games point the other way", closing.stopped_kinds(CFG, "2027-01-08"))

    def _page(self, today):
        g = {"practice_sum": {"groups": {
            "No props priced 40 to 60¢": kind("No props priced 40 to 60¢", "Behind"),
            "NFL props before game day": kind("NFL props before game day", "Behind", 183, 137, -6.58)}}}
        return digest.render_come_back(g, CFG, today)

    def test_moves_under_stopped(self):
        h = self._page(date(2026, 12, 24))
        text = page_check.page_text(h)
        self.assertIn("Stopped: no new picks · 1", text)
        self.assertIn("Judged: behind, stays practice · 1", text)
        self.assertIn("Stopped Dec 24", text)
        stop = h[h.index("Stopped: no new picks"):]
        self.assertIn("No props priced 40 to 60¢", stop)
        self.assertIn("−$17.34", stop)
        self.assertNotIn("Last 7 days", stop, "a stopped kind takes in no new picks, so no pace line")
        self.assertNotIn("stays practice", stop)
        self.assertEqual([p for p in page_check.text_problems(h) if "Practice group" in p], [])

    def test_before_the_stop_day(self):
        text = page_check.page_text(self._page(date(2026, 12, 23)))
        self.assertNotIn("Stopped", text)
        self.assertIn("Judged: behind, stays practice · 2", text)


if __name__ == "__main__":
    unittest.main()
