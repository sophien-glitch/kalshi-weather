"""Dec 14, on Sophie's "Build all five": the five tabs cleaned up after a Laws of UX review.
Only order, folding and labels change; no rule or number does."""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def section(page, sid):
    a = page.index(f"<section id='{sid}'")
    return page[a:page.index("</section>", a)]


class TabCleanup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()

    # Picks
    def test_picks_has_one_help_fold(self):
        p = section(self.page, "picks")
        self.assertEqual(p.count("<summary>How this works</summary>"), 1)
        self.assertNotIn("data-pane='picks:have' hidden>Picks already", p)   # in the fold now
        self.assertIn("<dt>You have</dt><dd>already in your Kalshi account. The right side says whether to add more", p)

    def test_data_source_problem_is_at_the_bottom(self):
        p = section(self.page, "picks")
        if "Couldn't reach" in p:
            self.assertGreater(p.index("Couldn't reach"), p.index("<summary>How this works</summary>"))

    def test_day_counts_skip_zeros(self):
        p = section(self.page, "picks")
        for counts in re.findall(r"<span class='dcount'>(.*?)</h3>", p):
            for m in re.finditer(r"<span class='dc'( hidden)?>(?:<span class='\w+'>)?(\d+)", counts):
                self.assertEqual(bool(m.group(1)), m.group(2) == "0", counts)

    def test_open_card_puts_extras_under_more_detail(self):
        p = section(self.page, "picks")
        card = p[p.index("<div class='pbody'>"):]
        card = card[:card.index("</div></details>")]
        more = card.index("<div class='why'>")   # Dec 16: shown as soon as the card opens, no inner fold
        self.assertNotIn("<summary>More detail</summary>", card)
        self.assertLess(card.index("App's chance"), more)
        self.assertGreater(card.index("On average a share, after the fee"), more)
        self.assertNotIn("on $10", card)   # Dec 15: one unit, cents a share
        self.assertGreater(card.index("Bar: the app"), more)
        self.assertNotIn("Why the app likes it", self.page)

    # Game day
    def test_gameday_sources_inside_the_fold(self):
        from kweather.gameday_page import render_gameday
        h = render_gameday({"gameday": {"bets": [{"x": 1}]}})
        self.assertLess(h.index("<summary>What these mean</summary>"), h.index("Scores and stats come from ESPN"))
        self.assertLess(h.index("Scores and stats come from ESPN"), h.index("</details>"))

    # My bets
    def test_my_bets_is_about_today(self):
        m = section(self.page, "mine")
        self.assertIn("finished today, after fees", m.lower())
        self.assertIn("Finished today", m)
        self.assertIn("Every finished bet is on Record, this week and all time.", m)
        self.assertNotIn("<summary>By type</summary>", m)
        self.assertNotIn("Filled dot", m)
        self.assertIn("<summary>How this works</summary>", m)

    def test_quiet_calls_have_no_colored_pill(self):
        from kweather.digest import _open_row
        r = {"ticker": "KXT", "side": "yes", "contracts": 1, "price": 0.5, "status": "open", "title": "T",
             "label": "", "followed_pick": 0, "fees": 0, "kind": "sports", "legs": None, "day": None,
             "last_at": None, "pnl": None}
        # Dec 14 redesign: only a call you'd act on shows on the row; the rest say why when opened.
        for call in (None, "even", "hold"):
            row = _open_row(r, {"KXT": {"call": call}} if call else {})
            summ = row[:row.index("</summary>")]
            # Dec 14 (live Sell call): the pill is there for the live price to switch on, but hidden.
            import re as _re
            for m in _re.finditer(r"<span class='pill[^>]*>", summ):
                self.assertIn(" hidden", m.group(0))
            self.assertIn("class='callwhy'", row)
        self.assertIn("<b>Either way:</b>", _open_row(r, {"KXT": {"call": "even"}}))
        sell = _open_row(r, {"KXT": {"call": "sell"}})
        self.assertIn("pill pwon", sell[:sell.index("</summary>")])

    # Combos
    # Record
    def test_record_has_four_parts_and_behind_the_scenes(self):
        r = section(self.page, "record")
        # Dec 15 (her plan v3): your money, then Practice in five numbered parts. Nothing removed.
        order = ["<div class='lbl'>Your money</div>", "<div class='lbl'>Practice</div>",
                 "Could a practice-only kind come back?", "How it went lately", "<b>Latest results · newest ",
                 "<b>Still waiting · ", "<div class='lbl'>Kinds on Bet now</div>",
                 "<div class='lbl'>Ideas being tested</div>", "<b>Experiments</b>",
                 "<div class='lbl'>How the app checks itself</div>", "<b>Is the math honest?</b>"]
        idx = [r.index(x) for x in order]
        self.assertEqual(idx, sorted(idx))
        self.assertNotIn("Behind the scenes", r)

    def test_record_holds_all_your_results(self):
        r = section(self.page, "record")
        self.assertIn("came out ahead", r[:r.index("<div class='lbl'>Practice</div>")])
        self.assertTrue("<b>Every finished bet · " in r or "<b>Your newest 72 finished bets</b>" in r)
        self.assertIn("<b>Results by type, all time</b>", r)   # Dec 16: its own section, not inside the list
        self.assertNotIn("<summary>By type</summary>", r)

    def test_latest_results_one_list_of_30(self):
        # Dec 16 (her ask): no "See all" inside the fold; up to 30 in one list, the heading says how many.
        r = section(self.page, "record")
        a = r.index("<b>Latest results · newest ")
        part = r[a:].split("</details>", 1)[0]
        self.assertNotIn("<details", part)
        n = int(re.match(r"<b>Latest results · newest (\d+)", r[a:]).group(1))
        self.assertEqual(part.count("<div class='vrow'>"), n)
        self.assertLessEqual(n, 30)
        self.assertIn("Practice, 1 share each. Not your money.", r[a:a + 300])


