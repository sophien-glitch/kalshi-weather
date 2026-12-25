"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1hfQYlZErvq7MGgu6l5N
znZ0dPW5Llidqs6KfDEm47obHtA4WKkrudJ31EfY7fwR8nXrNqzayRefpaH0NpxX
YivNYrRkmx7QBBlrwaZBkl9XAbz72PPLb+xnPLJ7upqLQM7apuhMbI/SZgt3/P9p
WynWlXXDvf3vTGFysSfvakDuRdq8p8l5VcbFq/MZQouW9PIUBzZ5OR7PcQFd5Uz7
Lk8lo1RI4XgPmpWLDkDQ+W21HvtrKtDFGhb1ZQWwx+OPrBmbjfkLOoujFHUk+OG3
kPAs7WiJfa1sAQkKeC9NBpxMRW7GTOla/u0+PHX9yWvaPCHFG5puvKnooeTQce7B
ItstDcHfXi3Ykzab1aaXyQOj4n49vHorF2OgoQnP7sCdYFsAtb16M/Wqlwexk347
F4y3H/H4LVNGqrrqq6FnC063aTYyAVTMHf3bkR9glKoRp2gclVCtChvlMJ0w4PBV
ow0AQfoCRULkyYwPaKeNf3FhNdIR/SWegU2khcuDqjPJAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, re, traceback
    from collections import defaultdict, Counter
    from .learning import _pnl, _cost, on_bet_now
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    def agg(rs):
        n = len(rs); won = sum(r["result"] == "won" for r in rs); exp = sum(_cost(r) for r in rs)
        var = sum(_cost(r) * (1 - _cost(r)) for r in rs); pnl = sum(_pnl(r) for r in rs)
        z = (won - exp) / math.sqrt(var) if var > 0 else 0
        games = len({r["ticker"].split("-")[1] for r in rs})
        days = sorted(str(r["market_date"])[:10] for r in rs)
        return "n=%d games=%d won=%d exp=%.1f pnl=%+.2f c=%+.1f z=%+.2f sd_c=%.1f span=%s..%s" % (
            n, games, won, exp, pnl, pnl / n * 100 if n else 0, z, (math.sqrt(var) / n * 100 if n else 0),
            days[0] if days else "", days[-1] if days else "")
    try:
        rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND category='props'
                       AND (ticker LIKE 'KXNFLPASSYDS-%' OR ticker LIKE 'KXNFLRSHYDS-%' OR ticker LIKE 'KXNFLRECYDS-%')""")
        P("ALL", agg(rows))
        g = defaultdict(list)
        for r in rows:
            s = r["ticker"].split("-")[0]
            g[(s, r["side"])].append(r); g[("all", r["side"])].append(r)
            g[(s, r["side"], "bn" if on_bet_now(r, cfg) else "prac")].append(r)
        for k in sorted(g): P("G", k, agg(g[k]))
        kinds = Counter()
        books = Counter()
        for r in rows:
            why = str(r["reason"] or "") if "reason" in r.keys() else ""
            kinds["alt" if "alternate line" in why else ("est" if re.search(r"stretch|estimat|nearby", why, re.I) else ("main" if "sportsbook" in why else "other"))] += 1
            m = re.search(r"(\d+) sportsbook", why); books[int(m.group(1)) if m else 0] += 1
        P("LINE KIND", kinds.most_common()); P("BOOKS", sorted(books.items()))
        ex = [str(r["reason"])[:220] for r in rows[:2]] if rows and "reason" in rows[0].keys() else []
        for e in ex: P("EX", e)
        pl = db.q("SELECT league, MIN(fetched_at) a, MAX(fetched_at) b, COUNT(DISTINCT fetched_at) n, COUNT(*) c, SUM(alt) alt FROM props_lines GROUP BY league")
        for r in pl: P("PROPS_LINES", dict(r))
        st = db.q("SELECT stat, COUNT(*) c FROM props_lines WHERE league LIKE '%NFL%' GROUP BY stat ORDER BY c DESC LIMIT 12")
        P("NFL STATS", [(r["stat"], r["c"]) for r in st])
        reads = defaultdict(set)
        for r in db.q("SELECT fetched_at FROM props_lines WHERE league LIKE '%NFL%' GROUP BY fetched_at"):
            reads[r["fetched_at"][:10]].add(r["fetched_at"])
        P("NFL READS by UTC day", sorted((d, len(v)) for d, v in reads.items())[-40:])
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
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
