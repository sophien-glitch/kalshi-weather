"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAooy3Akwio3VHgHkXZOUA
ofjE+sIAY1vOwaXGsa8sGoR4xaBf6jfEjrenNQDKhFWv5LyRZDhbqvpp/uFJDjYW
xygMgelSaGsfdBTH8CVW+h/soLviPdVfl8FJnlCOzpBN6eitDwk7M+tcBrDWfAF9
W8g9Zu1doe2IhfR1F8jYQmdJLu51E2QxNF8kHqGxxNUMWcH8i7z5sCUJhxLv38iP
Pb9VxQrQMEO8R17ZXHXHQG/Sx+PwgxJuvAAWa9/za3BjfIAnJvmU2Wvni90mjj5x
Tuy2mUDCWDK6tnAvtGYvN1WuGoIQJ+OO9vahK2feC7i5G59hkKK909w8/eUxIPRI
SoKoKyYBABsFEw40pORRSvQWzxTbsRm61+JgyRKGhPLoNm6OP03QGZhs5uqgf1Fe
MnJM1BFLWtb9Ag0rSE+cjvTuojUwNILM+cObZlSodRC1zXQGAfDGSIzdA+kejKWe
oUHMsDBtfq7uNb3VRErLZJlhIv2SqRQdj74D/ToSnHWFAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, os, re, copy, traceback, datetime as dt
    from collections import defaultdict, Counter
    from . import closing, learning, digest, page_check
    from .learning import practice_reason, on_bet_now, _pnl, _cost
    from .fees import fee_per_contract
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    def agg(rows):
        n = len(rows); won = sum(r["result"] == "won" for r in rows)
        exp = sum(_cost(r) for r in rows); pnl = sum(_pnl(r) for r in rows)
        return "n=%d won=%d exp=%.1f pnl=%+.2f c=%+.1f" % (n, won, exp, pnl, (pnl / n * 100 if n else 0))
    c86 = copy.deepcopy(cfg); c86["picks"]["shown_series"]["props-yes"]["KXNBAREB"] = 0.86
    today = dt.date.today()
    # rebounds sets
    try:
        rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND ticker LIKE 'KXNBAREB-%' AND side='yes'")
        for days in (20, 21, 22):
            lo = str(today - dt.timedelta(days=days))
            rs = [r for r in rows if str(r["market_date"])[:10] >= lo]
            bn = [r for r in rs if on_bet_now(r, cfg)]
            P("REB win", days, lo, "all", agg(rs), "| betnow", agg(bn), "| b86", agg([r for r in bn if on_bet_now(r, c86)]))
        lo = str(today - dt.timedelta(days=21))
        rs = [r for r in rows if str(r["market_date"])[:10] >= lo]
        moved = [r for r in rs if on_bet_now(r, cfg) and not on_bet_now(r, c86)]
        stay = [r for r in rs if on_bet_now(r, c86)]
        off = [r for r in rs if not on_bet_now(r, cfg)]
        P("REB moved", agg(moved), "min/max", min((r["price"] for r in moved), default=None), max((r["price"] for r in moved), default=None))
        for a, b in ((0, .70), (.70, .86)):
            P("REB moved band", a, b, agg([r for r in moved if a <= r["price"] < b]))
        P("REB stay", agg(stay), "price min/max", min((r["price"] for r in stay), default=None), max((r["price"] for r in stay), default=None))
        P("REB off", agg(off))
        g = defaultdict(list)
        for r in off:
            g[practice_reason(r, cfg)].append(r)
        for k, v in g.items():
            P("REB off why", k, agg(v), "under86", sum(r["price"] < .86 for r in v))
        lo2 = "2026-12-04"
        m2 = [r for r in rows if lo2 <= str(r["market_date"])[:10] <= "2026-12-24" and on_bet_now(r, cfg) and .70 <= r["price"] < .86]
        P("REB study 70-86 Dec4-24 betnow", agg(m2))
    except Exception:
        P("REB ERR", traceback.format_exc()[-900:])
    # cap groups with c86
    try:
        ev = db.q("SELECT run_id, ticker, side, prob, ev_cents FROM evaluations WHERE flagged=2 ORDER BY run_id")
        runs = defaultdict(list)
        for r in ev: runs[r["run_id"]].append(r)
        first = {}
        for rid in sorted(runs):
            for i, r in enumerate(sorted(runs[rid], key=lambda r: (-(r["prob"] or 0), -(r["ev_cents"] or 0)))):
                first.setdefault((r["ticker"], r["side"]), i + 1)
        picks = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL")}
        for name, c in (("now", cfg), ("reb86", c86)):
            g = defaultdict(list); days = defaultdict(set); reb = defaultdict(list)
            for k, rank in first.items():
                p = picks.get(k)
                if not p or not on_bet_now(p, c): continue
                grp = "1-8" if rank <= 8 else ("9-20" if rank <= 20 else "21+")
                g[grp].append(p); days[grp].add(str(p["market_date"])[:10])
                if k[0].startswith("KXNBAREB-"): reb[grp].append(p)
            for grp in ("1-8", "9-20", "21+"):
                rs = g[grp]
                P("CAP", name, grp, agg(rs), "perday=%.1f avgprice=%.0f" % (len(rs) / max(1, len(days[grp])), sum(r["price"] for r in rs) / max(1, len(rs)) * 100), "| reb", agg(reb[grp]))
    except Exception:
        P("CAP ERR", traceback.format_exc()[-900:])
    # combos with results
    try:
        rows = db.q("SELECT ticker, MIN(checked_at) t, MAX(legs) legs, MAX(same_game) sg, legs_prob, yes_ask FROM combo_checks GROUP BY ticker")
        st = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements")}
        pr = [r for r in rows if r["legs_prob"] and r["yes_ask"] and 0 < r["yes_ask"] < 1]
        P("COMBO priced", len(pr), "first", min(str(r["t"])[:10] for r in pr), "last", max(str(r["t"])[:10] for r in pr))
        done = [r for r in pr if st.get(r["ticker"]) in ("yes", "no")]
        won = sum(st[r["ticker"]] == "yes" for r in done)
        fees = [fee_per_contract(r["yes_ask"], 1, 0.07) for r in done]
        exp = sum(r["legs_prob"] for r in done)
        pnl = sum(((1 - r["yes_ask"] - f) if st[r["ticker"]] == "yes" else -(r["yes_ask"] + f)) for r, f in zip(done, fees))
        P("COMBO done n=%d won=%d legs_exp=%.1f price_exp=%.1f pnl=%+.2f" % (len(done), won, exp, sum(r["yes_ask"] for r in done), pnl), "first", min((str(r["t"])[:10] for r in done), default=None))
        for r in done:
            P("COMBO row", str(r["t"])[:10], r["legs"], r["sg"], round(r["legs_prob"], 3), r["yes_ask"], st[r["ticker"]])
    except Exception:
        P("COMBO ERR", traceback.format_exc()[-900:])
    # Bet now before/after
    os.makedirs("/tmp/pgx", exist_ok=True)
    def picks_text(c, path):
        digest.write_digest(db, c, path); h = open(path).read()
        i = h.find("<section id='picks'>"); j = h.find("</section>", i)
        return page_check.page_text(h[i:j])
    try:
        P("BN BEFORE", picks_text(cfg, "/tmp/pgx/a.html")[:6000])
        c = copy.deepcopy(cfg); c["picks"]["likely"]["show"] = 500
        P("BN ALL", picks_text(c, "/tmp/pgx/b.html")[:9000])
        P("BN RUN", db.q("SELECT id, started_at FROM runs ORDER BY id DESC LIMIT 1")[0]["started_at"])
    except Exception:
        P("BN ERR", traceback.format_exc()[-900:])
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
