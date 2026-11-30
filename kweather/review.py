"""An honest scorecard, printed to the run log: how the app's forecasts and
picks did against what happened and against Kalshi's own prices, and how your
real bets did. Read-only: it only reads the database."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone


def _mid(r):
    b, a = r["yes_bid"], r["yes_ask"]
    if a is None and b is None:
        return None
    if a is None or a <= 0:
        return b
    if b is None or b <= 0:
        return a / 2
    return (a + b) / 2


def _range_value(r):
    if r["strike_type"] == "between":
        return (r["floor"] + r["cap"]) / 2
    if r["strike_type"] == "less":
        return r["cap"] - 1.5
    if r["strike_type"] == "greater":
        return r["floor"] + 1.5
    return None


def _brier(rows, key):
    rs = [r for r in rows if r.get(key) is not None]
    if not rs:
        return None, 0
    return sum((r[key] - r["y"]) ** 2 for r in rs) / len(rs), len(rs)


def weather_truth(db):
    """{(city, date): actual high} from Kalshi's settled ranges."""
    out = {}
    for r in db.q("""SELECT DISTINCT s.city, s.market_date, t.result, s.strike_type, s.floor, s.cap
                     FROM settlements t JOIN market_snapshots s ON s.ticker=t.ticker
                     WHERE s.category='weather' AND t.result='yes'"""):
        k = (r["city"], r["market_date"])
        if r["strike_type"] == "between":
            out[k] = (r["floor"] + r["cap"]) / 2  # within a degree
        elif k not in out:
            out[k] = r["cap"] - 1 if r["strike_type"] == "less" else r["floor"] + 1
    for r in db.q("""SELECT t.settled_value, s.city, s.market_date FROM settlements t
                     JOIN market_snapshots s ON s.ticker=t.ticker
                     WHERE s.category='weather' AND t.settled_value IS NOT NULL AND t.settled_value != ''"""):
        try:
            out[(r["city"], r["market_date"])] = float(r["settled_value"])
        except ValueError:
            pass
    return out


def _runs_for(db, city, mdate, cutoff_utc):
    r = db.q("""SELECT MAX(run_id) id FROM market_snapshots WHERE category='weather' AND city=?
                AND market_date=? AND fetched_at<=?""", (city, mdate, cutoff_utc))
    return r[0]["id"] if r and r[0]["id"] else None


def forecast_errors(db, cfg, truth):
    """Average miss of each source at two moments: the evening before (6 PM ET)
    and the morning of (10 AM ET), per city."""
    offs = {c["name"]: c.get("utc_offset_standard", -5) for c in cfg.get("cities") or []}
    moments = {"evening before": (-1, 18), "morning of": (0, 10)}
    errs = defaultdict(list)  # (moment, source, city) -> [forecast - actual]
    favs = defaultdict(lambda: [0, 0])  # (moment, who) -> [hits, n]
    for (city, md), actual in truth.items():
        d = date.fromisoformat(md)
        for mname, (dd, hour) in moments.items():
            cut = datetime(d.year, d.month, d.day, hour, tzinfo=timezone(timedelta(hours=-5))) + timedelta(days=dd)
            rid = _runs_for(db, city, md, cut.astimezone(timezone.utc).isoformat(timespec="seconds"))
            if not rid:
                continue
            for r in db.q("""SELECT ensemble, AVG(high_f) m FROM forecast_members WHERE run_id=? AND city=?
                             AND market_date=? GROUP BY ensemble""", (rid, city, md)):
                errs[(mname, r["ensemble"], city)].append(r["m"] - actual)
            app = db.q("""SELECT AVG(high_f) m FROM forecast_members WHERE run_id=? AND city=? AND market_date=?""",
                       (rid, city, md))
            if app and app[0]["m"] is not None:
                errs[(mname, "app (all models)", city)].append(app[0]["m"] - actual)
            names = {"nbm": "NOAA blend (NBM)", "hrrr": "HRRR", "nws_hourly": "NWS hourly"}
            for r in db.q("""SELECT source, high_f FROM point_forecasts WHERE run_id=? AND city=?
                             AND market_date=? AND high_f IS NOT NULL""", (rid, city, md)):
                errs[(mname, names.get(r["source"], r["source"]), city)].append(r["high_f"] - actual)
            a = db.q("SELECT anchor_f FROM weather_blend WHERE run_id=? AND city=? AND market_date=? LIMIT 1",
                     (rid, city, md))
            if a and a[0]["anchor_f"] is not None:
                errs[(mname, "app v2 middle", city)].append(a[0]["anchor_f"] - actual)
            o = db.q("SELECT high_f FROM official_forecasts WHERE run_id=? AND city=? AND market_date=?",
                     (rid, city, md))
            if o and o[0]["high_f"] is not None:
                errs[(mname, "NWS forecast", city)].append(o[0]["high_f"] - actual)
            snaps = db.q("""SELECT * FROM market_snapshots WHERE run_id=? AND category='weather' AND city=?
                            AND market_date=?""", (rid, city, md))
            mids = [(s, _mid(s)) for s in snaps if _mid(s) is not None and _range_value(s) is not None]
            tot = sum(m for _, m in mids)
            if tot > 0:
                errs[(mname, "Kalshi price", city)].append(
                    sum(_range_value(s) * m for s, m in mids) / tot - actual)
                fav = max(mids, key=lambda x: x[1])[0]
                favs[(mname, "Kalshi")][0] += _in(fav, actual)
                favs[(mname, "Kalshi")][1] += 1
            ev = db.q("""SELECT e.prob, s.strike_type, s.floor, s.cap FROM evaluations e JOIN market_snapshots s
                         ON s.run_id=e.run_id AND s.ticker=e.ticker WHERE e.run_id=? AND e.city=?
                         AND e.market_date=? AND e.side='yes' AND e.category='weather'""", (rid, city, md))
            if ev:
                fav = max(ev, key=lambda x: x["prob"])
                favs[(mname, "App")][0] += _in(fav, actual)
                favs[(mname, "App")][1] += 1
    return errs, favs


