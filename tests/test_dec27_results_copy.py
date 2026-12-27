"""Dec 27 audit fix 7: the results-only copy keeps results and leaves out raw inputs."""
import sqlite3

from kweather import results_copy
from kweather.storage import DB


def test_make_and_check(tmp_path):
    src = str(tmp_path / "w.db")
    db = DB(src)
    db.x("INSERT INTO runs (kind, started_at) VALUES ('update', '2026-12-27T12:00:00+00:00')")
    db.x("INSERT INTO picks (ticker, side, price, prob, created_at, run_id) VALUES ('T-1','yes',0.8,0.9,'x',1)")
    db.x("INSERT INTO settlements VALUES ('T-1','T','yes',NULL,'x')")
    db.x("INSERT INTO bet_results (key, source, status) VALUES ('k','kalshi','won')")
    db.x("INSERT INTO raw_responses (source, fetched_at) VALUES ('kalshi','x')")
    db.commit()
    dst = str(tmp_path / "r.db")
    kept = results_copy.make(src, dst)
    assert "bet_results" in kept and "raw_responses" not in kept and "evaluations" not in kept
    c = sqlite3.connect(dst)
    assert c.execute("SELECT ticker FROM picks").fetchone()[0] == "T-1"
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "raw_responses" not in names
    assert results_copy.check(dst)


def test_check_fails_on_bad_file(tmp_path):
    p = tmp_path / "bad.db"
    p.write_bytes(b"not a database")
    assert not results_copy.check(str(p))
    empty = str(tmp_path / "empty.db")
    sqlite3.connect(empty).execute("CREATE TABLE picks (x)")
    assert not results_copy.check(empty)
