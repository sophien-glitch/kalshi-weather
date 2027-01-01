"""Jan 1 (her yes to drawing the share fix): small-gain Bet now cards follow her Dec 15 rule, so a
kind that isn't Ahead gets 1 share. Before, NBA points Yes small-gain cards said 2 while the kind
was Behind, because order_plan only checked full picks."""
from kweather import page_check
from kweather.config import load_config
from kweather.digest import order_plan

PTS = "props|KXNBAPTS|yes"


def row(series="KXNBAPTS", side="yes", cat="props"):
    return {"category": cat, "ticker": f"{series}-27JAN01ORLDET-ORLDBANE22-10", "side": side,
            "price": 0.91, "ev_cents": 3.0}


def cfg_with(ok):
    c = load_config()
    return dict(c, picks=dict(c["picks"], order=dict(c["picks"]["order"], _kind_ok=set(ok))))


def test_points_yes_small_gain_gets_1_share_when_not_ahead():
    assert order_plan(row(), cfg_with(set()), "likely")[0] == 1


def test_points_yes_small_gain_goes_back_to_config_shares_when_ahead():
    c = cfg_with({PTS})
    want = int(c["picks"]["order"]["yes_series_shares"]["KXNBAPTS"])
    assert order_plan(row(), c, "likely")[0] == want


def test_full_picks_unchanged():
    c = cfg_with(set())
    assert order_plan(row(), c, "pick")[0] == 1
    c = cfg_with({PTS})
    assert order_plan(row(), c, "pick")[0] == int(c["picks"]["order"]["yes_series_shares"]["KXNBAPTS"])


def test_other_small_gain_kinds_stay_at_1():
    for ok in (set(), {"props|KXNBAREB|yes", "props|KXNBAREB|no"}):
        c = cfg_with(ok)
        assert order_plan(row("KXNBAREB"), c, "likely")[0] == 1
        assert order_plan(row("KXNBAREB", "no"), c, "likely")[0] == 1
        assert order_plan(row("KXNBAGAME", cat="sports"), c, "likely")[0] == 1


def test_price_and_expiry_unchanged():
    a = order_plan(row(), cfg_with(set()), "likely")
    b = order_plan(row(), cfg_with({PTS}), "likely")
    assert a[1:] == b[1:]


def test_no_kind_health_keeps_old_numbers():
    # Record not built (no _kind_ok): the card keeps the configured shares, as full picks do.
    c = load_config()
    assert order_plan(row(), c, "likely")[0] == int(c["picks"]["order"]["yes_series_shares"]["KXNBAPTS"])


def card(n, label, kind="likely"):
    return {"pane": "now", "card": kind, "category": "props", "side": "yes", "series": "KXNBAPTS",
            "label": label, "practice": False, "n": n}


def test_page_check_flags_small_gain_card_over_1_share_when_not_ahead():
    g = {"_audit": {"cards": [card(2, "Losing: move to practice?")], "record": {}}}
    probs = page_check.check(g)
    assert any("small-gain card says 2 shares" in p for p in probs)


def test_page_check_passes_small_gain_card_at_1_or_ahead():
    for c in (card(1, "Losing: move to practice?"), card(2, "Ahead"), card(1, None)):
        g = {"_audit": {"cards": [c], "record": {}}}
        assert not [p for p in page_check.check(g) if "small-gain" in p]
