"""Dec 16 (her "2 - option 1. And yes build the rest"): football kinds count their last 6 NFL game
weeks, no "See all" style folds come back, plain thin-day names, and four new practice tests."""
import sqlite3
import unittest
from datetime import date

from kweather import kind_tests as kt
from kweather import learning as L
from kweather.page_check import text_problems


def fb(day, ticker="KXNFLRSHYDS-26DEC21X-Y-50"):
    return {"ticker": ticker, "market_date": day, "created_at": day + "T12:00:00+00:00"}


class FootballWeeks(unittest.TestCase):
    def test_week_starts_tuesday(self):
        self.assertEqual(L.week_of("2026-12-21"), "2026-12-15")   # Monday night belongs to the week before
        self.assertEqual(L.week_of("2026-12-22"), "2026-12-22")   # Tuesday starts a new week
        self.assertEqual(L.week_of(date(2026, 12, 20)), "2026-12-15")

    def test_only_all_football_kinds_are_weekly(self):
        self.assertTrue(L.is_weekly([fb("2026-12-14"), fb("2026-12-20", "KXNCAAFGAME-26DEC20A-B")]))
        self.assertFalse(L.is_weekly([fb("2026-12-14"), fb("2026-12-14", "KXNBAPTS-26DEC14A-B-20")]))
        self.assertFalse(L.is_weekly([]))

    def test_window_keeps_last_six_game_weeks(self):
        days = ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14"]
        rows = [fb(d) for d in days]
        weeks = L.football_weeks(rows)
        keep, weekly = L._window(rows, "2099-01-01", weeks)
        self.assertTrue(weekly)
        self.assertEqual([r["market_date"] for r in keep], days[1:])   # the oldest week falls out

    def test_weeks_with_no_games_dont_count(self):
        rows = [fb("2026-11-02"), fb("2026-11-30")]   # three empty weeks in between
        weeks = L.football_weeks(rows)
        self.assertEqual(L.weeks_tracked("2026-11-02", weeks), 2)

    def test_pace_in_game_weeks(self):
        rows = [fb("2026-11-09")] * 2 + [fb("2026-11-16")] * 3 + [fb("2026-11-23")] * 1 + \
               [fb("2026-11-30")] * 1 + [fb("2026-12-07")] * 1 + [fb("2026-12-14")] * 4
        weeks = L.football_weeks(rows)
        p = L.weekly_pace(rows, weeks, date(2026, 12, 16))   # the Dec 15 week is under way
        self.assertEqual(p["add7"], 4)    # the Dec 8 week (its games on the 14th) is the last finished one
        self.assertEqual(p["drop7"], 2)   # the oldest of 6 weeks leaves next
        self.assertEqual(p["next"], len(rows) - 2 + 4)
        self.assertTrue(p["weekly"])

    def test_rule_needs_three_game_weeks(self):
        st = {"n": 120, "pnl": 1.0}
        self.assertEqual(L.rule_label(st, True, 2, L.WEEKLY_RULE_WEEKS), "Too new to judge")
        self.assertEqual(L.rule_label(st, True, 3, L.WEEKLY_RULE_WEEKS), "Ahead")
        self.assertEqual(L.bar_fill(50, 3, 3), 0.5)


class Wording(unittest.TestCase):
    def test_see_all_folds_fail_the_check(self):
        for bad in ("<summary>See all 40</summary>", "<summary class='x'>Show 12 older</summary>",
                    "<summary>14 more kinds</summary>", "<summary>See more</summary>"):
            self.assertTrue(any("fold hides" in p for p in text_problems(f"<div>{bad}</div>")), bad)
        self.assertFalse(text_problems("<p>See all your results in Record.</p>"
                                       "<summary>Settles after next week · 2</summary>"))

    def test_old_names_fail_the_check(self):
        for bad in ("Full picks (8¢+ expected gain)", "Smaller bets on thin days", "Paused smaller-bet types",
                    "That's less than a full pick needs", "1 share only, or skip it."):
            self.assertTrue(text_problems(f"<p>{bad}</p>"), bad)

    def test_saved_reasons_read_in_new_words(self):
        from kweather.digest import _reason_words
        from kweather.topup import reason
        old = ("Smaller bet. The app gives this 61% to win; Kalshi sells it at 55¢. After the 1.7¢ fee that's "
               "about 4.0¢ expected a share. That's less than a full pick needs, so it's only here because the "
               "day is thin. Keep it small.")
        new = _reason_words(old)
        self.assertEqual(new, reason(0.61, 0.55, 0.017, 4.0))
        self.assertFalse(text_problems(f"<p>{new}</p>"))

    def test_paused_group_name(self):
        self.assertEqual(L.PAUSED, "Thin-day picks the app paused for losing")
        self.assertFalse(hasattr(L, "TIER_NAMES"))   # Dec 17: thin-day picks count under their own kind


    def test_kind_line_never_says_zero_cents(self):
        from kweather.digest import kind_record_words
        st = {"name": "NFL rushing Yes", "n": 40, "won": 30, "avg_cents": -0.03, "label": "Too new to judge",
              "weekly": True}
        w = kind_record_words(st)
        self.assertIn("(NFL rushing Yes, last 6 game weeks): won 30 of 40, even so far.", w)
        self.assertFalse(text_problems(f"<p>{w}</p>"))


