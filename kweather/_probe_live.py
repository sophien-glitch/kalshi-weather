"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwDov5MmUskIeSv7b/bWK
w36YqRFkP26lT/Xvrjzqp8Pemwoh127u55xe7OpfaTwgIW6cOzyeLPnTfGDOVD20
wqKXvGdepDn+25OPnn8UYIZl2Np/ARi/1eHyucuMMd0EdbWIV1EZL58hHX4XG1d1
fUBa2YailkYiAzKA58R7T9vjVDGyliKij34j1EVHOEA1lwN0lVKwZO36x4e7VBjW
723xRxCQ4CnetMecZD9MQPH3Ry8qqxkzJDPR/e4+MALivQaYrogEmp2iKy+8bnH6
PhNSf9ua4cpqymH2igbZAJGhSdA9LCSyuAmULsMaE6ljSKyrpXt2wIo+BbxXWnV7
JAd++5DaydbbyT0XXuFnKqMqw0QF5hBX2yIEwxdgJg7jK3vtGEvh1XBZyYjpT1qk
DTEVz8AnFDg4rmcDfNthUAVCwvp1bYrfywAIxj1/EgQUf2Vhamw2vXzpcOCXQZes
MaQyw69qFDG7dZafM6QmvSVrOmOhrYLqcC2N5F9zXYO5AgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
    from .hourly_practice import live_result, band_of, favorite_result, settings as hs
    from .learning import practice_reason
    from .fees import taker_fee_total
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def t(s):
        x = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return x if x.tzinfo else x.replace(tzinfo=timezone.utc)
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    # A. hourly real price
    try:
        old = {r["ticker"]: r for r in db.q("SELECT * FROM hourly_practice")}
        over = int(hs(cfg).get("over_cents", 1))
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        ev = defaultdict(list)
        rows = db.q("SELECT * FROM hourly_live")
        P("LIVE_ROWS", len(rows))
        for r in rows:
            ev[r["event"]].append(r)
            if r["result"] not in ("yes", "no"):
                continue
            won, pnl = live_result(r["side"], r["price"], r["result"])
            mid = ((r["yes_bid"] or 0) + (r["yes_ask"] or 0)) / 2
            yes_now = r["price"] if r["side"] == "yes" else 1 - r["price"]
            lo, hi = band_of(yes_now)
            bnd = "%02d-%02d" % (round(lo * 100), round(min(hi, 1) * 100))
            ct = t(r["close_time"]).astimezone(ET)
            spread = round(((r["yes_ask"] or 0) - (r["yes_bid"] or 0)) * 100)
            sp = "0-2" if spread <= 2 else "3-5" if spread <= 5 else "6-15" if spread <= 15 else "16+"
            ml = r["mins_left"] or 0
            mb = "0-20" if ml < 20 else "20-40" if ml < 40 else "40-60"
            hr = ct.hour
            hb = "00-06" if hr < 6 else "06-12" if hr < 12 else "12-18" if hr < 18 else "18-24"
            o = old.get(r["ticker"])
            oldres = o["result"] if o else None
            for k in (("ALL",), ("band", bnd), ("city", r["series"]), ("band_city", bnd, r["series"]),
                      ("spread", sp), ("band_spread", bnd, sp), ("mins", mb), ("band_mins", bnd, mb),
                      ("hour", hb), ("band_hour", bnd, hb), ("day", ct.date().isoformat()),
                      ("res_match_old", oldres == r["result"] if o else "no_old_row")):
                x = g[k]; x[0] += 1; x[1] += won; x[2] += r["price"]; x[3] += pnl
            if bnd == "65-85":
                op = o["yes_price"] if o else None
                P("B6585", r["series"], ct.strftime("%m-%d %H:%M"), "mins", round(ml), "bid", r["yes_bid"], "ask", r["yes_ask"],
                  "side", r["side"], "paid", r["price"], "res", r["result"], "old_yes", op, "old_trades", o["trades"] if o else None,
                  "old_res", oldres, "logged", str(r["logged_at"])[:16], "ticker", r["ticker"][-14:])
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("HL", k, "n=%d won=%d price_exp=%.1f pnl=%+.2f" % tuple(x))
        # per event: how many brackets logged, how many Yes bought, sum of yes mids
        es = defaultdict(int)
        for e, rs in ev.items():
            ny = sum(1 for r in rs if r["side"] == "yes")
            es[("brackets", len(rs))] += 1
            es[("yes_bought", ny)] += 1
        P("EVENTS", len(ev), json.dumps({"%s=%s" % k: v for k, v in sorted(es.items())}))
        # old way, same 65-85 band, last 3 days vs before
        g2 = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in old.values():
            if r["yes_price"] is None:
                continue
            side, won, pnl = favorite_result(r["yes_price"], r["result"], over, 0.07)
            lo, hi = band_of(r["yes_price"])
            if round(lo * 100) != 65:
                continue
            day = t(r["close_time"]).astimezone(ET).date().isoformat()
            per = "dec21+" if day >= "2026-12-21" else "before"
            for k in (("old6585", per), ("old6585_city", per, r["series"])):
                x = g2[k]; x[0] += 1; x[1] += won; x[2] += r["yes_price"]; x[3] += pnl
        for k, x in sorted(g2.items(), key=lambda kv: str(kv[0])):
            P("OLD", k, "n=%d won=%d yes_sum=%.1f pnl=%+.2f" % tuple(x))
    except Exception:
        P("A ERR", traceback.format_exc()[-800:])
    # B. early vs late Bet now player picks since the wait was dropped
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        g = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        nopen = defaultdict(int)
        for r in db.q("SELECT * FROM picks WHERE category='props' AND market_date >= '2026-12-14'"):
            r = dict(r)
            st = starts.get(r["ticker"])
            if not st or not r.get("created_at"):
                continue
            why = practice_reason(r, cfg)
            is3 = str(r["ticker"]).startswith("KXNBA3PT") and r["side"] == "no"
            if why and not (is3 and why == "NBA threes No"):
                continue
            hours = (t(st) - t(r["created_at"])).total_seconds() / 3600
            if hours < 0:
                continue
            el = "early" if hours >= 3 else "late"
            era = "after_drop" if r["created_at"] >= "2026-12-21T13:00" else "before_drop"
            md = str(r["market_date"])[:10]
            if r["result"] not in ("won", "lost"):
                nopen[(era, el, md)] += 1
                continue
            win = r["result"] == "won"
            hb = "3-6h" if hours < 6 else "6-12h" if hours < 12 else "12h+"
            for k in ((era, el), (era, el, md), (era, el, "threesNo" if is3 else "other"),
                      (era, "early_hours", hb) if el == "early" else (era, "late", "x")):
                x = g[k]; x[0] += 1; x[1] += win; x[2] += r["prob"] or 0; x[3] += r["price"]; x[4] += pnl1(r["price"], win)
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("WAIT", k, "n=%d won=%d app_exp=%.1f price_exp=%.1f pnl=%+.2f" % tuple(x))
        P("WAITOPEN", json.dumps({"|".join(k): v for k, v in sorted(nopen.items())}))
        # her app bets on Dec 21+ games by how early the pick showed
        pk = {(p["ticker"], p["side"]): p for p in db.q("SELECT * FROM picks WHERE market_date >= '2026-12-20'")}
        hb = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for b in db.q("SELECT * FROM bet_results WHERE followed_pick=1"):
            if b["status"] not in ("won", "lost", "sold"):
                continue
            gd = _game_day(b)
            if gd < "2026-12-21":
                continue
            p = pk.get((b["ticker"], b["side"]))
            st = starts.get(b["ticker"])
            if not p or not st or p["category"] != "props":
                el = "not_player_pick"
            else:
                el = "early" if (t(st) - t(p["created_at"])).total_seconds() / 3600 >= 3 else "late"
            x = hb[(gd, el)]; x[0] += 1; x[1] += b["status"] == "won"; x[2] += b["pnl"] or 0; x[3] += b["price"] or 0
        for k, x in sorted(hb.items()):
            P("HERBETS", k, "n=%d won=%d pnl=%+.2f price_sum=%.2f" % tuple(x))
    except Exception:
        P("B ERR", traceback.format_exc()[-800:])
    return "\n".join(out)


def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            t = _summary(db, cfg)
        except Exception:
            import traceback
            t = "ERR " + traceback.format_exc()
    data = zlib.compress(t.encode(), 9)
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    ct = Fernet(key).encrypt(data)
    pub = serialization.load_pem_public_key(PUB)
    ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    print("PROBEKEY " + base64.b64encode(ek).decode())
    s = ct.decode()
    for i in range(0, len(s), 3000):
        print("PROBECT %04d %s" % (i // 3000, s[i:i + 3000]))
