"""Dec 31 (her "Build both"): two fixes.

1. Bet now's "more passed" line names every card. The cap of 8 covers small-gain picks only, so
   picks with a bigger gain (and small ones kept after their game started) show on top of it.
   Before: "24 more passed. Showing the 8 likeliest." over 9 cards.
   After: "Showing the 8 likeliest and 1 with a bigger gain. 24 more passed but aren't shown."
2. Once Open-Meteo says its daily limit is used up, the rest of that update stops asking it,
   instead of retrying every city (Dec 29: two updates took 12 and 15 minutes). A plain "slow
   down" reply or a one-off error is still retried. Picks are unchanged: Open-Meteo was refusing
   every request anyway.
"""
import unittest
from unittest import mock

from kweather import http as H
from kweather.digest import more_note, more_counts
from kweather.page_check import more_line_problems, text_problems, RETIRED


def card(kept=False):
    return {"ticker": "KXNBAREB-X", "tip_price": 0.9 if kept else None}


def plan(likely=8, bigger=0, kept=0, days=1):
    groups = {"now": [(card(), "likely") for _ in range(likely)] + [(card(), "pick") for _ in range(bigger)]
              + [(card(True), "likely") for _ in range(kept)], "have": [], "skip": []}
    out = [("2026-12-31", groups)]
    for _ in range(days - 1):
        out.append(("2027-01-01", {"now": [], "have": [], "skip": []}))
    return out


def page(line, cards):
    return ("<section id='picks'><p class='sub morenote' data-pane='picks:now'>" + line + "</p>"
            "<div class='sortable notbet' data-pane='picks:now'>"
            + "<details class='pick prow' data-live='pick'><summary>x</summary></details>" * cards
            + "</div><div class='sortable bet' data-pane='picks:have' hidden></div></section>")


class BetNowLine(unittest.TestCase):
    def test_no_bigger_gain(self):
        self.assertEqual(more_note(plan(8), 24, 8), "Showing the 8 likeliest. 24 more passed but aren't shown.")

    def test_one_bigger_gain_matches_the_drawing(self):
        self.assertEqual(more_note(plan(8, 1), 24, 8),
                         "Showing the 8 likeliest and 1 with a bigger gain. 24 more passed but aren't shown.")

    def test_two_bigger_gain(self):
        self.assertEqual(more_note(plan(8, 2), 5, 8),
                         "Showing the 8 likeliest and 2 with a bigger gain. 5 more passed but aren't shown.")

    def test_kept_after_start(self):
        self.assertEqual(more_note(plan(8, 0, 1), 3, 8),
                         "Showing the 8 likeliest and 1 kept after its game started. 3 more passed but aren't shown.")
        self.assertEqual(more_note(plan(8, 2, 2), 1, 8),
                         "Showing the 8 likeliest, 2 with a bigger gain and 2 kept after their games started. "
                         "1 more passed but isn't shown.")

    def test_no_line_when_nothing_left_out_or_fewer_than_eight(self):
        self.assertIsNone(more_note(plan(8, 1), 0, 8))
        self.assertIsNone(more_note(plan(6, 3), 4, 8))

    def test_counts_every_day(self):
        p = plan(5, 1) + [("2027-01-01", {"now": [(card(), "likely")] * 3 + [(card(), "small")], "have": [], "skip": []})]
        self.assertEqual(more_counts(p), (8, 2, 0))

    def test_numbers_add_up_to_the_cards(self):
        for lk, b, k in ((8, 0, 0), (8, 1, 0), (8, 3, 0), (8, 0, 2), (8, 2, 1)):
            line = more_note(plan(lk, b, k), 7, 8)
            self.assertEqual(more_line_problems(page(line, lk + b + k), 7), [], line)

    def test_check_catches_the_old_miscount(self):
        old = "24 more passed. Showing the 8 likeliest."
        probs = text_problems(page(old, 9), more=24)
        self.assertTrue(any("old wording" in x for x in probs))
        self.assertTrue(any("doesn't read as expected" in x for x in probs))
        # a line that names 8 over 9 cards fails too
        probs = more_line_problems(page("Showing the 8 likeliest. 24 more passed but aren't shown.", 9), 24)
        self.assertEqual(probs, ["the Bet now line names 8 cards but Bet now shows 9"])

    def test_check_catches_a_wrong_more(self):
        line = more_note(plan(8, 1), 24, 8)
        self.assertEqual(more_line_problems(page(line, 9), 23),
                         ["the Bet now line says 24 more passed but the app has 23"])

    def test_old_wording_retired(self):
        self.assertIn("more passed. Showing the", RETIRED)


