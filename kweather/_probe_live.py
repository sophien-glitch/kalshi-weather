"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAr0DV/ovf+5MT2Ha2VGWq
wm8LSyW1Qrkr/rMaHLI2gQkyPmn9fOu6qHMW+hr6FzWX8OvYTJs4We2D2JlMMbea
C+NmHWwtUsAhPyrx+91TGgqKC7OcZXkfPnmcLDsdPeNnojWBn7wAvJ5e0O7WNVE3
TQgBNxjgvej4+sh2ZeQuh5G7GpFBaaywF9/TM4ai3H2W3uKac6gocALNcUoKAwoD
N7LOJFMqtdSLH5I+i0duBFM0gI/N8Hcz4RWFaVURDS++ORqakt11tLUjraFC6BwK
BPMqwCdl0gNhz0jB8p6pwaS/nGbnQzrq2EerbEoa6YWzrAAKbvltHPpuZu3SHK5m
/H1NFgEEVJyXeZHhw32U2bWYUnh20kFOkX2JTsRqbPOYxwgh98TkjAah8/jBgSF+
C8OAKycc7IOKCyL1RJKNaDAORkcAssejpVxavuFhKNMZOETmsGVA/D+Z3lE3NyGr
9yXm4I58JfWcQLZoZXGbYn6TlsNtJP+ZFghnmpwF+6qnAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import defaultdict
    from .digest import _game_day
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        P("LASTRUN", db.q("SELECT MAX(started_at) m FROM runs")[0]["m"])
        rows = [dict(r) for r in db.q("SELECT * FROM bet_results")]
        tot = defaultdict(lambda: [0, 0.0])
        for r in rows:
            who = "app" if r["followed_pick"] else "own"
            if r["status"] in ("won", "lost", "sold"):
                for k in ("all", who):
                    tot[k][0] += 1; tot[k][1] += r["pnl"] or 0
        P("ALLTIME", {k: (v[0], round(v[1], 2)) for k, v in tot.items()})
        day = [r for r in rows if _game_day(r) == "2027-01-01"]
        day.sort(key=lambda r: str(r.get("bought_at") or r.get("at") or ""))
        for r in day:
            P("BET", "app" if r["followed_pick"] else "own", r["status"], (r["label"] or "")[:45], "|", (r["title"] or "")[:60], "|", r["ticker"], r["side"],
              "px=%s n=%s fees=%s pnl=%s sold=%s sv=%s app_px=%s bought=%s kind=%s" % (r["price"], r["contracts"], r["fees"], r["pnl"], r["sold_price"], r["settled_value"], r["app_price"], r["bought_at"], r["kind"]))
        # picks on Jan 1 (practice results, 1 share) by kind for Bet now ones
        from .learning import practice_reason, health_kind, kind_name, _pnl
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in db.q("SELECT * FROM picks WHERE market_date='2027-01-01' AND result IN ('won','lost') AND price IS NOT NULL"):
            why = practice_reason(r, cfg)
            k = ("BETNOW", kind_name(health_kind(r))) if why is None else ("PRAC", why)
            for kk in (k, (k[0], "ALL")):
                x = g[kk]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += _pnl(r)
            if why is None and r["result"] == "lost":
                P("BNLOSS", (r["label"] or "")[:80], r["side"], r["price"])
        for k, x in sorted(g.items()):
            P("PRAC", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
        P("OPENPICKS", db.q("SELECT COUNT(*) n FROM picks WHERE market_date='2027-01-01' AND result IS NULL")[0]["n"])
        # typical app-kind day: Bet now kinds per day Dec 28-31
        for d in ("2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"):
            n = w = 0; p = 0.0
            for r in db.q("SELECT * FROM picks WHERE market_date=? AND result IN ('won','lost') AND price IS NOT NULL", (d,)):
                if practice_reason(r, cfg) is None:
                    n += 1; w += r["result"] == "won"; p += _pnl(r)
            P("BNDAY", d, n, w, "%+.2f" % p)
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
