"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAzt8A4bcCTNc8KIJR6bNB
q9tMI95LDydzB6cPDoRqX/H6pPNRmUnvQWLKvLsUzsU5iA943mx1qwhcuveDynvv
I0gYzMnDvpTq325sNMtVOUWU18aicPCiQxTsZqG0x/Z04ycJwibfurb0r8SrcQjy
UnRiYiKk6UwSUMQGnJqy79hJLaTLoBDQdyAaNZq6I/QYkpYYidXnrS1CeIWmCnTJ
eVwQ1E2rZ0yTisstNKVPLtc4kRS8ALM/f7TvGLPpLv6BYa7nTn2wiWCQX7qsiIFR
iTlK/AsVkZoH09WxSh7e9SvoIpaq3OQUn3J6/dTXugMHjk16SHPHLvhLxucMKBTI
cb+jiDcLW623924RJLax60cgMR4wpyJpsUacEW3mj32R9HC8CQZn2KadERylUlNg
f6aZoz5skdk79OicCX0gjq/KX9MjlTUxtGDQ+4TOXVCQ+p1yB+jpJnFHQCpKFA9o
Cqc8Fq3ATunIg2f7peyFP5LW6kSJAvohXVZztwDBR+4TAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, traceback
    from collections import defaultdict
    from . import digest, closing
    from .bets import summary as bets_summary
    from .learning import on_bet_now, _pnl, _cost, health_kind, merge_key, kind_name
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    try:
        P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
        st = {}
        try:
            for r in db.q("SELECT * FROM market_starts"):
                d = dict(r); st[d.get("ticker") or d.get("event_ticker")] = d
            P("MSCOLS", list(d.keys()))
        except Exception as e:
            P("MS ERR", e)
        rows = bets_summary(db)["rows"]
        for r in [r for r in rows if digest._game_day(r) == "2026-12-25"]:
            d = dict(r); ev = "-".join((d["ticker"] or "").split("-")[:2])
            s = st.get(d["ticker"]) or st.get(ev) or {}
            P("BET", "|".join(str(d.get(k)) for k in ("label", "ticker", "side", "price", "contracts", "fees", "status", "pnl", "bid_now", "followed_pick", "kind", "at")), "| start", s.get("start") or s.get("starts_at") or s)
        alld = [r for r in rows if r["status"] in ("won", "lost", "sold")]
        P("ALLTIME n=%d pnl=%+.2f" % (len(alld), sum(r["pnl"] or 0 for r in alld)))
        live = defaultdict(list)
        for r in alld:
            d = dict(r); ev = "-".join((d["ticker"] or "").split("-")[:2]); s = st.get(d["ticker"]) or st.get(ev) or {}
            start = s.get("start") or s.get("starts_at")
            if start and d.get("at"):
                live["live" if d["at"] > start else "pre"].append(r)
        for k, rs in live.items():
            P("HIST live", k, "n=%d pnl=%+.2f" % (len(rs), sum(r["pnl"] or 0 for r in rs)))
        gw = [r for r in alld if "GAME-" in (r["ticker"] or "")]
        P("HIST game winners n=%d pnl=%+.2f" % (len(gw), sum(r["pnl"] or 0 for r in gw)))
    except Exception:
        P("ERR bets", traceback.format_exc()[-900:])
    # backtest
    try:
        picks = [r for r in db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND category IN ('props','sports','combo')") if on_bet_now(r, cfg)]
        picks.sort(key=lambda r: str(r["created_at"]))
        days = sorted({str(r["market_date"])[:10] for r in picks}); mid = days[len(days) // 2]
        P("BT picks", len(picks), "span", days[0], days[-1], "split", mid)
        def ev(r):
            try: return float(r["ev_cents"])
            except (TypeError, ValueError): return 0.0
        def kind(r):
            try: return merge_key(health_kind(r))
            except Exception: return "?"
        def stats(rs):
            pnl = sum(_pnl(r) for r in rs); var = sum(_cost(r) * (1 - _cost(r)) for r in rs)
            return len(rs), pnl, math.sqrt(var)
        def behind_filter(rs, minn, swings):
            hist = defaultdict(list); keep = []
            for r in rs:
                k = kind(r); h = hist[k]
                n, pnl, sd = stats(h) if h else (0, 0, 0)
                if not (n >= minn and sd > 0 and pnl < -swings * sd):
                    keep.append(r)
                h.append(r)
            return keep
        variants = {"base": lambda rs: rs}
        for m in (2, 3, 4, 5, 6):
            variants[f"ev>={m}"] = (lambda m: lambda rs: [r for r in rs if ev(r) >= m])(m)
        variants["price 70+"] = lambda rs: [r for r in rs if r["price"] >= .70]
        variants["price 80+"] = lambda rs: [r for r in rs if r["price"] >= .80]
        variants["price 80-92"] = lambda rs: [r for r in rs if .80 <= r["price"] < .93]
        variants["price <90"] = lambda rs: [r for r in rs if r["price"] < .90]
        for mn, sw in ((30, 1.0), (30, 1.5), (50, 1.0), (50, 1.5)):
            variants[f"behind n{mn} {sw}sd"] = (lambda mn, sw: lambda rs: behind_filter(rs, mn, sw))(mn, sw)
        res = {}
        for name, f in variants.items():
            kept = f(picks)
            ks = set(id(r) for r in kept)
            row = []
            for part, sel in (("early", lambda d: d < mid), ("late", lambda d: d >= mid)):
                pp = [r for r in picks if sel(str(r["market_date"])[:10])]
                kk = [r for r in pp if id(r) in ks]; dd = [r for r in pp if id(r) not in ks]
                n, pnl, sd = stats(kk); nd, pd, sdd = stats(dd)
                won_given = sum(_pnl(r) for r in dd if r["result"] == "won"); lost_avoid = -sum(_pnl(r) for r in dd if r["result"] == "lost")
                row.append((part, n, pnl, nd, pd, (pd / sdd if sdd else 0), won_given, lost_avoid))
                res[(name, part)] = pnl
            P("BT", name, " ; ".join("%s kept n=%d $%+.2f | cut n=%d $%+.2f z=%+.2f wins_given=$%.2f losses_avoided=$%.2f" % x for x in row))
        best = max((k for k in variants if k != "base"), key=lambda k: res[(k, "early")])
        P("BEST on early:", best, "early $%+.2f vs base $%+.2f ; late $%+.2f vs base $%+.2f" % (res[(best, "early")], res[("base", "early")], res[(best, "late")], res[("base", "late")]))
        P("VERSIONS", len(variants) - 1)
        # ahead both halves: kind x price band
        g = defaultdict(lambda: {"early": [], "late": []})
        for r in picks:
            p = r["price"]; band = "<70" if p < .7 else ("70-80" if p < .8 else ("80-90" if p < .9 else "90+"))
            part = "early" if str(r["market_date"])[:10] < mid else "late"
            k = kind(r)
            g[(k, band)][part].append(r); g[(k, "all")][part].append(r)
        for k in sorted(g):
            e, l = stats(g[k]["early"]), stats(g[k]["late"])
            if e[0] + l[0] >= 20:
                P("KB", kind_name(k[0]) if k[0] != "?" else "?", k[1], "early n=%d $%+.2f | late n=%d $%+.2f" % (e[0], e[1], l[0], l[1]))
    except Exception:
        P("ERR bt", traceback.format_exc()[-1200:])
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
