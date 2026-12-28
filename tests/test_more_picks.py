"""Checks for likely small-gain bets, open-bet sell or hold calls, and the
college leagues in the settings."""
import os
import tempfile
import unittest

from kweather.config import load_config
from kweather.digest import sell_advice
from kweather.flag import evaluate
from kweather.storage import DB

CFG = {"paper_stake": 10, "fee_rate": 0.07, "min_price_cents": 3, "max_price_cents": 97,
       "min_ev_cents": 5, "min_contracts_available": 20,
       "likely": {"enabled": True, "min_prob": 0.8, "min_ev_cents": 1.5, "max_price_cents": 97,
                  "max_trusted_prob": 0.97}}


def market(yes_ask, no_ask, size=100):
    return {"yes_ask": yes_ask, "no_ask": no_ask, "yes_ask_size": size, "no_ask_size": size, "label": "x"}


def side(evs, s):
    return next(e for e in evs if e["side"] == s)


class Likely(unittest.TestCase):
    def test_small_sure_gain_is_listed_apart(self):
        # 93% to win, sold at 90c: about 2.5c after the fee, under the 5c pick bar.
        e = side(evaluate(market(0.90, 0.12), 0.93, {"fresh": True}, CFG, describe_fn=lambda *a: "r"), "yes")
        self.assertEqual(e["flagged"], 2)
        self.assertGreater(e["ev_cents"], 1.5)

    def test_big_gain_is_still_a_pick(self):
        e = side(evaluate(market(0.80, 0.22), 0.95, {"fresh": True}, CFG, describe_fn=lambda *a: "r"), "yes")
        self.assertEqual(e["flagged"], 1)

    def test_near_certain_odds_are_not_trusted(self):
        # The app says 99.9%, but the gain is counted as if it were 97%: at 96c that's nothing left.
        e = side(evaluate(market(0.96, 0.05), 0.999, {"fresh": True}, CFG, describe_fn=lambda *a: "r"), "yes")
        self.assertEqual(e["flagged"], 0)

    def test_off_for_combos_and_when_disabled(self):
        e = side(evaluate(market(0.90, 0.12), 0.93, {"fresh": True}, CFG, describe_fn=lambda *a: "r",
                          likely=False), "yes")
        self.assertEqual(e["flagged"], 0)
        off = dict(CFG, likely=dict(CFG["likely"], enabled=False))
        e = side(evaluate(market(0.90, 0.12), 0.93, {"fresh": True}, off, describe_fn=lambda *a: "r"), "yes")
        self.assertEqual(e["flagged"], 0)

    def test_stale_odds_never_count(self):
        e = side(evaluate(market(0.90, 0.12), 0.93, {"fresh": False}, CFG, describe_fn=lambda *a: "r"), "yes")
        self.assertEqual(e["flagged"], 0)


class SellOrHold(unittest.TestCase):
    def advice(self, prob, bid, ev_side="yes", paid=0.40):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            if prob is not None:
                db.x("""INSERT INTO evaluations (run_id, category, ticker, side, prob) VALUES (1,'sports','T',?,?)""",
                     (ev_side, prob))
            rows = [{"status": "open", "ticker": "T", "side": "yes", "contracts": 10, "price": paid,
                     "bid_now": bid}]
            return sell_advice(db, 1, rows, load_config())["T"]

    def test_sell_when_kalshi_pays_more_than_it_is_worth(self):
        a = self.advice(0.55, 0.70)
        self.assertEqual(a["call"], "sell")
        self.assertGreater(a["gain"], 2.5)  # bought at 40c, sells at 70c less the fee, 10 contracts

    def test_hold_when_worth_more(self):
        self.assertEqual(self.advice(0.80, 0.60)["call"], "hold")

    def test_close_call(self):
        self.assertEqual(self.advice(0.68, 0.70, paid=0.65)["call"], "even")

    def test_near_sure_says_hold_even_if_the_app_is_lower(self):
        # Kalshi's buyers pay 95c (the game is nearly won); the app's pre-game 85% is stale.
        a = self.advice(0.85, 0.95)
        self.assertEqual((a["call"], a["why"]), ("hold", "near_sure"))

    def test_far_from_kalshi_goes_by_kalshi_not_sell(self):
        # The app says 40% but buyers pay 70c: it's likely missing the score, so no Sell.
        a = self.advice(0.40, 0.70, paid=0.65)
        self.assertEqual((a["call"], a["why"]), ("even", "stale"))

    def test_take_profit_when_well_up_and_still_swingy(self):
        a = self.advice(0.66, 0.65, paid=0.35)
        self.assertEqual((a["call"], a["why"]), ("take", "take_profit"))
        self.assertGreater(a["gain"], 2.5)

    def test_no_take_profit_when_the_app_sees_real_value_in_holding(self):
        self.assertEqual(self.advice(0.80, 0.65, paid=0.35)["call"], "hold")

    def test_take_profit_works_without_an_app_price(self):
        self.assertEqual(self.advice(None, 0.60, paid=0.30)["call"], "take")

    def test_uses_the_other_side_when_only_that_was_priced(self):
        self.assertEqual(self.advice(0.20, 0.70, ev_side="no")["call"], "hold")  # Yes worth 80%

    def test_no_call_without_a_price_from_the_app(self):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            rows = [{"status": "open", "ticker": "T", "side": "yes", "contracts": 10, "price": 0.4,
                     "bid_now": 0.5}]
            a = sell_advice(db, 1, rows, load_config())["T"]
            self.assertIsNone(a["call"])
            self.assertIsNotNone(a["gain"])