def _in(s, v):
    if s["strike_type"] == "between":
        return int(s["floor"] - 0.5 <= v <= s["cap"] + 0.5)
    if s["strike_type"] == "less":
        return int(v < s["cap"])
    return int(v > s["floor"])


def _when(evaluated_at, market_date, offset):
    """'day before', 'morning of' (before 11 AM local), 'afternoon of', or 'after'."""
    t = datetime.fromisoformat(evaluated_at) + timedelta(hours=offset)
    d = date.fromisoformat(market_date)
    if t.date() < d:
        return "day before"
    if t.date() > d:
        return "after"
    return "morning of" if t.hour < 11 else "afternoon of"


def brier_rows(db, cfg=None):
    """Every weather range the app priced, with Kalshi's price at that moment
    and how it ended."""
    offs = {c["name"]: c.get("utc_offset_standard", -5) for c in (cfg or {}).get("cities") or []}
    # Since v2 the saved chance already leans on Kalshi, so the forecast's own
    # chance (before blending) is what's scored against Kalshi here.
    return [{"app": r["app"], "mkt": _mid(r), "y": 1.0 if r["result"] == "yes" else 0.0,
             "city": r["city"], "when": _when(r["evaluated_at"], r["market_date"], offs.get(r["city"], -5))}
            for r in db.q("""SELECT COALESCE(w.app_yes, e.prob) AS app, e.city, e.evaluated_at, e.market_date,
                             s.yes_bid, s.yes_ask, t.result
                             FROM evaluations e JOIN market_snapshots s ON s.run_id=e.run_id AND s.ticker=e.ticker
                             JOIN settlements t ON t.ticker=e.ticker
                             LEFT JOIN weather_blend w ON w.run_id=e.run_id AND w.ticker=e.ticker
                             WHERE e.category='weather' AND e.side='yes' AND t.result IN ('yes','no')""")]


