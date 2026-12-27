from kweather.closing import practice_only
from kweather.digest import _practice_rows

CFG = {"picks": {"practice_only": {"no_series_from_cents": {"KXNFLREC": 70}}}}


def row(price, side="no", ticker="KXNFLREC-26DEC14PITJAC-JACTHUNTER12-3", category="props"):
    return {"category": category, "side": side, "ticker": ticker, "price": price, "fee": 0.01,
            "reason": "", "created_at": "2026-12-14T20:00:00+00:00", "odds_at": None, "market_date": "2026-12-14"}


def test_70_and_up_is_practice():
    assert practice_only(row(0.70), CFG)
    assert practice_only(row(0.86), CFG)


def test_under_70_stays_on_bet_now():
    assert not practice_only(row(0.69), CFG)


def test_yes_side_and_other_series_untouched():
    assert not practice_only(row(0.80, side="yes"), CFG)
    assert not practice_only(row(0.80, ticker="KXNFLRECYDS-26DEC14PITJAC-JACTHUNTER12-40"), CFG)


def test_rules_note_names_it():
    # Dec 27: the Picks practice list says where these picks count.
    g = {"run": {"started_at": "2026-12-27T16:34:00+00:00"}, "practice_sum": {"groups": {}}}
    h = _practice_rows(g, CFG)
    assert "NFL receptions No at 70¢ or more" in h and "in NFL yards and catches No" in h
