"""Dec 19 (her yes to 1 and 2): NBA points Yes lines close to the player's recent average get
1 share and a Close to average flag, with their own Record row counted from Nov 20."""
import json
import unittest

from kweather import close_line as cl
from kweather.config import load_config
from kweather.digest import _pick_card, order_plan, render_close_line
from kweather.storage import DB

CFG = load_config()
TK = "KXNBAPTS-26DEC19ATLNYK-NYKJBRUNSON11-10"
LABEL = "Jalen Brunson (New York) 10+ points, Atlanta at New York, Sat 7:30 PM ET"


def games(db, pts, before="2026-12-19"):
    for i, x in enumerate(pts):
        db.x("""INSERT INTO player_games (league, game_id, game_date, player_id, player, norm, team, team_name,
                position, minutes, played, stats) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("NBA", f"g{i}", f"2026-12-{int(before[-2:]) - 1 - i:02d}", "1", "Jalen Brunson", "jalen brunson",
              "NYK", "New York Knicks", "G", 30, 1, json.dumps({"points": x})))


def pick(db, result=None, day="2026-12-19", ticker=TK, prob=0.8, pnl=None):
    db.x("""INSERT INTO picks (created_at, category, ticker, market_date, label, side, prob, price, fee, ev_cents,
            stake, result, pnl_dollars, tier) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         ("2026-12-19T15:00:00", "props", ticker, day, LABEL, "yes", prob, 0.72, 0.02, 6, 1, result, pnl, "edge"))
    return db.q("SELECT * FROM picks ORDER BY id DESC LIMIT 1")[0]


class Close(unittest.TestCase):
    def test_average_under_13x_is_close(self):
        db = DB(":memory:")
        games(db, [11, 12, 13, 12, 11, 14, 10, 12, 13, 12])   # average 12 for a 10+ line: 1.2x
        p = pick(db)
        self.assertAlmostEqual(cl.average_ratio(db, p, CFG), 1.2)
        self.assertEqual(cl.close_keys(db, [p], CFG), {(TK, "yes")})

    def test_comfortable_line_is_not(self):
        db = DB(":memory:")
        games(db, [20, 22, 18, 25, 21])
        self.assertEqual(cl.close_keys(db, [pick(db)], CFG), set())

    def test_too_few_games_no_call(self):
        db = DB(":memory:")
        games(db, [9, 10])
        self.assertIsNone(cl.average_ratio(db, pick(db), CFG))

    def test_one_share_and_flag(self):
        db = DB(":memory:")
        games(db, [11, 12, 13])
        p = pick(db)
        ok = {"props|KXNBAPTS|yes"}
        cfg = dict(CFG, picks=dict(CFG["picks"], order=dict(CFG["picks"]["order"], _kind_ok=ok, _close={(TK, "yes")})))
        self.assertEqual(order_plan(p, cfg, "pick", True)[0], 1)
        audit = {}
        html = _pick_card(p, cfg, kind="pick", audit=audit)
        self.assertIn("Close to average", html)
        self.assertEqual(audit["n"], 1)
        self.assertTrue(audit["other_warn"])

    def test_record_row(self):
        db = DB(":memory:")
        games(db, [11, 12, 13], before="2026-12-10")
        pick(db, "lost", day="2026-12-10", pnl=-0.74)
        pick(db, "won", day="2026-12-10", ticker=TK.replace("NYKJBRUNSON11", "NYKJBRUNSON12"), pnl=0.26)
        pick(db, "won", day="2026-11-10", ticker=TK.replace("NYKJBRUNSON11", "NYKJBRUNSON13"), pnl=0.26)   # before Nov 20
        d = cl.stats(db, CFG)
        self.assertEqual((d["n"], d["won"], d["pnl"]), (2, 1, -0.48))
        html = render_close_line({"closek": d}, CFG)
        self.assertIn(cl.NAME, __import__("html").unescape(html))
        self.assertIn("2 of 100 finished", html)
        self.assertIn("won 1 where the app expected 2", html)
        self.assertIn("−$0.48 total, 1 share each · −24.0¢ a share", html)   # Dec 21: dollars first
        lab = "Behind" if cl.settings(CFG)["practice_from"] else "Still collecting"   # Dec 21: moved to practice
        self.assertIn(lab, html)


if __name__ == "__main__":
    unittest.main()