def run_review(db, cfg, out=print):
    out("=== Scorecard ===")
    truth = weather_truth(db)
    out(f"Weather days with a known high: {len(truth)}")

    # 1. Who forecasts the high best?
    errs, favs = forecast_errors(db, cfg, truth)
    for moment in ("evening before", "morning of"):
        out(f"-- Average miss in °F, {moment} (+ means too warm, - too cold) --")
        srcs = sorted({k[1] for k in errs if k[0] == moment})
        cities = sorted({k[2] for k in errs if k[0] == moment})
        for src in srcs:
            allv = [v for c in cities for v in errs.get((moment, src, c), [])]
            if not allv:
                continue
            bias = sum(allv) / len(allv)
            mae = sum(abs(v) for v in allv) / len(allv)
            per = ", ".join(f"{c} {sum(errs[(moment, src, c)]) / len(errs[(moment, src, c)]):+.1f}"
                            for c in cities if errs.get((moment, src, c)))
            out(f"  {src:18} miss {mae:.1f}° avg, lean {bias:+.1f}° ({len(allv)} days) | {per}")
        for who in ("App", "Kalshi"):
            h, n = favs.get((moment, who), [0, 0])
            if n:
                out(f"  {who}'s favorite range was right {h} of {n} days ({h / n:.0%})")

    # 2. Whose chances are better: the app's, Kalshi's, or a blend?
    rows = brier_rows(db, cfg)
    both = [r for r in rows if r["mkt"] is not None and r["when"] != "after"]
    for name, rs in [("all", both)] + [(w, [r for r in both if r["when"] == w])
                                       for w in ("day before", "morning of", "afternoon of")]:
        if not rs:
            continue
        a, n = _brier(rs, "app")
        m, _ = _brier(rs, "mkt")
        best = min(((w / 10, sum(((w / 10) * r["app"] + (1 - w / 10) * r["mkt"] - r["y"]) ** 2 for r in rs) / len(rs))
                    for w in range(11)), key=lambda x: x[1])
        out(f"-- Chance accuracy, {name} ({n} range checks; lower is better) --")
        out(f"  app {a:.4f}  Kalshi {m:.4f}  best blend {best[0]:.0%} app + {1 - best[0]:.0%} Kalshi: {best[1]:.4f}")
    early = [r for r in both if r["when"] in ("day before", "morning of")]
    out("-- By city, day before and morning of only --")
    for city in sorted({r["city"] for r in early}):
        rs = [r for r in early if r["city"] == city]
        a, n = _brier(rs, "app")
        m, _ = _brier(rs, "mkt")
        out(f"  {city:10} app {a:.4f}  Kalshi {m:.4f}  ({n})")

    out("-- When the app said X%, how often did it happen? (day before and morning of) --")
    for lo in range(0, 100, 10):
        for who in ("app", "mkt"):
            rs = [r for r in early if lo / 100 <= r[who] < (lo + 10) / 100 or (lo == 90 and r[who] >= 1)]
            if rs:
                out(f"  {'App' if who == 'app' else 'Kalshi':6} said {lo:2d}-{lo + 10}%: happened "
                    f"{sum(r['y'] for r in rs) / len(rs):.0%} of {len(rs)}")

    # 3. The app's practice picks, by type, side and chance
    out("-- App's practice picks (settled) --")
    for r in db.q("""SELECT category, side, COUNT(*) n, SUM(result='won') w, AVG(prob) p, AVG(price) c,
                     SUM(pnl_dollars) pnl FROM picks WHERE result IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2"""):
        out(f"  {r['category']:8} {r['side'].upper():3} {r['w']}/{r['n']} won ({r['w'] / r['n']:.0%}); app said "
            f"{r['p']:.0%}, Kalshi said {r['c']:.0%}; {r['pnl']:+.2f} dollars")
    for r in db.q("""SELECT city, COUNT(*) n, SUM(result='won') w, AVG(prob) p, AVG(price) c, SUM(pnl_dollars) pnl
                     FROM picks WHERE result IS NOT NULL AND category='weather' GROUP BY 1 ORDER BY 1"""):
        out(f"  weather {r['city']:10} {r['w']}/{r['n']} won; app said {r['p']:.0%}, Kalshi {r['c']:.0%}; "
            f"{r['pnl']:+.2f}")

    # 4. Your real bets
    out("-- Your real bets (settled or sold) --")
    for r in db.q("""SELECT CASE WHEN ticker LIKE 'KXHIGH%' THEN 'weather: daily high'
                                 WHEN ticker LIKE 'KXLOW%' THEN 'weather: daily low'
                                 WHEN ticker LIKE 'KXRAIN%' THEN 'weather: rain'
                                 WHEN ticker LIKE 'KXTEMP%' OR ticker LIKE 'KXHOURLY%' THEN 'weather: hourly temp'
                                 WHEN ticker LIKE 'KXMVE%' THEN 'combos'
                                 WHEN ticker LIKE 'KXNBA%' OR ticker LIKE 'KXNFL%' OR ticker LIKE 'KXNHL%'
                                   OR ticker LIKE 'KXNCAA%' OR ticker LIKE 'KXMLB%' THEN 'sports'
                                 ELSE 'other' END AS kind,
                            followed_pick, COUNT(*) n, SUM(status='won') w, SUM(status='lost') l,
                            SUM(status='sold') s, SUM(pnl) pnl, SUM(price*contracts) staked
                     FROM bet_results WHERE status IN ('won','lost','sold') GROUP BY 1, 2 ORDER BY 1, 2"""):
        who = "app's pick" if r["followed_pick"] else "own call"
        out(f"  {r['kind']:20} {who:10} {r['n']:3} bets: {r['w']} won, {r['l']} lost, {r['s']} sold; "
            f"${r['staked'] or 0:.2f} in, {r['pnl'] or 0:+.2f} dollars")
    for r in db.q("""SELECT substr(ticker,1,instr(ticker,'-')-1) series, COUNT(*) n, SUM(pnl) pnl
                     FROM bet_results WHERE status IN ('won','lost','sold') AND ticker LIKE 'KX%'
                     AND (ticker LIKE 'KXHIGH%' OR ticker LIKE 'KXLOW%' OR ticker LIKE 'KXRAIN%'
                          OR ticker LIKE 'KXTEMP%')
                     GROUP BY 1 ORDER BY pnl"""):
        out(f"  weather series {r['series']:14} {r['n']:3} bets {r['pnl'] or 0:+.2f} dollars")
    worst = db.q("""SELECT day, city, label, side, price, contracts, pnl, followed_pick FROM bet_results
                    WHERE status IN ('won','lost','sold') AND ticker LIKE 'KXHIGH%' ORDER BY pnl LIMIT 8""")
    for r in worst:
        out(f"  worst high bets: {r['day']} {r['city'] or ''} {(r['side'] or '').upper()} {r['label']} "
            f"{r['contracts']} x {round((r['price'] or 0) * 100)}c -> {r['pnl']:+.2f}"
            f"{' (app pick)' if r['followed_pick'] else ''}")
    _big_gaps(db, out)
    _vs_market(db, out)
    try:
        _probe_backtest(db, cfg, out)
    except Exception as e:  # probe only
        import traceback
        out(f"DAYPROBE failed: {e} {traceback.format_exc()[-600:]}")
    out("=== End of scorecard ===")


