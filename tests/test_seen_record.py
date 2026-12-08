"""Dec 8: the Record's first card is picks she saw or bet, at her share size; practice on
every pick sits under it as one smaller line."""
import json
import re

from kweather import digest


def _g(rows, results):
    return {"bets": {"rows": rows}, "seen_results": results}


def test_seen_card_carries_results_and_her_app_bets_only():
    rows = [
        {"ticker": "KXNBAPTSPROT-26DEC08X-Y-20", "side": "no", "followed_pick": 1, "kind": "sports",
         "status": "won", "pnl": 0.3, "price": 0.7, "contracts": 1, "at": "2026-12-08T20:00:00", "day": "2026-12-08"},
        {"ticker": "KXNBAPTS-26DEC08X-Z-20", "side": "yes", "followed_pick": 1, "kind": "sports",
         "status": "open", "pnl": None, "price": 0.4, "contracts": 2, "at": "2026-12-08T21:00:00", "day": "2026-12-08"},
        {"ticker": "KXHIGHNY-26DEC08-B40.5", "side": "no", "followed_pick": 1, "kind": "weather",
         "status": "lost", "pnl": -0.5, "price": 0.5, "contracts": 1, "at": "2026-12-08T10:00:00", "day": "2026-12-08"},
        {"ticker": "KXNBAGAME-26DEC08AB-A", "side": "yes", "followed_pick": 0, "kind": "sports",
         "status": "won", "pnl": 0.2, "price": 0.8, "contracts": 1, "at": "2026-12-08T10:00:00", "day": "2026-12-08"},
    ]
    html = digest._seen_card(_g(rows, [{"ticker": "T1", "side": "yes", "result": "won"},
                                       {"ticker": "T2", "side": "no", "result": "lost"}]))
    assert "Picks you saw, at your share size" in html
    data = json.loads(re.search(r"id='seendata'>(.*?)</script>", html).group(1))
    assert data["res"] == {"T1|yes": 1, "T2|no": 0}
    keys = [b["k"] for b in data["bets"]]
    # twin ticker maps to the pick's, weather and her own picks stay out
    assert keys == ["KXNBAPTS-26DEC08X-Y-20|no", "KXNBAPTS-26DEC08X-Z-20|yes"]
    assert data["bets"][0] == {"k": "KXNBAPTS-26DEC08X-Y-20|no", "at": "2026-12-08T20:00:00",
                               "done": 1, "pnl": 0.3, "paid": 0.7}
    assert data["bets"][1]["done"] == 0 and data["bets"][1]["pnl"] is None


def test_seen_card_cannot_break_out_of_its_script():
    html = digest._seen_card(_g([], [{"ticker": "</script><b>x", "side": "yes", "result": "won"}]))
    assert "</script><b>" not in html


def test_page_script_watches_bet_now_only():
    assert "kw-seen-v1" in digest.SEEN_JS
    assert "[data-pane='picks:now'] [data-live='pick']" in digest.SEEN_JS
