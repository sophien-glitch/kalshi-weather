"""Dec 27 audit fix 3 (her yes): the score at the moment you bought, from ESPN's play list."""
from datetime import datetime, timezone

from kweather import bet_scores


def _t(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


NBA = {"plays": [
    {"wallclock": "2026-12-25T17:10:33Z", "homeScore": 0, "awayScore": 0, "period": {"number": 1}, "clock": {"displayValue": "12:00"}},
    {"wallclock": "2026-12-25T18:39:28Z", "homeScore": 47, "awayScore": 59, "period": {"number": 3}, "clock": {"displayValue": "8:36"}},
    {"wallclock": "2026-12-25T19:49:36Z", "homeScore": 101, "awayScore": 110, "period": {"number": 4}, "clock": {"displayValue": "0:00"}},
]}
NFL = {"drives": {"previous": [{"plays": [
    {"wallclock": "2026-12-25T19:41:53Z", "homeScore": 7, "awayScore": 10, "period": {"number": 3}, "clock": {"displayValue": "14:21"}},
]}]}}


def test_score_at_takes_last_play_before_the_buy():
    assert bet_scores.score_at(NBA, _t("2026-12-25T18:50:00Z")) == (47, 59, 3, "8:36")
    assert bet_scores.score_at(NFL, _t("2026-12-25T19:45:00Z")) == (7, 10, 3, "14:21")


def test_no_score_before_first_play_or_long_after_last():
    assert bet_scores.score_at(NBA, _t("2026-12-25T17:00:00Z")) is None
    assert bet_scores.score_at(NBA, _t("2026-12-25T21:00:00Z")) is None
    assert bet_scores.score_at({}, _t("2026-12-25T18:00:00Z")) is None


def test_score_words():
    r = {"sport": "football/nfl", "home": "Cincinnati", "away": "Miami", "home_score": 7, "away_score": 10,
         "period": 3, "clock": "14:21"}
    assert bet_scores.score_words(r) == "Score then: Miami 10, Cincinnati 7, 3rd quarter, 14:21 left"
    r.update(sport="basketball/mens-college-basketball", period=1, clock="0:02")
    assert bet_scores.score_words(r).endswith("1st half, 0:02 left")
    r.update(sport="basketball/nba", period=5)
    assert bet_scores.score_words(r).endswith("overtime")
    r.update(sport="basketball/nba", period=3, clock="0.0")
    assert bet_scores.score_words(r).endswith(", end of the 3rd quarter")
    r.update(clock="0:00")
    assert bet_scores.score_words(r).endswith(", end of the 3rd quarter")
    r.update(clock="34.5")
    assert bet_scores.score_words(r).endswith("3rd quarter, 34 sec left") or bet_scores.score_words(r).endswith("3rd quarter, 35 sec left")
    # Not found: nothing at all, never a dash.
    assert bet_scores.score_words({"home": "A", "away": "B", "home_score": None}) == ""
    assert bet_scores.score_words(None) == ""


def test_bet_row_shows_score_line_only_when_found():
    from kweather import digest
    digest._SCORES = {("KXNFLPASSYDS-26DEC25MIACIN-CINJBURROW9-225", "2026-12-25T19:45:00+00:00"):
                      {"sport": "football/nfl", "home": "Cincinnati", "away": "Miami", "home_score": 7,
                       "away_score": 10, "period": 3, "clock": "14:21"}}
    try:
        assert digest._score_line({"ticker": "KXNFLPASSYDS-26DEC25MIACIN-CINJBURROW9-225",
                                   "bought_at": "2026-12-25T19:45:00+00:00"}).startswith("Score then: Miami 10")
        assert digest._score_line({"ticker": "OTHER", "bought_at": "x"}) == ""
    finally:
        digest._SCORES = {}


def test_run_saves_score_once(tmp_path, monkeypatch):
    from kweather import closing
    from kweather.sources import espn
    from kweather.storage import DB
    db = DB(str(tmp_path / "t.db"))
    tk = "KXNBAPTS-26DEC25CLENYK-NYKJBRUNSON11-25"
    db.x("INSERT INTO bet_results (key, source, ticker, label, status, bought_at) VALUES (?,?,?,?,?,?)",
         ("k", "kalshi", tk, "Jalen Brunson: 25+", "won", "2026-12-25T18:50:00+00:00"))
    db.x("INSERT OR REPLACE INTO market_starts (ticker, start) VALUES (?,?)", (tk, "2026-12-25T17:00:00+00:00"))
    db.commit()
    closing.use_db(db)
    board = {"events": [{"id": "401", "date": "2026-12-25T17:00Z", "competitions": [{"competitors": [
        {"homeAway": "home", "team": {"id": "18", "abbreviation": "NY", "displayName": "New York Knicks",
                                      "shortDisplayName": "Knicks", "location": "New York"}},
        {"homeAway": "away", "team": {"id": "5", "abbreviation": "CLE", "displayName": "Cleveland Cavaliers",
                                      "shortDisplayName": "Cavaliers", "location": "Cleveland"}}]}]}]}
    calls = {"sum": 0}
    monkeypatch.setattr(espn, "scoreboard", lambda http, sport, **p: board)

    def summ(http, sport, gid):
        calls["sum"] += 1
        return NBA
    monkeypatch.setattr(espn, "summary", summ)

    class Up:
        pass
    up = Up()
    up.db, up.http, up.now, up.now_iso = db, None, _t("2026-12-26T12:00:00Z"), "2026-12-26T12:00:00+00:00"
    assert bet_scores.run(up)["found"] == 1
    r = db.q("SELECT * FROM bet_scores")[0]
    assert (r["away"], r["away_score"], r["home"], r["home_score"]) == ("Cavaliers", 59, "Knicks", 47)
    bet_scores.run(up)
    assert calls["sum"] == 1   # looked up once
