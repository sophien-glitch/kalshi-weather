"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAw4hL6D+I+4XNWmmRjA/k
WrQs/nuc8jTP9ccxlK1CAzp/JHYblTUXarZKs8AoBflncIIb1r1aB60bXRb9LAVa
0gElYBUXiFY0kXpsYMdZBjdMt//NDgBbqP/aZcjtej0GRzH4Z6f1XeZrUeBf1XkF
qUEaHJojLjikvUa47McJzaLGn+/2Pk6yfbZ0IsoF5n+aCSsYRhNBFW/EFriOc1aA
+uA4im/2YkcnqVzXUseAtFUYVb6isiCyXtrBS9QERax7i7R/QAcIokinPzNeDgD1
pmvWUi0ZTGAh9uOiw0oC6Cf2cX3PrVrjJCkez5qGDfKkHB3ccCP7lRqvxMoG6fhN
Ggz2c+Df9pL/+M9JzlDI4RHXTm+IGKU958lvcYMYrC2fdr2OqLyvxe0irfJipfPA
mJUkIvuqEn0r2bLJIbO83ritMiWpaigxoVnnNsoHEc+60hrrWwuIUL4QMrU9UvqK
e8r29ytdz2isMNVR8fnwNbDfXMSfM2Y2RPUOrrlyU0yrAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, copy, traceback, unicodedata
    from collections import defaultdict
    from .learning import practice_reason, health_kind, kind_name, _pnl
    from . import closing
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    OLD = "NBA props on sportsbook odds over 3 hours old"
    try:
        rows = db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE '%26DEC26%' AND (ticker LIKE 'KXNBAGAME%' OR ticker LIKE 'KXNFLGAME%' OR ticker LIKE 'KXNCAA%GAME%' OR ticker LIKE 'KXNHLGAME%')")
        g = {}
        for r in rows:
            k = r["ticker"].split("-")[0] + "-" + r["ticker"].split("-")[1]
            g[k] = r["start"]
        P("TODAY", sorted(g.items(), key=lambda kv: kv[1])[:40])
        P("PROPREADS", [dict(r) for r in db.q("SELECT league, MAX(fetched_at) m, COUNT(*) n FROM props_lines WHERE fetched_at >= '2026-12-26' GROUP BY league")])
    except Exception:
        P("A ERR", traceback.format_exc()[-500:])
    try:
        c2 = copy.deepcopy(cfg); c2["picks"]["practice_only"]["max_odds_age_hours"] = None
        prs = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND market_date >= '2026-11-20'")
        g = defaultdict(lambda: [0, 0, 0.0, 0.0]); days = defaultdict(int); ex = []
        for r in prs:
            if practice_reason(r, cfg) != OLD:
                continue
            new = practice_reason(r, c2)
            md = str(r["market_date"])[:10]
            kn = kind_name(health_kind(r))
            win = r["result"] == "won"
            for span, ok in (("since Dec 5", md >= "2026-12-05"), ("Dec 19-25", "2026-12-19" <= md <= "2026-12-25"), ("Dec 25", md == "2026-12-25"), ("all", True)):
                if not ok: continue
                for k in ((span, "TOTAL"), (span, "BETNOW" if new is None else "PRAC " + new), (span, "BETNOW " + kn if new is None else "x")):
                    x = g[k]; x[0] += 1; x[1] += win; x[2] += float(r["price"]); x[3] += _pnl(r)
            if new is None and md >= "2026-12-05":
                days[md] += 1
            if md == "2026-12-25":
                ex.append(((r["label"] or "")[:60], r["side"], r["price"], r["result"], "%+.2f" % _pnl(r), new))
        for k, x in sorted(g.items()):
            if k[1] != "x":
                P("SIM", k, "n=%d won=%d price_sum=%.1f pnl=%+.2f" % tuple(x))
        P("SIMDAYS", dict(sorted(days.items())))
        P("SIM25", ex)
        # open old-odds picks now
        op = db.q("SELECT * FROM picks WHERE result IS NULL AND market_date >= '2026-12-26'")
        P("OPENOLD", [((r["label"] or "")[:50], r["side"], r["price"]) for r in op if practice_reason(r, cfg) == OLD][:10])
    except Exception:
        P("B ERR", traceback.format_exc()[-800:])
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        txt = unicodedata.normalize("NFKC", page_check.page_text(h))
        i = txt.find("Bet now"); P("TOP", txt[:5000])
        for key in (OLD, "over 3 hours old", "3 hours", "Kinds on Bet now 6 kinds", "Dropped off"):
            for m in list(re.finditer(re.escape(key), txt))[:6]:
                P("FIND", key[:24], "@%d" % m.start(), txt[max(0, m.start() - 300):m.start() + 900])
        j = h.find("Dropped off")
        P("HTML_DROPPED", h[max(0, j - 1500):j + 1500] if j > 0 else "none")
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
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