def _big_gaps(db, out, gap=0.3):
    """Player-prop picks where the app and Kalshi are far apart, with the
    sportsbook lines behind each, so a wrong line or name shows up in the log."""
    from .sources.sgo import norm_name
    run = db.q("SELECT id FROM runs WHERE kind='update' ORDER BY id DESC LIMIT 1")
    if not run:
        return
    rows = db.q("""SELECT * FROM evaluations WHERE run_id=? AND category='props' AND flagged>0
                   AND ABS(prob - price) >= ?""", (run[0]["id"], gap))
    for lg in db.q("SELECT DISTINCT league FROM props_lines"):
        st = db.q("""SELECT COUNT(*) n, SUM(books>0) real, SUM(books>=2) two, MAX(fetched_at) at FROM props_lines
                     WHERE league=? AND fetched_at=(SELECT MAX(fetched_at) FROM props_lines WHERE league=?)""",
                  (lg["league"], lg["league"]))[0]
        out(f"-- {lg['league']} prop lines at {st['at']}: {st['n']} lines, {st['real'] or 0} from real books, "
            f"{st['two'] or 0} from 2+ books --")
    picks = db.q("""SELECT e.city league, e.reason FROM evaluations e WHERE e.run_id=? AND e.category='props'
                    AND e.flagged>0""", (run[0]["id"],))
    est = sum(1 for p in picks if (p["reason"] or "").startswith("Estimated"))
    cons = sum(1 for p in picks if "consensus line" in (p["reason"] or ""))
    out(f"-- Prop picks this run: {len(picks)}, {est} estimated from a nearby line, {cons} from the consensus line only --")
    if not rows:
        return
    out(f"-- Player-prop picks {gap:.0%}+ apart from Kalshi, with the book lines behind them --")
    for r in rows:
        out(f"  {r['side'].upper()} {r['label']}: app {r['prob']:.0%}, Kalshi {r['price']:.0%} ({r['ticker']})")
        out(f"    why: {r['reason']}")
        who = norm_name(r["label"].split(" (")[0])
        lines = db.q("""SELECT * FROM props_lines WHERE player=? AND fetched_at=(
                          SELECT MAX(fetched_at) FROM props_lines WHERE player=?) ORDER BY stat, line""",
                     (who, who))
        for x in lines:
            out(f"    book line {x['stat']:10} {x['line']:5g}: over {x['p_over']:.0%} "
                f"({x['books']} books, read {x['fetched_at']})")


