"""Dec 21: hourly weather logged at Kalshi's real ask (her "start it now"), and the wait dropped."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import yaml

from kweather import hourly_practice as hp
from kweather.digest import early_until
from kweather.storage import DB

NOW = datetime(2026, 12, 21, 15, 40, tzinfo=timezone.utc)


def _m(t, close_min, bid, ask, result=None):
    return {"ticker": t, "event_ticker": "EV", "close_time": (NOW + timedelta(minutes=close_min)).isoformat(),
            "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
            "no_bid_dollars": f"{1 - ask:.4f}", "no_ask_dollars": f"{1 - bid:.4f}", "result": result}


class FakeKalshi:
    def __init__(self, markets, settled=None):
        self.markets, self.settled = markets, settled or {}

    def open_markets(self, series):
        return self.markets

    def markets_by_ticker(self, tickers):
        return {t: {"ticker": t, "result": self.settled[t]} for t in tickers if t in self.settled}


def _up(tmp_path, kalshi, now=NOW, db=None):
    cfg = {"picks": {"fee_rate": 0.07, "hourly_practice": {"enabled": True, "series": ["KXTEMPMIAH"],
                                                           "live_window_minutes": 60}}}
    db = db or DB(str(tmp_path / "t.db"))
    return SimpleNamespace(cfg=cfg, db=db, kalshi=kalshi, now=now, now_iso=now.isoformat(timespec="seconds"))


def test_live_pick_uses_the_real_ask_for_the_favored_side():
    assert hp.live_pick(0.60, 0.64) == ("yes", 0.64)
    assert hp.live_pick(0.10, 0.14, 0.90) == ("no", 0.90)
    assert hp.live_pick(0.10, 0.14) == ("no", 0.90)      # no ask from 1 - Yes bid
    assert hp.live_pick(None, 0.5) is None
    assert hp.live_pick(0.98, 1.0) is None                # nothing to buy at $1


def test_logs_each_hour_once_inside_the_window_then_grades_at_that_price(tmp_path):
    k = FakeKalshi([_m("A", 20, 0.60, 0.64), _m("B", 50, 0.02, 0.04), _m("C", 90, 0.5, 0.52)])
    up = _up(tmp_path, k)
    assert hp.record_live(up) == (2, 0)                   # C closes in 90 minutes: not yet
    assert hp.record_live(up) == (0, 0)                   # logged once
    later = NOW + timedelta(hours=1)
    k.markets, k.settled = [], {"A": "yes", "B": "yes"}
    up2 = _up(tmp_path, k, later, up.db)
    assert hp.record_live(up2) == (0, 2)
    d = hp.live_stats(up2.db, up2.cfg)
    fa = hp.fee_per_contract(0.64, 10, 0.07)
    fb = hp.fee_per_contract(0.98, 10, 0.07)
    assert d["n"] == 2 and d["won"] == 1
    assert abs(d["pnl"] - ((1 - 0.64 - fa) + (-0.98 - fb))) < 1e-9
    assert abs(d["exp"] - (0.64 + 0.98)) < 1e-9


def test_wait_is_off_in_config():
    cfg = yaml.safe_load(open("config.yaml"))
    assert not (cfg.get("picks") or {}).get("place_within_hours")
    p = {"category": "props"}
    assert early_until(p, cfg, 1_800_000_000_000) is None
