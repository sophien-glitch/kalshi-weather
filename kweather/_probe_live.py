"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApWqsPsA9sSIdcySArZBR
i/UkICUun1ZbSHhnuX4p5/YvkJHZXzW9Jn+BqG9ki3W2Rv9KxoCeJ36n9WRN+b0T
iofJMAnIgIohPdgvSLpnfspM3KBpRljGreZsprTgyUevOr4S/kRN7fsRL8Y5gSCQ
DjqtUNIZAmCF6kpn7Ov5Y3W3TBW7MV/s2vQ4Hr3f0P6GMkkfcUQan9pCHks892IN
tGmqfE1D5DhSx70P4TjRTpVJxwBVCoqX1x/0P+ItYWUKZt0R5zVcLDyPQs1J/8Xf
e/DGjcRwafc82k01F+nDAFU5ghGnBqVXHBNWolwak2djkmPYh2nLZxNWy9VOOje+
M+CJkvexf+lHMoTaLZbGS9AqIgmPjPb+2uRuBUNCFIdmyd98Dj+12SPoMVVtWyre
/L7RDStvvcaF+aah7WsVmXfDOHgPktm7pKCs8MTF1w2YoCmd1yp0qbXv8Exs698A
lu1nVXg7A8DfPh9cAVvi7bQ0RIqUuq2Ad77zegpC5QeRAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from collections import defaultdict
    from datetime import datetime, timedelta
    from .learning import practice_reason, health_kind, kind_name
    from .fees import taker_fee_total
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    def dt(s):
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    def sport(t):
        t = str(t or "")
        for k, v in (("KXNFL", "NFL"), ("KXNBA", "NBA"), ("KXNCAAMB", "CBB men"), ("KXNCAAWB", "CBB women"),
                     ("KXNCAAF", "CFB"), ("KXNHL", "NHL"), ("KXATP", "tennis"), ("KXWTA", "tennis"), ("KXMVE", "combo"),
                     ("KXHIGH", "weather")):
            if t.startswith(k):
                return v
        return "other"
    def band(p):
        p = p or 0
        return "<50" if p < .5 else "50-70" if p < .7 else "70-86" if p < .86 else "86-93" if p < .93 else "93+"
    DAYS = ["2026-12-%02d" % d for d in range(14, 21)]
    picks = db.q("SELECT * FROM picks WHERE market_date >= '2026-11-20'")
    import re as _re
    pk = {(r["ticker"], r["side"]): r for r in picks}
    def find(t, sd):
        t = str(t or "")
        return pk.get((t, sd)) or pk.get((_re.sub(r"^(KX[A-Z0-9]+?)PROT-", r"\1-", t), sd))
    # A. her bets by game day
    try:
        rows = [r for r in db.q("SELECT * FROM bet_results") if r["status"] in ("won", "lost", "sold")]
        g = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        for r in rows:
            d = _game_day(r)
            if d not in DAYS:
                continue
            who = "app" if r["followed_pick"] else "own"
            n = r["contracts"] or 0
            cost = (r["price"] or 0) * n + (r["fees"] or 0)
            won = r["status"] == "won"
            p = find(r["ticker"], r["side"])
            if p is None and who == "app" and len(out) < 400:
                P("NOPICK", str(r["ticker"])[:40], r["side"], r["kind"], (r["label"] or "")[:40])
            kind = kind_name(health_kind(p)) if p else "no pick row"
            prac = (practice_reason(p, cfg) is None) if p else None
            keys = [(who, d), (who, "7d")]
            if who == "app":
                keys += [("app7", "sport", sport(r["ticker"])), ("app7", "band", band(r["price"])),
                         ("app7", "kind", kind), ("app7", "betnow_now" if prac else "practice_now" if prac is False else "nopick", "")]
                if p:
                    x = g[("app7", "samepick_1share", "")]
                    x[0] += 1; x[1] += p["result"] == "won"; x[2] += pnl1(p["price"], p["result"] == "won") if p["result"] in ("won", "lost") else 0
                    x[3] += (r["price"] or 0) - (p["price"] or 0); x[4] += p["prob"] or 0
            for k in keys:
                x = g[k]; x[0] += 1; x[1] += won; x[2] += r["pnl"] or 0; x[3] += cost; x[4] += r["price"] or 0
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("BETS", k, "n=%d won=%d pnl=%+.2f cost=%.2f sum_price_or=%.2f" % tuple(x))
    except Exception:
        P("A ERR", traceback.format_exc()[-600:])
    # B. practice by game day and 3-week kinds
    try:
        fin = [r for r in picks if r["result"] in ("won", "lost") and r["price"] is not None]
        g = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        for r in fin:
            bn = practice_reason(r, cfg) is None
            win = r["result"] == "won"
            md = str(r["market_date"])[:10]
            keys = []
            if md in DAYS:
                keys.append(("day", md, "BETNOW" if bn else "PRAC"))
            if md >= "2026-11-30":
                keys.append(("3w", "BETNOW" if bn else "PRAC", kind_name(health_kind(r))))
                keys.append(("3w", "BETNOW" if bn else "PRAC", "ALL"))
                if bn:
                    keys.append(("3wbn", "band", band(r["price"])))
                    keys.append(("3wbn", "tier", r["tier"] if "tier" in r.keys() else ""))
            for k in keys:
                x = g[k]; x[0] += 1; x[1] += win; x[2] += r["prob"] or 0; x[3] += r["price"]; x[4] += pnl1(r["price"], win)
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("PRAC", k, "n=%d won=%d app_exp=%.1f price_exp=%.1f pnl=%+.2f" % tuple(x))
    except Exception:
        P("B ERR", traceback.format_exc()[-600:])
    # C. place-after wait times, last 3 weeks, Bet now props
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        hours = float((cfg.get("picks") or {}).get("place_within_hours") or 3)
        ev = db.q("""SELECT * FROM evaluations WHERE category='props' AND flagged=1
                     AND evaluated_at >= '2026-11-30' ORDER BY evaluated_at""")
        by = defaultdict(list)
        for r in ev:
            by[(r["ticker"], r["side"])].append(r)
        def reads(key, a, b):
            return db.q("""SELECT * FROM evaluations WHERE ticker=? AND side=? AND evaluated_at>=? AND evaluated_at<?
                           ORDER BY evaluated_at LIMIT 40""", (key[0], key[1], a, b))
        st = defaultdict(lambda: [0, 0, 0.0, 0.0])
        moves = []
        ex = []
        for key, rs in by.items():
            p = pk.get(key)
            if not p or p["result"] not in ("won", "lost"):
                continue
            s = starts.get(key[0])
            if not s:
                continue
            s = dt(s)
            on = [r for r in rs if r["flagged"] and dt(r["evaluated_at"]) < s and practice_reason(r, cfg) is None]
            if not on:
                continue
            t0 = dt(on[0]["evaluated_at"]); p0 = on[0]["price"]
            until = s - timedelta(hours=hours)
            win = p["result"] == "won"
            if t0 >= until:
                x = st["no_wait"]; x[0] += 1; x[1] += win; x[2] += pnl1(p0, win)
                continue
            later = [r for r in on if until <= dt(r["evaluated_at"]) < s]
            anyl = reads(key, until.isoformat(timespec="seconds"), s.isoformat(timespec="seconds")) if not later else []
            x = st["wait_all_first_sight"]; x[0] += 1; x[1] += win; x[2] += pnl1(p0, win)
            wt = (until - t0).total_seconds() / 3600
            x = st["wait_hours_sum"]; x[0] += 1; x[2] += wt
            if later:
                p1 = later[0]["price"]
                x = st["still_pick_first_sight"]; x[0] += 1; x[1] += win; x[2] += pnl1(p0, win); x[3] += p1 - p0
                x = st["still_pick_at_time"]; x[0] += 1; x[1] += win; x[2] += pnl1(p1, win)
            else:
                x = st["gone_first_sight"]; x[0] += 1; x[1] += win; x[2] += pnl1(p0, win)
                pu = anyl[0]["price"] if anyl else None
                if pu is not None:
                    x[3] += pu - p0
                why = "no later read" if not anyl else ("not flagged" if not any(r["flagged"] for r in anyl) else "practice rule")
                x = st["gone_why_" + why]; x[0] += 1; x[1] += win; x[2] += pnl1(p0, win)
                if len(ex) < 8:
                    ex.append((p["label"][:60], str(on[0]["evaluated_at"])[:16], str(until)[:16], p0, pu, p["result"]))
            sp = sport(key[0])
            x = st["wait_" + sp]; x[0] += 1; x[1] += win; x[2] += pnl1(p0, win)
        for k, x in sorted(st.items()):
            P("WAIT", k, "n=%d won=%d pnl=%+.2f pricemove_sum=%+.2f" % tuple(x))
        P("WAITEX", json.dumps(ex))
    except Exception:
        P("C ERR", traceback.format_exc()[-800:])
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
