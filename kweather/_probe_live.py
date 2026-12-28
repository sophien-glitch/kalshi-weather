"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA2OQyyuNTQuOVY4upp2sc
8b8APju+YRYpt5ofW4ePCK1lJCnCXGNWUPvo/erF2R1tvCeZgGf4SEJitJ1pVW0f
BkH5O+bX6rNi5C4fzNvZ0NZe0ijlfHb1kblrnI1VeLN/qbAYwYtHI5OdNXYjdkFx
RY6wRe4bWm4qp7aN1p1rAcGTtcRFbm3AaLWAohyWVynS2O7C6ymin0wf+GXVOLkF
+sxnNqDessl+SMIYVLJTRAkoQJf+XCnUzu6m18WHFbG+BBblB5/ThXSj3fdAuzZY
EbFSDDHk6vRV10oP7bSdX1MJxKMNFrc7WJAw+b4UNcO9c6a48/yJGxVCfjx1ghum
eeA3Dl6EPcEwIG5ZSEPl404S5XW/V9nRRx7pj9Tyxa12H66Q6sb866nZZJ2SzuEC
nWQqd3i3EvdNM3u8U6YfjY6UFv4Yy5BCyfXwqUqXoWx1+QDDZr52o21BY49mhbl0
1zvr4XwBm0hUxPZp1ZscIxzfbgk2ahaRJPqi/qMUtx2HAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    from collections import defaultdict
    out = ["START"]
    try:
        from .learning import on_bet_now, pick_group, kind_name
        P = []
        for r in db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND created_at >= '2026-11-20'"):
            try:
                if not on_bet_now(r, cfg): continue
                k = kind_name(pick_group(r))
            except Exception:
                continue
            keys = r.keys()
            P.append([k, r["tier"] if "tier" in keys else None, r["ev_cents"], r["price"], r["prob"],
                      1 if r["result"] == "won" else 0, str(r["created_at"])[:19], r["side"], r["category"]])
        out.append("PICKS " + json.dumps(P))
        pk = {}
        for r in db.q("SELECT ticker, side, tier, ev_cents, price, prob, category FROM picks"):
            pk[(r["ticker"], r["side"])] = (r["tier"], r["ev_cents"], r["price"], r["prob"], r["category"])
        from .kinds import same_market
        B = []
        cols = [c[1] for c in db.q("PRAGMA table_info(bet_results)")]
        for r in db.q("SELECT * FROM bet_results"):
            d = dict(r)
            if d.get("status") not in ("won", "lost", "sold"): continue
            t = pk.get((d["ticker"], d["side"])) or pk.get((same_market(d["ticker"] or ""), d["side"]))
            B.append([d.get("followed_pick"), t[0] if t else None, t[1] if t else None, d.get("price"),
                      d.get("app_price"), d.get("contracts"), d.get("fees"), d.get("pnl"), d.get("status"),
                      str(d.get("bought_at") or d.get("day") or "")[:19], t[4] if t else None])
        out.append("BETS " + json.dumps(B))
        # weather: app anchor and Kalshi-implied high vs the settled bracket
        W = []
        win = {}
        for r in db.q("""SELECT s.ticker, m.floor, m.cap, m.strike_type, m.market_date, m.city FROM settlements s
                         JOIN bet_markets m ON m.ticker=s.ticker WHERE s.result='yes' AND s.ticker LIKE 'KXHIGH%'"""):
            win[(r["city"], r["market_date"])] = (r["floor"], r["cap"], r["strike_type"])
        if not win:
            for r in db.q("""SELECT DISTINCT s.ticker, ms.floor, ms.cap, ms.strike_type, ms.market_date, ms.city
                             FROM settlements s JOIN market_snapshots ms ON ms.ticker=s.ticker
                             WHERE s.result='yes' AND s.ticker LIKE 'KXHIGH%'"""):
                win[(r["city"], r["market_date"])] = (r["floor"], r["cap"], r["strike_type"])
        for (city, d), (fl, cp, st) in win.items():
            a = db.q("""SELECT anchor_f, evaluated_at FROM weather_blend WHERE city=? AND market_date=?
                        AND evaluated_at < ? ORDER BY evaluated_at DESC LIMIT 1""", (city, d, d + "T16:00:00"))
            if not a: continue
            snaps = db.q("""SELECT floor, cap, strike_type, yes_bid, yes_ask FROM market_snapshots WHERE city=? AND market_date=?
                            AND category='weather' AND fetched_at <= ? AND fetched_at >= ?""",
                         (city, d, d + "T16:00:00", d + "T13:00:00"))
            W.append([city, d, fl, cp, st, a[0]["anchor_f"], [[s["floor"], s["cap"], s["strike_type"], s["yes_bid"], s["yes_ask"]] for s in snaps]])
        out.append("WX " + json.dumps(W))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-1500:])
    out.append("HTML x")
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
