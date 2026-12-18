"""TEMP probe (deleted after): after-tip-off study, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyZNFqXomyb5+1GeBLSqk
wmzbWO8AXrAauGM/DisqIWS8/WY9mqavE5I2iaA2rJW2+XtrkurRCA5T60kJ9LTg
RP0Ubr0UudPTraVrWqaT+Ot/VWhRvppHs5AJayfLKlVJlNrYM+Y9OlwhVlTvYMeO
679CuEm6qdTTenKSr7GTkOKpr1KTabME457xehPXQ0TTfcSEtrOskwZwr2Zq+lx5
hmf34XHJg3LxbQK/K7fwk+bjVuRTRw0QCZ4KE9wXAfdUqdqzeVt8pUUefm8IDUqp
vr9dEQo2YHKDOu2VOPo6uICOEiBB0qfG3W1EMkVIDi3vD0zG6tg4DE6AQeYw3uud
wUXncT2MAcKOGsNcqVnQZc5p4lWofPJxnf9rlaLXnAjVveNu8JDGaHkcn8fk1BbE
p4pSkri1Obroi4j5e46W7dbgCCgt9kvOLYSjqH8d51SrcNWtPLi8wW6PsSJZ4cmW
ZwY3zCCSVU+snR0iTbNOoYogCSKWxWU3EPclw8dslGpzAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import re
    from collections import defaultdict
    from datetime import datetime, timezone
    from .fees import fee_per_contract
    from . import learning as L
    from .ingame import _fee

    def when(s):
        try:
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except Exception:
            return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)

    def fee(p):
        try:
            return fee_per_contract(p, 1)
        except Exception:
            return 0.07 * p * (1 - p)

    out = []
    P = print
    picks = db.q("""SELECT * FROM picks WHERE category IN ('sports','props') AND result IN ('won','lost')""")
    P("settled sports/props picks", len(picks))
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    gstart = {}
    for t, s in starts.items():
        parts = t.split("-")
        if len(parts) > 1 and s:
            w = when(s)
            if w and (parts[1] not in gstart or w < gstart[parts[1]]):
                gstart[parts[1]] = w
    tks = {p["ticker"] for p in picks}
    snaps = defaultdict(list)
    for r in db.q("""SELECT ticker, fetched_at, yes_bid, yes_ask, no_bid, no_ask FROM market_snapshots
                     WHERE ticker IN (SELECT ticker FROM picks WHERE category IN ('sports','props'))"""):
        if r["ticker"] in tks:
            w = when(r["fetched_at"])
            if w:
                snaps[r["ticker"]].append((w, r))
    for v in snaps.values():
        v.sort(key=lambda x: x[0])

    def buy(r, side):
        if side == "yes":
            return r["yes_ask"]
        if r["no_ask"] is not None:
            return r["no_ask"]
        return 1 - r["yes_bid"] if r["yes_bid"] is not None else None

    B = [(0, 10), (10, 20), (20, 30), (30, 45), (45, 75)]
    agg = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0]))  # seg -> key -> n, w, exp, pnl_now, pnl_tip
    nostart = notip = 0
    kinds_n = defaultdict(int)
    for p in picks:
        tk, side = p["ticker"], p["side"]
        st = when(starts.get(tk)) if starts.get(tk) else None
        if st is None:
            parts = tk.split("-")
            st = gstart.get(parts[1]) if len(parts) > 1 else None
        if st is None:
            nostart += 1
            continue
        ss = snaps.get(tk) or []
        pre = [(w, r) for w, r in ss if w < st and (st - w).total_seconds() <= 3 * 3600]
        if not pre:
            notip += 1
            continue
        tipp = buy(pre[-1][1], side)
        if tipp is None or not (0.02 <= tipp <= 0.98):
            notip += 1
            continue
        # app's chance: last evaluation before the start, else the pick's
        ev = db.q("""SELECT prob FROM evaluations WHERE ticker=? AND side=? AND evaluated_at<? AND prob IS NOT NULL
                     ORDER BY evaluated_at DESC LIMIT 1""", (tk, side, st.isoformat(timespec="seconds")))
        prob = ev[0]["prob"] if ev else p["prob"]
        if prob is None:
            continue
        won = p["result"] == "won"
        hk = L.health_kind(p)
        segs = ["all", "nba-props" if tk.startswith("KXNBA") and p["category"] == "props" else "other",
                L.kind_name(hk)]
        kinds_n[L.kind_name(hk)] += 1
        tip_edge = prob - tipp - fee(tipp)
        tippnl = (1 - tipp if won else -tipp) - fee(tipp)
        for sg in segs:
            a = agg[sg]["tip"]
            a[0] += 1; a[1] += won; a[2] += prob; a[3] += tippnl; a[4] += tippnl
            if tip_edge >= 0.02:
                a = agg[sg]["tip_edge"]
                a[0] += 1; a[1] += won; a[2] += prob; a[3] += tippnl; a[4] += tippnl
        for lo, hi in B:
            hit = None
            for w, r in ss:
                m = (w - st).total_seconds() / 60
                if lo <= m < hi:
                    hit = r
                    break
            if hit is None:
                continue
            pr = buy(hit, side)
            if pr is None or not (0.01 <= pr <= 0.99):
                continue
            mv = pr - tipp
            edge = prob - pr - fee(pr)
            pnl = (1 - pr if won else -pr) - fee(pr)
            keys = ["%d-%d any" % (lo, hi)]
            if edge >= 0.02:
                keys.append("%d-%d shows" % (lo, hi))
                keys.append("%d-%d shows %s" % (lo, hi, "move<=3" if abs(mv) <= 0.03 else ("cheaper>3" if mv < 0 else "dearer>3")))
            if edge >= 0.02 and tip_edge >= 0.02 and abs(mv) <= 0.03:
                keys.append("%d-%d HOLDRULE" % (lo, hi))
            for sg in segs:
                for k in keys:
                    a = agg[sg][k]
                    a[0] += 1; a[1] += won; a[2] += prob; a[3] += pnl; a[4] += tippnl
    P("no start", nostart, "no tip price", notip)
    P("kinds:", sorted(kinds_n.items(), key=lambda x: -x[1])[:25])
    for sg in sorted(agg, key=lambda s: (s != "all", s != "nba-props", s)):
        if sum(v[0] for v in agg[sg].values()) < 20:
            continue
        P("== seg", sg)
        for k in sorted(agg[sg]):
            n, w, e, pn, pt = agg[sg][k]
            if n:
                P("  %-26s n=%4d won=%4d exp=%6.1f pnl_at_that_price=%+7.2f same_picks_at_tip=%+7.2f" % (k, n, w, e, pn, pt))

    # In-game snapshots (app picks only, never her bets)
    try:
        rows = db.q("""SELECT s.*, t.result AS res FROM ingame_snaps s LEFT JOIN settlements t ON t.ticker=s.ticker
                       WHERE s.source='pick' ORDER BY s.snapped_at""")
    except Exception as e:
        rows = []
        P("ingame err", e)
    P("ingame pick snaps", len(rows), "markets", len({r["ticker"] for r in rows}))
    FB = [(0, .1), (.1, .2), (.2, .3), (.3, .5), (.5, 1)]
    dec = defaultdict(lambda: [0, 0, 0, 0])  # n, decided(have>=line), within1(need<=1 or <=15% of line), far
    cal = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0, 0.0])  # n, yes, sum app, sum kalshi mid, brier app, brier k
    edge = defaultdict(lambda: [0, 0, 0.0, 0])  # n, won, pnl, waiting
    first = {}
    for r in rows:
        f = r["frac"] or 0
        fb = next(("%.1f-%.1f" % b for b in FB if b[0] <= f < b[1]), "1")
        res = (r["res"] or "").lower()
        if r["kind"] == "prop" and r["line"] is not None and r["have"] is not None:
            d = dec[(fb, r["stat"])]
            d[0] += 1
            need = r["line"] - r["have"]
            d[1] += need <= 0
            d[2] += 0 < need <= max(1, 0.15 * r["line"])
            d[3] += need > max(1, 0.15 * r["line"])
        if res in ("yes", "no") and r["yes_bid"] is not None and r["yes_ask"] is not None:
            mid = (r["yes_bid"] + r["yes_ask"]) / 2
            y = res == "yes"
            c = cal[(fb, r["kind"])]
            c[0] += 1; c[1] += y; c[2] += r["chance_yes"]; c[3] += mid
            c[4] += (r["chance_yes"] - y) ** 2; c[5] += (mid - y) ** 2
        for side, ch, cost in (("yes", r["chance_yes"], r["yes_ask"]),
                               ("no", 1 - r["chance_yes"], 1 - r["yes_bid"] if r["yes_bid"] is not None else None)):
            if cost is None or not (0.02 <= cost <= 0.98) or (r["ticker"], side) in first:
                continue
            if ch - cost - _fee(cost) >= 0.05:
                first[(r["ticker"], side)] = (fb, r["kind"], cost, res, side)
    for (tk, side), (fb, kind, cost, res, s) in first.items():
        e = edge[(fb, kind)]
        if res not in ("yes", "no"):
            e[3] += 1
            continue
        wn = res == s
        e[0] += 1; e[1] += wn; e[2] += (1 - cost if wn else -cost) - _fee(cost)
    P("-- how far along props were (app picks), by share of game played and stat: n, already hit, within ~1, far")
    for k in sorted(dec):
        P("  ", k, dec[k])
    P("-- calibration by share of game played & kind: n, came yes, avg app live chance, avg kalshi mid, brier app, brier kalshi")
    for k in sorted(cal):
        n, y, a, m, ba, bk = cal[k]
        P("   %s n=%d yes=%.2f app=%.2f kalshi=%.2f brier app=%.3f kalshi=%.3f" % (k, n, y / n, a / n, m / n, ba / n, bk / n))
    P("-- live model edge >=5c (first moment per market), 1 share after fee: n, won, pnl, waiting")
    for k in sorted(edge):
        P("  ", k, [round(x, 2) if isinstance(x, float) else x for x in edge[k]])
    # how many snapshots exist per pick game in 0-30 min (coverage)
    return ""


def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            _summary(db, cfg)
        except Exception:
            import traceback
            print("ERR " + traceback.format_exc())
    t = buf.getvalue()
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
