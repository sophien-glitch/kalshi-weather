"""Dec 27 (her yes): the waiting-order test and hourly weather count each game or hour on its own
Eastern day. Before, an evening game (after 7 PM Eastern) counted on the next UTC day, so the
waiting test read "Dec 8 to 27" on the evening of Dec 26."""
from kweather.closing import eastern_day


def test_evening_game_stays_on_its_day():
    assert eastern_day("2026-12-27T00:30:00+00:00") == "2026-12-26"   # 7:30 PM Eastern Dec 26
    assert eastern_day("2026-12-26T18:00:00Z") == "2026-12-26"
    assert eastern_day("2026-12-27T05:30:00+00:00") == "2026-12-27"   # 12:30 AM Eastern Dec 27


def test_hour_closing_at_midnight_counts_the_day_before():
    assert eastern_day("2026-12-27T05:00:00+00:00", 1) == "2026-12-26"
    assert eastern_day("2026-12-27T04:00:00+00:00", 1) == "2026-12-26"


def test_unreadable_falls_back():
    assert eastern_day(None) is None
    assert eastern_day("2026-12-26") == "2026-12-26"


def test_waiting_stats_days(tmp_path):
    from kweather.storage import DB
    from kweather.waiting_practice import SCHEMA, waiting_stats
    db = DB(str(tmp_path / "t.db"))
    db.x(SCHEMA)
    for i, (start, res) in enumerate((("2026-12-08T00:30:00+00:00", "won"), ("2026-12-27T01:00:00+00:00", "lost")), 1):
        db.x("INSERT INTO picks (id, ticker, side, price, prob, created_at, run_id, result) VALUES (?,?,?,?,?,?,?,?)",
             (i, f"KXNBAPTS-26DEC0{i}X-Y-{i}", "yes", 0.8, 0.9, start, 1, res))
        db.x("INSERT INTO waiting_practice VALUES (?,?,?,?,?,?,?,?,?,?,?)",
             (i, f"KXNBAPTS-26DEC0{i}X-Y-{i}", "yes", 0.8, 0.78, start, start, 1, 1, 0, start))
    db.commit()
    w = waiting_stats(db)
    assert (w["first"], w["last"]) == ("2026-12-07", "2026-12-26")
