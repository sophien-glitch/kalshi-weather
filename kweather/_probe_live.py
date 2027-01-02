"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoLAEzRBaIpZaQ+FKiGDh
9016aPsWmDBuYYPQX8ZjAcLj9msofT0A2FdwM3bx/W5lttpOf468d0iucKo7+Kor
JFpNPgBpuKcjD9OlH8fZwolrZkIm9GHljQvBffXrVt/8zm/8eRaWbdpeDfkeMbQK
+hvXjpcl5MPmWMeIgEVTs8jsA2ot/JC+AusnfubFp4Rrp8T9y6mmOkv+6GTIokNP
l7kS8jeEsMs2g0PzoFPjPMtBqv6bCAVfSEm0UBo0WVtpltAmFEdpdNlOSVg/+yTX
DvbCxS+Vw1X47qK1t3LIonMHh4d4ieqMbu8e5ebEpD+eu1K50QqddIGq0/eY7bDo
dF+yVnTkdXyOi/m961jcoqORYnyGJaZiwmTZLL70haXmYGkbMpMsSK9GTcCp84ed
hehBSlCNKxEfhi6wUEh/B19aPW++uCVLsOamQOjKVEqKJqMyD5pnGsnC8VH+N7iS
KjNNFDmwym5A2pVLA/JI40ZU42BBSfbGDMjUMHSKTt9lAgMBAAE=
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
        import statistics
        from collections import defaultdict as dd
        from .betnow import gain_cents as _g, bar_cents as _b
        BAR = _b(cfg)
        P("PGTEAMS", sorted({r["team"] for r in db.q("SELECT DISTINCT team FROM player_games WHERE league='NBA' AND game_date >= '2026-12-10'")})[:40])
        ALIAS = {"NY": "NYK", "SA": "SAS", "GS": "GSW", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHX": "PHX", "BKN": "BKN"}
        pg = [dict(r) for r in db.q("SELECT game_date, game_id, player, team, minutes, played FROM player_games WHERE league='NBA' AND game_date >= '2026-11-01'")]
        by_player = dd(list)
        for r in pg: by_player[(r["player"], r["team"])].append(r)
        # regular starters: avg minutes >= 28 over games played before date
        games_on = dd(lambda: dd(set))   # date -> team -> players with a row
        for r in pg: games_on[str(r["game_date"])[:10]][ALIAS.get(r["team"], r["team"])].add((r["player"], r["team"], bool(r["played"]) and (r["minutes"] or 0) > 0))
        def out_count(date, team):
            n = 0
            for (pl, tm), rows in by_player.items():
                if ALIAS.get(tm, tm) != team: continue
                prev = [x for x in rows if str(x["game_date"])[:10] < date and x["played"] and (x["minutes"] or 0) > 0]
                if len(prev) < 5 or sum(x["minutes"] for x in prev[-10:]) / len(prev[-10:]) < 28: continue
                today = [x for x in rows if str(x["game_date"])[:10] == date]
                if not today or not (today[0]["played"] and (today[0]["minutes"] or 0) > 0):
                    # team must have played that day
                    if team in games_on[date]: n += 1
            return n
        cache = {}
        runs_t = {r["id"]: r["started_at"] for r in db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-10'")}
        rows = db.q("""SELECT e.run_id, e.ticker, e.prob, e.price, e.market_date, e.event_ticker FROM evaluations e
                       WHERE e.ticker LIKE 'KXNBAREB-%' AND e.side='yes' AND e.market_date BETWEEN '2026-12-10' AND '2027-01-01'
                       AND e.prob >= 0.85 AND e.price IS NOT NULL AND e.price < 0.93 AND e.run_id >= ?""", (min(runs_t),))
        last = {}
        for e in rows:
            st = starts.get(e["ticker"])
            rt = runs_t.get(e["run_id"])
            if rt is None or (st is not None and ts(rt) >= st): continue
            k = e["ticker"]
            if k not in last or e["run_id"] > last[k]["run_id"]: last[k] = e
        grp = dd(list); night = dd(list); nout = {}
        for k, e in last.items():
            d = str(e["market_date"])[:10]
            ev = str(e["event_ticker"]).split("-")[-1]
            code = ev[7:]
            t1, t2 = code[:3], code[3:]
            key = (d, t1, t2)
            if key not in cache:
                cache[key] = out_count(d, t1) + out_count(d, t2)
            g = _g(e["prob"], e["price"], cfg)
            grp["game_out" if cache[key] > 0 else "game_none_out"].append(g)
            night[d].append(g)
            nout[d] = nout.get(d, 0)
        for key, v in cache.items():
            nout[key[0]] = nout.get(key[0], 0) + v
        def summ(v):
            return "n=%d median=%.1f clear=%.0f%%" % (len(v), statistics.median(v), 100 * sum(1 for x in v if x >= BAR) / len(v)) if v else "n=0"
        for k, v in grp.items(): P("OUTGAME", k, summ(v))
        nights = sorted(night)
        outs = sorted(nout[d] for d in nights)
        mid = statistics.median(outs) if outs else 0
        many = [g for d in nights if nout[d] > mid for g in night[d]]
        few = [g for d in nights if nout[d] <= mid for g in night[d]]
        P("OUTNIGHT median_starters_out=%s" % mid, "many", summ(many), "few", summ(few))
        for d in nights: P("NIGHT", d, "starters_out=%d" % nout[d], summ(night[d]))
        P("OUTCACHE_games", len(cache), "games_with_out", sum(1 for v in cache.values() if v > 0))
    except Exception:
        import traceback
        P("OUT ERR", traceback.format_exc()[-900:])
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
