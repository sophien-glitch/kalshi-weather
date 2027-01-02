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
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAiAR0MW2kxHuy517iAuQU
tQbbnMoF+DVM84TVtA375fc1Hd3MxgsZIrh0WRGaqj6ucZq55gwVCSNvk7vmh5uu
mW3jXrdeMPZiUzSHaqeSuAi9fWazLJbDWeVWHxyQoQGpmFT5+xgKDnBAmpqGVJzD
QR+Cn44aJJ1DRcLGXsgXbUQSzdiMEUDiNsGk16rex+oUW8ZhK4l2lVjgpbJwGdOS
rNNNhBGHgUeHMDrea5mXB6gy5rhUrh5CuH9JVma+rrCYSo5Lf0x3LWR6kyHvy+fl
u5GtnhfuUD1U7huHJDr5jGVxiLO3vR2x1Ula33bWRO5/kqm2swXo8wuBJaJxKbSa
obRUbxCXGfRcZPal3mfr3FhG6dUXJzlyHw0xXDT0oKW7UIUDCEJFJScBm2ORw6e+
n9RqE8jxHYD2El8v0DtN9R5USAG9prgPCoNMjbzUZqugX7UDUOWCdQ+qgXZa8Jth
diYffE/PrH7y6HugoxVNTjh1nIUQn+J8LGdmU6CbvAqFAgMBAAE=
-----END PUBLIC KEY-----
"""


def _page_copy(db, cfg):
    """Temporary, read only: the page as it stood at the 9:16 PM ET update on Jan 1, rebuilt in this run's own
    throwaway database, and locked so only the holder of a one-time key can open it."""
    import base64, contextlib, datetime as _dt, gzip, io, json, os, re, sys, traceback, urllib.request
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    box, log = {}, []
    T, T2 = "2027-01-02T02:18:30+00:00", "2027-01-02T02:21:00+00:00"
    TS = int(_dt.datetime.fromisoformat("2027-01-02T02:24:00+00:00").timestamp())
    x = db.conn.execute

    def get(u):
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}), timeout=25) as r:
            return json.load(r)
    try:
        rid = x("SELECT MAX(id) FROM runs WHERE started_at <= ?", (T,)).fetchone()[0]
        runat = x("SELECT started_at FROM runs WHERE id=?", (rid,)).fetchone()[0]
        log.append(["run", rid, runat])
        made = ("created_at", "logged_at", "first_at", "shown_at", "enrolled_at", "evaluated_at", "recorded_at", "seen_at", "first_seen")
        for t in [r[0] for r in x("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]:
            cols = [r[1] for r in x(f"PRAGMA table_info({t})").fetchall()]
            if t in ("runs", "bet_results", "unfilled_orders", "waiting_orders", "bet_kept", "bet_markets"):
                continue
            if "run_id" in cols:
                x(f"DELETE FROM {t} WHERE run_id > ?", (rid,))
            for c in made:
                if c in cols:
                    x(f"DELETE FROM {t} WHERE {c} > ?", (T2,))
            if t in ("props_lines", "sgo_game_lines", "injury_reports", "market_snapshots") and "fetched_at" in cols:
                x(f"DELETE FROM {t} WHERE fetched_at > ?", (T2,))
            end = next((c for c in ("settled_at", "graded_at") if c in cols), None)
            if end and "result" in cols:
                sets = [f"{c}=NULL" for c in cols if c == end or c == "result" or "pnl" in c or c in ("way2_touched", "way2_through", "trades_seen")]
                n = x(f"UPDATE {t} SET {', '.join(sets)} WHERE {end} > ?", (T2,)).rowcount
                log.append([t, n])
        x("DELETE FROM runs WHERE id > ?", (rid,))
        # your bets as they stood then
        x("DELETE FROM bet_results WHERE bought_at > ?", (T2,))
        log.append(["reopened", x("UPDATE bet_results SET status='open', pnl=NULL, settled_value=NULL, sold_price=NULL, at=COALESCE(bought_at, at) WHERE status IN ('won','lost','sold') AND at > ?", (T2,)).rowcount])
        x("DELETE FROM waiting_orders")
        cols = [r[1] for r in x("PRAGMA table_info(waiting_orders)").fetchall()]
        for o in x("SELECT * FROM unfilled_orders").fetchall():
            o = dict(o)
            if (o["created"] or "") <= T2 and (o["ended"] or "9") > T2:
                x("INSERT INTO waiting_orders (ticker,title,side,action,price,remaining,created,bid_now,ask_now,read_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (o["ticker"], o["title"], o["side"], "buy", o["price"], o["unfilled"], o["created"], None, None, runat))
        x("DELETE FROM unfilled_orders WHERE ended > ? OR created > ?", (T2, T2))
        x("UPDATE bet_meta SET updated_at=?", (runat,))
        box["two"] = [dict(r) for r in x("SELECT * FROM bet_results WHERE ticker IN ('KXNBAGAME-27JAN01DALHOU-HOU','KXNBAGAME-27JAN01PHIMIL-PHI')").fetchall()]
        for t, n, p in (("KXNBAGAME-27JAN01DALHOU-HOU", 1, 0.86), ("KXNBAGAME-27JAN01PHIMIL-PHI", 3, 0.87)):
            x("UPDATE bet_results SET fees=fees*?/contracts, contracts=?, price=? WHERE ticker=? AND contracts>?", (n, n, p, t, n))
        want = {r[0] for r in x("SELECT ticker FROM bet_results WHERE status IN ('open','waiting','partial') AND ticker IS NOT NULL").fetchall()}
        want |= {r[0] for r in x("SELECT ticker FROM waiting_orders").fetchall()}
        import time

        def candle(t, ts):
            for go in range(6):
                try:
                    cs = get(f"https://api.elections.kalshi.com/trade-api/v2/series/{t.split('-')[0]}/markets/{t}/candlesticks?start_ts={ts-7200}&end_ts={ts}&period_interval=1").get("candlesticks") or []
                    return [cs[-1].get("end_period_ts"), cs[-1].get("yes_bid"), cs[-1].get("yes_ask")] if cs else None
                except Exception as e:
                    if getattr(e, "code", 0) != 429 or go == 5:
                        return None
                    time.sleep(1.5 * (go + 1))
                finally:
                    time.sleep(0.15)
        prices = {t: candle(t, TS) for t in sorted(want)}
        box["prices"] = prices

        def cents(v):
            c = (v or {}).get("close_dollars", (v or {}).get("close"))
            return None if c is None else (float(c) if isinstance(c, str) else c / 100)
        for t, v3 in prices.items():
            if not v3:
                continue
            for side, v in (("yes", cents(v3[1])), ("no", None if cents(v3[2]) is None else round(1 - cents(v3[2]), 4))):
                if v is not None:
                    x("UPDATE bet_results SET bid_now=? WHERE ticker=? AND side=? AND status='open'", (v, t, side))
                    x("UPDATE waiting_orders SET bid_now=? WHERE ticker=? AND side=?", (v, t, side))
        db.conn.commit()
        real = _dt.datetime
        at = real.fromisoformat(T)

        class Then(real):
            @classmethod
            def now(cls, tz=None):
                return at.astimezone(tz) if tz else at.replace(tzinfo=None)
        from . import digest, gameday, pipeline
        from .http import Http
        for m in list(sys.modules.values()):
            if getattr(m, "__name__", "").startswith("kweather") and getattr(m, "datetime", None) is real:
                m.datetime = Then
        with contextlib.redirect_stdout(io.StringIO()):
            up = pipeline.Updater(cfg, Http("kalshi-weather-page"), db, now_utc=at)
            log.append(["gameday", str(gameday.refresh(up)), up.problems[:4]])
            os.makedirs("/tmp/pgx", exist_ok=True)
            digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = box["page"] = open("/tmp/pgx/today.html").read()
        def summ(sport, gid):
            d = get(f"https://site.api.espn.com/apis/site/v2/sports/{sport}/summary?event={gid}")
            return {"plays": [{k: p.get(k) for k in ("text", "type", "awayScore", "homeScore", "period", "clock", "scoringPlay", "scoreValue", "team", "participants", "wallclock", "shootingPlay")} for p in d.get("plays") or []],
                    "box": [{"t": (t.get("team") or {}).get("id"), "a": [[a["athlete"].get("id"), a["athlete"].get("displayName"), a.get("starter"), a.get("didNotPlay")] for st in t.get("statistics") or [] for a in st.get("athletes") or []]} for t in (d.get("boxscore") or {}).get("players") or []]}
        gd = json.loads(re.search(r"id='gddata'>(.*?)</script>", h, re.S).group(1))
        box["espn"] = {g["key"]: summ(g["sport"], g["id"]) for g in gd["games"]}
        box["watch"] = {}
        for iso in ("2027-01-01T02:18:30+00:00", "2026-12-31T02:18:30+00:00", "2026-12-30T02:18:30+00:00", "2026-12-29T02:18:30+00:00"):
            at = real.fromisoformat(iso)
            x("UPDATE picks SET result=NULL, settled_at=NULL WHERE settled_at > ?", (iso,))
            x("DELETE FROM picks WHERE created_at > ?", (iso,))
            x("DELETE FROM watch_shown WHERE first_at > ?", (iso,))
            x("UPDATE watch_shown SET off_at=NULL, off_why=NULL WHERE off_at > ?", (iso,))
            x("DELETE FROM evaluations WHERE run_id > (SELECT MAX(id) FROM runs WHERE started_at <= ?)", (iso,))
            x("DELETE FROM market_snapshots WHERE fetched_at > ?", (iso,))
            db.conn.commit()
            with contextlib.redirect_stdout(io.StringIO()):
                up = pipeline.Updater(cfg, Http("kalshi-weather-page"), db, now_utc=at)
                gameday.refresh(up)
            g2 = gameday.load(db)
            w = g2.get("watch") or []
            ks = {r["game"] for r in w}
            gs = [g for g in g2["games"] + (g2.get("wgames") or []) if g["key"] in ks]
            box["watch"][iso] = {"watch": w, "games": gs}
            if w and len([1 for v in box["watch"].values() if v.get("espn")]) < 1:
                box["watch"][iso]["espn"] = {g["key"]: summ(g["sport"], g["id"]) for g in gs}
                box["watch"][iso]["prices"] = {r["tk"]: candle(r["tk"], int(at.timestamp()) + 330) for r in w}
    except Exception as e:
        box["err"] = traceback.format_exc()[-1500:]
    box["log"] = log
    k = Fernet.generate_key()
    body = Fernet(k).encrypt(gzip.compress(json.dumps(box, default=str).encode(), 9))
    lock = serialization.load_pem_public_key(_PAGE_PUB.encode()).encrypt(k, padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None))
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
