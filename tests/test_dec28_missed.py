"""Dec 28 evening (her "Yes to all 3 fixes"): Game day's Watchlist / Practice keeps a pick it has
shown until its game ends; Picks › Skipped is renamed Missed and holds only picks that were on Bet
now; Record says "You didn't bet"; a Missed card gives the reason the update saved, not a guess
from the gain. Display only: how a pick is graded, and Record's and Reflect's totals, don't change."""
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from kweather import gameday
from kweather.config import load_config
from kweather.digest import saved_drop, drop_note, write_digest
from kweather.storage import DB

CFG = load_config()
REC = "KXNFLRECYDS-26DEC28NYGDET-NYGCSKATTEBO44-15"
START = "2026-12-29T01:15:00Z"
LABEL = "Cam Skattebo (New York G) 15+ receiving yards, New York G at Detroit"


def ev(prob, skip):
    return {"prob": prob, "skip_reason": skip}


class SavedReason(unittest.TestCase):
    def test_one_pick_a_player(self):
        k, short, long = saved_drop(ev(0.965, "already a pick on Neemias Queta in this game"), CFG)
        self.assertEqual(short, "Missed: an earlier pick on Neemias Queta in this game holds the one pick a player gets")
        self.assertIn("even after it drops off", long)

    def test_chance_under_80_needs_the_full_gain(self):
        # Jarrett Allen 6+ rebounds at 5:16 PM ET: 79% after the 3:16 PM odds, 2.2¢ a share.
        k, short, _ = saved_drop(ev(0.7856, "expected gain 2.2¢ is under 5.0¢"), CFG)
        self.assertEqual(short, "Missed: chance now 79%, under 80%, so it needs 5¢ a share and has 2¢")
        self.assertNotIn("less than a pick needs", short)

    def test_likely_bet_names_its_own_bar(self):
        _, short, _ = saved_drop(ev(0.86, "expected gain 0.9¢ is under 5.0¢"), CFG)
        self.assertEqual(short, "Missed: about 0.9¢ a share now; it needs 1.5¢")

    def test_no_gain(self):
        self.assertEqual(saved_drop(ev(0.6, "expected gain -1.0¢ is under 5.0¢"), CFG)[1],
                         "Missed: no gain at this price now")

    def test_shares_range_seller_and_context(self):
        self.assertEqual(saved_drop(ev(0.9, "only 17 shares available at that price"), CFG)[1],
                         "Missed: only 17 shares for sale at this price; the app wants 20")
        self.assertEqual(saved_drop(ev(0.9, "price 98¢ is outside 10¢ to 97¢"), CFG)[1],
                         "Missed: price now 98¢, outside the 10¢ to 97¢ it buys at")
        self.assertEqual(saved_drop(ev(0.9, "no one is selling at the moment"), CFG)[1], "Missed: no one is selling right now")
        self.assertEqual(saved_drop(ev(0.9, "a key teammate is out; under needs 7¢"), CFG)[1],
                         "Missed: a key teammate is out, so it needs 7¢ a share")

    def test_no_saved_reason_falls_back(self):
        self.assertIsNone(saved_drop(ev(0.9, None), CFG))
        self.assertIsNone(saved_drop({"prob": 0.9}, CFG))

    def test_drop_note_counts_only_practice_reasons(self):
        rows = [{"_why": ("kind", "x", "y")}, {"_why": ("player", "x", "y")}]
        self.assertEqual(drop_note(rows), "1 pick moved to Missed because its kind is practice only now.")


def _db(tier="smaller", flagged_at="2026-12-28T18:42:00+00:00"):
    db = DB(":memory:")
    db.x("""INSERT INTO picks (created_at, last_flagged_at, run_id, category, ticker, event_ticker, market_date,
            label, side, prob, price, fee, ev_cents, contracts_available, stake, tier, rule_set)
            VALUES ('2026-12-28T18:42:00+00:00', ?, 1, 'props', ?, 'KXNFLRECYDS-26DEC28NYGDET', '2026-12-28',
                    ?, 'no', 0.69, 0.66, 0.016, 1.5, 100, 1, ?, 'baseline_2026_12_27')""",
         (flagged_at, REC, LABEL, tier))
    return db


def _rows(db, now, bets=None):
    def place(info, into=None):
        into["k"] = {"key": "k", "start": START}
        return "k", "away"

    def bet_row(b, info, key, side):
        return {"tk": b["tk"], "side": b["side"], "game": key}

    return gameday.watch_rows(db, CFG, date(2026, 12, 28), bets or {}, place, bet_row, {}, now=now)


