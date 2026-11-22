"""Checks for the bet log: reading bets.csv, matching ranges, grading with
fees, the optional Kalshi export and the optional view-only account key."""
import base64
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from kweather.bets import (account_bets, find_city, grade_bets, match_range, parse_day,
                           parse_price, read_bets_csv, summary, user_range, Resolver)
from kweather.config import ROOT, load_config
from kweather.demo import FakeHttp
from kweather.digest import write_digest
from kweather.pipeline import Updater
from kweather.sources.kalshi import KalshiClient
from kweather.sources import kalshi_account
from kweather.storage import DB

NOW = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)


def demo_setup(d):
    cfg = load_config()
    cities = [dict(c, enabled=c["name"] in ("New York", "Chicago")) for c in cfg["cities"]]
    cfg = dict(cfg, cities=cities)
    db = DB(os.path.join(d, "t.db"))
    for when in (NOW - timedelta(days=2), NOW - timedelta(days=1), NOW):
        Updater(cfg, FakeHttp(when, cities), db, now_utc=when).run()
    kalshi = KalshiClient(FakeHttp(NOW, cities), cfg["kalshi"]["base_urls"])
    return cfg, cities, db, kalshi


def write(path, text):
    with open(path, "w") as f:
        f.write(text)
    return path


class Parsing(unittest.TestCase):
    def test_prices(self):
        for typed, want in (("31", 0.31), ("31c", 0.31), ("31¢", 0.31), ("0.31", 0.31),
                            ("$0.31", 0.31), (".31", 0.31), ("8", 0.08)):
            self.assertAlmostEqual(parse_price(typed), want, msg=typed)
        for bad in ("", "abc", "0", "100", "150"):
            self.assertIsNone(parse_price(bad), bad)

    def test_days(self):
        today = date(2026, 11, 20)
        self.assertEqual(parse_day("2026-11-19", today), date(2026, 11, 19))
        self.assertEqual(parse_day("11/19", today), date(2026, 11, 19))
        self.assertEqual(parse_day("11/19/26", today), date(2026, 11, 19))
        self.assertEqual(parse_day("Nov 19", today), date(2026, 11, 19))
        self.assertEqual(parse_day("12/30", date(2027, 1, 2)), date(2026, 12, 30))
        self.assertIsNone(parse_day("yesterday", today))

    def test_cities(self):
        cities = load_config()["cities"]
        for typed in ("New York", "new york", "NYC", "NY", "KXHIGHNY", "KNYC"):
            self.assertEqual(find_city(typed, cities)["name"], "New York", typed)
        self.assertEqual(find_city("chi", cities)["name"], "Chicago")
        self.assertIsNone(find_city("Boston", cities))

    def test_ranges(self):
        self.assertEqual(user_range("56-57"), ("between", 56, 57))
        self.assertEqual(user_range("56° to 57°"), ("between", 56, 57))
        self.assertEqual(user_range("57 or above"), ("above", 57.0))
        self.assertEqual(user_range("57+"), ("above", 57.0))
        self.assertEqual(user_range("48 or below"), ("below", 48.0))
        self.assertIsNone(user_range("warm"))

    def test_match(self):
        ms = [{"label": "48° or below", "strike_type": "less", "floor": None, "cap": 49, "ticker": "A"},
              {"label": "49° to 50°", "strike_type": "between", "floor": 49, "cap": 50, "ticker": "B"},
              {"label": "51° or above", "strike_type": "greater", "floor": 50, "cap": None, "ticker": "C"}]
        self.assertEqual(match_range("49-50", ms)[0]["ticker"], "B")
        self.assertEqual(match_range("51 or above", ms)[0]["ticker"], "C")
        self.assertEqual(match_range("50 or above", ms)[0]["ticker"], "C")  # within a degree
        self.assertEqual(match_range("under 48", ms)[0]["ticker"], "A")
        m, why = match_range("52-53", ms)
        self.assertIsNone(m)
        self.assertIn("48° or below, 49° to 50°, 51° or above", why)

    def test_csv_comments_and_commas(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(os.path.join(d, "b.csv"),
                      "day,city,range,side,price,contracts,fees,sold_price,ticker,note\n"
                      "# a comment\n\n"
                      "11/19,NYC,56-57,yes,31,10,,,,good, I think\n")
            rows, problems = read_bets_csv(p)
            self.assertEqual(problems, [])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["note"], "good, I think")
            self.assertEqual(rows[0]["_line"], 4)

    def test_csv_needs_header(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(os.path.join(d, "b.csv"), "11/19,NYC,56-57,yes,31,10\n")
            rows, problems = read_bets_csv(p)
            self.assertEqual(rows, [])
            self.assertIn("first line", problems[0])


class Grading(unittest.TestCase):
    def test_bets_csv_graded_from_kalshi(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            pick = db.q("SELECT * FROM picks WHERE result IS NOT NULL ORDER BY market_date LIMIT 1")[0]
            from kweather.model import label_range
            lo, hi = label_range(pick["label"])
            rng = f"{lo}-{hi}" if lo is not None and hi is not None else (
                f"{lo} or above" if lo is not None else f"{hi} or below")
            md = date.fromisoformat(pick["market_date"])
            p = write(os.path.join(d, "bets.csv"),
                      "day,city,range,side,price,contracts,fees,sold_price,ticker,note\n"
                      f"{md.month}/{md.day},{pick['city']},{rng},{pick['side']},30,10,,,,\n"
                      f"{md.month}/{md.day},{pick['city']},{rng},{pick['side']},30,10,0,,,limit order\n"
                      f"{md.month}/{md.day},{pick['city']},{rng},{pick['side']},30,10,,45,,sold\n"
                      f"{md.month}/{md.day},Boston,{rng},yes,30,10,,,,\n"
                      f"{md.month}/{md.day},{pick['city']},99-100,yes,30,10,,,,\n"
                      f"{md.month}/{md.day},{pick['city']},{rng},maybe,30,10,,,,\n")
            res = grade_bets(db, kalshi, cfg, NOW, d, bets_path=p)
            self.assertEqual(res["bets"], 6)
            rows = {r["line"]: r for r in db.q("SELECT * FROM bet_results")}
            won = pick["result"] == "won"
            self.assertEqual(rows[2]["status"], "won" if won else "lost")
            self.assertEqual(rows[2]["followed_pick"], 1)
            # taker fee on 10 at 30c: 0.07 x 10 x 0.3 x 0.7 = 0.147 -> 0.15
            self.assertAlmostEqual(rows[2]["fees"], 0.15)
            self.assertAlmostEqual(rows[2]["pnl"], (7.0 if won else -3.0) - 0.15)
            self.assertAlmostEqual(rows[3]["pnl"], 7.0 if won else -3.0)  # fees typed as 0
            self.assertEqual(rows[4]["status"], "sold")
            self.assertAlmostEqual(rows[4]["pnl"], 10 * 0.15 - 0.15 - 0.18)
            self.assertIn("don't know the city 'Boston'", rows[5]["problem"])
            self.assertIn("no range matches '99-100'", rows[6]["problem"])
            self.assertIn("side should be yes or no", rows[7]["problem"])
            b = summary(db)
            self.assertEqual(b["source"], "csv")
            self.assertEqual(len(b["problems"]), 3)
            path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
            page = open(path).read()
            self.assertIn("Your finished bets", page)
            self.assertIn("don&#x27;t know the city", page)

    def test_open_bet_by_ticker(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            t = db.q("""SELECT ticker FROM market_snapshots WHERE market_date=? LIMIT 1""",
                     ("2026-11-20",))[0]["ticker"]
            p = write(os.path.join(d, "bets.csv"),
                      "day,city,range,side,price,contracts,fees,sold_price,ticker,note\n"
                      f",,,no,0.62,4,,,{t.lower()},by ticker\n"
                      ",,,no,62,4,,,KX/../portfolio,\n")
            grade_bets(db, kalshi, cfg, NOW, d, bets_path=p)
            rows = {r["line"]: r for r in db.q("SELECT * FROM bet_results")}
            self.assertEqual(rows[2]["status"], "open")
            self.assertEqual(rows[2]["ticker"], t)
            self.assertIn("doesn't look like a Kalshi ticker", rows[3]["problem"])

    def test_kalshi_export_needs_mapping(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            t = db.q("SELECT ticker FROM settlements LIMIT 1")[0]["ticker"]
            write(os.path.join(d, "export.csv"), "Market,Dir,Px,Qty,Kind\n"
                  f"{t},yes,0.40,3,Buy\n{t},yes,0.50,3,Sell\n")
            empty = os.path.join(d, "none.csv")
            cfg2 = dict(cfg, bets={"kalshi_export": {"file": "export.csv", "columns": {}}})
            grade_bets(db, kalshi, cfg2, NOW, d, bets_path=empty)
            self.assertIn("fill in the column names", summary(db)["problems"][0])
            cfg3 = dict(cfg, bets={"kalshi_export": {"file": "export.csv", "columns": {
                "ticker": "Market", "side": "Direction", "price": "Px", "contracts": "Qty"}}})
            grade_bets(db, kalshi, cfg3, NOW, d, bets_path=empty)
            self.assertIn("Direction not found", summary(db)["problems"][0])
            cfg4 = dict(cfg, bets={"kalshi_export": {
                "file": "export.csv",
                "columns": {"ticker": "Market", "side": "Dir", "price": "Px", "contracts": "Qty"},
                "only_rows_where": {"column": "Kind", "equals": "buy"}}})
            grade_bets(db, kalshi, cfg4, NOW, d, bets_path=empty)
            rows = db.q("SELECT * FROM bet_results")
            self.assertEqual(len(rows), 1)
            self.assertIn(rows[0]["status"], ("won", "lost"))
            self.assertEqual(rows[0]["source"], "Kalshi export")


class FakeAccount:
    def __init__(self, settlements, fills):
        self._s, self._f = settlements, fills

    def settlements(self, since):
        return self._s

    def fills(self, since):
        return self._f


class Account(unittest.TestCase):
    def test_account_rows(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            settled = db.q("SELECT ticker, result FROM settlements LIMIT 1")[0]
            open_t = db.q("""SELECT ticker FROM market_snapshots WHERE market_date='2026-11-20' LIMIT 1""")[0]["ticker"]
            acct = FakeAccount(
                [{"ticker": settled["ticker"], "market_result": settled["result"], "yes_count_fp": "10.00",
                  "no_count_fp": "0.00", "yes_total_cost_dollars": "3.0000", "no_total_cost_dollars": "0.0000",
                  "revenue": 1000 if settled["result"] == "yes" else 0, "fee_cost": "0.1500"}],
                [{"ticker": open_t, "outcome_side": "no", "action": "buy", "count_fp": "4.00",
                  "no_price_dollars": "0.6200", "yes_price_dollars": "0.3800", "fee_cost": "0.0700"},
                 {"ticker": settled["ticker"], "outcome_side": "yes", "action": "buy", "count_fp": "10.00",
                  "yes_price_dollars": "0.3000", "no_price_dollars": "0.7000", "fee_cost": "0.1500"}])
            res = grade_bets(db, kalshi, cfg, NOW, d, account=acct)
            self.assertEqual(res["source"], "account")
            rows = {r["ticker"]: r for r in db.q("SELECT * FROM bet_results")}
            self.assertEqual(len(rows), 2)  # the settled market's fill isn't counted twice
            s = rows[settled["ticker"]]
            won = settled["result"] == "yes"
            self.assertEqual(s["status"], "won" if won else "lost")
            self.assertAlmostEqual(s["pnl"], (10 if won else 0) - 3.0 - 0.15)
            self.assertAlmostEqual(s["price"], 0.30)
            o = rows[open_t]
            self.assertEqual((o["status"], o["side"], o["contracts"]), ("open", "no", 4))
            self.assertEqual(summary(db)["source"], "account")

    def test_account_profit_counts_sales_and_older_trades(self):
        """Kalshi's settlement cost includes contracts you'd already sold; profit
        has to come from the fills. Mirrors trading in and out before settlement."""
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)

            def fill(t, outcome, n, yes_price, fee, when):
                return {"ticker": t, "outcome_side": outcome, "book_side": "bid" if outcome == "yes" else "ask",
                        "count_fp": f"{n:.2f}", "yes_price_dollars": f"{yes_price:.4f}",
                        "no_price_dollars": f"{1 - yes_price:.4f}", "fee_cost": f"{fee:.4f}",
                        "created_time": when}

            def settle(t, result, yes_n, no_n, cost, revenue_cents, when="2026-11-18T23:00:00Z"):
                return {"ticker": t, "market_result": result, "yes_count_fp": f"{yes_n:.2f}",
                        "no_count_fp": f"{no_n:.2f}", "yes_total_cost_dollars": f"{cost:.4f}",
                        "no_total_cost_dollars": "0.0000", "revenue": revenue_cents, "fee_cost": "0.0000",
                        "settled_time": when}

            fills = [
                # A: buy 10 Yes at 40c, sell 6 at 70c (a fill toward No at Yes price 70c), keep 4; Yes wins.
                fill("KXNFLGAME-26NOV16BUFKC-KC", "yes", 10, 0.40, 0.17, "2026-11-16T18:00:00Z"),
                fill("KXNFLGAME-26NOV16BUFKC-KC", "no", 6, 0.70, 0.13, "2026-11-16T20:00:00Z"),
                # B: buy 5 No at 80c (Yes price 20c), sell all 5 at 90c (Yes price 10c); market later settles.
                fill("KXNBAGAME-26NOV17LALBOS-LAL", "no", 5, 0.20, 0.06, "2026-11-17T23:00:00Z"),
                fill("KXNBAGAME-26NOV17LALBOS-LAL", "yes", 5, 0.10, 0.04, "2026-11-18T01:00:00Z"),
                # C: a year-end market still open.
                fill("KXFEDDECISION-26DEC31-H0", "yes", 3, 0.55, 0.05, "2026-11-19T15:00:00Z"),
                # D: an older-style fill with only side/action.
                {"ticker": "KXNHLGAME-26NOV18NYRBOS-NYR", "side": "no", "action": "buy", "count_fp": "2.00",
                 "yes_price_dollars": "0.3000", "no_price_dollars": "0.7000", "fee_cost": "0.0300",
                 "created_time": "2026-11-18T22:00:00Z"},
            ]
            settlements = [
                settle("KXNFLGAME-26NOV16BUFKC-KC", "yes", 4, 0, 4.00, 400, "2026-11-17T05:00:00Z"),
                settle("KXNBAGAME-26NOV17LALBOS-LAL", "no", 0, 0, 0.0, 0),
                settle("KXNHLGAME-26NOV18NYRBOS-NYR", "yes", 0, 2, 1.40, 0),
                # E: settled, but its buys are older than the app can read.
                settle("KXMLBGAME-26OCT01NYYBOS-NYY", "yes", 7, 0, 3.50, 700),
            ]
            grade_bets(db, kalshi, cfg, NOW, d, account=FakeAccount(settlements, fills))
            rows = {r["ticker"]: r for r in db.q("SELECT * FROM bet_results")}
            a = rows["KXNFLGAME-26NOV16BUFKC-KC"]
            # -4.00 + 4.20 - 0.30 fees + 4 x $1
            self.assertEqual((a["status"], a["side"], a["contracts"]), ("won", "yes", 4))
            self.assertAlmostEqual(a["pnl"], 3.90)
            self.assertEqual(a["day"], "2026-11-17")
            b = rows["KXNBAGAME-26NOV17LALBOS-LAL"]
            # paid 5 x 80c, got 5 x 90c back, 10c fees
            self.assertEqual((b["status"], b["side"]), ("sold", "no"))
            self.assertAlmostEqual(b["pnl"], 0.40)
            self.assertAlmostEqual(b["price"], 0.80)
            self.assertAlmostEqual(b["sold_price"], 0.90)
            c = rows["KXFEDDECISION-26DEC31-H0"]
            self.assertEqual((c["status"], c["day"]), ("open", "2026-11-19"))
            dd = rows["KXNHLGAME-26NOV18NYRBOS-NYR"]
            self.assertEqual((dd["status"], dd["side"]), ("lost", "no"))
            self.assertAlmostEqual(dd["pnl"], -1.43)
            self.assertEqual(rows["KXMLBGAME-26OCT01NYYBOS-NYY"]["status"], "partial")
            sm = summary(db)
            self.assertEqual((sm["all"]["n"], sm["partial"], sm["open"]), (3, 1, 1))
            self.assertAlmostEqual(sm["all"]["pnl"], 3.90 + 0.40 - 1.43)
            # newest activity first, so year-end markets don't float to the top
            self.assertEqual([r["ticker"] for r in sm["rows"]][0], "KXFEDDECISION-26DEC31-H0")

    def test_falls_back_to_csv_without_a_working_key(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            write(os.path.join(d, "bets.csv"), "day,city,range,side,price,contracts\n")
            secret = "-----BEGIN PRIVATE KEY-----\nNOTAREALKEYdoNotEcho\n-----END PRIVATE KEY-----"
            grade_bets(db, kalshi, cfg, NOW, d, environ={})
            self.assertEqual(summary(db)["source"], "csv")
            grade_bets(db, kalshi, cfg, NOW, d,
                       environ={"KALSHI_API_KEY_ID": "abc", "KALSHI_PRIVATE_KEY": secret})
            b = summary(db)
            self.assertEqual(b["source"], "csv")
            text = " ".join(b["problems"])
            self.assertIn("couldn't read KALSHI_PRIVATE_KEY", text)
            self.assertNotIn("NOTAREALKEY", text)


class Signing(unittest.TestCase):
    class Capture:
        def __init__(self):
            self.calls = []

        def get_json(self, url, params=None, headers=None):
            self.calls.append((url, params, headers))
            return {"fills": [], "settlements": [], "cursor": ""}

    def _pem(self, key):
        from cryptography.hazmat.primitives import serialization
        return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode()

    def _check(self, key, verify):
        http = self.Capture()
        acct = kalshi_account.KalshiAccount(
            http, ["https://api.elections.kalshi.com/trade-api/v2"],
            {"KALSHI_API_KEY_ID": "key-id", "KALSHI_PRIVATE_KEY": self._pem(key)})
        acct.fills(0)
        url, params, h = http.calls[0]
        self.assertTrue(url.endswith("/trade-api/v2/portfolio/fills"))
        self.assertEqual(h["KALSHI-ACCESS-KEY"], "key-id")
        msg = (h["KALSHI-ACCESS-TIMESTAMP"] + "GET/trade-api/v2/portfolio/fills").encode()
        verify(base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"]), msg)  # raises if wrong
        for path in ("/portfolio/orders/abc", "/portfolio/orders/batched", "/portfolio/balance"):
            with self.assertRaises(ValueError):
                acct.get(path)  # anything that could touch an order is refused
        http.calls.clear()
        acct.resting_orders()
        url, params, h = http.calls[0]
        self.assertTrue(url.endswith("/trade-api/v2/portfolio/orders"))
        self.assertEqual(params.get("status"), "resting")
        msg = (h["KALSHI-ACCESS-TIMESTAMP"] + "GET/trade-api/v2/portfolio/orders").encode()
        verify(base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"]), msg)

    def test_ed25519(self):
        from cryptography.hazmat.primitives.asymmetric import ed25519
        k = ed25519.Ed25519PrivateKey.generate()
        self._check(k, lambda sig, msg: k.public_key().verify(sig, msg))

    def test_rsa_pss(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._check(k, lambda sig, msg: k.public_key().verify(
            sig, msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256()))

    def test_no_order_code_anywhere(self):
        """The app has no way to place, change or cancel a bet."""
        for folder, _, files in os.walk(os.path.join(ROOT, "kweather")):
            for name in files:
                if not name.endswith(".py"):
                    continue
                src = open(os.path.join(folder, name)).read().lower()
                if name == "kalshi_account.py":
                    # The one read-only list of waiting orders (GET only) is allowed here.
                    src = src.replace('"/portfolio/orders"', "")
                for bad in (".post(", ".put(", ".delete(", ".patch(", "/orders", "create_order",
                            "cancel_order", "batch_create", "amend", "decrease"):
                    self.assertNotIn(bad, src, f"{name} contains {bad}")


if __name__ == "__main__":
    unittest.main()


class BetKinds(unittest.TestCase):
    def test_sorting_by_ticker(self):
        from kweather.bet_types import bet_type
        self.assertEqual(bet_type("KXMVENFLMULTIGAMEEXTENDED-S2026ABC-123"), "combo")
        self.assertEqual(bet_type("KXHIGHNY-26NOV20-B54.5"), "weather")
        self.assertEqual(bet_type("KXNFLGAME-26NOV23KCBUF-KC"), "sports")
        self.assertEqual(bet_type("KXFEDDECISION-26DEC-H0"), "other")

    def test_category_wins_but_combo_stays_combo(self):
        from kweather.bet_types import bet_type

        class Info:
            failed = 0

            def category(self, s):
                return {"KXODDTICKER": "Sports", "KXMVESPORTS": "Sports"}.get(s)
        self.assertEqual(bet_type("KXODDTICKER-26NOV20-X", Info()), "sports")
        self.assertEqual(bet_type("KXMVESPORTS-S1-1", Info()), "combo")

    def test_breakdown_totals(self):
        import json
        from kweather.bet_types import breakdown, print_breakdown
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            rows = [("a", "KXMVENBA-S1-1", "won", 0.2, 10, 0.1, 7.9),
                    ("b", "KXMVENBA-S1-2", "lost", 0.3, 10, 0.1, -3.1),
                    ("c", "KXNBAGAME-26NOV20LALBOS-LAL", "sold", 0.5, 4, 0.05, 0.4),
                    ("d", "KXHIGHNY-26NOV20-B54.5", "open", 0.4, 1, 0.0, None)]
            for k, t, st, pr, n, fee, pnl in rows:
                db.x("INSERT INTO bet_results (key, ticker, status, price, contracts, fees, pnl) "
                     "VALUES (?,?,?,?,?,?,?)", (k, t, st, pr, n, fee, pnl))
            db.commit()
            b = breakdown(db)
            json.dumps(b)  # stored in the run notes, so it must be plain JSON
            c = b["kinds"]["combo"]
            self.assertEqual((c["n"], c["won"], c["lost"], c["staked"], c["pnl"]), (2, 1, 1, 5.0, 4.8))
            s = b["kinds"]["sports"]
            self.assertEqual((s["n"], s["sold"], s["up"]), (1, 1, 1))
            self.assertEqual(b["kinds"]["weather"]["n"], 0)  # open bets aren't counted
            print_breakdown(b)
