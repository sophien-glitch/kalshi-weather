"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAzo1Eo4OVjS7WsMPErMx/
F8UMe0/m+RLyMkRQrkfFcME6wsFV/v6Y2QFztYmdi8L/I3chyT7x6eB55n2mndoo
In22UC6DhFvpXXDqSelInf+D0G13E6rQzl9+EDO+oDqTPDiaESeX0MIbekMR7YF/
3wFYhOvWXQ9TJllVGF5yYz5GCJjmX0eUnqx2JVPyVFXVV6H1DHcA0GVMUJnglnsH
y9tAcBUnf8fC45T+rzhAmqf+QzM/GkkYTg1Nu+9Azphb2eXR49zGCWDYtMv2A8Cj
zzFf9zznq+s+0olXgUgvrwLYyY/iPzl5QrgB0CGnkgWYsAIgBUU6sXxM0n4+XpyB
3C2pDYKxZaHZAKq65LhYrG+RTwdzR6WngaKedCYdWVCLk4mFCzan8d1HEAd0UAf5
5HIKsGRhSXtusAHUToJAFp0Whx8EnkLCgP614Oq2TWhU4AI5h1YLpYo9V7sb0iHP
VS4YH36YtkctmuK8PRg9MAYha/XIMl63lMxSRmO4Rl0BAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json, math, statistics
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from . import learning as L
    from .closing import odds_age_hours, stale_odds
    from .gameday import _label_player
    from .sources.sgo import norm_name
    from .fees import taker_fee_total
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def pn(r):
        return (r["pnl_dollars"] or 0) / (r["stake"] or 1)
    def agg(name, rs):
        rs = [r for r in rs if r["result"] in ("won", "lost")]
        if not rs:
            return
        n = len(rs); w = sum(r["result"] == "won" for r in rs)
        exp = sum(r["prob"] or 0 for r in rs); pnl = sum(pn(r) for r in rs)
        P("  %-44s n=%4d won=%4d exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, n, w, exp, pnl, 100 * pnl / n))
    # ---- A. bench study: NBA points Yes picks
    pk = [r for r in db.q("""SELECT * FROM picks WHERE category='props' AND side='yes' AND ticker LIKE 'KXNBAPTS-%'
                             AND result IN ('won','lost') AND market_date >= '2026-11-20'""")]
    P("A total points Yes finished", len(pk))
    info = []
    games_cache = {}
    nomatch = 0
    for r in pk:
        pl = _label_player(r["label"])
        nm = norm_name(pl)
        try:
            line = float(str(r["ticker"]).rsplit("-", 1)[-1])
        except ValueError:
            line = None
        if nm not in games_cache:
            games_cache[nm] = [dict(g) for g in db.q("""SELECT game_date, minutes, played, stats FROM player_games
                               WHERE league='NBA' AND norm=? ORDER BY game_date DESC LIMIT 80""", (nm,))]
        gs = games_cache[nm]
        md = str(r["market_date"])[:10]
        prior = [g for g in gs if str(g["game_date"])[:10] < md and g["played"]][:10]
        this = [g for g in gs if str(g["game_date"])[:10] == md]
        mins = [g["minutes"] for g in prior if g["minutes"] is not None]
        pts = []
        for g in prior:
            try:
                pts.append(float(json.loads(g["stats"] or "{}").get("points")))
            except (TypeError, ValueError):
                pass
        d = {"r": r, "line": line, "avgmin": statistics.mean(mins) if len(mins) >= 3 else None,
             "sdmin": statistics.pstdev(mins) if len(mins) >= 3 else None,
             "avgpts": statistics.mean(pts) if len(pts) >= 3 else None,
             "minpts_hit": (sum(p >= line for p in pts) / len(pts)) if pts and line else None,
             "this_min": this[0]["minutes"] if this else None, "betnow": L.practice_reason(r, cfg) is None,
             "recent": md >= "2026-11-28"}
        if d["avgmin"] is None:
            nomatch += 1
        info.append(d)
    P("A no minutes history", nomatch)
    def role(d):
        m = d["avgmin"]
        return "?" if m is None else "bench<20" if m < 20 else "mid20-28" if m < 28 else "starter28+"
    def lineb(d):
        l = d["line"] or 0
        return "5+" if l <= 5 else "10+" if l <= 10 else "15+" if l <= 15 else "20+"
    def vol(d):
        s = d["sdmin"]
        return "?" if s is None else "steady<5" if s < 5 else "swingy5-8" if s < 8 else "wild8+"
    def cush(d):
        if d["avgpts"] is None or not d["line"]:
            return "?"
        c = d["avgpts"] / d["line"]
        return "avg<1.3x" if c < 1.3 else "1.3-1.8x" if c < 1.8 else "1.8x+"
    for scope, sel in (("ALL since Nov 20", lambda d: True), ("BETNOW since Nov 20", lambda d: d["betnow"]),
                       ("BETNOW 3wk", lambda d: d["betnow"] and d["recent"])):
        S = [d for d in info if sel(d)]
        P("== " + scope)
        agg("all", [d["r"] for d in S])
        for fn, nm in ((lineb, "line"), (role, "role"), (vol, "minutes swing"), (cush, "avg pts vs line")):
            g = defaultdict(list)
            for d in S:
                g[fn(d)].append(d["r"])
            for k in sorted(g):
                agg(nm + " " + k, g[k])
        g = defaultdict(list)
        for d in S:
            g[lineb(d) + " | " + role(d)].append(d["r"])
        for k in sorted(g):
            agg(k, g[k])
        g = defaultdict(list)
        for d in S:
            if lineb(d) == "5+":
                g["5+ | " + vol(d)].append(d["r"])
        for k in sorted(g):
            agg(k, g[k])
    # losses vs actual minutes
    lo = [d for d in info if d["r"]["result"] == "lost" and d["this_min"] is not None and d["avgmin"]]
    short = [d for d in lo if d["this_min"] < 0.7 * d["avgmin"]]
    wn = [d for d in info if d["r"]["result"] == "won" and d["this_min"] is not None and d["avgmin"]]
    P("A losses with minutes known", len(lo), "played <70% usual minutes", len(short), "| wins", len(wn), "short", sum(d["this_min"] < 0.7 * d["avgmin"] for d in wn))
    for d in info:
        if d["r"]["market_date"] == "2026-12-18" and d["r"]["result"] == "lost":
            P("A DEC18LOSS", d["r"]["label"][:40], "avgmin", d["avgmin"] and round(d["avgmin"], 1), "sd", d["sdmin"] and round(d["sdmin"], 1), "avgpts", d["avgpts"] and round(d["avgpts"], 1), "this_min", d["this_min"], "betnow", d["betnow"], "price", d["r"]["price"])
    # ---- B. stale-odds group
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    allp = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND market_date >= '2026-11-20' AND category='props' AND ticker LIKE 'KXNBA%'")
    grp = [r for r in allp if L.practice_reason(r, cfg) == "NBA props on sportsbook odds over 3 hours old"]
    P("B group size since Nov 20", len(grp))
    for scope, sel in (("6wk", lambda r: str(r["market_date"]) >= "2026-11-07"), ("3wk", lambda r: str(r["market_date"]) >= "2026-11-28"), ("since Dec 4 rule", lambda r: str(r["created_at"]) >= "2026-12-04T17")):
        P("== B " + scope)
        S = [r for r in grp if sel(r)]
        agg("all", S)
        g = defaultdict(list)
        for r in S:
            a = odds_age_hours(r) or 0
            g["side " + r["side"]].append(r)
            g["age " + ("3-5h" if a < 5 else "5-8h" if a < 8 else "8-12h" if a < 12 else "12h+")].append(r)
            g["kind " + L.kind_name(L.health_kind(r))].append(r)
        for k in sorted(g):
            agg(k, g[k])
    # did they reach Bet now later on fresh odds, and at what price?
    ref, never = [], []
    later_pnl = 0.0; later_n = later_w = 0; later_exp = 0.0
    for r in grp:
        if str(r["market_date"]) < "2026-11-28":
            continue
        evs = db.q("""SELECT evaluated_at, odds_at, price, prob, flagged FROM evaluations WHERE ticker=? AND side=?
                      AND evaluated_at > ? AND flagged IN (1,2) ORDER BY evaluated_at""", (r["ticker"], r["side"], r["created_at"]))
        fresh = None
        for e in evs:
            a = odds_age_hours(e)
            if a is not None and a <= 3:
                fresh = e; break
        if fresh:
            ref.append(r)
            won = r["result"] == "won"
            later_n += 1; later_w += won; later_exp += fresh["prob"] or 0
            later_pnl += (1 - fresh["price"] if won else -fresh["price"]) - taker_fee_total(fresh["price"], 1, 0.07)
        else:
            never.append(r)
    P("B 3wk later shown on fresh odds:", len(ref), "never:", len(never))
    agg("B 3wk refreshed, at first price", ref)
    P("  B 3wk refreshed, at the fresh-odds price n=%d won=%d exp=%.1f pnl=%+.2f" % (later_n, later_w, later_exp, later_pnl))
    agg("B 3wk never refreshed", never)
    # Record's own view of the group
    try:
        ps = L.practice_summary(db, cfg)
        st = (ps.get("groups") or {}).get("NBA props on sportsbook odds over 3 hours old")
        P("B record row", json.dumps({k: v for k, v in (st or {}).items() if not isinstance(v, (list, dict))}, default=str)[:900])
    except Exception as e:
        P("B pg err", e)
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
