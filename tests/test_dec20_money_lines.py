"""Dec 20 (her "Build it"): pick cards lead with what a win makes after the fee and the app's chance;
the average a share sits under it, and the opened card ties the two together."""
from kweather.digest import _edge_words, _avg_words, _money_explain, _win_cents, _fee_whole, _dropped_words
from kweather.page_check import RETIRED


def pick(price, prob, ev):
    return {"price": price, "prob": prob, "ev_cents": ev}


def test_headline_is_the_win_after_the_fee_and_the_chance():
    # Ben Yurosek 30+ receiving yards No, 90% at 88c (Dec 20, 12:37 PM update)
    assert _edge_words(1.1, pick(0.88, 0.90, 1.1)) == "Wins 11¢ a share · 90% chance"
    # Charles Bassey 5+ points Yes, 88% at 82c
    assert _edge_words(5.2, pick(0.82, 0.88, 5.2)) == "Wins 17¢ a share · 88% chance"
    assert _avg_words(1.1) == "About 1¢ a share on average"
    assert _avg_words(0.4) == "About 0.4¢ a share on average"
    assert _edge_words(-1, pick(0.88, 0.85, -1)) == "no edge now"


def test_win_loss_and_price_add_up():
    for price in (0.50, 0.71, 0.82, 0.88, 0.93):
        pc = round(price * 100)
        win, fee = _win_cents(price), _fee_whole(price)
        assert win + pc + fee == 100
        text = _money_explain(pick(price, 0.9, 1.0))
        assert f"a win makes {win}¢" in text and f"A loss costs {pc + fee}¢" in text


def test_skipped_and_old_words():
    assert _dropped_words(3.0).endswith("about 3¢ a share on average, less than a pick needs")
    for old in ("You'd gain about", "Expected gain a share", "expected gain a share"):
        assert old in RETIRED
