"""Dec 14 consistency checks (her ask: "Do we need to build regression tests?"). The page used
to disagree with itself: every player prop card said "Not beating Kalshi" beside its edge,
Record said "1 share" for points Yes while the rules gave 2, all No props shared one row, and
the combos the app builds were never counted. These tests fail the build if any of that comes
back."""
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

from kweather import combo_log, page_check
from kweather.config import load_config as _load_config


def load_config():
    """Dec 22: NBA threes No moved to practice only. These tests use it as a Bet now No series,
    so they keep it off the practice list."""
    import copy
    c = copy.deepcopy(_load_config())
    po = c["picks"]["practice_only"]
    po["no_series"] = [s for s in po.get("no_series") or [] if s != "KXNBA3PT"]
    return c
from kweather.digest import (kind_shares, render_kinds_on_bet_now, render_picks, shares_words, weak_kinds,
                             write_digest)
from kweather.learning import kind_health
from kweather.storage import DB

NOW = datetime(2026, 12, 14, 21, tzinfo=timezone.utc)   # 4 PM ET: no NBA morning rule


def add(db, series, side, price, won, n, cat="props", days_ago=3, start=0, tier="edge", md="2026-12-11"):
    for i in range(n):
        at = (NOW - timedelta(days=days_ago, minutes=i)).isoformat()
        db.x("""INSERT INTO picks (created_at, category, ticker, side, price, fee, ev_cents, tier, result,
                pnl_dollars, market_date, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
             (at, cat, f"{series}-26DEC{start + i}-P{i}-5", side, price, 0.01, 6.0, tier,
              "won" if i < won else "lost", (1 - price) * 10 if i < won else -price * 10, md, ""))
    db.commit()


def history(db):
    # Dec 15, her rule: a kind is judged once it has 100+ finished picks in 3 weeks.
    add(db, "KXNBAPTS", "yes", 0.80, won=100, n=110)             # Ahead: about +10c a share
    add(db, "KXNBA3PT", "no", 0.75, won=70, n=110, start=200)    # Losing: move to practice?: behind after 100+, on Bet now
    add(db, "KXNFLRSHYDS", "no", 0.70, won=30, n=40, start=400)  # ahead so far, too new to judge
    add(db, "KXNBAAST", "no", 0.70, won=20, n=40, start=500)     # practice only (no_series)
    add(db, "KXNFLPASSYDS", "no", 0.70, won=5, n=6, start=600)   # too new to judge
    # Dec 16: her rule's other half, 3 weeks tracked. One old pick each (outside the 3-week count)
    # shows points Yes and threes No have been tracked since Nov 20.
    add(db, "KXNBAPTS", "yes", 0.80, won=1, n=1, days_ago=25, start=900, md="2026-11-20")
    add(db, "KXNBA3PT", "no", 0.75, won=1, n=1, days_ago=25, start=950, md="2026-11-20")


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
    health = kind_health(db, cfg, NOW)
    weak = weak_kinds({"kind_health": health})
    assert "props|KXNBA3PT|no" in weak
    assert "props|KXNBAPTS|yes" not in weak          # points Yes is ahead, whatever props as a whole did
    assert "props|KXNFLYDS|no" not in weak            # under 100 picks: too new to judge (Dec 17: yards merged)
    assert health["props|KXNBAPTS|yes"]["label"] == "Ahead"
    assert health["props|KXNBA3PT|no"]["label"] == "Losing: move to practice?"
    assert health["props|KXNFLYDS|no"]["label"] == "Still collecting"
    assert health["props|KXNFLYDS|no"]["name"] == "NFL yards and catches No"
    assert "props|KXNFLRSHYDS|no" not in health
    assert not health["props|KXNBAREBAST|no"]["live"]


def test_kinds_on_bet_now_rows_and_shares_from_the_rules(tmp_path):
    db = DB(str(tmp_path / "k.db"))
    history(db)
    cfg = load_config()
    g = {"kind_health": kind_health(db, cfg, NOW)}
    html = render_kinds_on_bet_now(g, cfg)
    for name in ("NBA threes No", "NFL yards and catches No"):
        assert name in html, name
    assert "NFL rushing yards No" not in html
    assert "NFL passing yards No" not in html                       # Dec 21: pooled into NFL yards and catches No
    assert "NBA rebounds and assists No" not in html                  # practice only, under Could a practice-only kind come back
    pts = cfg["picks"]["order"]["yes_series_shares"]["KXNBAPTS"]
    rec = g["_audit"]["record"]
    assert rec["props|KXNBAPTS|yes"] == f"Ahead, {pts} shares"
    assert rec["props|KXNBA3PT|no"] == "Losing: move to practice?, 1 share"
    assert rec["props|KXNFLYDS|no"].startswith("Still collecting")
    assert "3 weeks: won 100 of 110" in html


def test_share_label_follows_the_config():
    cfg = load_config()
    order = dict(cfg["picks"]["order"], yes_series_shares={"KXNBAPTS": 3})
    cfg = dict(cfg, picks=dict(cfg["picks"], order=order))
    assert shares_words(*kind_shares(cfg, "props", "KXNBAPTS", "yes")) == "3 shares"
    assert shares_words(*kind_shares(cfg, "props", "KXNBAPTS", "yes", weak=True)) == "1 share"
    assert shares_words(*kind_shares(cfg, "props", "KXNBA3PT", "no")).startswith("up to ")
    # Dec 15, her rule: a kind that isn't Ahead gets 1 share.
    gated = dict(cfg, picks=dict(cfg["picks"], order=dict(order, _kind_ok={"props|KXNBAPTS|yes"})))
    assert shares_words(*kind_shares(gated, "props", "KXNBAPTS", "yes")) == "3 shares"
    assert shares_words(*kind_shares(gated, "props", "KXNBA3PT", "no")) == "1 share"


def weather_g(behind):
    pick = {"category": "weather", "city": "Chicago", "ticker": "KXHIGHCHI-26NOV22-B40", "side": "yes",
            "prob": 0.7, "price": 0.5, "ev_cents": 10, "market_date": "2026-11-22", "label": "40-41°",
            "reason": "", "event_ticker": "KXHIGHCHI-26NOV22", "run_id": 1, "fee": 0.02,
            "contracts_available": 100, "logged_run": 1}
    st = {"name": "Weather", "n": 140, "won": 50 if behind else 100, "avg_cents": -9.0 if behind else 4.0,
          "z": -2.2 if behind else 1.1, "behind": behind, "live": True, "label": "Losing: move to practice?" if behind else "Ahead"}
    return {"picks": [pick], "likely": [], "vs_market": {}, "mine": {}, "kind_health": {"weather": st}}


def test_card_shows_this_picks_edge_and_its_kinds_record_apart():
    cfg = load_config()
    cfg["picks"]["hidden_kinds"] = []
    cfg["picks"]["hide_weak_types"] = False
    html = render_picks(weather_g(False), cfg, date(2026, 11, 22))
    assert "About 10¢ a share on average" in html
    assert "This pick: the app expects about 10¢ a share after the fee." in html
    assert ("Its kind so far (Weather, last 3 weeks): won 100 of 140, +4.0¢ a share. Ahead after fees "
            "with 100+ picks.") in html
    assert "kt-ahead'>Ahead<" in html
    html = render_picks(weather_g(True), cfg, date(2026, 11, 22))
    assert "kt-call'>Losing: move to practice?<" in html and "1 share" in html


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


def card(series="KXNBAPTS", side="yes", n=2, label="Ahead", cat="props", practice=False):
    return {"pane": "now", "card": "pick", "category": cat, "series": series, "side": side, "n": n,
            "weak": label in ("Losing: move to practice?", "Can come back", "Behind"), "label": label, "practice": practice,
            "other_warn": False, "thin": True}


def test_check_catches_each_kind_of_mismatch():
    ok = {"_audit": {"cards": [card()], "record": {"props|KXNBAPTS|yes": "Ahead, 2 shares"}}}
    assert page_check.check(ok) == []
    tag = {"_audit": {"cards": [card(label="Losing: move to practice?", n=1)], "record": {"props|KXNBAPTS|yes": "Ahead, 2 shares"}}}
    assert any("card says Losing: move to practice?" in p for p in page_check.check(tag))
    shares = {"_audit": {"cards": [card()], "record": {"props|KXNBAPTS|yes": "Ahead, 1 share"}}}
    assert any("shares" in p for p in page_check.check(shares))
    notahead = {"_audit": {"cards": [card(label="Still collecting")],
                           "record": {"props|KXNBAPTS|yes": "Still collecting, 2 shares"}}}
    assert any("Still collecting but the card says 2 shares" in p for p in page_check.check(notahead))
    norow = {"_audit": {"cards": [card()], "record": {"props|KXNBA3PT|no": "Ahead, 3 shares"}}}
    assert any("no row on Record" in p for p in page_check.check(norow))
    prac = {"_audit": {"cards": [card(practice=True)], "record": {"props|KXNBAPTS|yes": "Ahead, 2 shares"}}}
    assert page_check.check(prac) == ["NBA points Yes is practice only but shows on Bet now"]
    new = {"_audit": {"cards": [card("KXNFLPASSYDS", "no", 1, label=None)],
                      "record": {"props|KXNFLYDS|no": "Still collecting, up to 2 shares"}}}
    assert page_check.check(new) == []                     # Dec 21: passing yards No sits in the NFL No pool
    ahead = {"_audit": {"cards": [card("KXNFLREC", "no", 1, label="Ahead")],
                        "record": {"props|KXNFLYDS|no": "Ahead, up to 2 shares"}}}
    assert page_check.check(ahead) == []                   # ...and stays at its own 1 share when the pool is Ahead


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
    assert kind_bar({"n": 265, "avg_cents": 5.4, "label": "Ahead"}) == "ahead"
    assert kind_bar({"n": 114, "avg_cents": -9.7, "label": "Losing: move to practice?"}) == "behind"
    assert kind_bar({"n": 120, "avg_cents": -2.0, "label": "Behind"}) == "behind"
    assert kind_bar({"n": 59, "avg_cents": 3.4, "label": "Still collecting"}) == "few"
    assert kind_bar({"n": 7, "avg_cents": 9.0}) == "few"
    assert kind_bar(None) == "few"
    assert kind_bar({"n": 7, "avg_cents": 9.0}, weak=True) == "behind"