def _vs_market(db, out):
    from .market_check import my_bets_vs_price, scorecard
    out("-- Is the app beating Kalshi? (practice picks) --")
    for cat, d in sorted(scorecard(db).items()):
        line = f"  {d['name']}: {d['n']} settled, won {d['won']}, ${d['pnl']:+.2f} after fees"
        if d["n"]:
            line += (f"; won {d['win_rate']:.0%} vs Kalshi's price {d['kalshi_said']:.0%} vs app {d['app_said']:.0%}"
                     f" (z {d['z']:+.1f}); error app {d['app_error']:.3f} vs Kalshi {d['kalshi_error']:.3f}")
        if d.get("moves_n"):
            line += (f"; price after pick moved {d['move_cents']:+.1f}c on average, "
                     f"{d['moved_our_way']:.0%} our way ({d['moves_n']} picks incl. {d['open_n']} open)")
        out(line)
        out(f"    -> {d['verdict']}")
    out("-- Your bets held to the end: win rate vs the price you paid --")
    for k, d in sorted(my_bets_vs_price(db).items()):
        out(f"  {k}: {d['n']} held, won {d['win_rate']:.0%}, paid {d['paid']:.0%} on average")


def _probe_backtest(db, cfg, out):
    """Settled No props that were stretched from a book line: kept or dropped with wider spreads?"""
    import re, math
    from statistics import NormalDist
    from .props import SPREAD_K
    N = NormalDist()
    stat_of = {"KXNBAPTS": "points", "KXNBAREB": "rebounds", "KXNBAAST": "assists", "KXNBA3PT": "threes",
               "KXNFLRECYDS": "receiving_yards", "KXNFLRSHYDS": "rushing_yards", "KXNFLPASSYDS": "passing_yards",
               "KXNFLREC": "receptions"}
    for label, newk in (("A", {"points": 1.8, "rebounds": 1.35, "assists": 1.2, "receiving_yards": 5.2, "rushing_yards": 5.4}),
                        ("B", {"points": 1.7, "rebounds": 1.3, "assists": 1.15, "receiving_yards": 4.8, "rushing_yards": 5.0})):
        agg = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in db.q("""SELECT ticker, prob, price, result, pnl_dollars, reason, created_at, tier FROM picks
                         WHERE category='props' AND side='no' AND result IN ('won','lost')"""):
            ser = r["ticker"].split("-")[0]
            stat = stat_of.get(ser)
            rs = r["reason"] or ""
            m = re.search(r"line of ([0-9.]+)", rs)
            fee = re.search(r"After the ([0-9.]+)", rs)
            under = re.search(r"under [0-9.]+ [a-z ]+? about (\d+)%", rs)
            est = "rougher guess" in rs and m and stat
            if not est:
                g = agg[(ser, "exact")]
            else:
                L = float(m.group(1)); F = float(r["ticker"].rsplit("-", 1)[-1])
                pu = (int(under.group(1)) / 100) if under else r["prob"]
                pu = min(max(pu, 0.01), 0.99)
                ko, kn = SPREAD_K[stat], newk.get(stat, SPREAD_K[stat])
                so, sn = max(0.5, ko * max(L, 0.5) ** 0.5), max(0.5, kn * max(L, 0.5) ** 0.5)
                mu_o = (F - 0.5) - so * N.inv_cdf(pu)
                zline = (mu_o - L) / so
                mu_n = L + sn * zline
                pn = N.cdf((F - 0.5 - mu_n) / sn)
                shift = pn - pu
                app_n = r["prob"] + shift
                f = float(fee.group(1)) / 100 if fee else 0.01
                ev_n = app_n - r["price"] - f
                g = agg[(ser, "kept" if ev_n >= 0.01 else "dropped")]
            g[0] += 1; g[1] += r["result"] == "won"; g[2] += r["pnl_dollars"] or 0; g[3] += r["prob"]
        tot = defaultdict(lambda: [0, 0, 0.0])
        for k, g in sorted(agg.items()):
            out(f"BT{label} {k[0]} {k[1]} n={g[0]} won={g[1]} ({g[1]/g[0]:.0%}) app={g[3]/g[0]:.0%} pnl={g[2]:.2f}")
            t = tot[k[1]]; t[0] += g[0]; t[1] += g[1]; t[2] += g[2]
        for k, t in tot.items():
            out(f"BT{label} ALL {k} n={t[0]} won={t[1]} pnl={t[2]:.2f}")
    # Today's her bets under A
    for tk in ("KXNFLRSHYDS-26NOV29NOCIN-CINJBURROW9-20", "KXNFLRECYDS-26NOV29NYGIND-INDAGOULD6-40",
               "KXNFLRECYDS-26NOV29NOCIN-CINJENDRIES84-25", "KXNBAREB-26NOV29LALMEM-MEMISTEWART28-6",
               "KXNBAAST-26NOV29PHXUTA-UTAJNURKIC30-8", "KXNBAREB-26NOV29ATLNYK-NYKOANUNOBY8-6"):
        for r in db.q("SELECT reason, prob, price FROM picks WHERE ticker=? AND side='no'", (tk,)):
            out(f"TODAYREASON {tk} p={r['prob']} pr={r['price']} | {(r['reason'] or '')[:300]}")

