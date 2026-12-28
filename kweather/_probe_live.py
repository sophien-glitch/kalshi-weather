"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAlKYMHfTLpGd+ExHxkiBM
Wmns/8CU2aecH5q0kueYyro3frheM6nh9DnOSTEyiD9FAEUHzrlyfo1Jx+QaaBLO
Dl0H0CKL8VCPVDQR/ErkkvcnG/FEDB5O+R60f4JugxinDmzTOfI6BZj960CNEKSj
c6Eauu56Cvp1EZ8lAJ68TCKRWRLt7yZBbo/zBtV5ihFk33TACBEXb+pWCbA9kdB9
gRST80d/37YetbcB77UCfJ8QAZnP1jivZWF7aAepgWDYfSrZ2LK7PvZSxwRD+hOI
+2toXtC21YnMtpqRbm1hDr4V/Muk5R+ZwRQcIveqhIjSF6sBW0KujQE5NbtmNosD
tn0aYbiD/Rdj2TB4gB3C5HQCrq3d2gRNBRP+x4kMv+A0dy3TZmmVdjDouCtt54AC
FUMGrxhMzENwjSNu0WhYPxOaNUkR6j6lFPixaEQI54ilg4fe+jJ21vekU2YraL35
t81nD4hfrR2h260kNMd3p6w2sT2jp3dT7vyGMJuHGMh1AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, re, os, traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name, _pnl
    from .digest import _game_day
    out = ['START']
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    DAY = "2026-12-27"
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
                    if k[1] in ("ever", DAY, "2026-12-26", "2026-12-28"):
                        x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0
                if d == DAY:
                    P("BET", who, st, (r["label"] or "")[:70], r["side"], r["price"], r["contracts"], "fees=%s" % r["fees"], "pnl=%+.2f" % (r["pnl"] or 0), "sold=%s" % r["sold_price"], "sv=%s" % r["settled_value"])
            elif d in (DAY, "2026-12-28"):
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
        from . import digest
        from . import page_check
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
    # F. flag check, waiting dates, both versions
    try:
        from .learning import practice_reason
        rids = [r["id"] for r in db.q("SELECT id FROM runs WHERE started_at >= '2026-12-27T11:00' ORDER BY id")]
        P("RUNS_DB", len(rids))
        cols = {r["name"] for r in db.q("PRAGMA table_info(evaluations)")}
        late = n = old = 0
        for rid in rids:
            st = db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"]
            for e in db.q("SELECT e.*, m.start AS mstart FROM evaluations e LEFT JOIN market_starts m ON m.ticker=e.ticker WHERE e.run_id=? AND e.flagged=1", (rid,)):
                try:
                    if practice_reason(e, cfg) is not None:
                        continue
                except Exception:
                    pass
                n += 1
                if e["mstart"] and str(e["mstart"]) < st[:19].replace(" ", "T") and (datetime.fromisoformat(st.replace("Z","+00:00")) - datetime.fromisoformat(str(e["mstart"]).replace("Z","+00:00"))).total_seconds() > 1800:
                    late += 1
                if "odds_at" in cols and e["odds_at"] and (datetime.fromisoformat(st.replace("Z","+00:00")) - datetime.fromisoformat(str(e["odds_at"]).replace("Z","+00:00"))).total_seconds() > 3*3600 and str(e["ticker"]).startswith("KXNBA"):
                    old += 1
        P("FLAGCHECK betnow_evals=%d late30=%d nba_odds_over3h=%d odds_col=%s" % (n, late, old, "odds_at" in cols))
        from .waiting_practice import waiting_stats
        w = waiting_stats(db)
        P("WAITDATES", w["first"], w["last"], "n=%d" % w["n"])
        tw = db.q("SELECT COUNT(*) n, SUM(twin_yes_ask IS NOT NULL) k FROM pick_marks WHERE fetched_at >= (SELECT MAX(fetched_at) FROM pick_marks)")[0]
        P("TWIN", tw["n"], tw["k"])
        h2 = open("/tmp/pgx/today.html").read()
        P("TWINLINES", h2.count("class='twin'"), re.findall(r"<span class='twin'.*?</span>(?:</b>)?</span>", h2)[:4])
        i = h2.find("Waiting order")
        P("WAITCARD", page_check.page_text(h2[i:i+3000])[:700] if i >= 0 else "none")
    except Exception:
        P("F ERR", traceback.format_exc()[-600:])
    try:
        from .waiting_practice import waiting_stats
        w = waiting_stats(db)
        P("WAITSTATS", {k: v for k, v in w.items() if not isinstance(v, list)})
    except Exception:
        P("W ERR", traceback.format_exc()[-400:])
    out.append("HTML x")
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