def _ev(db, run, at, price, skip, avail=10):
    db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, ev_cents,
            contracts_available, flagged, skip_reason) VALUES (?, ?, 'props', ?, 'no', 0.69, ?, 1.5, ?, 0, ?)""",
         (run, at, REC, price, avail, skip))


class Pinned(unittest.TestCase):
    T1 = datetime(2026, 12, 28, 18, 45, tzinfo=timezone.utc)    # 1:45 PM ET, listed
    T2 = datetime(2026, 12, 28, 22, 20, tzinfo=timezone.utc)    # 5:20 PM ET, off the list
    T3 = datetime(2026, 12, 29, 2, 0, tzinfo=timezone.utc)      # during the game

    def test_a_shown_pick_stays_with_one_line_on_what_moved(self):
        db = _db()
        first = _rows(db, self.T1)
        self.assertEqual([r["tk"] for r in first], [REC])
        self.assertNotIn("moved", first[0])
        _ev(db, 5, "2026-12-28T22:16:00+00:00", 0.66, "only 10 shares available at that price")
        later = _rows(db, self.T2)
        self.assertEqual([r["tk"] for r in later], [REC])            # still there
        self.assertEqual(later[0]["moved"], ["2026-12-28T22:20:00+00:00", "only 10 shares for sale at 66¢"])
        again = _rows(db, datetime(2026, 12, 28, 23, 20, tzinfo=timezone.utc))
        self.assertEqual(again[0]["moved"][0], "2026-12-28T22:20:00+00:00")   # the first time it moved, kept
        self.assertEqual([r["tk"] for r in _rows(db, self.T3)], [REC])        # and through the game

    def test_a_pick_never_shown_here_does_not_come_back(self):
        db = _db(flagged_at="2026-12-28T17:16:00+00:00")       # left before go-live
        self.assertEqual(_rows(db, self.T2), [])

    def test_it_leaves_when_you_bet_it(self):
        db = _db()
        _rows(db, self.T1)
        self.assertEqual(_rows(db, self.T2, bets={(REC, "no"): {}}), [])

    def test_it_leaves_when_it_clears_the_full_bar(self):
        # record() makes it a full pick (tier edge); it's on Bet now then, never in both places.
        db = _db()
        _rows(db, self.T1)
        db.x("UPDATE picks SET tier='edge' WHERE ticker=?", (REC,))
        self.assertEqual(_rows(db, self.T2), [])

    def test_pinning_never_touches_the_pick_or_its_grade(self):
        db = _db()
        before = [dict(r) for r in db.q("SELECT * FROM picks")]
        _rows(db, self.T1)
        _ev(db, 5, "2026-12-28T22:16:00+00:00", 0.52, "only 3 shares available at that price", avail=3)
        _rows(db, self.T2)
        _rows(db, self.T3)
        self.assertEqual([dict(r) for r in db.q("SELECT * FROM picks")], before)
        from kweather.settle import pick_pnl
        p = before[0]
        # Graded once, at 1 share at the price first saved (66¢), whatever happened after.
        self.assertEqual(round(pick_pnl("no", p["price"], p["stake"], "no", 0.07)[1], 2),
                         round(pick_pnl("no", 0.66, 1, "no", 0.07)[1], 2))


class SameTotals(unittest.TestCase):
    def test_record_and_reflect_are_the_same_with_and_without_the_pinned_list(self):
        from kweather.demo import FakeHttp
        from kweather.pipeline import Updater
        cities = [dict(c, enabled=c["name"] in ("New York", "Chicago")) for c in CFG["cities"]]
        cfg = dict(CFG, cities=cities)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
            Updater(cfg, FakeHttp(now, cities), db, now_utc=now).run()
            db.commit()
            a = open(write_digest(db, cfg, os.path.join(d, "a.html"))[0]).read()
            db.x(gameday.WATCH_SCHEMA)
            db.x("INSERT INTO watch_shown (ticker, side, first_at, off_at, off_why) VALUES ('X', 'no', 't', 't', 'w')")
            db.commit()
            b = open(write_digest(db, cfg, os.path.join(d, "b.html"))[0]).read()
            for sec in ("id='record'", "id='reflect'"):
                self.assertIn(sec, a)
                if sec in a:
                    cut = lambda h: h[h.index(sec):h.index("</section>", h.index(sec))]
                    self.assertEqual(_strip_time(cut(a)), _strip_time(cut(b)))


def _strip_time(h):
    import re
    return re.sub(r"\d{1,2}:\d{2}( ?[AP]M)?|\d{4}-\d{2}-\d{2}T[\d:.+Z-]+", "", h)


class PageWords(unittest.TestCase):
    def test_switch_empty_line_and_record(self):
        from kweather import digest
        self.assertIn(("skip", "Missed"), digest.PICK_VIEWS)
        src = open(digest.__file__).read()
        self.assertIn("Nothing missed: no Bet now pick changed before you bet it.", src)
        self.assertIn("You didn't bet <span class='ssn'>", src)
        self.assertNotIn("less than a pick needs'", src)

    def test_game_day_waits_for_the_score_instead_of_not_started(self):
        from kweather import gameday_page
        src = open(gameday_page.__file__).read()
        self.assertIn("nosc:'Waiting for score'", src)
        self.assertIn("' waiting for the score'", src)
        self.assertIn("'Since '+etTime(w.moved[0])+': '+w.moved[1]", src)


if __name__ == "__main__":
    unittest.main()
