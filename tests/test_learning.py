from datetime import datetime, timedelta, timezone

from kweather.closing import practice_only
from kweather.digest import render_learning
from kweather.learning import graded, log_today, review, would_hide
from kweather.storage import DB

NOW = datetime(2026, 12, 14, 15, tzinfo=timezone.utc)
CFG = {"picks": {"practice_only": {"no_series": ["KXNBAREB"]}}}


def add(db, series, side, price, won, n, days_ago=3, ev=6.0, start=0):
    for i in range(n):
        at = (NOW - timedelta(days=days_ago, minutes=i)).isoformat()
        db.x("""INSERT INTO picks (created_at, category, ticker, side, price, fee, ev_cents, tier, result,
                market_date, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
             (at, "props", f"{series}-26DEC{start + i}-P{i}-5", side, price, 0.01, ev, "edge",
              "won" if i < won else "lost", "2026-12-11", ""))
    db.commit()


def fresh(tmp_path):
    return DB(str(tmp_path / "k.db"))


def test_losing_kind_would_move_off(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBA3PT", "no", 0.70, won=15, n=40)   # priced 70c, won 15 of 40
    v = review(db, CFG, NOW)
    assert [(m["kind"], m["action"]) for m in v["moves"]] == [("props|KXNBA3PT|no", "off")]
    assert v["moves"][0]["name"] == "NBA threes No"


def test_winning_kind_in_practice_would_come_back(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBAREB", "no", 0.50, won=40, n=50)   # rebounds No is practice only in CFG
    v = review(db, CFG, NOW)
    # Dec 17: rebounds and assists No count as one kind.
    assert [(m["kind"], m["action"]) for m in v["moves"]] == [("props|KXNBAREBAST|no", "on")]
    assert v["moves"][0]["name"] == "NBA rebounds and assists No"


def test_too_few_or_even_is_left_alone(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBA3PT", "no", 0.70, won=5, n=20)              # too few
    add(db, "KXNBAPTS", "yes", 0.60, won=24, n=40, start=50)  # about even
    assert review(db, CFG, NOW)["moves"] == []


def test_old_picks_fall_out_of_the_window(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBA3PT", "no", 0.70, won=15, n=40, days_ago=30)
    assert review(db, CFG, NOW)["moves"] == []


def test_at_most_three_moves(tmp_path):
    db = fresh(tmp_path)
    for k, s in enumerate(("KXNBA3PT", "KXNBAPTS", "KXNBAAST", "KXNFLRECYDS", "KXNFLPASSYDS")):
        add(db, s, "no", 0.70, won=12, n=40, start=k * 100)
    v = review(db, CFG, NOW)
    # Dec 21: NFL passing yards No pools with receiving yards No, so 4 kinds: 3 moves, 1 more.
    assert len(v["moves"]) == 3 and v["more"] == 1


def test_bar_and_would_hide(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBAPTS", "yes", 0.60, won=24, n=40, ev=8.0)   # claimed 8c, made about -1c
    v = review(db, CFG, NOW)
    bar = v["bars"][0]
    assert bar["kind"] == "props|KXNBAPTS|yes" and 8 < bar["bar_cents"] < 10
    picks = [{"category": "props", "ticker": "KXNBAPTS-X-Y-10", "side": "yes", "ev_cents": 6.0},
             {"category": "props", "ticker": "KXNBAPTS-X-Y-15", "side": "yes", "ev_cents": 12.0},
             {"category": "props", "ticker": "KXNBA3PT-X-Y-2", "side": "yes", "ev_cents": 6.0}]
    assert would_hide(v, picks) == 1


def test_watch_only_leaves_bet_now_alone(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBA3PT", "no", 0.70, won=15, n=40)
    log_today(db, CFG, NOW)
    row = {"category": "props", "ticker": "KXNBA3PT-26DEC14-P-3", "side": "no", "price": 0.70, "fee": 0.01,
           "reason": "", "created_at": NOW.isoformat(), "odds_at": None, "market_date": "2026-12-14"}
    assert not practice_only(row, CFG)       # still on Bet now
    assert db.q("SELECT COUNT(*) AS n FROM picks")[0]["n"] == 40   # picks untouched


def test_log_and_grade(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBA3PT", "no", 0.70, won=15, n=40, days_ago=5)
    lines = log_today(db, CFG, NOW - timedelta(days=3))
    assert any("NBA threes No would move to practice" in l for l in lines)
    add(db, "KXNBA3PT", "no", 0.70, won=1, n=4, days_ago=1, start=500)   # after the suggestion
    g = graded(db, CFG, NOW)
    assert len(g) == 1 and g[0]["n"] == 4 and g[0]["won"] == 1


def test_card_renders(tmp_path):
    db = fresh(tmp_path)
    add(db, "KXNBA3PT", "no", 0.70, won=15, n=40)
    html = render_learning({"learning": review(db, CFG, NOW), "picks": []})
    assert "What the app learned" in html and "NBA threes No to practice only" in html
    assert render_learning({"learning": None}) == ""
