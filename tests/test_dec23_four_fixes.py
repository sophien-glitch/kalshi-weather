"""Dec 23 (her "Yes do 1234"): open bets go by their game's date, a kind moved to practice keeps
its early picks out of its row, NBA points No away games are practice only, and the hourly
real-price test is split by Kalshi's buy-sell gap."""
import sqlite3

from kweather import closing, digest
from kweather.config import load_config
from kweather.hourly_practice import gap_key, live_stats
from kweather.learning import practice_reason

CFG = load_config()
EARLY = "NBA No props shown 12+ hours before tip-off"


def _bet(ticker, day, status):
    return {"ticker": ticker, "day": day, "status": status}


def test_open_bet_goes_by_its_games_date():
    t = "KXNBAPTS-26DEC23HOUPHI-HOUKDURANT7-15"
    assert digest._game_day(_bet(t, "2026-12-22", "open")) == "2026-12-23"
    assert digest._game_day(_bet(t, "2026-12-24", "won")) == "2026-12-23"


def test_settled_season_market_still_goes_by_its_settle_day():
    assert digest._game_day(_bet("KXNBAWINS-26DEC31-BOS", "2026-12-20", "won")) == "2026-12-20"


def _pick(ticker, side="no", price=0.80, created="2026-12-22T23:00:00+00:00"):
    return {"category": "props", "ticker": ticker, "side": side, "price": price, "tier": None,
            "reason": "Going by 4 sportsbooks.", "created_at": created, "market_date": "2026-12-22",
            "odds_at": None}


def test_threes_no_early_pick_stays_in_the_early_group():
    closing.use_db(None)   # no start times known: the time-of-day rule (before noon Eastern)
    morning = _pick("KXNBA3PT-26DEC22DETOKC-DETDROBINSON55-3", created="2026-12-22T14:00:00+00:00")
    evening = _pick("KXNBA3PT-26DEC22DETOKC-DETDROBINSON55-3", created="2026-12-22T22:00:00+00:00")
    assert practice_reason(morning, CFG) == EARLY
    assert practice_reason(evening, CFG) == "NBA threes No"


def test_points_no_away_is_practice_and_home_is_not():
    away = _pick("KXNBAPTS-26DEC19ATLNYK-ATLTYOUNG11-20")
    home = _pick("KXNBAPTS-26DEC19ATLNYK-NYKJBRUNSON11-20")
    assert practice_reason(away, CFG) == closing.AWAY_NAME
    assert closing.practice_only(away, CFG, away["created_at"])
    assert practice_reason(home, CFG) is None


def test_points_yes_away_is_untouched():
    assert not closing.away_game(_pick("KXNBAPTS-26DEC19ATLNYK-ATLTYOUNG11-20", side="yes"),
                                 CFG["picks"]["practice_only"])


def test_gap_key():
    assert gap_key(0.70, 0.72) == "tight"
    assert gap_key(0.70, 0.73) == "wide"
    assert gap_key(None, 0.73) is None


class _DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row

    def x(self, sql, args=()):
        self.c.execute(sql, args)

    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchall()


def test_live_stats_split_by_gap_and_card_rows():
    db = _DB()
    live_stats(db, CFG)   # makes the table
    rows = [("A", "yes", 0.72, 0.70, 0.72, "yes"), ("B", "yes", 0.75, 0.68, 0.75, "no"),
            ("C", "no", 0.04, 0.95, 0.96, "no")]
    for t, side, price, bid, ask, res in rows:
        db.x("INSERT INTO hourly_live (ticker, series, event, close_time, side, price, yes_bid, yes_ask, mins_left,"
             " logged_at, result) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
             (t, "KXTEMPNYCHS", "E", "2026-12-22T20:00:00Z", side, price, bid, ask, 50, "x", res))
    st = live_stats(db, CFG)
    assert st["gaps"]["tight"]["n"] == 2 and st["gaps"]["wide"]["n"] == 1
    assert st["gaps"]["wide"]["won"] == 0
    html = digest._hourly_gap_rows(st)
    assert "Buy-sell gap 2¢ or less" in html and "Buy-sell gap 3¢ or more" in html
    assert "won 2 of 2" in html and "won 0 of 1" in html
