"""Dec 22 (her "Fix both"): each weather card goes by its own market's date, and a test whose
verdict date has passed says its verdict instead of the old date."""
from datetime import date

from kweather import digest
from kweather.config import load_config

CFG = load_config()


def _row(city, md, label, prob, ticker):
    return {"city": city, "market_date": md, "label": label, "prob": prob, "ticker": ticker,
            "yes_ask": prob, "yes_bid": prob}


def test_denver_after_midnight_gets_its_own_day():
    g = {"detail": [_row("Denver", "2026-12-21", "64° to 65°", 0.98, "KXHIGHDEN-26DEC21-B64.5"),
                    _row("Denver", "2026-12-22", "31° or below", 0.43, "KXHIGHDEN-26DEC22-T32")]}
    html = digest.render_ranges(g, CFG, date(2026, 12, 22))
    assert html.count("Denver · Today") == 1
    assert "Denver · " + digest.nice_day("2026-12-21") in html


def test_tomorrow_still_says_tomorrow():
    g = {"detail": [_row("Miami", "2026-12-23", "78° to 79°", 0.44, "KXHIGHMIA-26DEC23-B78.5")]}
    assert "Miami · Tomorrow" in digest.render_ranges(g, CFG, date(2026, 12, 22))


def _g(day, **kw):
    g = {"run": {"started_at": f"{day}T15:00:00+00:00"}}
    g.update(kw)
    return g


def test_cut_says_stays_cut_after_its_date():
    g = _g("2026-12-22", cut={"a": {"n": 120, "pnl": -5.0}}, cut_back={})
    pill, words = digest._past_verdict("cut", g)
    assert pill == "Stays cut" and "stay cut" in words
    html = digest._fold_practice("<div class='lbl'>Cut picks, practice only</div><div class='card'>"
                                 "<p class='plain'>How.</p><div class='list'>rows</div></div>", "line", "Dec 21",
                                 (pill, words))
    assert "Verdict: stays cut" in html and "Verdict Dec 21" not in html
    assert html.index("Verdict, Dec 21:") < html.index("rows") < html.index("How it's measured")


def test_cut_before_its_date_keeps_the_date():
    g = _g("2026-12-20", cut={"a": {"n": 120, "pnl": -5.0}}, cut_back={})
    assert digest._past_verdict("cut", g) is None


def test_pinnacle_under_100_keeps_collecting():
    g = _g("2026-12-22", pinnacle={"NBA": {"n": 20, "pnl": -2.9}, "CBB": {"n": 21, "pnl": 0.66}})
    pill, words = digest._past_verdict("pinnacle", g)
    assert pill == "Keeps collecting" and "41 finished" in words
    assert digest._verdict_words("pinnacle", g).startswith("Its verdict date was Dec 21")
    assert digest._verdict_words("pinnacle", _g("2026-12-20", pinnacle={})).startswith("Verdict due Dec 21")


def test_safer_after_its_date_names_the_better_line():
    g = _g("2026-12-24", safer={"n": 1029, "safer_pnl": -9.44, "pick_pnl": -33.33})
    pill, words = digest._past_verdict("safer", g)
    # Dec 24 (her yes): both lines lost, so the verdict is no change and says both lost.
    assert pill == "No change" and "both lines lost" in words and "safer line lost less" in words


def test_january_verdicts_are_not_past_in_december():
    g = _g("2026-12-22", hourly_live={"n": 171, "pnl": -13.73})
    assert digest._past_verdict("hourly", g) is None
