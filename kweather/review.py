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


def _probe_r(db, cfg, out):
    import random, time
    from datetime import datetime, timezone
    from .http import Http
    from .sources.kalshi import KalshiClient
    from .fees import fee_per_contract
    def t(x):
        try:
            d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except Exception:
            return None
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    res = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements")}
    # A. practice prop picks by series, side, price band, period
    agg = {}
    for p in db.q("SELECT * FROM picks WHERE category='props' AND result IN ('won','lost') AND market_date >= '2026-11-20'"):
        ser = (p["ticker"] or "").split("-")[0]
        pr = p["price"] or 0
        band = "80+" if pr >= .8 else ("60-80" if pr >= .6 else "<60")
        per = "nov30+" if (p["market_date"] or "") >= "2026-11-30" else "pre"
        for k in [(ser, p["side"], "all", "all"), (ser, p["side"], band, "all"), (ser, p["side"], "all", per)]:
            a = agg.setdefault(k, [0, 0, 0.0, 0.0])
            a[0] += 1; a[1] += p["result"] == "won"; a[2] += pr; a[3] += (p["pnl_dollars"] or 0) / 10
    for k, a in sorted(agg.items()):
        if a[0] >= 8:
            out(f"PROBE A {k} n={a[0]} won={a[1]} implied={a[2]:.1f} pershare={a[3]:+.2f}")
    # B. resting No orders vs buying at ask, using Kalshi's public trade prints
    kc = KalshiClient(Http("kalshi-weather-research"), cfg["kalshi"]["base_urls"])
    cases = []
    seen = set()
    for p in db.q("SELECT ticker, created_at, price FROM picks WHERE category='props' AND side='no' AND market_date >= '2026-11-25' ORDER BY id"):
        tk = p["ticker"]
        if tk in seen or res.get(tk) not in ("yes", "no") or not starts.get(tk):
            continue
        seen.add(tk); cases.append(("pick", tk, p["created_at"], p["price"]))
    others = [r["ticker"] for r in db.q("SELECT ticker FROM settlements WHERE (ticker LIKE 'KXNBA%' OR ticker LIKE 'KXNFL%') AND ticker NOT LIKE 'KXNBAGAME%' AND ticker NOT LIKE 'KXNFLGAME%' AND recorded_at >= '2026-11-25' AND result IN ('yes','no')") if r["ticker"] not in seen and starts.get(r["ticker"])]
    random.seed(7); random.shuffle(others)
    n_other = 0
    for tk in others:
        if n_other >= 260:
            break
        st = starts[tk]
        ev = db.q("SELECT evaluated_at, price FROM evaluations WHERE ticker=? AND side='no' AND evaluated_at < ? AND price BETWEEN 0.55 AND 0.95 ORDER BY evaluated_at LIMIT 1", (tk, st))
        if not ev:
            continue
        cases.append(("all", tk, ev[0]["evaluated_at"], ev[0]["price"])); n_other += 1
    out(f"PROBE B cases picks={sum(1 for c in cases if c[0]=='pick')} all={n_other}")
    stats = {}
    fails = 0
    t0 = time.time()
    for kind, tk, at, ask in cases:
        if time.time() - t0 > 900:
            out("PROBE B time cap hit"); break
        a, s = t(at), t(starts[tk])
        if not a or not s or not ask:
            continue
        lead = (s - a).total_seconds() / 3600
        if lead <= 0:
            continue
        trades, cursor = [], None
        try:
            for _ in range(6):
                prm = {"ticker": tk, "min_ts": int(a.timestamp()), "max_ts": int(s.timestamp()), "limit": 1000}
                if cursor:
                    prm["cursor"] = cursor
                d = kc._get("/markets/trades", prm)
                trades += d.get("trades") or []
                cursor = d.get("cursor")
                if not cursor:
                    break
                time.sleep(0.05)
        except Exception as e:
            fails += 1
            if fails < 4:
                out(f"PROBE B err {tk} {str(e)[:120]}")
            continue
        time.sleep(0.05)
        won = res[tk] == "no"
        lb = "lead>8h" if lead > 8 else ("3-8h" if lead > 3 else "0-3h")
        def nop(tr):
            v = tr.get("no_price_dollars")
            if v is None:
                v = (tr.get("no_price") or 0) / 100
            return float(v)
        def tside(tr):
            return tr.get("taker_outcome_side") or tr.get("taker_side")
        rows = [("taker@ask", ask, True, fee_per_contract(ask, 3))]
        for off in (1, 2, 4):
            q = round(ask - off / 100, 2)
            loose = any(tside(tr) == "yes" and nop(tr) <= q + 1e-9 for tr in trades)
            strict = any(tside(tr) == "yes" and nop(tr) < q - 1e-9 for tr in trades)
            rows.append((f"rest-{off}c-loose", q, loose, 0.0))
            rows.append((f"rest-{off}c-strict", q, strict, 0.0))
        for name, q, filled, fee in rows:
            for key in [(kind, name, "all"), (kind, name, lb)]:
                g = stats.setdefault(key, [0, 0, 0, 0.0, 0.0, 0.0])
                g[0] += 1
                if filled:
                    g[1] += 1; g[2] += won; g[3] += q
                    g[4] += (1 - q if won else -q) - fee
                    g[5] += (0.0175 * q * (1 - q)) if fee == 0 else 0
    out(f"PROBE B fetch fails={fails}")
    for k, g in sorted(stats.items()):
        f = max(1, g[1])
        out(f"PROBE B {k} tried={g[0]} filled={g[1]} won={g[2]} implied={g[3]:.1f} pnl/share={g[4]:+.2f} avg={100*g[4]/f:+.2f}c avg_if_maker_fee={100*(g[4]-g[5])/f:+.2f}c")


def run_review(db, cfg, out=print):
    _probe_r(db, cfg, out)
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
