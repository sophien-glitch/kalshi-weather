"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApj45msEGro+pl0co+uJq
Xny3FQRLUvwT0EE+UvhaLNfMm7VCQY6rrmQVhuNYA1hsSVsDWwL3F32RBK4CDazL
oD90j4/KWeOknBnCSpgD2VA65Pr1KC4vO8x1+e4SMP7o1/oPMXQpXhWLVckf57Xl
K1huAKfitVwqZzAz+Sp8S18r5lgB4wGqMlFQfE6oo1mLNmwwnLRNLS1gwrAteFZm
xTHDQTohndCvd+KAZPS39griDVt335+WU/TMISOzEMAKzMv4yvH7xCcc4vHYFdWS
nR+lB8iO0B6J6yGi7liXEauLVuUlm3rSJaETbHHjFBaLie/3NUGgLHW90eMKC+FU
Eb+rEPvaULzfly4TGwxbmRo+3efPGK5Em/eSjRquVSlYGBYYbDeCW40BDvtnY+eu
CRcAiRruTTQLDGp9uxaDudT9r7Ct5jXFXMPONzPrFyioZNxbrHvqB6Y5tFBXL2DA
uF75u89+wto1+17tQn+wmS2zw7SJ551y6dldIpXbaYxRAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, re, traceback
    from collections import defaultdict
    from datetime import datetime, timezone
    from . import closing
    from .digest import is_hidden
    from .betnow import gain_cents, bar_cents
    from .fees import taker_fee_total
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        closing.use_db(db)
    except Exception:
        pass
    try:
        def ts(s):
            if not s: return None
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        LIVE = ts("2026-12-28T18:45:00+00:00")
        SHOW = int(((cfg.get("picks") or {}).get("likely") or {}).get("show", 8))
        BAR = bar_cents(cfg)
        starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
        picks = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks")}
        runs = {r["id"]: ts(r["started_at"]) for r in db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-09'")}
        runorder = sorted(runs)
        nextrun = {a: b for a, b in zip(runorder, runorder[1:])}
        # her bets: (ticker, side) -> first bought time
        def std(t):
            t = str(t or ""); a, sep, b = t.partition("-")
            return (a[:-4] + sep + b) if a.endswith("PROT") else t
        bought = {}
        for r in db.q("SELECT ticker, side, bought_at, at FROM bet_results"):
            t = ts(r["bought_at"] or r["at"])
            k = (std(r["ticker"]), r["side"])
            if t and (k not in bought or t < bought[k]): bought[k] = t
        bases = defaultdict(list)
        for (t, s), when in bought.items():
            b, _, suf = (t or "").rpartition("-")
            if b and re.fullmatch(r"\d+(\.\d+)?", suf): bases[(b, s)].append(when)
        def held(e, rt):
            k = (e["ticker"], e["side"])
            if k in bought and bought[k] <= rt: return True
            b, _, suf = (e["ticker"] or "").rpartition("-")
            return any(w <= rt for w in bases.get((b, e["side"]), []))
        cols = [c["name"] for c in db.q("PRAGMA table_info(evaluations)")]
        P("EVCOLS_HAS_ODDS_AT", "odds_at" in cols)
        rows = db.q("SELECT * FROM evaluations WHERE flagged IN (1,2) AND run_id >= ? ORDER BY run_id, prob DESC, ev_cents DESC",
                    (min(runs) if runs else 0,))
        P("ROWS", len(rows), "RUNS", len(runs))
        stats = defaultdict(int)
        def keep(e, rt, pk):
            d = dict(e)
            if pk is not None:
                for f in ("tier", "rule_set", "created_at"):
                    if f in pk.keys(): d[f] = pk[f]
            if is_hidden(d, cfg): stats["hidden"] += 1; return None
            if closing.practice_only(d, cfg): stats["practice"] += 1; return False
            return True
        ranked = defaultdict(list)   # run -> eligible likely rows in cap order
        big = {}                     # (t,s) -> (e, rt) first run shown as bigger-gain
        elig_any = defaultdict(set)  # (t,s) -> runs where eligible likely (not held)
        rank_at = {}                 # (run,(t,s)) -> rank
        heldskip = 0; errs = 0
        for e in rows:
            rt = runs.get(e["run_id"])
            if rt is None: continue
            st = starts.get(e["ticker"])
            if st is not None and st <= rt: continue
            k = (e["ticker"], e["side"]); pk = picks.get(k)
            try:
                v = keep(e, rt, pk)
            except Exception:
                errs += 1; continue
            if not v: continue
            if e["flagged"] == 1:
                if pk is not None and "tier" in pk.keys() and pk["tier"] == "smaller": continue
                if e["prob"] is not None and e["price"] is not None and gain_cents(e["prob"], e["price"], cfg) >= BAR - 1e-9:
                    if k not in big: big[k] = (e, rt)
                continue
            if held(e, rt): heldskip += 1; continue
            ranked[e["run_id"]].append(e)
        P("SKIPS", dict(stats), "held", heldskip, "errs", errs)
        made, over = {}, {}
        underbar = 0
        for rid in sorted(ranked):
            for i, e in enumerate(ranked[rid]):
                k = (e["ticker"], e["side"]); rank = i + 1
                rank_at[(rid, k)] = rank
                if gain_cents(e["prob"], e["price"], cfg) < BAR - 1e-9: underbar += 1
                if rank <= SHOW:
                    if k not in made: made[k] = (e, runs[rid])
                elif k not in over:
                    over[k] = (e, runs[rid])
        P("UNDERBAR_RANKED_ROWS", underbar)
        nrun_elig = len(ranked); nrun_over = sum(1 for r in ranked if len(ranked[r]) > SHOW)
        def result(k):
            pk = picks.get(k)
            return pk["result"] if pk is not None and pk["result"] in ("won", "lost") else None
        def agg(label, items):
            recs = [(k, e, rt, result(k)) for k, (e, rt) in items]
            fin = [r for r in recs if r[3]]
            n = len(fin)
            if not n:
                P(label, "n=0 open=%d" % (len(recs) - n)); return None
            won = sum(r[3] == "won" for r in fin)
            costs = [e["price"] + taker_fee_total(e["price"], 1) for k, e, rt, res in fin]
            pnls = [(1 - c) if r[3] == "won" else -c for c, r in zip(costs, fin)]
            be = sum(costs); pnl = sum(pnls); mean = pnl / n
            var = sum((x - mean) ** 2 for x in pnls) / max(1, n - 1)
            days = sorted(str(r[1]["market_date"])[:10] for r in fin)
            P(label, "n=%d won=%d breakeven_wins=%.1f pnl=%+.2f c_share=%+.2f se_c=%.2f open=%d first=%s last=%s"
              % (n, won, be, pnl, mean * 100, math.sqrt(var / n) * 100, len(recs) - n, days[0], days[-1]))
            return mean, math.sqrt(var / n)
        # rebuild check on the latest run
        lr = max(ranked) if ranked else None
        if lr:
            nb = sum(1 for k, (e, rt) in big.items() if True)
            bl = [e for e in rows if e["run_id"] == lr and e["flagged"] == 1]
            P("LATEST_RUN", lr, runs[lr].isoformat()[:16], "eligible_likely", len(ranked[lr]), "shown_likely", min(SHOW, len(ranked[lr])), "more", max(0, len(ranked[lr]) - SHOW))
        # bigger-gain picks shown at the latest run
        bigrun = defaultdict(set)
        for e in rows:
            rt = runs.get(e["run_id"])
            if rt is None or e["flagged"] != 1: continue
            k = (e["ticker"], e["side"])
            if k in big and big[k][0]["run_id"] <= e["run_id"]:
                st = starts.get(e["ticker"])
                if st is None or st > rt: bigrun[e["run_id"]].add(k)
        if lr: P("LATEST_RUN_big_rows", len(bigrun.get(lr, ())))
        from .digest import _game_day
        S = {k: v for k, v in list(made.items()) + list(big.items()) if v[1] >= LIVE}
        for k, v in made.items():
            if v[1] >= LIVE: S[k] = v
        H = {k: v for k, v in over.items() if k not in made and k not in big and v[1] >= LIVE}
        P("HIDDEN_BUT_BIG", sum(1 for k, v in over.items() if k not in made and k in big and v[1] >= LIVE))
        def res1(k, e):
            r = result(k)
            if not r: return None
            c = e["price"] + taker_fee_total(e["price"], 1)
            return (r == "won", (1 - c) if r == "won" else -c, c)
        days = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0, 0.0, 0.0]))
        for grp, D in (("shown", S), ("hidden", H)):
            for k, (e, rt) in D.items():
                d = str(e["market_date"])[:10]
                x = days[d][grp]; x[0] += 1; x[1] += k in bought
                o = res1(k, e)
                if o: x[2] += 1; x[3] += o[0]; x[4] += o[1]; x[5] += o[2]
        for d in sorted(days):
            for grp in ("shown", "hidden"):
                x = days[d][grp]
                P("DAY", d, grp, "picks=%d she_bet=%d finished=%d won=%d breakeven=%.1f pnl=%+.2f" % (x[0], x[1], x[2], x[3], x[5], x[4]))
        # her settled app bets since Dec 28 game day, classified
        cls = defaultdict(lambda: [0, 0.0]); tot = [0, 0.0]
        for r in db.q("SELECT * FROM bet_results WHERE followed_pick=1 AND status IN ('won','lost','sold')"):
            gd = _game_day(r)
            if gd < "2026-12-28": continue
            k = (std(r["ticker"]), r["side"]); b = ts(r["bought_at"] or r["at"])
            if k in S: c = "shown_rebuilt"
            elif k in H: c = "hidden_rebuilt"
            elif b is not None and b < LIVE: c = "bought_before_go_live"
            elif k in made or k in over or k in big: c = "rebuilt_before_go_live_list"
            else:
                pk = picks.get(k)
                c = "other_app_pick:" + ("nopick" if pk is None else (str(pk["tier"]) + "/" + str(pk["category"]) + "/" + str(closing.practice_only(dict(pk), cfg) if True else "")))
            cls[c][0] += 1; cls[c][1] += r["pnl"] or 0; tot[0] += 1; tot[1] += r["pnl"] or 0
        P("APPBETS_SINCE_DEC28", tot[0], "%+.2f" % tot[1], {k: (v[0], round(v[1], 2)) for k, v in cls.items()})
        P("APPBET_DISTINCT", len({(r["ticker"], r["side"]) for r in db.q("SELECT ticker, side, at, bought_at FROM bet_results WHERE followed_pick=1")}))
        for W, test in (("LIVE_SINCE_DEC28", lambda rt: rt >= LIVE), ("REPLAY_DEC10_TO_DEC28", lambda rt: rt < LIVE and rt >= ts("2026-12-10T05:00:00+00:00"))):
            a = agg(W + " A_made_top8", [(k, v) for k, v in made.items() if test(v[1])])
            b = agg(W + " B_passed_never_made", [(k, v) for k, v in over.items() if k not in made and k not in big and test(v[1])])
            c = agg(W + " C_bigger_gain", [(k, v) for k, v in big.items() if test(v[1])])
            if a and b:
                P(W, "A_minus_B c_share=%+.2f z=%.2f" % ((a[0] - b[0]) * 100, (a[0] - b[0]) / math.sqrt(a[1] ** 2 + b[1] ** 2 + 1e-12)))
            # Q3 flow for overflow picks, by first overflow moment
            flow = defaultdict(int); betn = 0; tot = 0
            evq = {}
            for k, (e, rt) in over.items():
                if not test(rt): continue
                if k in big and k not in made:
                    flow["shown_as_bigger_gain"] += 1; tot += 1
                    if k in bought: betn += 1
                    continue
                tot += 1
                if k in bought: betn += 1
                rid0 = e["run_id"]
                if k in made and made[k][1] > rt:
                    nr = nextrun.get(rid0)
                    flow["made_next_update" if nr is not None and rank_at.get((nr, k), 99) <= SHOW else "made_later_update"] += 1
                    continue
                if k in made:
                    flow["made_before_overflow"] += 1; continue
                # never made: look at the update after its last eligible run
                last = max(r for (r, kk) in rank_at if kk == k)
                nr = nextrun.get(last)
                st = starts.get(k[0])
                if nr is None or (st is not None and runs[nr] >= st):
                    flow["game_started_still_behind_8"] += 1; continue
                if nr not in evq:
                    evq[nr] = {(x["ticker"], x["side"]): x for x in db.q("SELECT * FROM evaluations WHERE run_id=?", (nr,))}
                x = evq[nr].get(k)
                if x is None:
                    flow["not_rated_next_update"] += 1; continue
                if held(x, runs[nr]):
                    flow["she_bet_it"] += 1; continue
                if x["flagged"] == 2:
                    flow["became_practice_or_hidden"] += 1; continue
                lastrow = next(r for r in ranked[last] if (r["ticker"], r["side"]) == k)
                if x["prob"] is not None and x["price"] is not None and gain_cents(x["prob"], x["price"], cfg) < BAR - 1e-9 and x["price"] > lastrow["price"] + 1e-9:
                    flow["price_moved_past_max"] += 1
                elif x["prob"] is not None and lastrow["prob"] is not None and x["prob"] < lastrow["prob"] - 1e-9:
                    flow["app_chance_fell"] += 1
                else:
                    flow["dropped_other:" + str(x["skip_reason"])[:40]] += 1
            P(W, "Q3_TOTAL", tot, "she_bet_any_time", betn, dict(flow), "sum", sum(flow.values()))
            rr = [r for r in ranked if test(runs[r])]
            P(W, "UPDATES_WITH_OVERFLOW", sum(1 for r in rr if len(ranked[r]) > SHOW), "of_updates_with_eligible", len(rr), "max_eligible", max((len(ranked[r]) for r in rr), default=0))
    except Exception:
        P("ERR", traceback.format_exc()[-1500:])

    try:
        from collections import Counter, defaultdict as dd
        from datetime import timedelta
        import json
        days = [r["market_date"] for r in db.q("SELECT DISTINCT market_date FROM evaluations WHERE ticker LIKE 'KXNBAPTS-%' AND market_date BETWEEN '2026-12-10' AND '2027-01-01' ORDER BY 1")]
        games = {r["market_date"]: r["n"] for r in db.q("SELECT market_date, COUNT(DISTINCT substr(event_ticker, instr(event_ticker,'-')+1)) n FROM evaluations WHERE ticker LIKE 'KXNBAPTS-%' AND market_date BETWEEN '2026-12-10' AND '2027-01-01' GROUP BY market_date")}
        P("GAMES", json.dumps(games))
        def cut(d): return ts(d + "T00:00:00+00:00") + timedelta(days=1, hours=1, minutes=17)
        shown = dd(Counter); elig = dd(Counter)
        allS = {}
        for k, v in list(made.items()) + list(big.items()):
            if k not in allS or v[1] < allS[k][1]: allS[k] = v
        for k, (e, rt) in allS.items():
            d = str(e["market_date"])[:10]
            if d in games and rt <= cut(d) and str(e["ticker"]).startswith("KXNBA"):
                shown[d][str(e["ticker"]).split("-")[0] + "|" + e["side"]] += 1
        for k, v in over.items():
            e, rt = v; d = str(e["market_date"])[:10]
            if d in games and rt <= cut(d) and k not in allS and str(e["ticker"]).startswith("KXNBA"):
                elig[d]["hidden|" + str(e["ticker"]).split("-")[0] + "|" + e["side"]] += 1
        for d in sorted(games):
            P("SHOWN", d, games[d], sum(shown[d].values()), dict(shown[d].most_common()), dict(elig[d]))
        q = """SELECT e.market_date d, substr(e.ticker,1,instr(e.ticker,'-')-1) s, e.side sd,
               COUNT(DISTINCT e.ticker) rated,
               COUNT(DISTINCT CASE WHEN e.odds_at IS NOT NULL THEN e.ticker END) withodds,
               COUNT(DISTINCT CASE WHEN e.prob >= 0.8 THEN e.ticker END) p80,
               COUNT(DISTINCT CASE WHEN e.flagged > 0 THEN e.ticker END) flagged,
               COUNT(DISTINCT CASE WHEN e.flagged = 0 AND e.skip_reason LIKE 'expected gain %' AND e.skip_reason NOT LIKE 'expected gain -%' THEN e.ticker END) underbar,
               COUNT(DISTINCT CASE WHEN e.skip_reason LIKE 'only %shares%' OR e.skip_reason LIKE 'only %contracts%' OR e.skip_reason LIKE 'no one is selling%' THEN e.ticker END) thin,
               COUNT(DISTINCT CASE WHEN e.skip_reason LIKE 'already a pick%' THEN e.ticker END) oneper,
               COUNT(DISTINCT CASE WHEN e.skip_reason LIKE 'price %outside%' THEN e.ticker END) priceout,
               COUNT(DISTINCT CASE WHEN e.skip_reason LIKE '%works against%' OR e.skip_reason LIKE '%out%tonight%' THEN e.ticker END) other
               FROM evaluations e JOIN runs r ON r.id = e.run_id
               WHERE e.category='props' AND e.ticker LIKE 'KXNBA%' AND e.market_date = ? AND r.started_at < ?
                 AND (e.side='yes' OR e.side='no')
               GROUP BY 1,2,3"""
        for d in sorted(games):
            c = cut(d).isoformat()
            for r in db.q(q, (d, c)):
                P("KIND", d, r["s"], r["sd"], "rated=%d odds=%d p80=%d flagged=%d underbar=%d thin=%d oneper=%d priceout=%d" % (r["rated"], r["withodds"], r["p80"], r["flagged"], r["underbar"], r["thin"], r["oneper"], r["priceout"]))
        # sportsbook lines per day
        for r in db.q("""SELECT substr(fetched_at,1,10) f, COUNT(DISTINCT player||stat||line) n, AVG(books) b, COUNT(DISTINCT player) pl FROM props_lines WHERE league='NBA' AND fetched_at >= '2026-12-10' GROUP BY 1 ORDER BY 1"""):
            P("LINES", r["f"], r["n"], "%.1f" % (r["b"] or 0), r["pl"])
        # gain distribution: best gain per market for p>=0.85 points/rebounds Yes
        from .betnow import gain_cents as _g
        for d in sorted(games):
            c = cut(d).isoformat()
            best = {}
            for e in db.q("""SELECT e.ticker, e.side, e.prob, e.price FROM evaluations e JOIN runs r ON r.id=e.run_id WHERE e.category='props'
                             AND (e.ticker LIKE 'KXNBAPTS-%' OR e.ticker LIKE 'KXNBAREB-%') AND e.side='yes' AND e.market_date=? AND r.started_at < ? AND e.prob >= 0.85 AND e.price IS NOT NULL AND e.price < 0.93""", (d, c)):
                g = _g(e["prob"], e["price"], cfg)
                k = e["ticker"]
                if k not in best or g > best[k]: best[k] = g
            v = sorted(best.values())
            if v:
                P("GAIN", d, "n=%d" % len(v), "median=%.1f" % v[len(v)//2], "ge1.1=%d" % sum(1 for x in v if x >= 1.1), "ge5=%d" % sum(1 for x in v if x >= 5))
        for r in db.q("SELECT * FROM sports_meta"):
            P("SPORTSMETA", dict(r))
        for r in db.q("SELECT at, credits_left FROM odds_credits ORDER BY at DESC LIMIT 5"):
            P("CREDITS", dict(r))
    except Exception:
        import traceback
        P("X ERR", traceback.format_exc()[-900:])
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
