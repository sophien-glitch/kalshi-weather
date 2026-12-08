"""Temporary probe. Her bets are private and the run log is public, so the whole result is
encrypted with a one-time public key before it is printed. Nothing readable about her
account reaches the log."""
import base64, json, os, subprocess, tempfile
from datetime import datetime, timedelta, timezone
from .kinds import same_market
from .fees import taker_fee_total

PUB = """-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwPubYOUJxaAVZeYRRFAp
/s9EMI+eS+n4x34fNGfSatP7T4omzm+5EGHWAEDgwpJ/OqdbPJsqHJB5HKyQg7qF
tP/pfhYx7CwCoVF6LL124EtpI+EgJreap65ahO+4MIB/qBRA61hJm9EsxOctvEbb
lKUDcxvpx8ZhANw5YArjotiULyht3Atnuq1tPylGzHIKk63PJZkD3/4UrNHvx8+Q
MCgfOGBJFzmHHwBOrC8BMme19bQbh8uHM0wP4dk5jDMsAi3xI+3zg3xZdL6LI8tp
gg2GNzSXF/bPvh0AbhpGSA2kv9XFdhp7x4h7qVzDtk9GqdhFe1qgIA6dbqRpKVVF
u5K48zv4nNYa8v1SIRiT+h8ptcrIG63uDIkEABrw5EYAGODeYITfwkXxolB4WATw
th/zUFyyRkDNNCrxPfFrqJ79+LZeHbQxosLjABT5ws+mQQ/PzJ4zDQr/Hnj/Tk6u
4mpm8mYg93s1Hl8H2a3Ci8Y7kVqI3KudgZdnjxnDdWb7AgMBAAE=
-----END PUBLIC KEY-----"""


def _et_hour(iso):
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (t - timedelta(hours=5)).hour
    except Exception:
        return None


def _hours(a, b):
    try:
        ta = datetime.fromisoformat(str(a).replace("Z", "+00:00"))
        tb = datetime.fromisoformat(str(b).replace("Z", "+00:00"))
        return (tb - ta).total_seconds() / 3600
    except Exception:
        return None