class KindTests(unittest.TestCase):
    def test_weather_verdict(self):
        g = {"indoor": 0}
        rough = {"wind_mph": 18, "precip_in": 0, "snow_in": 0}
        calm = {"wind_mph": 6, "precip_in": 0.02, "snow_in": 0}
        self.assertEqual(kt.weather_verdict("yes", g, rough, True), "against")
        self.assertEqual(kt.weather_verdict("no", g, rough, True), "with")
        self.assertEqual(kt.weather_verdict("yes", g, calm, True), "calm")
        self.assertEqual(kt.weather_verdict("yes", {"indoor": 1}, None, True), "dome")
        self.assertEqual(kt.weather_verdict("yes", g, None, False), "dome")
        self.assertIsNone(kt.weather_verdict("yes", g, None, True))   # forecast not read yet

    def test_spread_verdict(self):
        self.assertEqual(kt.spread_verdict(-6.5), "favored")
        self.assertEqual(kt.spread_verdict(2.5), "close")
        self.assertEqual(kt.spread_verdict(3.0), "underdog")

    def test_other_side_money(self):
        from kweather.fees import fee_per_contract
        f = fee_per_contract(0.30, 1)
        self.assertAlmostEqual(kt.other_side_pnl("lost", 0.30), round(0.70 - f, 4))   # the app's side lost
        self.assertAlmostEqual(kt.other_side_pnl("won", 0.30), round(-(0.30 + f), 4))

    def test_polymarket_winner_chance(self):
        events = [{"slug": "nba-was-bos-2026-12-16", "markets": [
            {"sportsMarketType": "moneyline", "outcomes": "[\"Wizards\", \"Celtics\"]", "bestBid": 0.17,
             "bestAsk": 0.18, "slug": "nba-was-bos-2026-12-16"},
            {"sportsMarketType": "points", "question": "X: Points O/U 20.5", "line": 20.5}]}]
        games = kt.poly_games(events)
        self.assertEqual(len(games), 1)
        bos = kt.winner_chance("KXNBAGAME-26DEC16WASBOS-BOS", "yes", games)
        self.assertAlmostEqual(bos, 0.825)
        self.assertAlmostEqual(kt.winner_chance("KXNBAGAME-26DEC16WASBOS-WAS", "no", games), 0.825)
        self.assertIsNone(kt.winner_chance("KXNBAGAME-26DEC17WASBOS-BOS", "yes", games))   # other day
        self.assertEqual(kt.poly_verdict(bos, 0.80, 0.01), "beats")
        self.assertEqual(kt.poly_verdict(bos, 0.82, 0.01), "under")
        thin = [dict(games[0], bid=0.10, ask=0.40)]
        self.assertEqual(kt.winner_chance("KXNBAGAME-26DEC16WASBOS-BOS", "yes", thin), "thin")

    def test_stats_split_and_other_side(self):
        db = _Db()
        db.x("CREATE TABLE picks (ticker TEXT, side TEXT, result TEXT, pnl_dollars REAL, stake INTEGER)")
        kt.setup(db)
        db.x("INSERT INTO picks VALUES ('A','yes','lost',-3.3,10)")
        db.x("INSERT INTO picks VALUES ('B','yes','won',0.5,10)")
        db.x("INSERT INTO picks VALUES ('C','no',NULL,NULL,10)")
        for t, s, src, v, verdict in (("A", "yes", "otherside", 0.70, "noted"), ("B", "yes", "nflfav", -6.5, "favored"),
                                      ("C", "no", "nflwx", 18, "with")):
            db.x("INSERT INTO src_check VALUES (?,?,?,?,?,?,?,?)", (src, t, s, "x", 0.3, v, verdict, ""))
        out = kt.stats(db, {})
        self.assertEqual(out["otherside"]["pick"]["n"], 1)
        self.assertEqual(out["otherside"]["pick"]["won"], 0)
        self.assertEqual(out["otherside"]["other"]["won"], 1)
        self.assertAlmostEqual(out["otherside"]["other"]["pnl"], round(kt.other_side_pnl("lost", 0.70), 2))
        self.assertEqual(out["nflfav"]["favored"]["won"], 1)
        self.assertEqual(out["nflwx"]["with"]["open"], 1)

    def test_record_card(self):
        from kweather.digest import render_kind_tests_practice
        cfg = {"kind_tests": {"enabled": True, "since": "2026-12-17", "until": "2027-01-07"}}
        h = render_kind_tests_practice({"kindt": {"nflfav": {"favored": {"n": 3, "won": 2, "pnl": 0.4, "open": 1}}}}, cfg)
        self.assertIn("From Dec 17 to Jan 7, four tests", h)
        self.assertIn("Team favored by 3 points or more", h)
        self.assertIn("Won 2 of 3 · 1 waiting", h)
        self.assertEqual(h.count("Nothing noted yet"), 3)
        self.assertFalse(text_problems(h))


class _Db:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row

    def x(self, sql, args=()):
        self.c.execute(sql, args)

    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchall()


if __name__ == "__main__":
    unittest.main()
