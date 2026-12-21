"""Dec 21 (her "Fix all"): no '-0.0¢' when a pick has no edge, a comma on the safer-line count, and
plain words for a data source's raw error."""
from kweather.digest import _money_explain, _plain_problem


def test_no_edge_says_so():
    t = _money_explain({"price": 0.88, "prob": 0.88, "ev_cents": -0.02})
    assert "-0.0¢" not in t and "no edge at this price" in t
    assert "about 1¢ a share on average" in _money_explain({"price": 0.88, "prob": 0.90, "ev_cents": 1.1})


def test_raw_source_errors_become_plain_words():
    raw = ("Austin: NBM forecast unavailable (network error from https://api.open-meteo.com/v1/forecast: 429 "
           "{\"reason\":\"Daily API request limit exceeded. Please try again tomorrow.\",\"error\":true})")
    assert _plain_problem(raw) == "Austin: NBM forecast unavailable (it hit its daily limit and resets tomorrow)"
    assert _plain_problem("NHL news: ESPN's injury list unavailable (HTTPError: https://x.y/z)") == \
        "NHL news: ESPN's injury list unavailable (it didn't answer)"
    keep = "NBA props: sportsbook odds unavailable (the props key was refused; check the SPORTSGAMEODDS_API_KEY secret)"
    assert _plain_problem(keep) == keep   # a useful plain message stays as it is


def test_safer_line_count_has_a_comma():
    import inspect, kweather.digest as d
    assert "{n:,} finished pair" in inspect.getsource(d)
