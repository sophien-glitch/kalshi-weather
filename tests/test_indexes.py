from kweather.storage import DB


def test_price_lookups_use_an_index(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    plan = " ".join(r[3] for r in db.conn.execute(
        "EXPLAIN QUERY PLAN SELECT evaluated_at, side, price FROM evaluations WHERE ticker=? "
        "AND price IS NOT NULL ORDER BY evaluated_at DESC", ("X",)))
    assert "evaluations_ticker" in plan
    plan = " ".join(r[3] for r in db.conn.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM evaluations WHERE run_id=? AND category=?", (1, "props")))
    assert "evaluations_run" in plan
