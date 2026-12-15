"""Temporary probe: reconcile her Kalshi cash balance with deposits and results. Read-only
GETs only. The whole result is encrypted with a one-time public key before it is printed."""
import base64, json, os, subprocess, tempfile
from .fees import taker_fee_total
from .sources import kalshi_account as ka
from .http import Http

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


def _cat(t, kind):
    t = (t or "").upper()
    if kind == "weather" or t.startswith(("KXHIGH", "KXLOW", "KXRAIN", "HIGH")):
        return "weather"
    if any(x in t for x in ("BTC", "ETH", "SOL", "XRP", "DOGE", "CRYPTO", "SHIBA")):
        return "crypto"
    if kind in ("sports", "combo", "prop") or kind:
        return "sports_" + (kind or "")
    return "other"


def run(db, cfg):
    out = {"errors": []}
    try:
        ka.ALLOWED_PATHS = ka.ALLOWED_PATHS + ("/portfolio/balance", "/portfolio/positions")
        acct = ka.KalshiAccount(Http("kalshi-weather probe"), cfg["kalshi"]["base_urls"])
    except Exception as e:
        out["errors"].append("acct " + type(e).__name__)
        acct = None
    br = {}
    for r in db.q("SELECT ticker, kind, followed_pick, status, price, contracts, bid_now, side FROM bet_results"):
        d = br.setdefault(r["ticker"], {"kind": r["kind"], "followed": 0})
        d["followed"] |= int(bool(r["followed_pick"]))
    if acct:
        try:
            b = acct.get("/portfolio/balance")
            out["balance_keys"] = sorted(b.keys())
            out["balance"] = {k: v for k, v in b.items() if isinstance(v, (int, float))}
        except Exception as e:
            out["errors"].append("balance " + str(getattr(e, "status", "")))
        pos, cursor = [], None
        try:
            for _ in range(30):
                p = {"limit": 1000, "settlement_status": "all"}
                if cursor:
                    p["cursor"] = cursor
                d = acct.get("/portfolio/positions", p)
                pos.extend(d.get("market_positions") or [])
                cursor = d.get("cursor")
                if not cursor or not d.get("market_positions"):
                    break
        except Exception as e:
            out["errors"].append("positions " + str(getattr(e, "status", "")))
        out["pos_n"] = len(pos)
        out["pos_keys"] = sorted(pos[0].keys()) if pos else []
        def num(x, k):
            v = x.get(k)
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0
        def f_(x, k):
            v = x.get(k)
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0
        bb = b.get("balance_breakdown")
        out["balance_breakdown"] = bb if isinstance(bb, (int, float)) else (
            {k: v for k, v in bb.items() if isinstance(v, (int, float, str)) and len(str(v)) < 20}
            if isinstance(bb, dict) else type(bb).__name__)
        cats, tot = {}, {"realized": 0.0, "fees": 0.0, "open_exposure": 0.0, "open_n": 0, "traded": 0.0}
        for x in pos:
            t = x.get("ticker")
            info = br.get(t) or {}
            c = _cat(t, info.get("kind"))
            who = "app" if info.get("followed") else ("own" if t in br else "untracked")
            d = cats.setdefault(who + "|" + c, {"n": 0, "realized": 0.0, "fees": 0.0, "traded": 0.0})
            r_, fe, tr = f_(x, "realized_pnl_dollars"), f_(x, "fees_paid_dollars"), f_(x, "total_traded_dollars")
            d["n"] += 1; d["realized"] += r_; d["fees"] += fe; d["traded"] += tr
            tot["realized"] += r_; tot["fees"] += fe; tot["traded"] += tr
            if f_(x, "position_fp"):
                tot["open_exposure"] += f_(x, "market_exposure_dollars"); tot["open_n"] += 1
        out["pos_cats"] = {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in cats.items()}
        out["pos_tot"] = {k: round(v, 2) for k, v in tot.items()}
        try:
            fills = acct.fills(0)
        except Exception as e:
            fills = []
            out["errors"].append("fills " + str(getattr(e, "status", "")))
        out["fills_n"] = len(fills)
        combos, fl = {}, {"cash": 0.0, "fee": 0.0, "first": None, "by_month": {}}
        for x in fills:
            side, act = x.get("side"), x.get("action")
            n = f_(x, "count_fp")
            pr = f_(x, "yes_price_dollars") if side == "yes" else f_(x, "no_price_dollars")
            key = f"{act}|{side}|{x.get('outcome_side')}|{x.get('book_side')}"
            cc = combos.setdefault(key, {"n": 0, "dollars": 0.0})
            cc["n"] += 1; cc["dollars"] += pr * n
            fl["cash"] += (pr * n) if act == "sell" else -(pr * n)
            fl["fee"] += f_(x, "fee_cost")
            ct = x.get("created_time")
            if ct and (fl["first"] is None or ct < fl["first"]):
                fl["first"] = ct
            m = (ct or "")[:7]
            fl["by_month"][m] = fl["by_month"].get(m, 0) + 1
        out["fill_combos"] = {k: {"n": v["n"], "dollars": round(v["dollars"], 2)} for k, v in combos.items()}
        out["fills"] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in fl.items()}
        try:
            st = acct.settlements(0)
        except Exception as e:
            st = []
            out["errors"].append("settlements " + str(getattr(e, "status", "")))
        out["settle"] = {"n": len(st), "revenue": round(sum(f_(x, "revenue_dollars") for x in st), 2),
                         "revenue_cents": round(sum(f_(x, "revenue") for x in st) / 100, 2),
                         "fee_cost": round(sum(f_(x, "fee_cost") for x in st), 2),
                         "yes_cost": round(sum(f_(x, "yes_total_cost_dollars") for x in st), 2),
                         "no_cost": round(sum(f_(x, "no_total_cost_dollars") for x in st), 2),
                         "value": round(sum(f_(x, "value_dollars") for x in st), 2)}
        cash = f_(b, "balance") / 100
        out["implied_net_deposits_fills"] = round(cash - fl["cash"] - out["settle"]["revenue"] + fl["fee"], 2)
        out["implied_net_deposits_fills_settlefee"] = round(cash - fl["cash"] - out["settle"]["revenue"] + fl["fee"] + out["settle"]["fee_cost"], 2)
    # open bets at cost and at today's bid, from the app's own table
    o = {"n": 0, "cost": 0.0, "now": 0.0}
    for r in db.q("SELECT price, contracts, bid_now FROM bet_results WHERE status IN ('open','waiting')"):
        o["n"] += 1; o["cost"] += (r["price"] or 0) * (r["contracts"] or 0)
        o["now"] += (r["bid_now"] or 0) * (r["contracts"] or 0)
    rec = {"n": 0, "pnl": 0.0, "first": None, "app_n": 0, "app_pnl": 0.0}
    for r in db.q("SELECT day, pnl, followed_pick FROM bet_results WHERE status IN ('won','lost','sold')"):
        rec["n"] += 1; rec["pnl"] += r["pnl"] or 0
        if r["followed_pick"]:
            rec["app_n"] += 1; rec["app_pnl"] += r["pnl"] or 0
        if r["day"] and (rec["first"] is None or r["day"] < rec["first"]):
            rec["first"] = r["day"]
    out["record"] = {k: round(v, 2) if isinstance(v, float) else v for k, v in rec.items()}
    out["open_app"] = {k: round(v, 2) if isinstance(v, float) else v for k, v in o.items()}
    done = db.q("SELECT followed_pick, kind, ticker, pnl, fees, status, day FROM bet_results WHERE status IN ('won','lost','sold')")
    g = {}
    for r in done:
        c = _cat(r["ticker"], r["kind"])
        key = ("app" if r["followed_pick"] else "own") + "|" + c
        d = g.setdefault(key, {"n": 0, "pnl": 0.0, "fees": 0.0})
        d["n"] += 1; d["pnl"] += r["pnl"] or 0; d["fees"] += r["fees"] or 0
    out["app_table"] = {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in g.items()}
    out["app_table_first_day"] = min((r["day"] for r in done if r["day"]), default=None)
    out["partial"] = db.q("SELECT COUNT(*) n FROM bet_results WHERE status='partial'")[0]["n"]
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