class Reply:
    def __init__(self, status, text="", data=None):
        self.status_code, self.text, self._d, self.headers = status, text, data, {}
        self.content = text.encode()

    def json(self):
        return self._d if self._d is not None else {}


LIMIT = '{"reason":"Daily API request limit exceeded. Please try again tomorrow.","error":true}'
BUSY = '{"reason":"Too many concurrent requests","error":true}'


class OpenMeteoLimit(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(H.time, "sleep", lambda s: None)
        p.start(); self.addCleanup(p.stop)
        self.http = H.Http("test", retries=2)

    def feed(self, replies):
        calls = []
        it = iter(replies)

        def get(url, **kw):
            calls.append(url)
            return next(it)
        self.http.session.get = get
        return calls

    def test_daily_limit_stops_later_calls(self):
        calls = self.feed([Reply(429, LIMIT)])
        with self.assertRaises(H.HttpError) as e:
            self.http.get_json("https://api.open-meteo.com/v1/forecast", params={"latitude": 1})
        self.assertEqual(e.exception.status, 429)
        self.assertEqual(len(calls), 1)   # not retried
        # the ensemble host is the same service and the same limit
        for url in ("https://api.open-meteo.com/v1/forecast", "https://ensemble-api.open-meteo.com/v1/ensemble"):
            with self.assertRaises(H.HttpError) as e:
                self.http.get_json(url)
            self.assertIn("daily limit", e.exception.detail)
        self.assertEqual(len(calls), 1)   # no more requests went out

    def test_other_sites_still_asked(self):
        calls = self.feed([Reply(429, LIMIT), Reply(200, data={"ok": 1})])
        with self.assertRaises(H.HttpError):
            self.http.get_json("https://api.open-meteo.com/v1/forecast")
        self.assertEqual(self.http.get_json("https://api.weather.gov/points/1,2"), {"ok": 1})
        self.assertEqual(len(calls), 2)

    def test_plain_rate_limit_still_retried(self):
        calls = self.feed([Reply(429, BUSY), Reply(200, data={"hourly": {}})])
        self.assertEqual(self.http.get_json("https://api.open-meteo.com/v1/forecast"), {"hourly": {}})
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.http.limited, {})

    def test_one_off_error_still_retried(self):
        calls = self.feed([Reply(502, "bad gateway"), Reply(200, data={"hourly": {}})])
        self.assertEqual(self.http.get_json("https://api.open-meteo.com/v1/forecast"), {"hourly": {}})
        self.assertEqual(len(calls), 2)

    def test_same_words_elsewhere_dont_stop_that_site(self):
        calls = self.feed([Reply(429, LIMIT), Reply(200, data={"ok": 1})])
        self.assertEqual(self.http.get_json("https://api.example.com/x"), {"ok": 1})
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.http.limited, {})

    def test_raw_pages_skip_too(self):
        calls = self.feed([Reply(429, LIMIT)])
        with self.assertRaises(H.HttpError):
            self.http.get_raw("https://api.open-meteo.com/v1/forecast")
        with self.assertRaises(H.HttpError):
            self.http.get_raw("https://api.open-meteo.com/v1/forecast")
        self.assertEqual(len(calls), 1)

    def test_lookalike_host_not_matched(self):
        self.assertIsNone(H._limited_host("https://open-meteo.com.evil.example/x"))
        self.assertEqual(H._limited_host("https://ensemble-api.open-meteo.com/v1/ensemble"), "open-meteo.com")

    def test_forecast_reader_fails_the_same_way(self):
        # noaa.fetch_point tries each model name; with the limit hit it fails as before, just at once.
        from kweather.sources import noaa
        calls = self.feed([Reply(429, LIMIT)])
        with self.assertRaises(H.HttpError):
            noaa.fetch_point(self.http, 41.9, -87.6, ["ncep_nbm_conus", "nbm_conus"])
        self.assertEqual(len(calls), 1)

    def test_page_words_for_a_skipped_call(self):
        from kweather.digest import _plain_problem
        e = H.HttpError("https://api.open-meteo.com/v1/forecast", 429,
                        "skipped: open-meteo.com said its daily limit was used up earlier this update")
        self.assertTrue(_plain_problem(f"NBM for Chicago ({e})").endswith("(it hit its daily limit and resets tomorrow)"))

    def test_new_update_starts_fresh(self):
        self.feed([Reply(429, LIMIT)])
        with self.assertRaises(H.HttpError):
            self.http.get_json("https://api.open-meteo.com/v1/forecast")
        fresh = H.Http("test")
        self.assertEqual(fresh.limited, {})


if __name__ == "__main__":
    unittest.main()
