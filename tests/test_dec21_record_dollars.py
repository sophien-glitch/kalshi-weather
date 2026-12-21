"""Dec 21 (her "Build Record"): dollars lead on Record, one-line group heads, 93¢+ on pace,
the hourly real-price rows and the early vs late card."""
import html

from kweather import digest
from kweather.digest import _kind_group, _cents_line, _test_lines, _GROUP_HEADS, render_hourly_practice, render_early_late


def test_count_every_pick_kind_on_pace_within_8_weeks():
    st = {"n": 37, "add7": 17, "span": "all", "next": 54, "level": None, "label": "Still collecting"}
    assert _kind_group(st) == "close"
    slow = dict(st, n=10, add7=3, next=13)
    assert _kind_group(slow) == "short"          # 30 weeks away


def test_group_heads_are_one_short_line():
    for title, sub in _GROUP_HEADS.values():
        assert len(sub) <= 60 and "." in sub


def test_cents_line_and_high_price_win_loss():
    st = {"n": 37, "avg_cents": -1.95, "price_cents": 94.0, "week": {"n": 17, "pnl": -0.3}}
    line = html.unescape(_cents_line(st))
    assert "−1.9¢ a share." in line or "−2.0¢ a share." in line
    assert "A win makes about 6¢; a loss costs about 94¢." in line
    assert "Last 7 days" not in line
    pace = html.unescape(digest._pace_line(dict(st, add7=17, span="all")))
    assert "Last 7 days: 17 came in, −$0.30. None leave" in pace


def test_test_lines_money_first():
    x = {"n": 156, "won": 117, "exp": 117.7, "pnl": 5.38}
    h = html.unescape(_test_lines(x))
    assert "156 finished, past the 100 it needs" in h
    assert "won 117 where the app expected 118" in h
    assert "+$5.38 total · +3.4¢ a share" in h


def test_hourly_card_real_price_first_old_way_kept():
    cfg = {"picks": {"hourly_practice": {"enabled": True, "over_cents": 1}}}
    live = {"n": 8, "won": 7, "pnl": -0.85, "open": 8, "first": "2026-12-21", "last": "2026-12-21",
            "bands": {(0.0, 0.05): {"n": 3, "won": 2, "pnl": -0.94}, (0.95, 1.01): {"n": 5, "won": 5, "pnl": 0.09}}}
    old = {"n": 2, "won": 2, "pnl": 0.3, "untraded": 0, "first": "2026-12-07", "last": "2026-12-21",
           "bands": {(0.0, 0.05): {"n": 2, "won": 2, "pnl": 0.3}}}
    h = html.unescape(render_hourly_practice({"hourly_live": live, "hourlyp": old}, cfg))
    assert h.index("At the price you'd pay") < h.index("Old way: 1¢ over the last trade · Dec 7 to Dec 21")
    assert "won 2 of 3 · −31.3¢ a share" in h
    assert "8 finished · −$0.85 total" in h


def test_early_late_card():
    d = {"early": {"n": 346, "won": 279, "exp": 280.0, "pnl": 8.4, "open": 0},
         "late": {"n": 87, "won": 65, "exp": 68.0, "pnl": -4.07, "open": 2}, "first": "2026-11-30", "last": "2026-12-20"}
    h = html.unescape(render_early_late({"early_late": d}, {}))
    assert "Shown 3+ hours before the game" in h and "Shown in the last 3 hours" in h
    assert "87 of 100 finished" in h and "−$4.07 total" in h
    assert "Ahead" in h and "Still collecting" in h


def test_far_behind_judged_early_and_pools():
    from kweather.learning import rule_label, merge_key, kind_name, MOVE
    st = {"n": 40, "z": -2.6, "pnl": -3.0}
    assert rule_label(st, True, 10) == MOVE                  # on Bet now: waits for her word
    assert rule_label(st, False, 10) == "Behind"
    assert rule_label(dict(st, n=29), False, 10) == "Still collecting"
    assert rule_label(dict(st, z=-2.4), False, 10) == "Still collecting"
    assert merge_key("props|KXNFLREC|no") == "props|KXNFLYDS|no"
    assert merge_key("props|KXNFLPASSYDS|yes") == "props|KXNFLYDSY|yes"
    assert kind_name("props|KXNFLYDSY|yes") == "NFL yards Yes"
    assert kind_name("props|KXNFLYDS|no") == "NFL yards and catches No"


def test_close_to_average_practice_from_dec21():
    from kweather.close_line import practice_close
    cfg = {"picks": {"close_line": {"practice_from": "2026-12-21T16:00:00Z"}}}
    row = {"category": "props", "side": "yes", "ticker": "KXNBAPTS-26DEC22ATLNYK-NYKJBRUNSON11-20",
           "created_at": "2026-12-21T17:00:00+00:00",
           "reason": "Last 10 games: 20+ in 5 of 10, averaging 22.0 in 34 minutes"}
    assert practice_close(row, cfg)                          # 22 / 20 = 1.1, under 1.3
    assert not practice_close(dict(row, created_at="2026-12-20T17:00:00+00:00"), cfg)   # before: as shown
    assert not practice_close(dict(row, reason="Last 10 games: 20+ in 9 of 10, averaging 30.0"), cfg)
    assert not practice_close(dict(row, side="no"), cfg)


def test_member_shares_and_hourly_two_weeks():
    import yaml
    from kweather.digest import order_plan, VERDICT_DAYS
    cfg = yaml.safe_load(open("config.yaml"))
    base = {"category": "props", "side": "no", "price": 0.60, "ev_cents": 8}
    assert order_plan(dict(base, ticker="KXNFLREC-26DEC21-X"), cfg, "pick")[0] == 1
    assert order_plan(dict(base, ticker="KXNFLPASSYDS-26DEC21-X"), cfg, "pick")[0] == 1
    assert VERDICT_DAYS["hourly"] == "Jan 4"
