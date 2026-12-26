"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvxKP6OYYGroqklsfLWVv
RR2oU2nUeoLBYgF5+Aao6j9J+FC7QJpp41gccfMmi/9rK75i5KD8zuHCqyC+NlKQ
XCFS+Q0BDoRfbtcGbUjEevCnKkXEcZhKMNg4gyNhGLDZMSNSnf5z52spzVh7TS7z
X/g5eiX199AwbrJzX3ZRbwVEZrpT7En2skk66/2SHEFpq7YkKZ/w6LVD6ce3B7sS
P1P+d/Oq25UPCUN1kyC0Mjkc7H+JZXLpRVrmBRWNdv3Hn1ftZ6icQOCNQWHMrjJD
z+GLfB/j27GC+Qj0F038p0oQwq3GRvtvEMIj0GRHfxs4spgXGFV42Ms9o0aH+pkG
df8n8MgTiDmrNTs1O0CQVKV2xYtO1wLwEKpSi5rZMtgigYk/wIpVmXzzOhSfCgPU
8MvjECQeZ0FrKzV2rVWAQpSspHvEd5zKlfZTLCAGXH4mVsJIrup7Ly1i0ZlXf2p9
yVSQYVn1YgJBv72ro0fzumkYzG9Pjjt3TiKq0Grgn3ifAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name, _pnl
    from .digest import _game_day
    from . import closing
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
    try:
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in db.q("SELECT * FROM bet_results"):
            d = _game_day(r); who = "app" if r["followed_pick"] else "own"; st = r["status"]
            if st in ("won", "lost", "sold"):
                for k in (("all", "ever"), (who, "ever"), ("all", d), (who, d)):
                    if k[1] in ("ever", "2026-12-25", "2026-12-26"):
                        x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0
                if d >= "2026-12-25" and str(r["at"] if "at" in r.keys() else "") >= "2026-12-26T05":
                    P("BET", d, who, st, (r["label"] or "")[:60], r["side"], round(r["price"] or 0, 3), r["contracts"], "fees=%s" % r["fees"], "pnl=%+.2f" % (r["pnl"] or 0))
                if d == "2026-12-25" and "Braun" in (r["label"] or ""):
                    P("BRAUN", st, "pnl=%+.2f" % (r["pnl"] or 0))
            elif d >= "2026-12-25":
                P("OPENBET", d, who, st, (r["label"] or "")[:60], r["side"], round(r["price"] or 0, 3), r["contracts"], "bid=%s" % (r["bid_now"] if "bid_now" in r.keys() else ""))
        for k, x in sorted(g.items()):
            P("SUM", k, "n=%d ahead=%d pnl=%+.2f" % tuple(x))
    except Exception:
        P("A ERR", traceback.format_exc()[-600:])
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date='2026-12-25' AND result IN ('won','lost') AND settled_at >= '2026-12-26T06:16'")
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in prs:
            why = practice_reason(r, cfg)
            k = "BETNOW " + kind_name(health_kind(r)) if why is None else "PRAC " + why
            x = g[k]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += _pnl(r)
        for k, x in sorted(g.items()):
            P("LATESETTLE", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
        P("OPENPICKS25", db.q("SELECT COUNT(*) n FROM picks WHERE market_date='2026-12-25' AND result IS NULL")[0]["n"])
    except Exception:
        P("B ERR", traceback.format_exc()[-600:])
    try:
        ev = db.q("SELECT * FROM evaluations WHERE flagged IN (1,2) AND evaluated_at >= '2026-12-25T11:00' AND category IN ('sports','props')")
        late = old = 0; ex = []
        for r in ev:
            if practice_reason(r, cfg) is not None:
                continue
            s = closing.game_start(r["ticker"])
            t = datetime.fromisoformat(str(r["evaluated_at"]).replace("Z", "+00:00"))
            if s and t > s + timedelta(minutes=30):
                late += 1; ex.append(("late", (r["label"] or "")[:50], r["evaluated_at"]))
            oa = r["odds_at"] if "odds_at" in r.keys() else None
            if r["category"] == "props" and str(r["ticker"]).startswith("KXNBA") and oa:
                o = datetime.fromisoformat(str(oa).replace("Z", "+00:00"))
                if t - o > timedelta(hours=3, minutes=5):
                    old += 1; ex.append(("old", (r["label"] or "")[:50], r["evaluated_at"], oa))
        P("FLAGCHECK", len(ev), "late", late, "old", old, ex[:8])
    except Exception:
        P("C ERR", traceback.format_exc()[-600:])
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        txt = page_check.page_text(h)
        for key in ("Women's college basketball, college football and NHL winners", "Kinds on Bet now"):
            for m in re.finditer(re.escape(key), txt):
                P("FIND", key[:20], txt[m.start():m.start() + 700])
        i = h.find("<section id='reflect'>"); j = h.find("</section>", i)
        P("REFLECT", page_check.page_text(h[i:j])[:3500])
        P("WORDS", page_check.text_problems(h)[:10])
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