class Settings(unittest.TestCase):
    def test_college_leagues_are_on(self):
        names = {l["name"]: l for l in load_config()["sports"]["leagues"] if l.get("enabled")}
        self.assertIn("College football", names)
        self.assertIn("College basketball", names)
        self.assertEqual(names["College basketball"]["odds_sport"], "basketball_ncaab")
        self.assertEqual(names["Women's college basketball"]["kalshi_series"], "KXNCAAWBGAME")
        self.assertEqual(names["NHL"]["odds_sport"], "icehockey_nhl")

    def test_odds_credits_fit_the_free_plan(self):
        import math
        sc = load_config()["sports"]
        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        run_hours = 20   # runs happen 6 AM to 1 AM Eastern
        month = 0.0
        for lg in [l for l in sc["leagues"] if l.get("enabled")]:
            by_day = lg.get("odds_by_day")
            if not by_day:   # every day, all day: the worst case
                month += 31 * 24 / float(lg.get("odds_every_hours", sc["odds_every_hours"]))
                continue
            per = [math.ceil(run_hours / by_day[d]) if d in by_day else 0 for d in days]
            # The busiest 31 days (5 of three weekdays), plus one extra game day a month
            # (Black Friday in November, Christmas in December).
            worst = max(sum(per[(start + i) % 7] for i in range(31)) for start in range(7))
            month += worst + math.ceil(run_hours / lg["game_day_every_hours"])
        self.assertLessEqual(month, 500)


if __name__ == "__main__":
    unittest.main()


class PageOrder(unittest.TestCase):
    def test_picks_by_day_soonest_game_then_chance_then_record(self):
        import re
        import subprocess, sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        subprocess.run([sys.executable, os.path.join(root, "run.py"), "demo"], cwd=root,
                       check=True, capture_output=True)
        page = open(os.path.join(root, "output", "demo.html")).read()
        a, c = page.index("id='picks'"), page.index("id='record'")
        self.assertLess(page.index("id='mine'"), c)
        self.assertNotIn("data-tab='combos'", page)   # Dec 15: combos are a part of Picks now
        self.assertIn("Did the likely ones win?", page)
        self.assertIn("Your real money first", page)
        self.assertIn("Practice only: logged and graded at 1 share, nothing to buy", page)  # Dec 27 (her yes to design fix 6): one practice list, by Record's names
        self.assertIn("class='tabs'", page)
        self.assertIn("/api/prices", page)
        days = page[a:page.index("id='mine'")].split("<div class='day")[1:]
        self.assertTrue(days)
        # Days run soonest first. The demo's games are always tomorrow, so a Today group
        # shows only when that day's made-up weather turns up a pick.
        heads = [d[:300] for d in days]
        self.assertTrue("Today" in heads[0] or "Tomorrow" in heads[0], heads[0])
        self.assertFalse(any("Today" in h for h in heads[1:]))
        for day in days:
            # Each day has the three lists (Bet now, You have, Skipped); some can be empty.
            groups = day.split("<div class='sortable ")[1:]
            self.assertEqual(len(groups), 3)
            self.assertTrue([g for g in groups if "data-prob=" in g])
            for grp in groups:
                # Soonest game first, then the app's highest chance; no start time (weather) last.
                keys = [(int(s) if s else float("inf"), -float(p)) for p, s in
                        re.findall(r"data-prob='([\d.]+)'.*?data-start='(\d*)'", grp)]
                self.assertEqual(keys, sorted(keys))
        self.assertIn("data-seg='picks'", page)
        self.assertIn("How this works", page)
        self.assertNotIn("id='more'", page)        # the More tab is gone
        self.assertNotIn("Almost picks", page)
        self.assertIn("Is the math honest?", page)
        self.assertIn("Experiments", page)


