"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA2ABaIW2RL3QtI4bYbkM6
NIjbJfWZgyNMfJ3cfXujK6P/H0zGGGFqVU4+5Mdq9K07OHpgMIXWTzC4KayWV2Mt
bma0Gs9q3GXvu/ggDu3Rcecuc6p0IrNQNfro6o/HhGcvpeE5SoWExvhZyDGsn2w3
Z2vPKHVLa+CfPwrHZf/O/u27n/JZmP8HK/KruN4DvbFtf/Z1DZa/nUN4mOFwtEqJ
Yan+A5p2/AS+NjGboPCsRq7ViYLG63X072N1GvhtwA5RPlEJKagW38TD6BoO8aYD
hVmkV5sMLTsS3O74bW89hlkZgu6iSwjkmApzW544txkJ8TqxxjcpCES0ipbEj26Z
9mSTm/fvlE3OYKQHnlUvbaKz53b7Wwz3pusBQDxKSBUY5KsszfY78Pm5B6i4AfeI
TH0Dn9kzkTqr2tfujN1cf1ZBeom8OY5psFM3gj9fV7D/4tAit/onPqJlY9kpwikt
gc6DJSeeuo7luTqKqe9nrokjAVKp/jiaRm49VN/WqVFpAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, re, os, traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name, _pnl
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    DAY = "2026-12-24"
    # A. her bets
    try:
        rows = db.q("SELECT * FROM bet_results")
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in rows:
            d = _game_day(r)
            who = "app" if r["followed_pick"] else "own"
            st = r["status"]
            if st in ("won", "lost", "sold"):
                for k in (("all", "ever"), (who, "ever"), ("all", d), (who, d)):
                    if k[1] in ("ever", DAY, "2026-12-23", "2026-12-25"):
                        x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0
                if d == DAY:
                    P("BET", who, st, (r["label"] or "")[:70], r["side"], r["price"], r["contracts"], "fees=%s" % r["fees"], "pnl=%+.2f" % (r["pnl"] or 0), "sold=%s" % r["sold_price"], "sv=%s" % r["settled_value"])
            elif d in (DAY, "2026-12-25"):
                P("OPENBET", d, who, st, (r["label"] or "")[:60], r["side"], r["price"], r["contracts"])
        for k, x in sorted(g.items()):
            P("SUM", k, "n=%d ahead=%d pnl=%+.2f" % tuple(x))
    except Exception:
        P("A ERR", traceback.format_exc()[-600:])
    # C. practice picks for Dec 24 games
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date=? AND result IN ('won','lost') AND price IS NOT NULL", (DAY,))
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in prs:
            why = practice_reason(r, cfg)
            k = ("BETNOW" if why is None else "PRAC", kind_name(health_kind(r)) if why is None else why)
            win = r["result"] == "won"
            for kk in (k, (k[0], "ALL")):
                x = g[kk]; x[0] += 1; x[1] += win; x[2] += float(r["price"]) + float(r["fee"] or 0); x[3] += _pnl(r)
            if why is None and not win:
                P("BNLOSS", (r["label"] or "")[:80], r["side"], r["price"], "prob=%.2f" % (r["prob"] or 0), (r["reason"] or "")[:160])
        for k, x in sorted(g.items()):
            P("PRAC", k, "n=%d won=%d price_exp=%.1f pnl=%+.2f" % tuple(x))
        P("OPENPICKS", db.q("SELECT COUNT(*) n FROM picks WHERE market_date=? AND result IS NULL", (DAY,))[0]["n"])
    except Exception:
        P("C ERR", traceback.format_exc()[-600:])
    # D. page copy
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        def sect(a, b):
            i = h.find(a)
            if i < 0:
                return "MISSING " + a
            j = h.find(b, i + len(a)) if b else -1
            return page_check.page_text(h[i:j if j > 0 else i + 200000])
        P("REFLECT", sect("<section id='reflect'>", "</section>"))
        P("COMEBACK", sect("Could a practice-only kind come back?", "Ideas being tested</div>"))
        P("TESTS", sect("Ideas being tested</div>", "Experiments</b>"))
        P("BETNOWKINDS", sect("<section id='record'>", "Could a practice-only kind come back?")[:12000])
        P("WORDS", page_check.text_problems(h)[:10])
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
    # E. Bet now timing
    try:
        from . import digest
        gg = digest.gather(db, cfg)
        now = datetime.now(timezone.utc)
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        ks = set()
        for p in gg.get("picks") or []:
            ks |= set(p.keys())
            s = starts.get(p.get("ticker"))
            oa = p.get("odds_at")
            P("BNPICK", p.get("category"), (p.get("label") or "")[:50], "start=%s" % s, "odds_at=%s" % oa, "now=%s" % now.isoformat()[:16])
        P("PICKKEYS", sorted(ks)[:60])
    except Exception:
        P("E ERR", traceback.format_exc()[-600:])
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
