"""Dec 27 (audit fix 7, her yes): a small, results-only copy of the database for the weekly
locked backup. It keeps picks, results, your bets and the tests, and leaves out the big raw
inputs (every price check, forecast member and odds line), which the app can fetch again.

    python -m kweather.results_copy make data/weather.db results.db
    python -m kweather.results_copy check results.db

`check` prints only passed or failed, never a number from the copy, because the repo's run
logs are public."""
import sqlite3
import sys

# Raw inputs: large, and fetched again from their sources. Everything else is copied.
LEAVE_OUT = {
    "evaluations", "forecast_members", "market_snapshots", "props_lines", "combo_checks",
    "raw_responses", "second_opinions", "official_forecasts", "point_forecasts", "weather_blend",
    "observations", "player_games", "nhl_box", "sports_odds", "college_games", "src_check",
    "sgo_game_lines", "poly_check", "pinnacle_odds",
}
# A copy that's missing any of these didn't work.
MUST_HAVE = ("picks", "bet_results", "settlements", "runs")


def make(src, dst):
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    tables = [(n, sql) for n, sql in s.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    kept = []
    for name, sql in tables:
        if name in LEAVE_OUT or not sql:
            continue
        d.execute(sql)
        cols = [r[1] for r in s.execute(f'PRAGMA table_info("{name}")')]
        q = ",".join(f'"{c}"' for c in cols)
        marks = ",".join("?" * len(cols))
        cur = s.execute(f'SELECT {q} FROM "{name}"')
        while True:
            rows = cur.fetchmany(5000)
            if not rows:
                break
            d.executemany(f'INSERT INTO "{name}" ({q}) VALUES ({marks})', rows)
        kept.append(name)
    d.commit()
    d.execute("VACUUM")
    d.close()
    s.close()
    return kept


def check(path):
    """True when the copy opens, passes SQLite's own check and holds rows in each key table."""
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            return False
        for t in MUST_HAVE:
            if not c.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone():
                return False
        return True
    except sqlite3.Error:
        return False


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "make":
        make(sys.argv[2], sys.argv[3])
        print("Results copy made.")
    elif len(sys.argv) >= 3 and sys.argv[1] == "check":
        ok = check(sys.argv[2])
        print("Results copy check: passed" if ok else "Results copy check: FAILED")
        sys.exit(0 if ok else 1)
    else:
        print(__doc__)
        sys.exit(2)