def _probe_tail(db, cfg, out):
    """How often players beat a far rung, vs the bell curve's guess."""
    import json as _j, math
    from statistics import NormalDist
    from .props import estimate_over, SPREAD_K
    from .gameday import name_key
    N = NormalDist()
    acts = {}
    for r in db.q("SELECT league, norm, game_date, played, stats FROM player_games WHERE played=1"):
        acts[(r["league"].upper(), r["norm"], r["game_date"])] = _j.loads(r["stats"] or "{}")
    out(f"TAIL acts={len(acts)} leagues={sorted({k[0] for k in acts})}")
    last = {}
    for r in db.q("""SELECT fetched_at, league, player, stat, line, p_over, books, start FROM props_lines
                     WHERE books>=2 AND line>=2.5 AND start IS NOT NULL ORDER BY fetched_at"""):
        if r["fetched_at"] > r["start"]:
            continue
        last[(r["league"], name_key(r["player"]), r["stat"], r["start"], r["line"])] = r
    out(f"TAIL lines={len(last)}")
    # one line per player-game: the line closest to 50%
    best = {}
    for k, r in last.items():
        kk = k[:4]
        if kk not in best or abs(r["p_over"] - 0.5) < abs(best[kk]["p_over"] - 0.5):
            best[kk] = r
    sig = (0.5, 0.65, 0.8, 1.0)
    agg = defaultdict(lambda: [0, 0, 0.0] + [0.0] * len(sig))
    for (lg, nk, stat, start), r in best.items():
        try:
            st = datetime.fromisoformat(start.replace("Z", "+00:00")) - timedelta(hours=5)
        except Exception:
            continue
        a = acts.get((lg.upper(), nk, st.strftime("%Y-%m-%d")))
        if a is None or stat not in a:
            continue
        x = a[stat]
        L, p = r["line"], min(max(r["p_over"], 0.02), 0.98)
        k = SPREAD_K.get(stat, 1.0)
        sd = max(0.5, k * max(L, 0.5) ** 0.5)
        step = 5 if "yards" in stat else 1
        f = math.floor(L) + 1
        while f <= L + 1.6 * sd:
            if f % step == 0 or step == 1:
                pb, spreads = estimate_over(L, p, f - 0.5, k)
                if spreads >= 0.5:
                    b = "0.5-1.0" if spreads < 1.0 else "1.0-1.25" if spreads < 1.25 else "1.25-1.6"
                    g = agg[(lg, stat, b)]
                    g[0] += 1; g[1] += x >= f; g[2] += pb
                    for i, s_ in enumerate(sig):
                        med = L * math.exp(-s_ * N.inv_cdf(p))
                        g[3 + i] += 1 - N.cdf((math.log(f - 0.5) - math.log(max(med, 0.1))) / s_)
            f += 1
    for k, g in sorted(agg.items()):
        out(f"TAILBIN {k[0]} {k[1]} {k[2]} n={g[0]} actual_over={g[1]/g[0]:.3f} bell={g[2]/g[0]:.3f} "
            + " ".join(f"logn{s_}={g[3+i]/g[0]:.3f}" for i, s_ in enumerate(sig)))
    # Settled No prop picks, NFL and NBA: by how far the rung was stretched.
    pa = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
    for r in db.q("""SELECT ticker, label, prob, price, result, pnl_dollars, created_at, reason, tier FROM picks
                     WHERE category='props' AND side='no' AND result IN ('won','lost')"""):
        ser = r["ticker"].split("-")[0]
        stretched = "stretch" in (r["reason"] or "").lower() or "nearest" in (r["reason"] or "").lower()
        g = pa[(ser, "stretched" if stretched else "exact/other")]
        g[0] += 1; g[1] += r["result"] == "won"; g[2] += r["prob"]; g[3] += r["price"]; g[4] += r["pnl_dollars"] or 0
    for k, g in sorted(pa.items()):
        out(f"PICKSTRETCH {k} n={g[0]} won={g[1]/g[0]:.3f} app={g[2]/g[0]:.3f} price={g[3]/g[0]:.3f} pnl={g[4]:.2f}")
    rs = db.q("""SELECT reason FROM picks WHERE category='props' AND ticker LIKE 'KXNFLRECYDS%' AND side='no' LIMIT 3""")
    for r in rs:
        out(f"REASON {(r['reason'] or '')[:700]}")