if __name__ == "__main__":
    unittest.main()


class LiveSellCall(unittest.TestCase):
    """Dec 14, on her yes: a pre-game Sell call comes off once the game starts, and "if sold"
    counts the buy fee so it matches the break-even."""

    def _row(self):
        return {"ticker": "KXNCAAMBGAME-26DEC14UTUT-UTU", "side": "yes", "contracts": 1, "price": 0.61,
                "status": "open", "title": "T", "label": "Utah Tech", "followed_pick": 0, "fees": 0.02,
                "kind": "sports", "legs": None, "day": None, "last_at": None, "pnl": None, "bid_now": 0.77}

    def test_gain_counts_buy_fee(self):
        from kweather.digest import sell_advice

        class DB:
            def q(self, sql, args=()):
                if "evaluations" in sql:
                    return [{"prob": 0.55, "side": "yes"}]
                return []
        a = sell_advice(DB(), 1, [self._row()], {"picks": {"fee_rate": 0.07}, "bets": {}})["KXNCAAMBGAME-26DEC14UTUT-UTU"]
        # 77c bid - 2c sell fee - 61c paid - 2c buy fee
        self.assertAlmostEqual(a["gain"], 0.12)
        self.assertEqual(a["call"], "even")  # 22 points from Kalshi: too far to call

    def test_started_game_shows_live_not_sell(self):
        from kweather.digest import render_open_bets
        r = self._row()
        b = {"rows": [r], "advice": {r["ticker"]: {"call": "sell", "why": None, "prob": 0.55, "bid": 0.77,
                                                    "gain": 0.12, "fee": 0.02, "bfee": 0.02}}}
        g = {"run": {"started_at": "2026-12-15T02:45:00+00:00"},
             "starts": {r["ticker"]: "2026-12-15T02:00:00Z"}}
        html = render_open_bets(b, {}, None, g)
        self.assertNotIn("class='lbl'>Needs a decision", html)
        self.assertIn(">Live</span>", html)
        self.assertIn("<b>In play:</b>", html)
        self.assertIn("know the score", html)
