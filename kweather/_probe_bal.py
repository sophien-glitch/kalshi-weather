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
        cats = {}
        tot = {"realized_pnl": 0.0, "fees_paid": 0.0, "open_exposure": 0.0, "open_n": 0}
        for x in pos:
            t = x.get("ticker")
            info = br.get(t) or {}
            c = _cat(t, info.get("kind"))
            who = "app" if info.get("followed") else ("own" if t in br else "older_untracked")
            key = who + "|" + c
            d = cats.setdefault(key, {"n": 0, "realized_pnl": 0.0, "fees_paid": 0.0, "traded": 0.0})
            d["n"] += 1
            d["realized_pnl"] += num(x, "realized_pnl"); d["fees_paid"] += num(x, "fees_paid")
            d["traded"] += num(x, "total_traded")
            tot["realized_pnl"] += num(x, "realized_pnl"); tot["fees_paid"] += num(x, "fees_paid")
            if num(x, "position"):
                tot["open_exposure"] += num(x, "market_exposure"); tot["open_n"] += 1
        out["pos_cats"] = {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in cats.items()}
        out["pos_tot"] = {k: round(v, 2) for k, v in tot.items()}
        try:
            fills = acct.fills(0)
        except Exception as e:
            fills = []
            out["errors"].append("fills " + str(getattr(e, "status", "")))
        out["fills_n"] = len(fills)
        out["fill_keys"] = sorted(fills[0].keys()) if fills else []
        f = {"buy": 0.0, "sell": 0.0, "fee_reported": 0.0, "fee_calc": 0.0, "first": None}
        for x in fills:
            side = x.get("side"); n = float(x.get("count") or 0)
            pc = x.get("yes_price") if side == "yes" else x.get("no_price")
            pr = (float(pc) / 100) if pc is not None else 0.0
            if x.get("action") == "sell":
                f["sell"] += pr * n
            else:
                f["buy"] += pr * n
            fc = x.get("fee_cost")
            if fc is not None:
                try:
                    f["fee_reported"] += float(fc)
                except ValueError:
                    pass
            if x.get("is_taker"):
                f["fee_calc"] += taker_fee_total(pr, int(n) or 1)
            ct = x.get("created_time")
            if ct and (f["first"] is None or ct < f["first"]):
                f["first"] = ct
        out["fills"] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in f.items()}
        try:
            st = acct.settlements(0)
        except Exception as e:
            st = []
            out["errors"].append("settlements " + str(getattr(e, "status", "")))
        out["settle_n"] = len(st)
        out["settle_keys"] = sorted(st[0].keys()) if st else []
        rev = sum(float(x.get("revenue") or 0) for x in st) / 100
        sfee = 0.0
        for x in st:
            try:
                sfee += float(x.get("fee_cost") or 0)
            except ValueError:
                pass
        out["settle"] = {"revenue": round(rev, 2), "fee_cost": round(sfee, 2)}
    # open bets at cost and at today's bid, from the app's own table
    o = {"n": 0, "cost": 0.0, "now": 0.0}
    for r in db.q("SELECT price, contracts, bid_now FROM bet_results WHERE status IN ('open','waiting')"):
        o["n"] += 1; o["cost"] += (r["price"] or 0) * (r["contracts"] or 0)
        o["now"] += (r["bid_now"] or 0) * (r["contracts"] or 0)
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
