import unittest

from kweather.storage import DB
from kweather.tennis import comeback_spot, find_match, run_tennis, set_done


def mk(ticker, label, yb, ya, result=None):
    return {"ticker": ticker, "event_ticker": "KXATPMATCH-26NOV22ZVEALC", "yes_sub_title": label,
            "yes_bid_dollars": str(yb), "yes_ask_dollars": str(ya), "status": "active",
            "result": result or ""}


class FakeKalshi:
    def __init__(self, ms):
        self.ms = ms

    def open_markets(self, s):
        if s != "KXATPMATCH":
            raise RuntimeError("404")
        return self.ms

    def market(self, t):
        return next(m for m in self.ms if m["ticker"] == t)


class FakeHttp:
    def __init__(self, state, sets):
        self.state, self.sets = state, sets

    def get_json(self, url):
        cs = [{"athlete": {"displayName": n}, "linescores": [{"value": s[i]} for s in self.sets]}
              for i, n in enumerate(["Carlos Alcaraz", "Alexander Zverev"])]
        return {"events": [{"groupings": [{"grouping": {"displayName": "Men's Singles"},
                                           "competitions": [{"status": {"type": {"state": self.state}},
                                                             "competitors": cs}]}]}]}


class Up:
    def __init__(self, db, kalshi, http):
        self.db, self.kalshi, self.http = db, kalshi, http
        self.cfg = {"picks": {"fee_rate": 0.07}}


class Sets(unittest.TestCase):
    def test_set_done(self):
        self.assertTrue(set_done(6, 4))
        self.assertTrue(set_done(7, 6))
        self.assertFalse(set_done(6, 5))
        self.assertFalse(set_done(3, 2))

    def test_spot(self):
        m = {"state": "in", "players": ["Carlos Alcaraz", "Alexander Zverev"], "sets": [[4, 6], [1, 1]]}
        self.assertTrue(comeback_spot(m, "Carlos Alcaraz"))
        self.assertFalse(comeback_spot(m, "Alexander Zverev"))
        m["sets"] = [[4, 6], [6, 2]]
        self.assertFalse(comeback_spot(m, "Carlos Alcaraz"))
        m["sets"] = [[4, 5]]
        self.assertFalse(comeback_spot(m, "Carlos Alcaraz"))

    def test_find_by_last_name(self):
        ms = [{"players": ["C. Alcaraz", "A. Zverev"], "state": "pre", "sets": []}]
        self.assertIs(find_match(["Alexander Zverev", "Carlos Alcaraz"], ms), ms[0])
        self.assertIsNone(find_match(["Jannik Sinner", "Carlos Alcaraz"], ms))


class Flow(unittest.TestCase):
    def test_pre_then_comeback_then_graded(self):
        db = DB(":memory:")
        ms = [mk("T-ALC", "Carlos Alcaraz", 0.65, 0.66), mk("T-ZVE", "Alexander Zverev", 0.34, 0.35)]
        k = FakeKalshi(ms)
        run_tennis(Up(db, k, FakeHttp("pre", [])), "2026-11-22T10:00:00")
        self.assertEqual(db.q("SELECT pre_price FROM tennis_watch WHERE ticker='T-ALC'")[0][0], 0.655)
        ms[0].update(yes_bid_dollars="0.44", yes_ask_dollars="0.45")
        r = run_tennis(Up(db, k, FakeHttp("in", [[3, 6], [2, 1]])), "2026-11-22T11:00:00")
        self.assertEqual(r["logged"], 1)
        t = db.q("SELECT * FROM tennis_trials")[0]
        self.assertEqual((t["player"], t["price"], t["first_set"]), ("Carlos Alcaraz", 0.45, "3-6"))
        r = run_tennis(Up(db, k, FakeHttp("in", [[3, 6], [3, 1]])), "2026-11-22T11:30:00")
        self.assertEqual(r["logged"], 0)  # logged once only
        ms[0]["result"] = "yes"
        run_tennis(Up(db, k, FakeHttp("post", [[3, 6], [6, 3], [6, 4]])), "2026-11-22T13:00:00")
        t = db.q("SELECT * FROM tennis_trials")[0]
        self.assertEqual(t["result"], "won")
        self.assertGreater(t["pnl_dollars"], 5)
        self.assertEqual(db.q("SELECT COUNT(*) FROM picks")[0][0], 0)  # never a pick


if __name__ == "__main__":
    unittest.main()
