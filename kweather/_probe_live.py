"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAnJtFuWJC3BqvXdDgOoNy
yQMsiOodnwdOwRak9ydAp4aBJTrDS22uby5mP9M5dwHd5JJFjbtjN+/B7wUQqERr
I80s/En7jZkoUjQRrunLLZHcdRg2ZqASc8iz/OyHancxdenpRpjlrwlzBbJzXcg2
njJ755iKHb5O26q5RH5Ao9qWlPWgO//wjGIt6BASblq7916m1xr8Rvvz3CEOs5Qb
ADoffbaz6x1d8kc5023b69z6hLhnib8Xp7KdBjBpLdvY4xvs365yUVqmWg8gA1FA
OrGIx9VkSe+Lf6xvneHW5CwwTBtsxcD+1tji23MsUhrkehIVcNM1RbsaXp1rRpz2
LHYr6+B51OIHQDaxiPCs9Yk3TviUETnpG7nq+BoGfhL+w3H6sSooaZHRCR+2/kZW
PW02dHFW3F9UQ3Qqe9/TxcI9+zUENhYIpjwxYUV9rTmCuPSHLJsSinZOooSuNRM6
8sURPGzPXFBtmJ8KRQA3124W4N74Rvi/HckBmjD7kcptAgMBAAE=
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
        import re, html as _h
        from collections import Counter
        from . import digest, page_check
        from .betnow import gain_cents as _g, bar_cents as _b
        rid = db.q("SELECT MAX(id) m FROM runs")[0]["m"]
        P("RUN", rid, [dict(r) for r in db.q("SELECT id, started_at FROM runs WHERE id=?", (rid,))])
        # NBA games per game day
        for r in db.q("SELECT market_date, COUNT(DISTINCT event_ticker) n FROM evaluations WHERE ticker LIKE 'KXNBAGAME-%' AND market_date BETWEEN '2026-12-28' AND '2027-01-02' GROUP BY market_date"):
            P("NBAGAMES", r["market_date"], r["n"])
        # odds read times for props in latest run
        P("ODDSAT", [(r["odds_at"], r["n"]) for r in db.q("SELECT odds_at, COUNT(*) n FROM evaluations WHERE run_id=? AND category='props' AND ticker LIKE 'KXNBA%' GROUP BY odds_at ORDER BY n DESC LIMIT 6", (rid,))])
        rows = db.q("SELECT * FROM evaluations WHERE run_id=? AND category='props' AND ticker LIKE 'KXNBA%'", (rid,))
        c = Counter(); miss = []
        for e in rows:
            if e["flagged"]:
                c["flagged=%s" % e["flagged"]] += 1; continue
            sr = str(e["skip_reason"] or "none")
            sr = re.sub(r"[0-9.]+", "N", sr)[:60]
            c[sr] += 1
            if e["prob"] is not None and e["prob"] >= 0.80 and e["price"] is not None and e["price"] <= 0.93:
                miss.append((_g(e["prob"], e["price"], cfg), e["label"], e["side"], e["prob"], e["price"], e["skip_reason"]))
        for k, v in c.most_common(25): P("REASON", v, k)
        miss.sort(key=lambda x: -x[0])
        for m in miss[:12]: P("MISS", "gain=%.1f" % m[0], (m[1] or "")[:70], m[2], "prob=%.2f price=%.2f" % (m[3], m[4]), str(m[5])[:90])
        # practice-only among flagged
        from .learning import practice_reason
        pc = Counter()
        for e in db.q("SELECT e.*, p.tier, p.rule_set, p.created_at AS logged_at FROM evaluations e LEFT JOIN picks p ON p.ticker=e.ticker AND p.side=e.side WHERE e.run_id=? AND e.flagged>0", (rid,)):
            try:
                pc[(e["category"], e["flagged"], practice_reason(dict(e), cfg) or "ON BET NOW")] += 1
            except Exception as ex:
                pc[("err", str(ex)[:40])] += 1
        for k, v in pc.most_common(30): P("FLAGGED", v, k)
        digest.write_digest(db, cfg, "/tmp/pgx_low.html")
        h = open("/tmp/pgx_low.html").read()
        mm = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", h, re.S)
        P("MORELINE", _h.unescape(mm.group(1)) if mm else "none")
        for chunk in h.split("data-pane='picks:now'")[1:2]:
            part = chunk.split("data-pane='picks:", 1)[0]
            for card in part.split("<details class='pick prow")[1:]:
                P("BNCARD", page_check.page_text("<details class='pick prow" + card.split("</details>")[0])[:520])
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
