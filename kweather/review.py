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
        _probe_day(db, cfg, out)
    except Exception as e:  # probe only
        out(f"DAYPROBE failed: {e}")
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


def _probe_day(db, cfg, out):
    import json as _j
    D = "2026-11-28"
    # 1. Her bets, Nov 27 late settles and Nov 28.
    for r in db.q("""SELECT day, label, side, price, contracts, status, pnl, followed_pick, ticker, sold_price, kind, at
                     FROM bet_results WHERE day >= '2026-11-27' ORDER BY day, followed_pick DESC, label"""):
        out(f"DAYBET {r['day']} f={r['followed_pick']} k={r['kind']} {r['side']} {r['price']} x{r['contracts']} "
            f"{r['status']} pnl={r['pnl']} sold={r['sold_price']} at={r['at']} | {r['ticker']} | {(r['label'] or '')[:60]}")
    # 2. App picks by group for Nov 28 (and Nov 27 late), with expected vs actual wins.
    for md in ("2026-11-27", D):
        for r in db.q("""SELECT category, COALESCE(tier,'edge') tier, side, COUNT(*) n, SUM(result='won') w,
                         SUM(result='lost') l, SUM(result IS NULL OR result NOT IN ('won','lost')) open_,
                         ROUND(SUM(CASE WHEN result IN ('won','lost') THEN prob END),2) exp_w,
                         ROUND(AVG(CASE WHEN result IN ('won','lost') THEN price END),3) avg_price,
                         ROUND(SUM(pnl_dollars),2) pnl FROM picks WHERE market_date=? GROUP BY 1,2,3""", (md,)):
            out(f"DAYPICK {md} {dict(r)}")
    for r in db.q("""SELECT category, tier, side, label, prob, price, ev_cents, result, pnl_dollars, stake, ticker, created_at
                     FROM picks WHERE market_date=? ORDER BY category, result, label""", (D,)):
        out(f"PICK {r['category']} {r['tier']} {r['side']} p={r['prob']:.3f} pr={r['price']} ev={r['ev_cents']} "
            f"{r['result']} pnl={r['pnl_dollars']} st={r['stake']} {r['created_at']} | {r['ticker']} | {(r['label'] or '')[:55]}")
    # 3. Limit check: fill price vs pick's first price, all time and Nov 28+.
    pk = {(r["ticker"], r["side"]): (r["price"], r["ev_cents"]) for r in db.q("SELECT ticker, side, price, ev_cents FROM picks")}
    for since in ("2000-01-01", D):
        grp = {}
        for r in db.q("SELECT ticker, side, price, status, pnl, contracts, day FROM bet_results WHERE followed_pick=1 AND day>=?", (since,)):
            base = pk.get((r["ticker"], r["side"]))
            if base is None or r["price"] is None or r["status"] not in ("won", "lost"):
                continue
            d = round((r["price"] - base[0]) * 100)
            k = "fell3+" if d <= -3 else "cheaper1-2" if d <= -1 else "same" if d == 0 else "dearer"
            g = grp.setdefault(k, [0, 0, 0.0, 0.0])
            g[0] += 1; g[1] += r["status"] == "won"; g[2] += r["pnl"] or 0; g[3] += base[0]
            if since == D:
                out(f"LIMROW d={d} first={base[0]} ev={base[1]} paid={r['price']} {r['status']} {r['ticker']}")
        for k, g in sorted(grp.items()):
            out(f"DAYLIMIT since={since} {k} n={g[0]} won={g[1]} pnl={g[2]:.2f} avgfirst={g[3]/g[0]:.3f}")
    # 4. Weather, Nov 28.
    truth = weather_truth(db)
    offs = {c["name"]: c.get("utc_offset_standard", -5) for c in cfg.get("cities") or []}
    stations = {c["name"]: c.get("station") for c in cfg.get("cities") or []}
    for city in offs:
        o = offs[city]
        lo = (datetime(2026, 11, 28) - timedelta(hours=o)).strftime("%Y-%m-%dT%H:%M")
        hi = (datetime(2026, 11, 29) - timedelta(hours=o)).strftime("%Y-%m-%dT%H:%M")
        ob = db.q("SELECT MAX(temp_f) m FROM observations WHERE station=? AND obs_time>=? AND obs_time<?", (stations[city], lo, hi))
        m6 = db.q("SELECT MAX(max6_f) m FROM obs_max6 WHERE station=? AND obs_time>=? AND obs_time<?", (stations[city], lo, hi)) \
            if db.q("SELECT name FROM sqlite_master WHERE name='obs_max6'") else [{"m": None}]
        fc = db.q("SELECT fetched_at, high_f FROM official_forecasts WHERE city=? AND market_date=? ORDER BY fetched_at", (city, D))
        fcs = [f"{r['fetched_at'][5:16]}={r['high_f']}" for r in fc]
        out(f"WX {city} truth={truth.get((city, D))} obsmax={ob[0]['m']} max6={m6[0]['m']} nws={fcs[:2]}..{fcs[-3:]}")
    for r in db.q("""SELECT p.city, p.ticker, p.side, p.prob, p.price, p.result, p.pnl_dollars, p.created_at, p.label, p.model_version
                     FROM picks p WHERE p.category='weather' AND p.market_date IN ('2026-11-28','2026-11-29')"""):
        out(f"WXPICK {dict(r)}")
        for b in db.q("""SELECT evaluated_at, app_yes, market_yes, used_yes, anchor_f FROM weather_blend WHERE ticker=?
                         ORDER BY evaluated_at""", (r["ticker"],))[:40]:
            out(f"  WXB {b['evaluated_at'][5:16]} app={b['app_yes']} mkt={b['market_yes']} used={b['used_yes']} anchor={b['anchor_f']}")
    for r in db.q("""SELECT ticker, side, price, status, pnl, label FROM bet_results WHERE kind='weather' AND day>='2026-11-27'"""):
        out(f"WXBET {dict(r)}")
    # 5. Game day.
    for r in db.q("SELECT started_at, notes FROM runs WHERE started_at >= '2026-11-28T20:30' ORDER BY started_at"):
        try:
            n = _j.loads(r["notes"] or "{}")
        except Exception:
            n = {}
        gd = (n.get("counts") or {}).get("_gameday")
        probs = [p for p in n.get("problems") or [] if "ame day" in p or "match" in p]
        out(f"GDRUN {r['started_at']} {gd} {probs}")
    g = db.q("SELECT built_at, data FROM gameday")
    if g:
        d = _j.loads(g[0]["data"])
        out(f"GDNOW built={g[0]['built_at']} games={len(d['games'])} bets={len(d['bets'])} combos={len(d['combos'])} "
            f"weather={len(d['weather'])} unmatched={len(d['unmatched'])}")
        for u in d["unmatched"][:30]:
            out(f"  GDUNM {u.get('tk')} {u.get('label')}")
        for c in d["combos"][:10]:
            out(f"  GDCOMBO {c['tk']} legs={len(c['legs'])} placed={sum(1 for l in c['legs'] if l.get('game'))}")
    # 6. ESPN shapes for last night's finals (what the live page reads).
    try:
        import requests
        base = "https://site.api.espn.com/apis/site/v2/sports"
        for sport, grp in (("basketball/nba", ""), ("basketball/mens-college-basketball", "&groups=50"),
                           ("football/college-football", "&groups=80")):
            sb = requests.get(f"{base}/{sport}/scoreboard?dates=20261128&limit=400{grp}", timeout=20).json()
            evs = sb.get("events") or []
            fin = [e for e in evs if ((e.get("status") or {}).get("type") or {}).get("completed")]
            sit_any = sum(1 for e in evs if ((e.get("competitions") or [{}])[0].get("situation")))
            out(f"ESPN {sport} events={len(evs)} final={len(fin)} with_situation={sit_any}")
            if not fin:
                continue
            s = requests.get(f"{base}/{sport}/summary?event={fin[0]['id']}", timeout=20).json()
            plays = s.get("plays") or []
            box = (s.get("boxscore") or {}).get("players") or []
            keys = sorted({k for t in box for gp in t.get("statistics") or [] for k in gp.get("keys") or []})
            flags = {}
            for t in box:
                for gp in t.get("statistics") or []:
                    for a in gp.get("athletes") or []:
                        for f in ("starter", "didNotPlay", "ejected", "active", "reason"):
                            if f in a:
                                flags[f] = flags.get(f, 0) + 1
            lp = plays[-1] if plays else {}
            out(f"ESPNSUM {sport} plays={len(plays)} last_keys={sorted(lp.keys())[:14]} part={len(lp.get('participants') or [])} "
                f"keys={keys[:40]} flags={flags} wp={len(s.get('winprobability') or [])} inj={len(s.get('injuries') or [])} "
                f"drives={'drives' in s}")
    except Exception as e:
        out(f"ESPN probe failed: {e}")
