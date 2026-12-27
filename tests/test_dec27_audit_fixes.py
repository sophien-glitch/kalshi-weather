"""Dec 27 audit fixes 2, 3 and 6 (her yes): both versions of a Yes player bet, when you bought,
and app picks split by how close the price was to the app's."""
from datetime import datetime, timezone

from kweather import closing, digest, marks
from kweather.storage import DB


class FakeKalshi:
    def __init__(self, markets):
        self.markets = markets

    def markets_by_ticker(self, tickers):
        return {t: self.markets[t] for t in tickers if t in self.markets}


def _m(t, ya, status="active"):
    return {"ticker": t, "event_ticker": t.rsplit("-", 1)[0], "status": status,
            "yes_ask_dollars": str(ya), "yes_bid_dollars": str(ya - 0.01),
            "no_ask_dollars": str(round(1.01 - ya, 2)), "no_bid_dollars": str(round(1 - ya, 2))}


def test_twin_of():
    assert marks.twin_of("KXNBAPTS-26DEC27NOPCHI-NOPZWILL1-15") == "KXNBAPTSPROT-26DEC27NOPCHI-NOPZWILL1-15"
    assert marks.twin_of("KXNBAGAME-26DEC27NOPCHI-NOP") is None
    assert marks.twin_of("") is None


def test_twin_price_saved(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    t = "KXNBAPTS-26DEC27NOPCHI-NOPZWILL1-15"
    db.x("INSERT INTO picks (ticker, side, price, prob, created_at, run_id) VALUES (?,?,?,?,?,?)",
         (t, "yes", 0.85, 0.89, "2026-12-27T20:00:00+00:00", 1))
    db.commit()
    marks.mark_open_picks(db, FakeKalshi({t: _m(t, 0.85), marks.twin_of(t): _m(marks.twin_of(t), 0.87)}),
                          "2026-12-27T21:00:00+00:00")
    r = db.q("SELECT twin_ticker, twin_yes_ask FROM pick_marks WHERE ticker=?", (t,))[0]
    assert r["twin_ticker"] == marks.twin_of(t) and abs(r["twin_yes_ask"] - 0.87) < 1e-9


def test_twin_words():
    p = {"k_twin_ask": 0.87, "price": 0.85}
    over = digest._twin_words(p, "yes", 85)
    assert "Standard <span class='lc'>85¢</span>" in over
    assert "Injury-protected 87¢, over your limit" in over and "twover" in over
    under = digest._twin_words({"k_twin_ask": 0.85, "price": 0.86}, "yes", 86)
    assert "Injury-protected 85¢" in under and "over your limit" not in under
    # No picks stay as they are; no twin price, no line.
    assert digest._twin_words(p, "no", 85) == ""
    assert digest._twin_words({"k_twin_ask": None, "price": 0.85}, "yes", 85) == ""


def test_bought_words(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    t = "KXNBAPTS-26DEC26LALDEN-LALLJAMES23-25"
    db.x("INSERT OR REPLACE INTO market_starts (ticker, start) VALUES (?,?)", (t, "2026-12-27T01:00:00+00:00"))
    db.commit()
    closing.use_db(db)
    r = {"ticker": t, "bought_at": "2026-12-26T23:34:00+00:00"}
    assert digest._bought_words(r) == "Bought Dec 26, 6:34 PM ET, 1 hr 26 min before the start"
    r["bought_at"] = "2026-12-27T01:28:00+00:00"
    assert digest._bought_words(r) == "Bought Dec 26, 8:28 PM ET, 28 min after the start"
    # Unknown start: no start part, and nothing made up.
    assert digest._bought_words({"ticker": "KXOTHER-1", "bought_at": "2026-12-26T23:34:00+00:00"}) == \
        "Bought Dec 26, 6:34 PM ET"
    assert digest._bought_words({"ticker": t, "bought_at": None}) == ""


def test_app_price_split():
    rows = [{"price": 0.85, "app_price": 0.82}, {"price": 0.86, "app_price": 0.82},
            {"price": 0.78, "app_price": 0.82}, {"price": 0.80, "app_price": None}]
    near, far = digest.app_price_split(rows)
    assert [r["price"] for r in near] == [0.85, 0.80]
    assert [r["price"] for r in far] == [0.86, 0.78]
