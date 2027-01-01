"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEArp3rpkmzEBh5rd8Fxb7i
edPkVekM00V7wzgditszt9wAxMMA7JLKleXpcuIHVhgshtqU8S6zaDNZgt7CjTDF
9/J0kTQpaif4phutI9CD5Hi1N1wbTzIB+v6oPpypT0IrEftpTvIcN8Te1gMKd7DU
EH3N55RI+lfx4ebY8pSVD3cB4OHpt1nvcS7xBBGvVLfWAEn8Vm8awL9fCgdX9FSn
Q7Vu7ffaASPdiWeavBxOpCv+Jz6/DnFzHK7raFu27tNfNEJhLrcdA3Km6p/rFS7M
oGBPFWEMQU/zHuu/ZsnzBhgXYLLVrQeKzeCq68Fa+0f+IvyE1slwTqRDXofRMmct
dUbQTyJme+bvQbvvlqE9DMKMwW7+HLPWucnQPPDyeod7ElFXlutI24ziZMicDG25
xFf5FDumkswVeoXZMeoBfru1F2nyZcJInM/PB5BbcgnaD+1adt5hd36CA9emWzTB
F6WaTJdnS1CNyIWf7FsJ9mn4L7KZWz+tR3p8Rs4jR26tAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback
    from collections import Counter, defaultdict
    from .learning import practice_reason, on_bet_now
    from .betnow import max_price_cents
    from . import closing
    out = ['START']
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    try:
        from . import learning
        orig = learning.stats
        keys = {}
        def cap(rows):
            st = orig(rows); st["_rows"] = [dict(r) for r in rows]; return st
        learning.stats = cap
        kh = learning.kind_health(db, cfg)
        learning.stats = orig
        rebrows = []
        for k, st in kh.items():
            if "rebounds Yes" in str(st.get("name")):
                rebrows = st.get("_rows") or []
        rebkeys = {(r["ticker"], r["side"]) for r in rebrows if str(r["market_date"])[:10] >= "2026-12-28"}
        ex = db.q("SELECT * FROM exec_test ORDER BY id")
        c = Counter(); agg = defaultdict(lambda: [0, 0, 0.0, 0, 0.0])
        rebx = []
        for e in ex:
            p = db.q("SELECT * FROM picks WHERE ticker=? AND side=?", (e["ticker"], e["side"]))
            p = p[0] if p else None
            tagged = bool(p and p["rule_set"])
            pre = bool(p and str(p["created_at"]) < "2026-12-28T18:45")
            why = practice_reason(p, cfg) if p else "nopick"
            tier = p["tier"] if p else None
            md = str(p["market_date"])[:10] if p else None
            flag = "tagged" if tagged else "untagged"
            cls = (flag, "pre" if pre else "post", tier, "betnow" if why is None else "practice:" + str(why)[:40])
            c[cls] += 1
            for kk in (cls, ("ALL",), ("count",) if (tagged and not pre) else ("nocount",)):
                x = agg[kk]; x[0] += 1; x[1] += e["result"] == "won"; x[2] += e["way1_pnl"] or 0; x[3] += 1 if e["way2_through"] else 0; x[4] += e["way2_pnl"] or 0
            if e["kind"] == "NBA rebounds Yes":
                rebx.append((md, round((p["price"] or 0) * 100) if p else None, round(e["ask"] * 100), tier, why is None, (e["ticker"], e["side"]) in rebkeys, e["result"]))
        for k, v in sorted(c.items(), key=lambda x: -x[1]): P("CLS", k, v)
        for k, x in agg.items(): P("AGG", k, "n=%d won=%d buy=%+.2f filled=%d post=%+.2f" % tuple(x))
        P("REBX n=%d in_health=%d" % (len(rebx), sum(1 for r in rebx if r[5])))
        cr = Counter((r[0], "price<86" if (r[1] or 0) < 86 else "86-92" if (r[1] or 0) <= 92 else ">92", r[3], "betnow" if r[4] else "prac", "inKH" if r[5] else "notKH") for r in rebx)
        for k, v in sorted(cr.items()): P("REBCLS", k, v)
        P("KHREB since28 n=%d dates=%s" % (len(rebkeys), sorted(Counter(str(r["market_date"])[:10] for r in rebrows if str(r["market_date"])[:10] >= "2026-12-28").items())))
        # 92 definition: tagged, betnow by practice_reason, props/sports/combo
        n92 = db.q("SELECT ticker, side, tier, category FROM picks WHERE rule_set IS NOT NULL AND category IN ('props','sports','combo')")
        c92 = Counter()
        exk = {(e["ticker"], e["side"]) for e in ex}
        for p in n92:
            pp = db.q("SELECT * FROM picks WHERE ticker=? AND side=?", (p["ticker"], p["side"]))[0]
            if practice_reason(pp, cfg) is None:
                c92[(p["tier"], "inexec" if (p["ticker"], p["side"]) in exk else "notexec")] += 1
        P("C92", dict(c92))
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
