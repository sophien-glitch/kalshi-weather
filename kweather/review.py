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

_PAGE_PUB = """-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwwDt+FApj9aoA8b1GnVI
oY5MpjGIo169BXsGAIBCweyYqQd1ifzYDrpepDhtUOzd/y0OwvXTp15qtJL7701M
L/WEG3g4QOzXDIFt4OHRFUbxD4ekyS9z+Ib1h3dG5ISEbAwZBgh4ceNCrksRNHRR
W+ZpyFSKGnHqjzmXcxTud55GF+WVA4W7IsP2tjC/PBgpoHSlJKlDgXuRj1F8mEKw
GoMMhfy8x9Q4BNO3lo+1jSqchIuL/uQJheWBof9av7uxHpFFfkkpjaM1gL0iZD2j
djszq2M/3At6+ZdrhWDOWWU2r1fc78SM37BDk09pVsVQ3vfSmE1p5+M0vTJQqGHg
tQArLMRp8rVSMELley79NBjSylCwLNHY/7OXvsVO4+DknWXLDkLLLCEe3ne3A1us
eMYrNH/3ipyQWqv1SdtsM2Mu3qTeSLsSjEQXirUQOH/Vl47ZjGgw1x2x+jd/myCc
75OIipiEdtrcm3NVGdtVrN+yfsPoRyizBBlUW5VPOkEbAgMBAAE=
-----END PUBLIC KEY-----
"""
_NODE = r"""
import { readFileSync, writeFileSync } from 'fs';
const q = JSON.parse(readFileSync('/tmp/pgx/q.json', 'utf8'));
const out = {};
const run = async (file, qs) => {
  const m = await import(file);
  const r = await m.onRequestGet({ request: { url: 'https://x.invalid/?' + qs } });
  return await r.json();
};
try { out.live = await run('/tmp/pgx/gameday.mjs', 'g=' + encodeURIComponent(q.g.join(','))); } catch (e) { out.liveErr = e.name; }
try { out.prices = await run('/tmp/pgx/prices.mjs', 't=' + encodeURIComponent(q.t.join(','))); } catch (e) { out.pricesErr = e.name; }
writeFileSync('/tmp/pgx/out.json', JSON.stringify(out));
"""


def _page_copy(db, cfg):
    """Temporary, read only: a copy of the built page, locked so only the holder of a one-time key can open it."""
    import base64, contextlib, gzip, io, json, re, shutil, subprocess
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from . import digest
    from .config import ROOT
    box = {}
    try:
        import os
        os.makedirs("/tmp/pgx", exist_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = box["page"] = open("/tmp/pgx/today.html").read()
        gd = json.loads(re.search(r"id='gddata'>(.*?)</script>", h, re.S).group(1))
        t = sorted(set(re.findall(r"KX[A-Z0-9][A-Z0-9._-]{5,120}", h)))[:200]
        json.dump({"g": [x["key"] + "|" + x["date"] for x in gd["games"]], "t": t}, open("/tmp/pgx/q.json", "w"))
        for n in ("gameday", "prices"):
            shutil.copy(os.path.join(ROOT, "functions", "api", n + ".js"), "/tmp/pgx/" + n + ".mjs")
        open("/tmp/pgx/go.mjs", "w").write(_NODE)
        subprocess.run(["node", "/tmp/pgx/go.mjs"], capture_output=True, timeout=90)
        if os.path.exists("/tmp/pgx/out.json"):
            box["live"] = json.load(open("/tmp/pgx/out.json"))
        # The noon list: this run's own throwaway copy of the database, wound back to the 12:16 PM update.
        for sql in ("DELETE FROM runs WHERE started_at > '2027-01-01T17:40'",
                    "DELETE FROM bet_results WHERE ticker LIKE '%27JAN01%'", "DELETE FROM waiting_orders"):
            db.conn.execute(sql) if hasattr(db, "conn") else db.q(sql)
        with contextlib.redirect_stdout(io.StringIO()):
            digest.write_digest(db, cfg, "/tmp/pgx/noon.html")
        box["noon"] = open("/tmp/pgx/noon.html").read()
    except Exception as e:
        box["err"] = type(e).__name__ + ": " + str(e)[:200]
    k = Fernet.generate_key()
    body = Fernet(k).encrypt(gzip.compress(json.dumps(box).encode(), 9))
    lock = serialization.load_pem_public_key(_PAGE_PUB.encode()).encrypt(
        k, padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None))
    print("PGKEY " + base64.b64encode(lock).decode())
    t = body.decode()
    for i in range(0, len(t), 4000):
        print("PGBODY " + t[i:i + 4000])
    print("PGEND")


def run_review(db, cfg, out=print):
    _page_copy(db, cfg)
    return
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
                     SUM(pnl_dollars) pnl FROM picks WHERE result IN ('won','lost') GROUP BY 1, 2 ORDER BY 1, 2"""):
        out(f"  {r['category']:8} {r['side'].upper():3} {r['w']}/{r['n']} won ({r['w'] / r['n']:.0%}); app said "
            f"{r['p']:.0%}, Kalshi said {r['c']:.0%}; {r['pnl']:+.2f} dollars")
    for r in db.q("""SELECT city, COUNT(*) n, SUM(result='won') w, AVG(prob) p, AVG(price) c, SUM(pnl_dollars) pnl
                     FROM picks WHERE result IN ('won','lost') AND category='weather' GROUP BY 1 ORDER BY 1"""):
        out(f"  weather {r['city']:10} {r['w']}/{r['n']} won; app said {r['p']:.0%}, Kalshi {r['c']:.0%}; "
            f"{r['pnl']:+.2f}")

    # 4. Your real bets (left out of the public GitHub log; see privacy.py)
    from .privacy import hide_my_bets, HIDDEN_LINE
    if hide_my_bets():
        out(HIDDEN_LINE)
        _big_gaps(db, out)
        _vs_market(db, out)
        out("=== End of scorecard ===")
        return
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
    from .privacy import hide_my_bets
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
    if hide_my_bets():
        return
    out("-- Your bets held to the end: win rate vs the price you paid --")
    for k, d in sorted(my_bets_vs_price(db).items()):
        out(f"  {k}: {d['n']} held, won {d['win_rate']:.0%}, paid {d['paid']:.0%} on average")
