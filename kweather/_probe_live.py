"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3Lny9whJPSwqHu10062C
FsH3Fztf0U4aiFa9Ad84f9CRz+bpVf5tMFzsUeOSmOOwWEeWfFKSnRh+oC6WuX+M
q/OErG1B178A2lcadp6Iv8AXBeRDTStUxVcgkEQ9dA2Feue4X0J5FFU8HszBuceb
RrCyfzkBAIcFs27+IlJrHFDboVKbArBAW3HX6pk5coLZKVyq3DIaV6GbcAQAIZre
RJXvaWq4pRn03VJDgd7mh3tB4LxZ2n8R4slh5qbSJ5lHiHHw2u0AAvLZYfR6x1Nh
P/RIk39icNz6O4m9rFx4i+upx1zsYQ7pZAHT+wzAOsFHuT+5e5ovr9P3DP834n34
kt7ToF1sl9TaZLnFVD5utHEyAC+Q+cVcU/38H1nkDhfrv0BZfqv05LR6hBsnY3P5
yLuFKJYGjiIa3DvQGvZtPz7DXO7Y8Zxv0CUeWxeuVJf3AW51hUGFyIStNogMt8jn
q/mROrlvtYv+3mIdSd8KA1KPR9UF+DDbDXjVAGTVtcE9AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, math, traceback
    from collections import defaultdict
    from datetime import datetime, timedelta
    from .sources.sgo import norm_name
    from .learning import _pnl, _cost, on_bet_now
    from .fees import fee_per_contract
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    def clus(items):
        by = defaultdict(float); s = 0.0
        for gm, rr in items:
            by[gm] += rr; s += rr
        var = sum(v * v for v in by.values()); n = len(items)
        return n, len(by), (s / n if n else 0), (s / math.sqrt(var) if var > 0 else 0)
    def gday(start):
        return (datetime.fromisoformat(start.replace("Z", "+00:00")) - timedelta(hours=5)).date()
    lk = (cfg["picks"].get("likely") or {})
    def run(league, statset, series, label):
        res = {}
        for r in db.q("SELECT norm, player, game_date, stats FROM player_games WHERE league LIKE ? AND played=1", (f"%{league}%",)):
            try: st = json.loads(r["stats"] or "{}")
            except ValueError: continue
            nm = r["norm"] or norm_name(r["player"])
            for s in statset:
                if st.get(s) is not None:
                    try: res[(nm, s, str(r["game_date"])[:10])] = float(st[s])
                    except (TypeError, ValueError): pass
        last = {}
        for r in db.q("SELECT fetched_at, player, stat, line, p_over, books, start FROM props_lines WHERE league=? AND start IS NOT NULL", (league,)):
            if r["stat"] not in statset or r["fetched_at"] >= r["start"]: continue
            k = (norm_name(r["player"]), r["stat"], r["line"], r["start"])
            if k not in last or r["fetched_at"] > last[k][0]:
                last[k] = (r["fetched_at"], float(r["p_over"]))
        obs = []
        for (nm, s, line, start), (fa, p) in last.items():
            d0 = gday(start); v = None
            for dd in (d0, d0 + timedelta(days=1), d0 - timedelta(days=1)):
                v = res.get((nm, s, str(dd)))
                if v is not None: break
            if v is None: continue
            obs.append((str(d0), start[:16], p, 1.0 if v > line else 0.0))
        if not obs:
            P(label, "no lines matched"); return
        days = sorted({o[0] for o in obs}); mid = days[len(days) // 2]
        P(label, "LINES matched", len(obs), "span", days[0], days[-1], "split at", mid)
        trims = {}
        for part, sel in (("all", lambda d: True), ("early", lambda d: d < mid), ("late", lambda d: d >= mid)):
            for band, lo, hi in (("80-90", .80, .90), ("90+", .90, 1.01), ("80+", .80, 1.01), ("60-80", .60, .80)):
                it = [(o[1], o[3] - o[2]) for o in obs if sel(o[0]) and lo <= o[2] < hi]
                n, g, m, z = clus(it)
                P(label, "CAL", part, band, "n=%d kickoffs=%d hit_minus_said=%+.3f z=%+.2f" % (n, g, m, z))
                if band == "80+": trims[part] = m
        T = -trims["early"] if trims.get("early", 0) < 0 else 0.0
        P(label, "TRIM from early half = %.3f" % T)
        picks = db.q(f"SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND side='yes' AND ({' OR '.join(f'ticker LIKE {chr(39)}{s}-%{chr(39)}' for s in series)})")
        def passes(r, t):
            p = float(r["prob"]); price = float(r["price"]); fee = fee_per_contract(price, 1, 0.07)
            pt = p - t if p >= .80 else p
            ev = (pt - price - fee) * 100
            if (r["tier"] or "") == "likely":
                return pt >= float(lk.get("min_prob", .8)) and ev >= float(lk.get("min_ev_cents", 1.5))
            return ev >= 2.0 if league == "NBA" else ev >= 2.0
        def agg(rs):
            it = [(x["ticker"].split("-")[1], (1.0 if x["result"] == "won" else 0.0) - _cost(x)) for x in rs]
            n, g, m, z = clus(it)
            return "n=%d games=%d won=%d price_said=%.1f app_said=%.1f pnl=%+.2f z=%+.2f" % (n, g, sum(x["result"] == "won" for x in rs), sum(_cost(x) for x in rs), sum(float(x["prob"]) for x in rs), sum(_pnl(x) for x in rs), z)
        for scope, sel in (("all", lambda r: True), ("betnow", lambda r: on_bet_now(r, cfg))):
            ps = [r for r in picks if sel(r)]
            for part, ds in (("all", lambda d: True), ("early", lambda d: d < mid), ("late", lambda d: d >= mid)):
                q = [r for r in ps if ds(str(r["market_date"])[:10])]
                keep = [r for r in q if passes(r, T)]; cut = [r for r in q if not passes(r, T)]
                P(label, "PICKS", scope, part, "| all", agg(q), "| kept", agg(keep), "| cut", agg(cut))
            for band, lo, hi in (("<80", 0, .80), ("80-90", .80, .90), ("90+", .90, 1.01)):
                q = [r for r in ps if lo <= float(r["price"]) < hi]
                P(label, "BAND", scope, band, agg(q))
        return T
    try:
        T = run("NBA", ("points",), ("KXNBAPTS",), "NBA")
        rid = db.q("SELECT MAX(run_id) m FROM evaluations")[0]["m"]
        names = ("LARAVIA", "DOSUNMU", "MCCAIN", "STIRTZ", "JMURRAY", "JOKIC", "GSANTOS")
        for r in db.q("SELECT ticker, side, prob, price, ev_cents, flagged FROM evaluations WHERE run_id=? AND ticker LIKE 'KXNBAPTS-%' AND side='yes' AND flagged>0", (rid,)):
            if any(n in r["ticker"] for n in names):
                p = float(r["prob"]); price = float(r["price"]); fee = fee_per_contract(price, 1, 0.07)
                pt = p - (T or 0) if p >= .80 else p
                P("TODAY", r["ticker"], "prob=%.3f price=%.2f ev=%.1f trimmed_prob=%.3f trimmed_ev=%.1f" % (p, price, r["ev_cents"], pt, (pt - price - fee) * 100))
        P("RUN", rid, db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"])
        run("NFL", ("receiving_yards", "rushing_yards", "passing_yards"), ("KXNFLPASSYDS", "KXNFLRSHYDS", "KXNFLRECYDS"), "NFL")
    except Exception:
        P("ERR", traceback.format_exc()[-1200:])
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
