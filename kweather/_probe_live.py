"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsWgcb1Wc2EhP7+U5F9Hc
3BJaqb3dXzCHGg9lUWlzaK8wbc+DVda5DbNRy8Vjyz6jFSz2iFfRhSsdD2SJ/eLx
wpRQkP+lzBl/liUATop3hVghwN45+D30xPVqEE0jLaD/wIKvFUDUpnGr63yHga6Z
7OPUpRFGn4D1NLYJpxrgb79j1n05MGrZjSBiGP/VRv8Vhzyarfp37s97PeMrw5CJ
RYIzCT+XYthuEnSCeeDjWTrKPdVE0P302afi01xTwV1swF1SQfO8CV1rj2iyYOI/
TFD+HZxxTTwbsuhOOmKuveiiK9o2otPd3Xx8bnJVE+PkXGI/gx/IWsevz3EEI9RJ
Fly3rw7xpAHaVMkTsaVLUrJhiRXHRY+eBJx9XP8/a1tGRFbpYOGGyqnM50+ov4w5
J7aotyC1Ed1ABD/cJb5ZIFHJeyOO2QQVG8yGFuPmg/qKA57fVWliGbvLWNVTUDG1
LYBqQy23zCtoFH1ZzVkg3iK0+v6Z5MvT8fv9wL8COqZhAgMBAAE=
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
    DAY = "2026-12-29"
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
                    if k[1] in ("ever", DAY, "2026-12-28", "2026-12-30"):
                        x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0
                if d == DAY:
                    P("BET", who, st, (r["label"] or "")[:70], r["side"], r["price"], r["contracts"], "fees=%s" % r["fees"], "pnl=%+.2f" % (r["pnl"] or 0), "sold=%s" % r["sold_price"], "sv=%s" % r["settled_value"])
            elif d in (DAY, "2026-12-30"):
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
            p = dict(p)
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
        rids = [r["id"] for r in db.q("SELECT id FROM runs WHERE started_at >= '2026-12-29T11:00' ORDER BY id")]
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

    # G. new Bet now first nights: max price crossings, watchlist, exec_test, tags
    try:
        from .betnow import max_price_cents, off_bet_now, strict
        rids = [r["id"] for r in db.q("SELECT id FROM runs WHERE started_at >= '2026-12-29T11:00' ORDER BY id")]
        cross = []
        for p in db.q("""SELECT * FROM picks WHERE market_date IN ('2026-12-29','2026-12-30') AND category IN ('props','sports')"""):
            try:
                if practice_reason(p, cfg) is not None:
                    continue
                mx = max_price_cents(float(p["prob"]), cfg)
            except Exception:
                continue
            evs = db.q(f"SELECT run_id, evaluated_at, price FROM evaluations WHERE ticker=? AND side=? AND run_id IN ({','.join('?'*len(rids))}) ORDER BY run_id", (p["ticker"], p["side"], *rids)) if rids else []
            over = [e for e in evs if e["price"] and round(float(e["price"]) * 100) > mx]
            if over:
                cross.append([(p["label"] or "")[:50], p["side"], mx, [round(float(e["price"])*100) for e in over][:6], str(over[0]["evaluated_at"])[11:16]])
        P("MAXCROSS n=%d" % len(cross), json.dumps(cross[:15]))
        try:
            P("MARKS_OVER", db.q("SELECT COUNT(*) n FROM pick_marks")[0]["n"])
        except Exception:
            pass
        tg = db.q("SELECT tier, COUNT(*) n, SUM(betnow_at IS NOT NULL) moved, SUM(result IS NOT NULL) done FROM picks WHERE rule_set IS NOT NULL GROUP BY tier")
        P("TAGGED", json.dumps([dict(r) for r in tg]))
        up = db.q("SELECT label, side, price, practice_price, betnow_at, rule_set FROM picks WHERE rule_set IS NOT NULL AND (betnow_at IS NOT NULL OR (reason LIKE 'Thin-day pick.%' AND tier IN ('edge','eight')))")
        P("WATCH2BETNOW", json.dumps([dict(r) for r in up]))
        ex = db.q("SELECT * FROM exec_test ORDER BY id")
        P("EXEC n=%d graded=%d" % (len(ex), sum(1 for r in ex if r["graded_at"])), json.dumps([{k: r[k] for k in ("enrolled_at","kind","ask","ask_fee","post_price","post_fee","result","way1_pnl","way2_pnl","way2_touched","way2_through") if k in r.keys()} for r in ex]))
        try:
            ws = db.q("SELECT * FROM watch_shown")
            P("WATCHSHOWN", json.dumps([dict(r) for r in ws]))
        except Exception as e:
            P("WATCHSHOWN err", e)
        sm = db.q("""SELECT market_date, COUNT(*) n FROM picks WHERE tier='smaller' AND category IN ('props','sports') AND rule_set IS NOT NULL GROUP BY market_date""")
        P("SMALLTAGGED", json.dumps([dict(r) for r in sm]))
        from .gameday import load
        d = load(db) or {}
        bt = {(b["tk"], b["side"]) for b in d.get("bets") or []}
        wt = {(w["tk"], w["side"]) for w in d.get("watch") or []}
        P("GDOVERLAP", len(bt & wt), "bets", len(bt), "watch", len(wt), "built", d.get("built_at"))
    except Exception:
        P("G ERR", traceback.format_exc()[-700:])
    # H. rebounds Yes at the real fee, and Record rows vs Together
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
            rows = st.get("_rows") or []
            md = sorted(str(r["market_date"])[:10] for r in rows) or ["", ""]
            line = {"name": st.get("name"), "live": st.get("live"), "n": st.get("n"), "pnl": round(st.get("pnl") or 0, 2), "span": [md[0], md[-1]], "label": st.get("label"), "days": st.get("days"), "won": st.get("won")}
            if "rebounds Yes" in str(st.get("name")):
                s1 = orig([dict(r, fee=near(float(r["price"]))) for r in rows])
                line["pnl_real_fee"] = round(s1["pnl"], 2)
            P("KH", json.dumps(line))
    except Exception:
        P("H ERR", traceback.format_exc()[-700:])

    # I. combos closed after midnight ET, with their legs' game dates
    try:
        for r in db.q("SELECT key, ticker, label, status, pnl, day, at, bought_at FROM bet_results WHERE kind='combo' AND at >= '2026-12-29T05:00' AND status IN ('won','lost','sold')"):
            legs = db.q("SELECT event_ticker FROM combo_legs WHERE combo=?", (r["ticker"],))
            P("COMBOAT", json.dumps(dict(r)), [l["event_ticker"] for l in legs])
    except Exception:
        P("I ERR", traceback.format_exc()[-400:])
    # J. test spans
    try:
        def span(sql, *a):
            x = db.q(sql, a)[0]; return dict(x)
        P("SPAN cut", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM cut_practice WHERE result IS NOT NULL"))
        P("SPAN pinnacle", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM pinnacle_practice WHERE result IS NOT NULL"))
        P("SPAN safer", span("SELECT MIN(created_at) a, MAX(created_at) b, COUNT(*) n FROM safer_practice WHERE result IS NOT NULL"))
        P("SPAN fav", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM ingame_fav WHERE result IS NOT NULL"))
        P("SPAN keep", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM started_keep WHERE result IS NOT NULL"))
        P("SPAN half", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM ingame_half WHERE result IS NOT NULL"))
        P("SPAN college", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM college_form_practice WHERE result IS NOT NULL"))
        P("SPAN hourlylive", span("SELECT MIN(logged_at) a, MAX(logged_at) b, COUNT(*) n FROM hourly_live WHERE result IS NOT NULL"))
        P("SPAN longshot", span("SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM longshot_trials WHERE result IS NOT NULL"))
        P("SPAN poly", span("SELECT MIN(checked_at) a, MAX(checked_at) b, COUNT(*) n FROM poly_check"))
        P("SPAN src", span("SELECT MIN(checked_at) a, MAX(checked_at) b, COUNT(*) n FROM src_check"))
        P("SPAN snaps", span("SELECT MIN(snapped_at) a, MAX(snapped_at) b, COUNT(*) n FROM ingame_snaps"))
        P("SPAN waiting", span("SELECT MIN(shown_at) a, MAX(shown_at) b, COUNT(*) n FROM waiting_practice"))
        P("SPAN gamelines", span("SELECT MIN(shown_at) a, MAX(shown_at) b, COUNT(*) n, SUM(result IS NOT NULL) g, SUM(pnl) p FROM game_line_picks"))
        P("SPAN exec", span("SELECT MIN(enrolled_at) a, MAX(enrolled_at) b, COUNT(*) n FROM exec_test"))
        from . import wx_practice as W, combo_test as C, reb_yes as R, threes_one as T, split_tests as S
        w = W.stats(db, cfg); P("SPAN wx", w.get("first"), w.get("last"), sum(g["n"] for g in w["groups"].values()))
        P("SPAN combo", C.stats(db)["all"], C.stats(db).get("first"))
        P("SPAN reb", R.stats(db), span("SELECT MIN(market_date) a, MAX(market_date) b FROM picks WHERE category='props' AND side='yes' AND ticker LIKE 'KXNBAREB-%' AND price>=0.86 AND price<0.93 AND market_date>='2026-12-18' AND result IN ('won','lost')"))
        P("SPAN threes", {k: T.stats(db).get(k) for k in ("n","won","pnl","open")})
        P("SPAN split", json.dumps({t: {k: {kk: round(vv,2) if isinstance(vv,float) else vv for kk, vv in d.items()} for k, d in v["new"].items()} for t, v in S.stats(db, cfg).items()}))
    except Exception:
        P("J ERR", traceback.format_exc()[-500:])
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
