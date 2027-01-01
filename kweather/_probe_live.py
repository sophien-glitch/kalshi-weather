"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAqocBI2m9WQTlKMm8njqM
avlbVO3Nl0j+l8v2yqkwt7TkmXHKFlZx0EMgwp82zzbvMPngP5khB3RipKktsgEy
DczUAIMNR/4jTVcIPcKt5PjjfjCm4i2iXPqpthxRBMpx61t8PFpRKkAGeEogKHoY
iv3Df98KYSp5CBjbc453auWI+ipIPdz7FeoQXEpUhG5WTSI5DHvd0GGiWxle/T9J
6WDEmHAb+Kqf9IPxt7gyYuBflPYDcR05C1wXsUcYwFkjV4NtfrLA2mxdLOBMfmyd
8ekU24sX4XlA0R18ByXkAhFIb8GZKtLsQ+uCbpm0MAwT3ZbnWmaRoZQG+PfWRXaA
wlsiQeHAT1TJO7yzKnQkS6MSaFBXAYmlsIX88E29uNurapXbtFObpJ1ebUTY+hRp
vZ8U5z86w/02DJgb/WiDqmRH2Cr5196h2Ur4ChPA1tBmfzsIoD1NKpdASN04c0xX
/auoU6iXW7MvP0Uas8h452N3ZQVWvcVuJ/6Z2/FuOCpnAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, re, os, traceback
    from collections import defaultdict
    from datetime import datetime, timezone
    from .digest import _game_day
    out = ['START']
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    P("LASTRUN", db.q("SELECT MAX(started_at) m FROM runs")[0]["m"], [dict(r) for r in db.q("SELECT * FROM bet_meta")])
    # 1. real money
    try:
        g = defaultdict(lambda: [0, 0, 0.0, 0.0]); pre = []; openn = defaultdict(int)
        for r in db.q("SELECT * FROM bet_results"):
            d = _game_day(r); who = "app" if r["followed_pick"] else "own"
            if r["status"] in ("won", "lost", "sold"):
                paid = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
                ks = [("ever", "all"), ("ever", who)]
                if d >= "2026-12-28":
                    ks += [(d, "all"), (d, who), ("since", "all"), ("since", who)]
                for k in ks:
                    x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0; x[3] += paid
                if d == "2026-12-28" and (r["bought_at"] or "") < "2026-12-28T18:45":
                    pre.append((who, (r["label"] or "")[:30], round(r["pnl"] or 0, 2), str(r["bought_at"])[:16]))
            elif d >= "2026-12-28":
                openn[(d, who)] += 1
        for k, x in sorted(g.items()): P("SUM", k, "n=%d ahead=%d pnl=%+.2f paid=%.2f" % tuple(x))
        P("DEC28PRE n=%d pnl=%+.2f" % (len(pre), sum(p[2] for p in pre)), pre[:40])
        P("OPENBETS", dict(openn))
        late = db.q("SELECT key, label, pnl, day, at FROM bet_results WHERE kind='combo' AND status IN ('won','lost','sold') AND at >= '2026-12-28T05:00'")
        P("COMBOS", [(r["label"][:40] if r["label"] else "", round(r["pnl"] or 0, 2), r["day"], str(r["at"])[:16], _game_day(r)) for r in late])
    except Exception:
        P("ERR1", traceback.format_exc()[-800:])
    # 2. checks
    try:
        from .betnow import max_price_cents
        from .learning import practice_reason
        rids = [r["id"] for r in db.q("SELECT id FROM runs WHERE started_at >= '2026-12-28T18:45' ORDER BY id")]
        cross = []; nbn = 0
        for p in db.q("SELECT * FROM picks WHERE rule_set IS NOT NULL AND category IN ('props','sports','combo')"):
            try:
                if practice_reason(p, cfg) is not None or p["prob"] is None: continue
                mx = max_price_cents(float(p["prob"]), cfg)
            except Exception:
                continue
            if mx is None: continue
            nbn += 1
            evs = db.q("SELECT evaluated_at, price FROM evaluations WHERE ticker=? AND side=? AND run_id >= ? ORDER BY run_id", (p["ticker"], p["side"], rids[0] if rids else 0))
            over = [e for e in evs if e["price"] and round(float(e["price"]) * 100) > mx]
            if over: cross.append(((p["label"] or "")[:45], mx, [round(float(e["price"]) * 100) for e in over][:4], str(over[0]["evaluated_at"])[5:16]))
        P("MAXCROSS betnow_tagged=%d crossed_at_an_update=%d" % (nbn, len(cross)), json.dumps(cross[:12]))
        ws = db.q("SELECT * FROM watch_shown")
        P("WATCHSHOWN n=%d" % len(ws), "off=%d" % sum(1 for w in ws if w["off_at"]), json.dumps([dict(w) for w in ws][:60]))
        up = db.q("SELECT ticker, side, label, price, practice_price, betnow_at, rule_set, tier, result FROM picks WHERE rule_set IS NOT NULL AND betnow_at IS NOT NULL")
        P("PROMOTED n=%d" % len(up), json.dumps([dict(r) for r in up]))
        for r in up:
            ex = db.q("SELECT * FROM exec_test WHERE ticker=? AND side=?", (r["ticker"], r["side"])) if "ticker" in [c["name"] for c in db.q("PRAGMA table_info(exec_test)")] else []
            P("PROMOEXEC", r["label"][:40] if r["label"] else "", json.dumps([dict(e) for e in ex])[:600])
        tg = db.q("SELECT tier, COUNT(*) n, SUM(result IS NOT NULL) done FROM picks WHERE rule_set IS NOT NULL GROUP BY tier")
        P("TAGGED", json.dumps([dict(r) for r in tg]))
        sm = db.q("SELECT COUNT(*) n, SUM(result IS NOT NULL) done FROM picks WHERE tier='smaller' AND category IN ('props','sports') AND rule_set IS NOT NULL")
        P("WATCHPICKS", dict(sm[0]))
    except Exception:
        P("ERR2", traceback.format_exc()[-800:])
    # 3. exec test
    try:
        cols = [c["name"] for c in db.q("PRAGMA table_info(exec_test)")]
        P("EXECCOLS", cols)
        ex = db.q("SELECT * FROM exec_test ORDER BY id")
        gr = [r for r in ex if r["graded_at"]]
        def s(k): return round(sum((r[k] or 0) for r in gr), 2)
        w2f = [r for r in gr if r["way2_through"]]
        w2u = [r for r in gr if not r["way2_through"]]
        P("EXEC enrolled=%d graded=%d open=%d" % (len(ex), len(gr), len(ex) - len(gr)),
          "buy_now_won=%d pnl1=%+.2f" % (sum(1 for r in gr if r["result"] == "won"), s("way1_pnl")),
          "post_filled=%d won=%d pnl2=%+.2f" % (len(w2f), sum(1 for r in w2f if r["result"] == "won"), s("way2_pnl")),
          "post_unfilled=%d unfilled_winners=%d unfilled_losers=%d" % (len(w2u), sum(1 for r in w2u if r["result"] == "won"), sum(1 for r in w2u if r["result"] == "lost")),
          "first=%s last=%s" % (min((str(r["enrolled_at"]) for r in ex), default=""), max((str(r["enrolled_at"]) for r in ex), default="")))
        if gr:
            P("EXECROW", json.dumps({k: gr[0][k] for k in cols})[:500])
    except Exception:
        P("ERR3", traceback.format_exc()[-800:])
    # 4/5 page text
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        def sect(a, b):
            i = h.find(a)
            if i < 0: return "MISSING " + a
            j = h.find(b, i + len(a)) if b else -1
            return page_check.page_text(h[i:j if j > 0 else i + 200000])
        P("TESTS", sect("Ideas being tested</div>", "Experiments</b>")[:9000])
        P("EXECCARD", sect("Buy now or post", "</details>")[:2500])
        P("STAMP", re.findall(r"data-stamp='([^']+)'", h)[:1])
    except Exception:
        P("ERR4", traceback.format_exc()[-800:])
    try:
        from . import learning
        orig = learning.stats
        def cap(rows):
            st = orig(rows); st["_rows"] = [dict(r) for r in rows]; return st
        learning.stats = cap
        kh = learning.kind_health(db, cfg)
        learning.stats = orig
        near = lambda p: max(0.01, round(0.07 * p * (1 - p) + 1e-9, 2))
        for k, st in kh.items():
            if "rebounds Yes" not in str(st.get("name")): continue
            rows = st.get("_rows") or []
            md = sorted(str(r["market_date"])[:10] for r in rows) or ["", ""]
            def both(rs):
                a = orig(rs); b = orig([dict(r, fee=near(float(r["price"]))) for r in rs])
                return {"n": a["n"], "won": a.get("won"), "pnl_model": round(a["pnl"], 2), "pnl_real": round(b["pnl"], 2)}
            since = [r for r in rows if str(r["market_date"])[:10] >= "2026-12-28"]
            P("REB", st.get("name"), "live=%s label=%s span=%s..%s" % (st.get("live"), st.get("label"), md[0], md[-1]), "all=%s" % both(rows), "since28=%s" % (both(since) if since else None))
    except Exception:
        P("ERR5", traceback.format_exc()[-800:])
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
