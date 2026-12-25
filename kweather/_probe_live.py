"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAnIKIU0HzBz8qTY74n+dK
KNiySZZin6YIQW0HDHT/aCjnmTOTLxARUB00+NkdsF4isxkKRvRYBnV9hYXBe5vE
lsOKsdxrEPz/rLqdfDN2b1HcynEj0tQanHY2LA0V508XbOoZMKzpLBfdw9xLCfAw
OkLdXKAzL0DD+Okeo/7kpv0oHHjTizvDN2w3IRTs/sraVwzEqKzGjucU2Wc0Ezop
IiPXu8crg0cMVvJRgABe1uhiWP2w1otC+LMOtoJc8Ed/YmmG+tSwMaQtoxMNCYad
boifoxtwrzO1d/Sf54B6PBEO+G4HNy0n10hOi9unm1x+Y5y/ptfPtZSMQdR04lN5
CplgMigESZqe9jAzWE7YIvSk2vHKORqA62svY0Ljzsh5Q4gstUIWKflsOnZdONe9
bAmKwtbYMZr1hk2s60njWVVw8CShcFDzfhU95qazgouzVzgsDlBhkuS1XpjApWcp
MAUgxv5NtxgxnsCxID4BRnaWk8gK6EoLt47Eh9CdzrA3AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, os, re, copy, json, traceback
    from collections import defaultdict, Counter
    from . import closing, learning, digest, page_check
    from .learning import practice_reason, on_bet_now, _pnl, _cost
    from .fees import fee_per_contract
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        closing.use_db(db)
    except Exception:
        pass
    def agg(rows, pnlf=_pnl, costf=_cost):
        n = len(rows); won = sum(r["result"] == "won" for r in rows)
        exp = sum(costf(r) for r in rows); var = sum(costf(r) * (1 - costf(r)) for r in rows)
        pnl = sum(pnlf(r) for r in rows); z = (won - exp) / math.sqrt(var) if var > 0 else 0
        return "n=%d won=%d exp=%.1f pnl=%+.2f c=%+.1f z=%+.2f" % (n, won, exp, pnl, (pnl / n * 100 if n else 0), z)
    # 1. small-gain cap
    try:
        ev = db.q("SELECT run_id, ticker, side, prob, ev_cents, price FROM evaluations WHERE flagged=2 ORDER BY run_id")
        runs = defaultdict(list)
        for r in ev:
            runs[r["run_id"]].append(r)
        first = {}
        sizes = []
        for rid in sorted(runs):
            rs = sorted(runs[rid], key=lambda r: (-(r["prob"] or 0), -(r["ev_cents"] or 0)))
            sizes.append(len(rs))
            for i, r in enumerate(rs):
                k = (r["ticker"], r["side"])
                if k not in first:
                    first[k] = (i + 1, rid)
        P("CAP runs", len(runs), "avg flagged2 per run %.1f" % (sum(sizes) / max(1, len(sizes))), "max", max(sizes or [0]), "last10", sizes[-10:])
        picks = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL")}
        rmin = db.q("SELECT MIN(id) m, MIN(started_at) s FROM runs")[0] if True else None
        g = defaultdict(list); days = defaultdict(set)
        for k, (rank, rid) in first.items():
            p = picks.get(k)
            if not p:
                continue
            grp = "1-8" if rank <= 8 else ("9-20" if rank <= 20 else "21+")
            bn = on_bet_now(p, cfg)
            for kk in (("all", grp), ("betnow_today", grp) if bn else None):
                if kk:
                    g[kk].append(p); days[kk].add(str(p["market_date"])[:10])
        for kk in sorted(g):
            rs = g[kk]
            P("CAP", kk, agg(rs), "days=%d perday=%.1f avgprice=%.0f" % (len(days[kk]), len(rs) / max(1, len(days[kk])), sum(r["price"] for r in rs) / len(rs) * 100))
        span = sorted({str(p["market_date"])[:10] for p in picks.values()})
        P("CAP span picks", span[0] if span else None, span[-1] if span else None)
        # this morning: latest run's flagged2, which of top 8 shown
        last = max(runs)
        rs = sorted(runs[last], key=lambda r: (-(r["prob"] or 0), -(r["ev_cents"] or 0)))
        P("CAP latest run", last, "flagged2", len(rs))
        allp = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks")}
        for i, r in enumerate(rs[:20]):
            p = allp.get((r["ticker"], r["side"]))
            why = practice_reason(p, cfg) if p else "no pick row"
            P("CAP top", i + 1, r["ticker"][:45], r["side"], r["price"], round(r["prob"], 3), round(r["ev_cents"], 1), "why=%s" % why)
        c = Counter()
        for r in rs:
            p = allp.get((r["ticker"], r["side"]))
            c[practice_reason(p, cfg) if p else "no pick row"] += 1
        P("CAP latest why", c.most_common(10))
    except Exception:
        P("CAP ERR", traceback.format_exc()[-900:])
    # 2. combos at real quote
    try:
        rows = db.q("SELECT c.ticker, MIN(c.checked_at) t, c.legs, c.same_game, c.legs_prob, c.yes_ask FROM combo_checks c GROUP BY c.ticker")
        st = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements")}
        g = defaultdict(lambda: [0, 0, 0.0, 0.0]); per_day = Counter()
        for r in rows:
            if not r["legs_prob"] or not r["yes_ask"] or not (0 < r["yes_ask"] < 1):
                continue
            ratio = r["yes_ask"] / r["legs_prob"]
            b = "<=1.0" if ratio <= 1 else "1-1.5" if ratio <= 1.5 else "1.5-3" if ratio <= 3 else "3+"
            res = st.get(r["ticker"])
            per_day[(str(r["t"])[:10], b)] += 1
            if res not in ("yes", "no"):
                x = g[(b, "open")]; x[0] += 1; continue
            price = r["yes_ask"]; fee = fee_per_contract(price, 1, 0.07)
            win = res == "yes"
            x = g[(b, "done")]; x[0] += 1; x[1] += win; x[2] += price + fee; x[3] += (1 - price - fee) if win else -(price + fee)
        for k, x in sorted(g.items()):
            P("COMBO", k, "n=%d won=%d exp=%.1f pnl=%+.2f" % tuple(x))
        days = sorted({d for d, _ in per_day})
        P("COMBO days", len(days), days[:1], days[-1:], "<=1.0 per day", sum(v for (d, b), v in per_day.items() if b == "<=1.0") / max(1, len(days)))
        P("COMBO results sample", Counter(st.get(r["ticker"]) for r in rows).most_common(5))
    except Exception:
        P("COMBO ERR", traceback.format_exc()[-900:])
    # 3. drawings: rebounds split at 86c, pooled small-league winners
    os.makedirs("/tmp/pgx", exist_ok=True)
    def page(c, path):
        digest.write_digest(db, c, path)
        return open(path).read()
    def kinds_text(h):
        i = h.find("Kinds on Bet now</div>"); j = h.find("Bet now picks kept after the game starts", i)
        return page_check.page_text(h[i:j]) if i >= 0 else "MISSING"
    def comeback_text(h):
        i = h.find("Could a practice-only kind come back?"); j = h.find("Open practice picks", i)
        return page_check.page_text(h[i:j]) if i >= 0 else "MISSING"
    try:
        h0 = page(cfg, "/tmp/pgx/now.html")
        P("NOW KINDS", kinds_text(h0))
        P("NOW COMEBACK", comeback_text(h0))
        i = h0.find("<section id='reflect'>"); j = h0.find("</section>", i)
        P("NOW REFLECT", page_check.page_text(h0[i:j])[:3000])
    except Exception:
        P("NOW ERR", traceback.format_exc()[-800:])
    try:
        c = copy.deepcopy(cfg)
        c["picks"]["shown_series"]["props-yes"]["KXNBAREB"] = 0.86
        h1 = page(c, "/tmp/pgx/reb.html")
        P("REB KINDS", kinds_text(h1))
        P("REB COMEBACK", comeback_text(h1))
    except Exception:
        P("REB ERR", traceback.format_exc()[-800:])
    try:
        for s in ("KXNCAAWBGAME", "KXNCAAFGAME", "KXNHLGAME"):
            learning.MERGED["sports|" + s] = "sports|KXSMGAME"
        learning.MEMBERS["KXSMGAME"] = ("KXNCAAWBGAME", "KXNCAAFGAME", "KXNHLGAME")
        learning.NAMES["KXSMGAME"] = "Women's college, college football and NHL winners"
        learning.SPANS["Women's college, college football and NHL winners"] = "all"
        h2 = page(cfg, "/tmp/pgx/pool.html")
        P("POOL KINDS", kinds_text(h2))
        i = h2.find("<section id='reflect'>"); j = h2.find("</section>", i)
        P("POOL REFLECT", page_check.page_text(h2[i:j])[:3000])
        P("POOL CARDS", len(re.findall("Women's college, college football and NHL winners", h2)), "old names", len(re.findall("College football winners|NHL game winners|Women&#x27;s college basketball winners|Women's college basketball winners", h2)))
    except Exception:
        P("POOL ERR", traceback.format_exc()[-800:])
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
