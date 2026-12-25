"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA25oxBPWV2ct2DDiPNkV5
eJF7k/k2IG1o7RrNIYlPUF7WaIaLOiTX762fDue7xeAt0g4ZEbBOWWXJ+eMs2tT3
B1VX2cYI+BHqzfE3nuasy6OyqQaaDvB+Pnxbd6VYOPLFsnCiNseSwSVilBa+Nkyu
p1Tiyzg+XeeQSjMzOgItmW3Jpk2nD1OxDBsJo3sI/d4fEhsv69tOPrYBZFu6wpwd
Ur2Z+GDYHPHEthYPjiZMG+IEeM08FeEFRPIgs/NLAqoWLCitVCjOdY/AxEK0/n7Q
XM2n6ZiUR4qmZKl4LJZ1Kt9tKzbPraWHmA+151wGa4OYlb9nM6vqSJR3Zshk7FY7
JUsNL71PycDcw1Y1Jv2lVao74qkxfS3R5foUwZdZf/EM907uniIG2uhiQEwMrrYc
vtxWvKR7YB3zptPvHdWiX8gWNZxVI2ZBrZdJFTSlKud64H4fURbI+x/o9f/jlmrG
GIYUXmeRprBZR5gUEeRHWRHdsTA/BrXjEKL7QIQQDPcLAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, math, re, traceback
    from collections import defaultdict
    from datetime import datetime, timedelta
    from .sources.sgo import norm_name
    from .learning import _pnl, _cost
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    def clus(items):
        by = defaultdict(float); s = 0.0
        for gm, rr in items:
            by[gm] += rr; s += rr
        var = sum(v * v for v in by.values()); n = len(items)
        return n, len(by), (s / n if n else 0), (s / math.sqrt(var) if var > 0 else 0)
    try:
        rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND category='props'
                       AND (ticker LIKE 'KXNFLPASSYDS-%' OR ticker LIKE 'KXNFLRSHYDS-%' OR ticker LIKE 'KXNFLRECYDS-%')""")
        sname = {"KXNFLPASSYDS": "pass", "KXNFLRSHYDS": "rush", "KXNFLRECYDS": "rec"}
        def books(r):
            why = str(r["reason"] or "")
            if re.search(r"Estimated from|rougher guess|no book has", why, re.I):
                return "est"
            m = re.search(r"(\d+) sportsbook", why)
            if not m:
                return "?"
            n = int(m.group(1))
            return "1" if n == 1 else ("2-3" if n <= 3 else "4+")
        g = defaultdict(list)
        for r in rows:
            b = books(r); s = sname[r["ticker"].split("-")[0]]
            for k in ((r["side"], b), (r["side"], b, s), (r["side"], "all", s), (r["side"], "all")):
                g[k].append(r)
        for k in sorted(g):
            rs = g[k]
            items = [(x["ticker"].split("-")[1], (1.0 if x["result"] == "won" else 0.0) - _cost(x)) for x in rs]
            n, gm, m, z = clus(items)
            days = sorted(str(x["market_date"])[:10] for x in rs)
            P("B", k, "n=%d games=%d won=%d app_said=%.1f price_said=%.1f pnl=%+.2f c=%+.1f z=%+.2f avgprice=%.0f span=%s..%s" % (
                n, gm, sum(x["result"] == "won" for x in rs), sum(float(x["prob"]) for x in rs), sum(_cost(x) for x in rs),
                sum(_pnl(x) for x in rs), sum(_pnl(x) for x in rs) / n * 100, z, sum(x["price"] for x in rs) / n * 100, days[0], days[-1]))
        # Yes by price band: app vs price vs result
        bands = defaultdict(list)
        for r in g[("yes", "all")]:
            p = r["price"]; bands["<70" if p < .70 else ("70-80" if p < .80 else ("80-90" if p < .90 else "90+"))].append(r)
        for k in sorted(bands):
            rs = bands[k]
            P("YESBAND", k, "n=%d won=%d app_said=%.1f price_said=%.1f pnl=%+.2f" % (len(rs), sum(x["result"] == "won" for x in rs), sum(float(x["prob"]) for x in rs), sum(_cost(x) for x in rs), sum(_pnl(x) for x in rs)))
        # all saved lines, last read before start
        res = {}
        for r in db.q("SELECT norm, player, game_date, stats FROM player_games WHERE league LIKE '%NFL%' AND played=1"):
            try: st = json.loads(r["stats"] or "{}")
            except ValueError: continue
            nm = r["norm"] or norm_name(r["player"])
            for stat in ("receiving_yards", "rushing_yards", "passing_yards"):
                if st.get(stat) is not None:
                    res[(nm, stat, str(r["game_date"])[:10])] = float(st[stat])
        last = {}
        for r in db.q("SELECT fetched_at, player, stat, line, p_over, books, start, alt FROM props_lines WHERE league='NFL' AND start IS NOT NULL"):
            if r["fetched_at"] >= r["start"]:
                continue
            k = (norm_name(r["player"]), r["stat"], r["line"], r["start"])
            if k not in last or r["fetched_at"] > last[k]["fetched_at"]:
                last[k] = dict(r)
        cal = defaultdict(list)
        for (nm, stat, line, start), r in last.items():
            d0 = (datetime.fromisoformat(start.replace("Z", "+00:00")) - timedelta(hours=5)).date()
            v = None
            for dd in (d0, d0 + timedelta(days=1), d0 - timedelta(days=1)):
                v = res.get((nm, stat, str(dd)))
                if v is not None: break
            if v is None: continue
            o = 1.0 if v > line else 0.0
            p = float(r["p_over"]); nb = int(r["books"] or 0)
            bb = "1" if nb <= 1 else ("2-3" if nb <= 3 else "4+")
            pb = "over.80+" if p >= .80 else ("over.60-80" if p >= .60 else ("mid" if p > .40 else "under side"))
            gm = start[:16]
            for k in (("books", bb), ("books", bb, pb), ("alt" if r["alt"] else "main", pb), ("all", pb), ("stat", stat, pb)):
                cal[k].append((gm, o - p))
        for k in sorted(cal):
            n, gmn, m, z = clus(cal[k])
            P("CAL", k, "n=%d kickoffs=%d over_hit_minus_odds=%+.3f z=%+.2f" % (n, gmn, m, z))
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
