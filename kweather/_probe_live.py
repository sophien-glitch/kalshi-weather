"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAzgZjGnrJCzC8fwrZYrhB
kbwJHd/yFY8CCc8mvA2e7whEF+tJt2QvNa4QT28w65dBhQPQoF6bfBdWVKTg7qiZ
oz4R15Miv5tStzDg2QwJw4T5N8NVqsaZb/QvQFEHhy9V51P9vS3aGkzp95eVAUSX
nt/X8nRXUVmdftCg5Tjm417U6pVCZifl0n0SjR1vn+frFZwNo41okPII7+P7w/BM
Mxwxd3ad7zCgKO5GKYlqqzRplpUsGjGzKKCxSVOTtZtnjBy3JY9Um/LwDO8pqgE8
8qpuatj8BwB/LdUwngYmHLmNZOuiquMTUthW4/8xeYMz7jmAdCtSNqMAPa3g3t9c
EbjVd3fx56+UVkCzeTmdC666ILW56aBicvzTXnJ7kGvBx0Pfgg1qo7A+M1FmxvH6
pZ0p3VPGrNN/F16l7EnkvRrf1yuX6O1ioC0D+qEuQIikLmFUmeB53tvm9MvRBQ46
NvyXdXCeRV6kJ/CxN00QrmUngtfL/xrmuZKLPF8W7YL/AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, json, traceback
    from collections import Counter, defaultdict
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        for lg in ("NBA", "NFL"):
            P("LINES", lg, db.q("SELECT MAX(fetched_at) m, COUNT(*) n FROM props_lines WHERE league=? AND fetched_at=(SELECT MAX(fetched_at) FROM props_lines WHERE league=?)", (lg, lg))[0]["m"],
              [r["fetched_at"] for r in db.q("SELECT DISTINCT fetched_at FROM props_lines WHERE league=? ORDER BY fetched_at DESC LIMIT 4", (lg,))])
    except Exception:
        P("L ERR", traceback.format_exc()[-400:])
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        i = h.find("<section id='picks'>"); j = h.find("<section id='", i + 10)
        P("PICKS", page_check.page_text(h[i:j])[:14000])
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
    try:
        # NFL props for today's 3 games: latest evaluation per market+side today
        rows = db.q("""SELECT ticker, side, price, prob, ev_cents, flagged, skip_reason, evaluated_at, category, label FROM evaluations
                       WHERE category='props' AND ticker LIKE 'KXNFL%26DEC25%' AND evaluated_at >= '2026-12-25T10:00'""")
        last = {}
        for r in rows:
            k = (r["ticker"], r["side"])
            if k not in last or r["evaluated_at"] > last[k]["evaluated_at"]:
                last[k] = r
        c = Counter()
        best = []
        for r in last.values():
            c[(r["flagged"], (r["skip_reason"] or "")[:60])] += 1
            if r["ev_cents"] is not None and r["ev_cents"] > 0:
                best.append(r)
        for k, n in c.most_common(25):
            P("NFLEV", k, n)
        best.sort(key=lambda r: -(r["ev_cents"] or 0))
        for r in best[:25]:
            P("NFLTOP", (r["label"] or "")[:60], r["side"], r["price"], round(r["prob"] or 0, 3), round(r["ev_cents"] or 0, 1), r["flagged"], (r["skip_reason"] or "")[:80])
        ever = db.q("""SELECT ticker, side, MIN(evaluated_at) a, MAX(evaluated_at) b FROM evaluations WHERE category='props' AND ticker LIKE 'KXNFL%26DEC25%' AND flagged=1 GROUP BY ticker, side""")
        P("NFLFLAGGEDEVER", len(ever))
        for r in ever[:40]:
            P("FL", r["ticker"][:50], r["side"], r["a"], r["b"])
        pk = db.q("SELECT label, side, price, created_at, tier FROM picks WHERE ticker LIKE 'KXNFL%26DEC25%'")
        P("NFLPICKS", len(pk))
        from .learning import practice_reason
        for r in db.q("SELECT * FROM picks WHERE ticker LIKE 'KXNFL%26DEC25%' OR ticker LIKE 'KXNBA%26DEC25%'"):
            P("PK", (r["label"] or "")[:60], r["side"], r["price"], r["created_at"], "why=%s" % practice_reason(r, cfg))
    except Exception:
        P("N ERR", traceback.format_exc()[-800:])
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