def _probe_day(db, cfg, out):
    import json as _j
    from .gameday import parse_bet, name_key
    out("BETMETA " + str([dict(r) for r in db.q("SELECT * FROM bet_meta")]))
    out("LASTRUN " + str([dict(r)["started_at"] for r in db.q("SELECT started_at FROM runs ORDER BY started_at DESC LIMIT 2")]))
    pk = {}
    for r in db.q("SELECT * FROM picks"):
        pk[(r["ticker"], r["side"])] = dict(r)
    rows = db.q("""SELECT * FROM bet_results WHERE day >= '2026-11-28' OR at >= '2026-11-29' ORDER BY day, at""")
    props = []
    for r in rows:
        r = dict(r)
        p = pk.get((r["ticker"], r["side"]))
        extra = ""
        if p:
            ev = db.q("""SELECT evaluated_at, prob, price FROM evaluations WHERE ticker=? AND side=? AND evaluated_at<=?
                         ORDER BY evaluated_at DESC LIMIT 1""", (r["ticker"], r["side"], r["at"] or "9"))
            evs = f"evAt={ev[0]['evaluated_at'][5:16]} p={ev[0]['prob']:.3f} pr={ev[0]['price']}" if ev else "ev=none"
            extra = (f" PICK cat={p['category']} tier={p['tier']} p0={p['prob']:.3f} pr0={p['price']} ev0={p['ev_cents']} "
                     f"made={(p['created_at'] or '')[5:16]} res={p['result']} {evs} reason={(p['reason'] or '')[:160]}")
        out(f"BET day={r['day']} at={(r['at'] or '')[5:16]} f={r['followed_pick']} k={r['kind']} {r['side']} pr={r['price']} "
            f"x{r['contracts']} {r['status']} pnl={r['pnl']} bid={r['bid_now']} sold={r['sold_price']} legs={r['legs']} "
            f"| {r['ticker']} | {(r['label'] or '')[:70]}{extra}")
        info = parse_bet(r["ticker"], r["label"])
        if info and info["kind"] == "prop":
            props.append((r, info))
    # App's own picks, Nov 29, by group.
    for md in ("2026-11-28", "2026-11-29", "2026-11-30"):
        for r in db.q("""SELECT category, COALESCE(tier,'edge') tier, side, COUNT(*) n, SUM(result='won') w,
                         SUM(result='lost') l, SUM(result IS NULL OR result NOT IN ('won','lost')) open_,
                         ROUND(SUM(CASE WHEN result IN ('won','lost') THEN prob END),2) exp_w,
                         ROUND(AVG(price),3) avg_price, ROUND(SUM(pnl_dollars),2) pnl
                         FROM picks WHERE market_date=? GROUP BY 1,2,3""", (md,)):
            out(f"DAYPICK {md} {dict(r)}")
    # Nov 29 picks by series.
    ser = defaultdict(lambda: [0, 0, 0, 0.0, 0.0])
    for r in db.q("SELECT ticker, prob, result, pnl_dollars FROM picks WHERE market_date='2026-11-29'"):
        g = ser[r["ticker"].split("-")[0]]
        g[0] += 1
        if r["result"] in ("won", "lost"):
            g[1] += r["result"] == "won"; g[2] += 1; g[3] += r["prob"]; g[4] += r["pnl_dollars"] or 0
    for k, g in sorted(ser.items()):
        out(f"DAYSER {k} n={g[0]} settled={g[2]} won={g[1]} exp={g[3]:.2f} pnl={g[4]:.2f}")
    # Props: actual stat, minutes, line moves, injuries.
    for r, info in props:
        nk = name_key(info["player"])
        pg = db.q("""SELECT game_date, team_name, minutes, played, stats FROM player_games WHERE league=? AND norm=?
                     ORDER BY game_date DESC LIMIT 4""", (info["league"].lower(), nk)) or \
             db.q("""SELECT game_date, team_name, minutes, played, stats FROM player_games WHERE norm=?
                     ORDER BY game_date DESC LIMIT 4""", (nk,))
        hist = [f"{x['game_date']}:{_j.loads(x['stats'] or '{}').get(info['stat'])}{'' if x['played'] else 'DNP'}" for x in pg]
        pl = db.q("""SELECT fetched_at, line, p_over, books FROM props_lines WHERE stat=? AND player=? AND fetched_at>='2026-11-27'
                     ORDER BY fetched_at""", (info["stat"], nk))
        if not pl:
            pl = [x for x in db.q("""SELECT fetched_at, player, line, p_over, books FROM props_lines WHERE stat=? AND fetched_at>='2026-11-27'
                     ORDER BY fetched_at""", (info["stat"],)) if name_key(x["player"]) == nk]
        pls = [f"{x['fetched_at'][5:16]} {x['line']}/{x['p_over']:.2f}/{x['books']}" for x in pl]
        inj = db.q("""SELECT fetched_at, status, note FROM injury_reports WHERE norm=? AND fetched_at>='2026-11-26'
                      ORDER BY fetched_at DESC LIMIT 2""", (nk,))
        out(f"PROP {r['status']} {info['player']} {info['stat']} {info['line']} {r['side']} | box {hist} | "
            f"lines {pls[:2]}..{pls[-2:]} n={len(pls)} | inj {[dict(x) for x in inj]}")
    # ESPN finals for Nov 29: box stat for each prop and the final score.
    try:
        import requests
        base = "https://site.api.espn.com/apis/site/v2/sports"
        want = defaultdict(list)
        for r, info in props:
            want[info["sport"]].append((r, info))
        for sport, items in want.items():
            sb = requests.get(f"{base}/{sport}/scoreboard?dates=20261129&limit=400", timeout=20).json()
            evs = sb.get("events") or []
            box = {}
            for e in evs:
                comp = (e.get("competitions") or [{}])[0]
                cs = comp.get("competitors") or []
                st = ((e.get("status") or {}).get("type") or {}).get("shortDetail")
                out(f"GAME {sport} {st} " + " vs ".join(f"{c['team'].get('abbreviation')} {c.get('score')}" for c in cs))
                s = requests.get(f"{base}/{sport}/summary?event={e['id']}", timeout=20).json()
                for t in (s.get("boxscore") or {}).get("players") or []:
                    ab = (t.get("team") or {}).get("abbreviation")
                    for gp in t.get("statistics") or []:
                        for a in gp.get("athletes") or []:
                            nm = name_key((a.get("athlete") or {}).get("displayName"))
                            box.setdefault(nm, []).append(f"{ab} {gp.get('name')}:{dict(zip(gp.get('labels') or [], a.get('stats') or []))}")
            for r, info in items:
                nk = name_key(info["player"])
                out(f"ESPNBOX {r['status']} {info['player']} {info['stat']} {info['line']} {r['side']} -> {box.get(nk, 'not found')}")
    except Exception as e:
        out(f"ESPN failed: {e}")
