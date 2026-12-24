"""Dec 24 (her yes): The Odds API's 500 free credits a month ran out on Dec 23, and the page
said the key was refused. The app now keeps to a monthly pace with Bet now leagues first,
stops asking once the credits are used up, and says so in plain words."""
import os
import tempfile
import unittest
from datetime import datetime, timezone

from kweather import odds_budget
from kweather.config import load_config
from kweather.http import HttpError
from kweather.sports import run_sports
from kweather.storage import DB

QUOTA = ('{"message":"Usage quota has been reached. See usage plans at the site",'
         '"error_code":"OUT_OF_USAGE_CREDITS"}')


def market(series, ev, team):
    return {"ticker": f"{series}-{ev}-{team}", "event_ticker": f"{series}-{ev}", "yes_sub_title": team,
            "title": "Game", "status": "active", "yes_bid_dollars": "0.40", "yes_ask_dollars": "0.42",
            "no_bid_dollars": "0.58", "no_ask_dollars": "0.60"}


class FakeKalshi:
    def __init__(self, now):
        self.day = now.strftime("%y%b%d").upper()

    def open_markets(self, series):
        ev = {"KXNBAGAME": "AAABBB", "KXNFLGAME": "CCCDDD"}.get(series)
        return [market(series, self.day + ev, "AAA")] if ev else []


class FakeHttp:
    def __init__(self, refuse=None, left="300"):
        self.asked, self.refuse, self.left, self.last_headers = [], refuse, left, {}

    def get_json(self, url, params=None, headers=None):
        self.asked.append(url)
        if self.refuse:
            raise HttpError(url, 401, self.refuse)
        self.last_headers = {"x-requests-remaining": self.left}
        return []


class Up:
    def __init__(self, db, http, now):
        self.db, self.http, self.kalshi = db, http, FakeKalshi(now)
        self.cfg = load_config()
        self.now = now
        self.now_iso = now.isoformat(timespec="seconds")
        self.problems = []


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = DB(os.path.join(self.d, "t.db"))

    def run_once(self, http, now):
        up = Up(self.db, http, now)
        out = run_sports(up, 1, environ={"ODDS_API_KEY": "x" * 32})
        return up, out

    def asked_sports(self, http):
        return [u.split("/sports/")[1].split("/")[0] for u in http.asked]


class Pace(unittest.TestCase):
    def test_month_fraction_and_reset(self):
        now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
        self.assertAlmostEqual(odds_budget.month_fraction(now), (23.5 * 24) / (31 * 24), places=4)
        self.assertEqual(odds_budget.next_reset(now).date().isoformat(), "2027-01-01")

    def test_quota_refusal_is_recognised(self):
        self.assertTrue(odds_budget.out_of_credits(HttpError("u", 401, QUOTA)))
        self.assertFalse(odds_budget.out_of_credits(HttpError("u", 401, '{"message":"API key is not valid"}')))


class Loop(Base):
    def test_used_up_says_so_once_and_asks_nothing(self):
        http = FakeHttp(refuse=QUOTA)
        up, out = self.run_once(http, datetime(2026, 12, 24, 12, tzinfo=timezone.utc))
        self.assertEqual(len(http.asked), 1, "the first refusal stops the other leagues asking")
        notes = [p for p in up.problems if "odds" in p.lower()]
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("free credits for this month are used up", notes[0])
        self.assertIn("Jan 1", notes[0])
        self.assertNotIn("key was refused", " ".join(up.problems))
        http2 = FakeHttp()
        up2, _ = self.run_once(http2, datetime(2026, 12, 24, 13, tzinfo=timezone.utc))
        self.assertEqual(http2.asked, [], "no more asking this month")
        self.assertIn("used up", " ".join(up2.problems))

    def test_new_month_starts_fresh(self):
        self.run_once(FakeHttp(refuse=QUOTA), datetime(2026, 12, 31, 12, tzinfo=timezone.utc))
        http = FakeHttp(left="499")
        self.run_once(http, datetime(2027, 1, 1, 0, 30, tzinfo=timezone.utc))
        self.assertTrue(http.asked, "credits are back on the 1st")

    def test_over_pace_practice_league_waits_bet_now_league_asks(self):
        # Dec 10 is about 30% through the month; 300 used is over that pace.
        odds_budget.record(self.db, "2026-12-10T11:00:00+00:00", 200)
        http = FakeHttp(left="199")
        up, out = self.run_once(http, datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
        asked = self.asked_sports(http)
        self.assertNotIn("basketball_nba", asked, "NBA winners are practice only, so they wait")
        self.assertIn("americanfootball_nfl", asked, "NFL winners can show on Bet now, so they go first")
        self.assertEqual(out["leagues"]["NBA"].get("odds"), "waiting to save credits for Bet now leagues")
        self.assertFalse([p for p in up.problems if "NBA" in p], "waiting on purpose isn't a problem")
        self.assertFalse([u for u in http.asked if "bookmakers=pinnacle" in u])

    def test_under_pace_everyone_asks(self):
        odds_budget.record(self.db, "2026-12-20T11:00:00+00:00", 300)
        http = FakeHttp(left="299")
        self.run_once(http, datetime(2026, 12, 20, 12, tzinfo=timezone.utc))
        asked = self.asked_sports(http)
        self.assertIn("basketball_nba", asked)
        self.assertIn("americanfootball_nfl", asked)

    def test_a_bad_key_still_says_check_the_key(self):
        http = FakeHttp(refuse='{"message":"API key is not valid"}')
        up, _ = self.run_once(http, datetime(2026, 12, 20, 12, tzinfo=timezone.utc))
        self.assertIn("key was refused", " ".join(up.problems))


if __name__ == "__main__":
    unittest.main()