class MyBets(unittest.TestCase):
    def positions(self, rows, orders=()):
        from kweather.digest import my_positions
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            for i, (t, s, price, n, status) in enumerate(rows):
                db.x("INSERT INTO bet_results (key, ticker, side, price, contracts, status) VALUES (?,?,?,?,?,?)",
                     (f"k{i}", t, s, price, n, status))
            for t, s, action, price, left in orders:
                db.x("INSERT INTO waiting_orders (ticker, title, side, action, price, remaining) VALUES (?,?,?,?,?,?)",
                     (t, "x", s, action, price, left))
            return my_positions(db)

    def test_order_still_waiting_counts_as_bet(self):
        from kweather.digest import _mine_note
        mine = self.positions([], [("T1", "no", "buy", 0.80, 5), ("T2", "yes", "sell", 0.5, 2)])
        note = _mine_note("T1", "no", mine)
        self.assertIn("You bet this: order waiting to fill", note)
        self.assertIn("5 at 80", note)
        self.assertEqual(_mine_note("T2", "yes", mine), "")          # a sell order isn't a new bet
        self.assertIn("other side", _mine_note("T1", "yes", mine))

    def test_part_filled_shows_both(self):
        from kweather.digest import _mine_note
        mine = self.positions([("T1", "no", 0.80, 2, "open")], [("T1", "no", "buy", 0.80, 3)])
        note = _mine_note("T1", "no", mine)
        self.assertIn("2 at 80", note)
        self.assertIn("3 more waiting to fill", note)

    def test_open_bet_is_marked_with_size_and_price(self):
        from kweather.digest import _mine_note
        mine = self.positions([("T1", "no", 0.40, 3, "open"), ("T1", "no", 0.60, 1, "open")])
        note = _mine_note("T1", "no", mine)
        self.assertIn("You bet this", note)
        self.assertIn("4 at 45", note)
        self.assertNotIn(" at ", _mine_note("T1", "no", mine, short=True))

    def test_sold_other_side_and_none(self):
        from kweather.digest import _mine_note
        mine = self.positions([("T1", "yes", 0.40, 3, "sold"), ("T2", "yes", 0.30, 2, "open")])
        self.assertIn("sold or settled", _mine_note("T1", "yes", mine))
        self.assertIn("other side (YES)", _mine_note("T2", "no", mine))
        self.assertEqual(_mine_note("T3", "yes", mine), "")
        self.assertEqual(_mine_note("T1", "yes", {}), "")

    def test_page_marks_a_pick_you_hold(self):
        from datetime import datetime, timezone
        from kweather.demo import FakeHttp
        from kweather.digest import write_digest
        from kweather.pipeline import Updater
        cfg = load_config()
        cities = [dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]]
        cfg = dict(cfg, cities=cities)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
            Updater(cfg, FakeHttp(now, cities), db, now_utc=now).run()
            p = db.q("SELECT ticker, side FROM evaluations WHERE flagged=1 LIMIT 1")[0]
            db.x("INSERT INTO bet_results (key, ticker, side, price, contracts, status) VALUES ('k',?,?,0.4,5,'open')",
                 (p["ticker"], p["side"]))
            db.commit()
            path, _ = write_digest(db, cfg, os.path.join(d, "p.html"))
            self.assertIn("✓ You bet this · 5 at 40", open(path).read())

    def test_a_shown_pick_stays_on_the_list_when_it_drops(self):
        from datetime import datetime, timezone
        from kweather.demo import FakeHttp
        from kweather.digest import write_digest
        from kweather.pipeline import Updater
        cfg = load_config()
        cities = [dict(c, enabled=c["name"] in ("New York", "Chicago")) for c in cfg["cities"]]
        cfg = dict(cfg, cities=cities, picks=dict(cfg["picks"], hidden_kinds=["props-yes"]))  # demo picks are weather
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
            Updater(cfg, FakeHttp(now, cities), db, now_utc=now).run()
            rid = db.q("SELECT MAX(id) id FROM runs")[0]["id"]
            mine = db.q("SELECT ticker, side FROM evaluations WHERE run_id=? AND flagged=1 LIMIT 1", (rid,))[0]
            # Another pick shown in an earlier run that this run no longer flags.
            other = db.q("""SELECT * FROM evaluations WHERE run_id=? AND flagged=0 AND price>0
                            AND ev_cents IS NOT NULL AND ticker<>? LIMIT 1""", (rid, mine["ticker"]))[0]
            db.x("""INSERT INTO picks (created_at, run_id, category, city, ticker, event_ticker, market_date,
                    label, side, prob, price, fee, ev_cents, contracts_available, stake)
                    VALUES ('2026-11-20T12:00:00+00:00',?,?,?,?,?,?,?,?,?,?,?,?,?,10)""",
                 (rid, other["category"], other["city"], other["ticker"], other["event_ticker"],
                  other["market_date"], other["label"], other["side"], other["prob"], other["price"],
                  other["fee"], 9.0, 50))
            flagged = [mine, other]
            db.x("INSERT INTO bet_results (key, ticker, side, price, contracts, status, followed_pick) "
                 "VALUES ('k',?,?,0.4,3,'open',1)", (mine["ticker"], mine["side"]))
            db.x("INSERT INTO bet_results (key, ticker, side, price, contracts, status, followed_pick) "
                 "VALUES ('k2','KXOTHER-1','yes',0.3,1,'open',0)")
            # Still ahead of the price, but too few contracts left to add more.
            db.x("UPDATE evaluations SET flagged=0, ev_cents=3.9, contracts_available=17, "
                 "skip_reason='expected gain 3.9¢ is under 8.0¢' WHERE run_id=? AND ticker=? AND side=?",
                 (rid, mine["ticker"], mine["side"]))
            # A pick you never bet whose edge is gone stays on the list too.
            db.x("UPDATE evaluations SET flagged=0, ev_cents=-2.0, skip_reason='expected gain -2.0¢ is under 8.0¢' "
                 "WHERE run_id=? AND ticker=? AND side=?", (rid, other["ticker"], other["side"]))
            db.commit()
            path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
            page = open(path).read()
            got = {(r["ticker"], r["side"]): r["held"] for r in g["earlier"]}
            self.assertEqual(got, {(mine["ticker"], mine["side"]): True, (other["ticker"], other["side"]): False})
            # The pick you bet sits under You have; the dropped one you never bet under Missed.
            def group_of(r):
                at = page.index(f"data-tk='{r['ticker']}' data-side='{r['side']}'")
                return page[:at].rsplit("data-pane='picks:", 1)[1].split("'")[0]
            self.assertEqual(group_of(mine), "have")
            self.assertEqual(group_of(other), "skip")
            self.assertIn("data-sort='chance'", page)
            # The one you have says so plainly; the dropped one you never bet is folded under Skip these.
            self.assertIn("Don&#x27;t buy more", page)
            self.assertIn("You have this. It left Bet now", page)
            self.assertIn("it needs 8¢", page)   # Dec 28: the reason the update saved, not a guess
            self.assertIn("flag-stop'>Don&#x27;t buy now<", page)
            self.assertIn("no longer beats the price", page)
            self.assertNotIn("Hold, don", page)
            self.assertNotIn("Edge gone", page)
            self.assertIn("✓ You bet this · 3 at 40", page)
            # Open bets say which came from an app pick and which were your own.
            self.assertIn("From app pick", page)
            self.assertIn("tag-own'>Your own<", page)
            # Both stay in the app's record, once each, at the price first shown.
            for r in flagged:
                self.assertEqual(db.q("SELECT COUNT(*) n FROM picks WHERE ticker=? AND side=?",
                                      (r["ticker"], r["side"]))[0]["n"], 1)
