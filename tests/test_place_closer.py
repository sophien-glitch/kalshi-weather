from kweather.digest import early_until


def _p(cat="props"):
    return {"category": cat, "side": "no", "ticker": "KXNBAPTS-X"}


CFG = {"picks": {"place_within_hours": 3}}
START = 1_800_000_000_000


def test_prop_gets_time_three_hours_before_start():
    assert early_until(_p(), CFG, START) == START - 3 * 3600 * 1000


def test_games_and_missing_start_get_none():
    assert early_until(_p("sports"), CFG, START) is None
    assert early_until(_p(), CFG, None) is None


def test_off_without_setting():
    assert early_until(_p(), {"picks": {}}, START) is None
