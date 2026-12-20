from kweather.digest import LIVE_JS, odds_deadline_ms

CFG = {"picks": {"practice_only": {"odds_series": ["KXNBA"], "max_odds_age_hours": 3}}}


def test_nba_prop_gets_a_three_hour_odds_deadline():
    p = {"ticker": "KXNBAPTS-26DEC12NYKMIA-X-5", "odds_at": "2026-12-12T23:33:00+00:00"}
    # 6:33 PM ET odds -> off Bet now at 9:33 PM ET (02:33 UTC)
    assert odds_deadline_ms(p, CFG) == 1797129180000


def test_no_deadline_without_odds_or_outside_the_rule():
    assert odds_deadline_ms({"ticker": "KXNBAPTS-X", "odds_at": None}, CFG) is None
    assert odds_deadline_ms({"ticker": "KXHIGHNY-X", "odds_at": "2026-12-12T23:33:00+00:00"}, CFG) is None


def test_live_prices_take_started_and_stale_picks_off_bet_now():
    assert "gone(el,'started')" in LIVE_JS and "oldOdds(el)" in LIVE_JS   # Dec 19: old odds move to Skipped
    assert "setInterval(timed,30000)" in LIVE_JS
