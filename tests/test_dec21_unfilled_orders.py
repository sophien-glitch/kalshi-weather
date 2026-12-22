"""Dec 21 (her "Do it"): orders that didn't fill leave You have and show on Skipped through the end
of their game day; a list note over 2 lines fails the look check."""
import html
from datetime import date

from kweather.bets import save_unfilled
from kweather.digest import _unfilled_by_day, _unfilled_group, _wait_only
from kweather.look_check import problems
from kweather.storage import DB

TK = "KXNFLREC-26DEC20JACHOU-JACBTHOMAS7-2"


class Acct:
    def canceled_orders(self, min_ts):
        self.min_ts = min_ts
        return [{"order_id": "a", "ticker": TK, "side": "no", "action": "buy", "initial_count_fp": "1.00",
                 "fill_count_fp": "0.00", "no_price_dollars": "0.6500", "created_time": "2026-12-20T16:00:00Z"},
                {"order_id": "b", "ticker": TK, "side": "no", "action": "buy", "initial_count_fp": "2.00",
                 "fill_count_fp": "2.00", "no_price_dollars": "0.6500"},          # filled: not unfilled
                {"order_id": "c", "ticker": TK, "side": "no", "action": "sell", "initial_count_fp": "1.00",
                 "fill_count_fp": "0.00", "no_price_dollars": "0.9000"}]          # a sell: not a bet


class Res:
    def market(self, t):
        return {"title": "Brian Thomas Jr. (Jacksonville): 2+ receptions", "label": None}


def test_saves_only_unfilled_buys():
    db = DB(":memory:")
    a = Acct()
    save_unfilled(db, a, Res(), "2026-12-20T18:16:00+00:00")
    rows = db.q("SELECT * FROM unfilled_orders")
    assert len(rows) == 1 and rows[0]["unfilled"] == 1 and abs(rows[0]["price"] - 0.65) < 1e-9
    from datetime import datetime, timezone, timedelta
    want = (datetime(2026, 12, 20, 18, 16, tzinfo=timezone.utc) - timedelta(hours=36)).timestamp()
    assert abs(a.min_ts - want) < 1                                    # orders that ended in the last 36 hours


def test_skipped_group_until_end_of_game_day():
    rows = [{"ticker": TK, "side": "no", "price": 0.65, "unfilled": 1.0,
             "title": "Brian Thomas Jr. (Jacksonville): 2+ receptions"}]
    g = {"unfilled": rows}
    assert date(2026, 12, 20) in _unfilled_by_day(g, date(2026, 12, 20))
    assert not _unfilled_by_day(g, date(2026, 12, 21))           # gone the next day
    h = html.unescape(_unfilled_group(rows, [], g))
    assert "Orders that didn't fill" in h and "Shown until the end of the game day." in h
    assert "No · 1 at 65¢ · cancelled or expired" in h
    assert "data-live='order'" in h


def test_wait_only_and_list_note_rule():
    mine = {(TK, "no"): {"open": 0, "waiting": 1.0, "done": False}}
    assert _wait_only(mine, {"ticker": TK, "side": "no", "category": "props", "label": ""})
    held = {(TK, "no"): {"open": 1.0, "waiting": 1.0, "done": False}}
    assert not _wait_only(held, {"ticker": TK, "side": "no", "category": "props", "label": ""})
    page = ("<section id='picks'><p class='sub'>" + "word " * 30 + "</p><div class='card list'></div></section>")
    assert ("notes", "a note over 2 lines above a list, on Picks") in problems(page)