def run(db):
    out = {}
    picks = db.q("SELECT * FROM picks")
    pick_by = {(p["ticker"], p["side"]): p for p in picks}
    bets = db.q("SELECT * FROM bet_results")
    def k(b): return (same_market(b["ticker"]), b["side"])
    def is_weather_bet(b):
        p = pick_by.get(k(b))
        return (b["kind"] == "weather") or (p is not None and p["category"] == "weather")
    done = [b for b in bets if b["status"] in ("won", "lost", "sold")]
    out["bets_all_done"] = len(done)
    out["bets_kinds"] = {}
    for b in done:
        kk = b["kind"] or "none"; d = out["bets_kinds"].setdefault(kk, [0, 0.0]); d[0] += 1; d[1] += b["pnl"] or 0
    nw = [b for b in done if not is_weather_bet(b)]
    fol = [b for b in nw if b["followed_pick"]]
    def tot(rs):
        return {"n": len(rs), "won": sum(r["status"] == "won" for r in rs), "lost": sum(r["status"] == "lost" for r in rs),
                "sold": sum(r["status"] == "sold" for r in rs), "pnl": round(sum(r["pnl"] or 0 for r in rs), 2),
                "paid": round(sum((r["price"] or 0) * (r["contracts"] or 0) for r in rs), 2),
                "contracts": sum(r["contracts"] or 0 for r in rs),
                "fees": round(sum(r["fees"] or 0 for r in rs), 2),
                "first_day": min((r["day"] or "9") for r in rs) if rs else None}
    out["followed_nonweather"] = tot(fol)
    out["own_nonweather"] = tot([b for b in nw if not b["followed_pick"]])
    # by month
    out["followed_by_week"] = {}
    for b in fol:
        try:
            wk = datetime.fromisoformat(b["day"]).strftime("%Y-%W")
        except Exception:
            wk = "?"
        d = out["followed_by_week"].setdefault(wk, [0, 0.0]); d[0] += 1; d[1] = round(d[1] + (b["pnl"] or 0), 2)
    # practice picks she bet vs not (non-weather, finished)
    bet_keys = {k(b) for b in bets}
    fin = [p for p in picks if p["result"] and p["category"] != "weather"]
    yes_bet = [p for p in fin if (p["ticker"], p["side"]) in bet_keys]
    no_bet = [p for p in fin if (p["ticker"], p["side"]) not in bet_keys]
    def ptot(rs):
        return {"n": len(rs), "w": sum(p["result"] == "won" for p in rs),
                "pnl10": round(sum(p["pnl_dollars"] or 0 for p in rs), 2)}
    out["practice_she_bet"] = ptot(yes_bet)
    out["practice_not_bet"] = ptot(no_bet)
    def bucket(p):
        tier = p["tier"] or "edge"
        if tier in ("smaller", "paused"):
            return "smaller/paused tier"
        if p["category"] == "props" and p["side"] == "yes" and tier != "likely" and str(p["created_at"]) >= "2026-11-24" and str(p["created_at"]) < "2026-12-06":
            return "yes props while hidden"
        h = _hours(p["created_at"], p["last_flagged_at"])
        if h is not None and h < 1:
            return "on list under 1 hour"
        eh = _et_hour(p["created_at"])
        if eh is not None and (eh < 8):
            return "first shown midnight-8am"
        return "other"
    out["not_bet_buckets"] = {}
    for p in no_bet:
        d = out["not_bet_buckets"].setdefault(bucket(p), {"n": 0, "pnl10": 0.0})
        d["n"] += 1; d["pnl10"] = round(d["pnl10"] + (p["pnl_dollars"] or 0), 2)
    out["she_bet_buckets"] = {}
    for p in yes_bet:
        d = out["she_bet_buckets"].setdefault(bucket(p), {"n": 0, "pnl10": 0.0})
        d["n"] += 1; d["pnl10"] = round(d["pnl10"] + (p["pnl_dollars"] or 0), 2)
    # selling early
    mk = {r["ticker"]: r for r in db.q("SELECT * FROM bet_markets")}
    def payout(b):
        p = pick_by.get(k(b))
        if p is not None and p["result"] in ("won", "lost"):
            return 1.0 if p["result"] == "won" else 0.0
        m = mk.get(b["ticker"]) or mk.get(same_market(b["ticker"]))
        if m and m["result"] in ("yes", "no"):
            return 1.0 if (m["result"] == b["side"]) else 0.0
        return None
    def sells(rs):
        groups = {}
        for b in rs:
            if b["status"] != "sold" or b["sold_price"] is None:
                continue
            pay = payout(b)
            sp, n = b["sold_price"], b["contracts"] or 0
            g = "sold under 10c" if sp < 0.10 else ("sold 90c+" if sp >= 0.90 else ("sold above cost" if sp > (b["price"] or 0) else "sold below cost"))
            d = groups.setdefault(g, {"n": 0, "known": 0, "would_win": 0, "sold_pnl": 0.0, "hold_minus_sold": 0.0})
            d["n"] += 1; d["sold_pnl"] = round(d["sold_pnl"] + (b["pnl"] or 0), 2)
            if pay is None:
                continue
            d["known"] += 1; d["would_win"] += int(pay == 1.0)
            d["hold_minus_sold"] = round(d["hold_minus_sold"] + n * (pay - sp) + taker_fee_total(sp, n), 2)
        return groups
    out["sells_followed_nonweather"] = sells(fol)
    out["sells_all_nonweather"] = sells(nw)
    blob = json.dumps(out, default=str).encode()
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "pub.pem"), "w").write(PUB)
        key = os.urandom(32).hex().encode()
        open(os.path.join(d, "k"), "wb").write(key)
        ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", os.path.join(d, "pub.pem"),
                             "-in", os.path.join(d, "k"), "-pkeyopt", "rsa_padding_mode:oaep"], capture_output=True, check=True).stdout
        ct = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-pass",
                             "file:" + os.path.join(d, "k"), "-a", "-A"], input=blob, capture_output=True, check=True).stdout
    print("PROBEKEY " + base64.b64encode(ek).decode())
    print("PROBEDATA " + ct.decode())
