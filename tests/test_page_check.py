"""Dec 14 consistency checks (her ask: "Do we need to build regression tests?"). The page used
to disagree with itself: every player prop card said "Not beating Kalshi" beside its edge,
Record said "1 share" for points Yes while the rules gave 2, all No props shared one row, and
the combos the app builds were never counted. These tests fail the build if any of that comes
back."""
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

from kweather import combo_log, page_check
from kweather.config import load_config
from kweather.digest import (kind_shares, render_picks, render_report_card, shares_words, weak_kinds,
                             write_digest)
from kweather.learning import kind_health
from kweather.storage import DB

NOW = datetime(2026, 12, 14, 15, tzinfo=timezone.utc)


def add(db, series, side, price, won, n, cat="props", days_ago=3, start=0, tier="edge"):
    for i in range(n):
        at = (NOW - timedelta(days=days_ago, minutes=i)).isoformat()
        db.x("""INSERT INTO picks (created_at, category, ticker, side, price, fee, ev_cents, tier, result,
                pnl_dollars, market_date, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
             (at, cat, f"{series}-26DEC{start + i}-P{i}-5", side, price, 0.01, 6.0, tier,
              "won" if i < won else "lost", (1 - price) * 10 if i < won else -price * 10, "2026-12-11", ""))
    db.commit()


def history(db):
    add(db, "KXNBAPTS", "yes", 0.80, won=46, n=50)               # ahead: +11c a share
    add(db, "KXNBA3PT", "no", 0.75, won=27, n=40, start=100)     # behind: won 27 of 40 at 75c
    add(db, "KXNFLRSHYDS", "no", 0.70, won=30, n=40, start=200)  # ahead
    add(db, "KXNBAAST", "no", 0.70, won=20, n=40, start=300)     # behind, and practice only
    add(db, "KXNFLPASSYDS", "no", 0.70, won=5, n=6, start=400)   # too few for its own row


def g_for(db, cfg):
    health = kind_health(db, cfg, NOW)
    rows = db.q("SELECT ticker, price, side, category, tier, result, pnl_dollars FROM picks")
    by = {}
    for r in rows:
        k = f"props-{r['side']}" if r["category"] == "props" else r["category"]
        d = by.setdefault(k, {"kind": k, "n": 0, "w": 0, "pnl": 0.0})
        d["n"] += 1
        d["w"] += r["result"] == "won"
        d["pnl"] += r["pnl_dollars"]
    return {"kind_health": health, "kind_rows": rows, "by_kind": list(by.values()),
            "yes_props": [r for r in rows if r["side"] == "yes"]}


def test_tag_goes_by_kind_not_by_category(tmp_path):
    db = DB(str(tmp_path / "k.db"))
    history(db)
    cfg = load_config()
    weak = weak_kinds({"kind_health": kind_health(db, cfg, NOW)})
    assert "props|KXNBA3PT|no" in weak and "props|KXNBAAST|no" in weak
    assert "props|KXNBAPTS|yes" not in weak          # points Yes is ahead, whatever props as a whole did
    assert "props|KXNFLRSHYDS|no" not in weak


def test_record_splits_no_props_and_reads_shares_from_the_rules(tmp_path):
    db = DB(str(tmp_path / "k.db"))
    history(db)
    cfg = load_config()
    html = render_report_card(g_for(db, cfg), cfg)
    assert "Player props, betting No" not in html
    for name in ("NBA threes No", "NFL rushing yards No", "NBA assists No", "Other No props"):
        assert name in html, name
    assert "Behind lately" in html          # threes No
    assert "Practice only" in html          # assists No (practice_only.no_series)
    pts = cfg["picks"]["order"]["yes_series_shares"]["KXNBAPTS"]
    assert f"On Bet now, {pts} shares" in html
    assert "On Bet now, 1 share<" not in html


def test_share_label_follows_the_config():
    cfg = load_config()
    order = dict(cfg["picks"]["order"], yes_series_shares={"KXNBAPTS": 3})
    cfg = dict(cfg, picks=dict(cfg["picks"], order=order))
    assert shares_words(*kind_shares(cfg, "props", "KXNBAPTS", "yes")) == "3 shares"
    assert shares_words(*kind_shares(cfg, "props", "KXNBAPTS", "yes", weak=True)) == "1 share"
    assert shares_words(*kind_shares(cfg, "props", "KXNBA3PT", "no")).startswith("up to ")


def weather_g(behind):
    pick = {"category": "weather", "city": "Chicago", "ticker": "KXHIGHCHI-26NOV22-B40", "side": "yes",
            "prob": 0.7, "price": 0.5, "ev_cents": 10, "market_date": "2026-11-22", "label": "40-41°",
            "reason": "", "event_ticker": "KXHIGHCHI-26NOV22", "run_id": 1, "fee": 0.02,
            "contracts_available": 100, "logged_run": 1}
    st = {"name": "Weather", "n": 40, "won": 12 if behind else 30, "avg_cents": -9.0 if behind else 4.0,
          "z": -2.2 if behind else 1.1, "behind": behind}
    return {"picks": [pick], "likely": [], "vs_market": {}, "mine": {}, "kind_health": {"weather": st}}


def test_card_shows_this_picks_edge_and_its_kinds_record_apart():
    cfg = load_config()
    cfg["picks"]["hidden_kinds"] = []
    cfg["picks"]["hide_weak_types"] = False
    html = render_picks(weather_g(False), cfg, date(2026, 11, 22))
    assert "You'd gain about 10¢ a share" in html
    assert "Weather, last 3 weeks: won 30 of 40, +4.0¢ a share" in html
    assert "flag-weak" not in html
    html = render_picks(weather_g(True), cfg, date(2026, 11, 22))
    assert "Behind lately" in html and "1 share" in html


def test_combos_are_logged_once_and_graded(tmp_path):
    db = DB(str(tmp_path / "k.db"))
    legs = [{"ticker": "A-1", "side": "yes", "price": 0.8, "prob": 0.9},
            {"ticker": "B-1", "side": "no", "price": 0.75, "prob": 0.85}]
    combo = {"legs": legs, "chance": 0.765, "edge": 9.0}
    day = date(2026, 12, 14)
    assert combo_log.record(db, {day: [combo]}, {None: [combo]}, NOW.isoformat()) == 1   # undated not shown
    assert combo_log.record(db, {day: [combo]}, {}, NOW.isoformat()) == 0                # once only
    st = combo_log.stats(db)
    assert st["edge"]["open"] == 1 and st["edge"]["n"] == 0
    db.x("INSERT INTO settlements (ticker, result) VALUES ('A-1', 'yes')")
    assert combo_log.settle(db, NOW.isoformat()) == 0      # one leg still open
    db.x("INSERT INTO settlements (ticker, result) VALUES ('B-1', 'no')")
    assert combo_log.settle(db, NOW.isoformat()) == 1
    st = combo_log.stats(db)["edge"]
    assert (st["n"], st["won"]) == (1, 1) and abs(st["pnl"] - (1 - 0.6 - combo_log.fee_per_contract(0.6, 10))) < 1e-6


def card(series="KXNBAPTS", side="yes", n=2, weak=False, cat="props"):
    return {"pane": "now", "card": "pick", "category": cat, "series": series, "side": side, "n": n,
            "weak": weak, "other_warn": False, "thin": True}


def test_check_catches_each_kind_of_mismatch():
    ok = {"_audit": {"cards": [card()], "record": {"props|KXNBAPTS|yes": "On Bet now, 2 shares"}}}
    assert page_check.check(ok) == []
    tag = {"_audit": {"cards": [card(weak=True, n=1)], "record": {"props|KXNBAPTS|yes": "On Bet now, 2 shares"}}}
    assert any("Behind lately" in p for p in page_check.check(tag))
    shares = {"_audit": {"cards": [card()], "record": {"props|KXNBAPTS|yes": "On Bet now, 1 share"}}}
    assert any("shares" in p for p in page_check.check(shares))
    norow = {"_audit": {"cards": [card()], "record": {"props-no": "Ahead so far"}}}
    assert any("no row on Record" in p for p in page_check.check(norow))
    other = {"_audit": {"cards": [card("KXNFLPASSYDS", "no", 3)], "record": {"props|OTHER|no": "Too few to judge"}}}
    assert page_check.check(other) == []


def test_check_catches_combos_shown_but_not_counted(tmp_path):
    db = DB(str(tmp_path / "k.db"))
    combo_log.record(db, {}, {}, NOW.isoformat())
    g = {"_audit": {"combos": [("edge", "A-1:yes,B-1:no")]}}
    assert page_check.check(g, db) == ["1 of 1 combos shown under Build your own aren't logged as practice"]


def test_whole_page_agrees_with_itself():
    from tests.test_props import KEYS, run
    with tempfile.TemporaryDirectory() as d:
        cfg, db, up = run(d, KEYS)
        add(db, "KXNBAPTS", "yes", 0.80, won=46, n=50, days_ago=-1)
        add(db, "KXNBA3PT", "no", 0.75, won=27, n=40, start=100, days_ago=-1)
        path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
        page = open(path).read()
        assert page_check.check(g, db) == []
        assert g["_audit"].get("record")
        assert "Not beating Kalshi" not in page.split("id='record'")[0]


def test_color_bar_says_how_the_kind_has_done():
    from kweather.digest import kind_bar
    assert kind_bar({"n": 265, "avg_cents": 5.4}) == "ahead"
    assert kind_bar({"n": 59, "avg_cents": -3.4}) == "even"
    assert kind_bar({"n": 114, "avg_cents": -9.7}, weak=True) == "behind"
    assert kind_bar({"n": 7, "avg_cents": 9.0}) == "few"
    assert kind_bar(None) == "few"
