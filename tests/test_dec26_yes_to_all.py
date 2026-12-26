"""Dec 26 (her "Yes to all"): a No pick priced on odds read before a key teammate was ruled out
waits for the next odds read; her oldest bets come back from Kalshi's archive; and the card says
"No sportsbook line close to this one yet"."""
import os
import tempfile
import unittest

from kweather import closing, digest, props
from kweather.bets import Resolver, grade_bets
from kweather.config import load_config
from tests.test_bets import NOW, FakeAccount, demo_setup
from tests.test_dec26_keep_settled import fill, settle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def row(ticker, side, reason, price=0.18):
    return {"ticker": ticker, "side": side, "category": "props", "price": price, "reason": reason,
            "ev_cents": 20.0, "odds_at": None, "city": "NFL"}


class LateTeammate(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config(os.path.join(ROOT, "config.yaml"))
        self.po = self.cfg["picks"]["practice_only"]

    def test_sentence_round_trip(self):
        r = row("KXNFLRSHYDS-26DEC26CININD-CINSPERINE34-30", "no",
                "Going by 4 sportsbooks. " + props.late_words(["Chase Brown"]) + ".")
        self.assertEqual(closing.late_mate(r, self.po), "Chase Brown")
        r2 = row("KXNBAPTS-26DEC26PHXDAL-DALCFLAGG32-20", "no",
                 "x. " + props.late_words(["Kyrie Irving", "P.J. Washington Jr."]) + ".")
        self.assertEqual(closing.late_mate(r2, self.po), "Kyrie Irving and P.J. Washington Jr.")

    def test_no_pick_is_practice_only(self):
        r = row("KXNFLRSHYDS-26DEC26CININD-CINSPERINE34-30", "no",
                "Going by 4 sportsbooks. " + props.late_words(["Chase Brown"]) + ".")
        self.assertTrue(closing.practice_only(r, self.cfg))

    def test_yes_picks_and_other_leagues_unchanged(self):
        reason = "Going by 4 sportsbooks. " + props.late_words(["Chase Brown"]) + "."
        self.assertEqual(closing.late_mate(row("KXNFLRSHYDS-26DEC26CININD-CINSPERINE34-30", "yes", reason), self.po), "")
        self.assertEqual(closing.late_mate(row("KXNHLPTS-26DEC26X-Y-1", "no", reason), self.po), "")
        self.assertEqual(closing.late_mate(row("KXNFLRSHYDS-26DEC26CININD-CINSPERINE34-30", "no",
                                               "Going by 4 sportsbooks."), self.po), "")

    def test_skipped_reason_words(self):
        r = row("KXNFLRSHYDS-26DEC26CININD-CINSPERINE34-30", "no",
                "Going by 4 sportsbooks. " + props.late_words(["Chase Brown"]) + ".")
        key, short, long = digest.practice_drop(r, self.cfg)
        self.assertEqual(key, "mate")
        self.assertEqual(short, "Dropped off: Chase Brown was ruled out after these odds were read")
        self.assertEqual(long, "Chase Brown was ruled out after these odds were read. Back after the next "
                               "odds read if it still passes.")
        r["_why"] = (key, short, long)
        self.assertEqual(digest.drop_note([r]), "1 pick moved to Skipped because a key teammate was ruled out "
                                                "after its odds were read.")


class LateMatesOut(unittest.TestCase):
    def test_only_news_after_the_read(self):
        from kweather.playerstats import LeagueInfo
        info = LeagueInfo.__new__(LeagueInfo)
        info.league = "NFL"
        info.key_mates_out = lambda norm, stat: [("Chase Brown", "chasebrown"), ("Ja'Marr Chase", "jamarrchase")]

        class DB:
            def q(self, sql, args):
                return [{"first_seen": {"chasebrown": "2026-12-26T20:16:00+00:00",
                                        "jamarrchase": "2026-12-20T15:00:00+00:00"}[args[1]]}]
        info.db = DB()
        self.assertEqual(info.late_mates_out("sperine", "rushing_yards", "2026-12-26T15:16:26+00:00"), ["Chase Brown"])
        self.assertEqual(info.late_mates_out("sperine", "rushing_yards", None), [])


class Archive(unittest.TestCase):
    def test_archived_fills_bring_bets_back_once(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            a, b = db.q("SELECT ticker, result FROM settlements WHERE result IN ('yes','no') ORDER BY ticker LIMIT 2")
            live = [dict(fill(a["ticker"], "yes", 2, 0.40, 0.02, "2026-11-18T15:00:00Z"), fill_id="f1")]
            old = [dict(fill(b["ticker"], "no", 3, 0.30, 0.05, "2026-11-03T16:00:00Z"), fill_id="f2"),
                   dict(live[0])]   # Kalshi may list one in both places: it counts once

            class Acct(FakeAccount):
                def historical_fills(self, since):
                    return old
            grade_bets(db, kalshi, cfg, NOW, d, account=Acct([], live))
            rows = {r["ticker"]: r for r in db.q("SELECT * FROM bet_results")}
            self.assertEqual(set(rows), {a["ticker"], b["ticker"]})
            self.assertEqual(rows[a["ticker"]]["contracts"], 2)
            won = b["result"] == "no"
            self.assertEqual(rows[b["ticker"]]["status"], "won" if won else "lost")
            self.assertAlmostEqual(rows[b["ticker"]]["pnl"], (3 if won else 0) - 3 * 0.70 - 0.05)

    def test_archive_down_keeps_live_bets(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            a, _ = db.q("SELECT ticker, result FROM settlements WHERE result IN ('yes','no') ORDER BY ticker LIMIT 2")

            class Acct(FakeAccount):
                def historical_fills(self, since):
                    raise RuntimeError("archive down")
            grade_bets(db, kalshi, cfg, NOW, d,
                       account=Acct([], [fill(a["ticker"], "yes", 1, 0.5, 0.01, "2026-11-18T15:00:00Z")]))
            self.assertEqual(len(db.q("SELECT * FROM bet_results")), 1)

    def test_archived_market_used_when_kalshi_moves_it(self):
        from kweather.http import HttpError

        class K:
            def market(self, t):
                raise HttpError("/markets/" + t, 404, "gone")

            def historical_market(self, t):
                return {"ticker": t, "event_ticker": "KXBTC15M-26NOV031400", "status": "finalized",
                        "result": "yes", "title": "Bitcoin up?"}
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, _ = demo_setup(d)
            m = Resolver(db, K(), "2026-12-26T21:00:00+00:00").market("KXBTC15M-26NOV031400-00")
            self.assertEqual(m["result"], "yes")

    def test_read_only_paths(self):
        from kweather.sources import kalshi_account
        self.assertIn("/historical/fills", kalshi_account.ALLOWED_PATHS)
        self.assertFalse([p for p in kalshi_account.ALLOWED_PATHS if "order" in p and p != "/portfolio/orders"])


class CardLine(unittest.TestCase):
    def test_new_words(self):
        src = open(os.path.join(ROOT, "kweather", "props.py")).read()
        self.assertIn("No sportsbook line close to this one yet. Leaning on recent games", src)
        self.assertNotIn("No sportsbook lists this player", src)


if __name__ == "__main__":
    unittest.main()
