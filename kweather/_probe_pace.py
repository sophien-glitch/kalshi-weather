"""TEMP probe: do team pace and efficiency ratings beat Kalshi's college prices?
Uses ESPN's public scoreboards and the app's saved Kalshi price snapshots and
practice picks. Prints aggregates only, no account data."""
import math
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from .fees import fee_per_contract
from .http import Http
from .sports import game_date, team_matches, _norm

ET = timezone(timedelta(hours=-5))
LEAGUES = {"College basketball": ("mens-college-basketball", "KXNCAAMBGAME"),
           "Women's college basketball": ("womens-college-basketball", "KXNCAAWBGAME")}
POWER = {"2", "4", "7", "8", "21", "23"}  # ACC, Big East, Big Ten, Big 12, Pac-12, SEC (ESPN ids)


def _np():
    try:
        import numpy
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "numpy"], check=False)
        import numpy
    return numpy


def _stat(c, name):
    for s in c.get("statistics") or []:
        if s.get("name") == name:
            try:
                return float(s.get("displayValue"))
            except (TypeError, ValueError):
                return None
    return None


def fetch_games(http, sport, d0, d1, out, seen_names):
    games = []
    d = d0
    while d <= d1:
        try:
            b = http.get_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/{sport}/scoreboard",
                              params={"dates": d.strftime("%Y%m%d"), "groups": "50", "limit": "500"}) or {}
        except Exception as e:
            out(f"PROBE espn err {sport} {d} {str(e)[:80]}")
            b = {}
        for e in b.get("events") or []:
            if not (((e.get("status") or {}).get("type") or {}).get("completed")):
                continue
            comp = (e.get("competitions") or [{}])[0]
            side = {}
            for c in comp.get("competitors") or []:
                t = c.get("team") or {}
                for s in c.get("statistics") or []:
                    seen_names.add(s.get("name"))
                try:
                    sc = float(c.get("score"))
                except (TypeError, ValueError):
                    sc = None
                fga, fta = _stat(c, "fieldGoalsAttempted"), _stat(c, "freeThrowsAttempted")
                orb, tov = _stat(c, "offensiveRebounds"), _stat(c, "turnovers")
                side[c.get("homeAway")] = dict(id=str(t.get("id")), names=[t.get("displayName"), t.get("location"),
                                               t.get("shortDisplayName"), t.get("name")],
                                               conf=str(t.get("conferenceId") or ""), score=sc, fga=fga, fta=fta,
                                               orb=orb, tov=tov)
            h, a = side.get("home"), side.get("away")
            if not h or not a or h["score"] is None or a["score"] is None:
                continue
            try:
                start = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
            except ValueError:
                continue
            poss = None
            if all(x["fga"] is not None and x["fta"] is not None for x in (h, a)):
                ps = []
                for x in (h, a):
                    p = x["fga"] + 0.44 * x["fta"]
                    if x["orb"] is not None and x["tov"] is not None:
                        p += x["tov"] - x["orb"]
                    ps.append(p)
                poss = sum(ps) / 2
            games.append(dict(start=start, day=start.astimezone(ET).date(), neutral=bool(comp.get("neutralSite")),
                              h=h, a=a, poss=poss))
        d += timedelta(days=1)
    return games


def _fit(np, games, prior, lam, h0):
    """Ridge fits toward prior: margin model and efficiency + pace model."""
    ids = sorted({g["h"]["id"] for g in games} | {g["a"]["id"] for g in games} | set(prior.get("ids", [])))
    ix = {t: i for i, t in enumerate(ids)}
    n = len(ids)
    pm = prior.get("m", {})
    po, pd, pt = prior.get("o", {}), prior.get("d", {}), prior.get("t", {})
    # margin
    A = np.eye(n + 1) * lam
    A[n, n] = 0.01
    rhs = np.zeros(n + 1)
    for t, i in ix.items():
        rhs[i] = lam * pm.get(t, 0.0)
    rhs[n] = 0.01 * h0
    for g in games:
        i, j = ix[g["h"]["id"]], ix[g["a"]["id"]]
        y = max(-25, min(25, g["h"]["score"] - g["a"]["score"]))
        x = {i: 1.0, j: -1.0}
        if not g["neutral"]:
            x[n] = 1.0
        for p, vp in x.items():
            rhs[p] += vp * y
            for q, vq in x.items():
                A[p, q] += vp * vq
    bm = np.linalg.solve(A, rhs)
    # efficiency (points per 100 possessions) and pace
    eg = [g for g in games if g["poss"] and g["poss"] > 40]
    mu = sum((g["h"]["score"] + g["a"]["score"]) / 2 / g["poss"] * 100 for g in eg) / max(1, len(eg)) if eg else 100
    P = sum(g["poss"] for g in eg) / max(1, len(eg)) if eg else 70
    m = 2 * n + 1
    A = np.eye(m) * lam
    A[2 * n, 2 * n] = 0.01
    rhs = np.zeros(m)
    for t, i in ix.items():
        rhs[i] = lam * po.get(t, 0.0)
        rhs[n + i] = lam * pd.get(t, 0.0)
    rhs[2 * n] = 0.01 * h0 * 100 / P
    T = np.eye(n) * lam
    trhs = np.zeros(n)
    for t, i in ix.items():
        trhs[i] = lam * pt.get(t, 0.0)
    for g in eg:
        i, j = ix[g["h"]["id"]], ix[g["a"]["id"]]
        hh = 0.0 if g["neutral"] else 0.5
        for off, de, pts, s in ((i, j, g["h"]["score"], hh), (j, i, g["a"]["score"], -hh)):
            y = pts / g["poss"] * 100 - mu
            x = {off: 1.0, n + de: 1.0}
            if s:
                x[2 * n] = s
            for p, vp in x.items():
                rhs[p] += vp * y
                for q, vq in x.items():
                    A[p, q] += vp * vq
        yp = g["poss"] - P
        trhs[i] += yp
        trhs[j] += yp
        T[i, i] += 1
        T[j, j] += 1
        T[i, j] += 1
        T[j, i] += 1
    be = np.linalg.solve(A, rhs)
    bt = np.linalg.solve(T, trhs)
    return dict(ids=ids, m={t: bm[i] for t, i in ix.items()}, hm=bm[n],
                o={t: be[i] for t, i in ix.items()}, d={t: be[n + i] for t, i in ix.items()}, he=be[2 * n],
                t={t: bt[i] for t, i in ix.items()}, mu=mu, P=P)


def _predict(r, g):
    h, a = g["h"]["id"], g["a"]["id"]
    hm = 0.0 if g["neutral"] else r["hm"]
    m1 = r["m"].get(h, 0) - r["m"].get(a, 0) + hm
    poss = r["P"] + r["t"].get(h, 0) + r["t"].get(a, 0)
    he = 0.0 if g["neutral"] else r["he"]
    m2 = poss / 100 * (r["o"].get(h, 0) + r["d"].get(a, 0) - r["o"].get(a, 0) - r["d"].get(h, 0) + he)
    return m1, m2, poss


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _ll(p, y):
    p = min(0.995, max(0.005, p))
    return -math.log(p if y else 1 - p)


def _lg(p):
    p = min(0.995, max(0.005, p))
    return math.log(p / (1 - p))


def _match(label, names):
    return any(nm and (team_matches(label, nm) or _norm(label) == _norm(nm)) for nm in names)


def run_probe(db, out):
    np = _np()
    http = Http("kalshi-weather-probe/1.0")
    today = datetime.now(ET).date()
    for league, (sport, series) in LEAGUES.items():
        names = set()
        last = fetch_games(http, sport, date(2025, 11, 3), date(2026, 4, 8), out, names)
        cur = fetch_games(http, sport, date(2026, 11, 2), today - timedelta(days=1), out, names)
        withposs = sum(1 for g in cur if g["poss"])
        orb = sum(1 for g in cur if g["h"]["orb"] is not None and g["h"]["tov"] is not None)
        out(f"PROBE data {league}: last season {len(last)} games, this season {len(cur)} (poss {withposs}, orb+tov {orb})")
        out(f"PROBE stats {league}: {sorted(n for n in names if n)[:40]}")
        if len(last) < 500 or len(cur) < 200:
            continue
        prior = _fit(np, last, {}, 2.0, 3.0)
        out(f"PROBE prior {league}: home margin {prior['hm']:.2f}, avg pace {prior['P']:.1f}, mu {prior['mu']:.1f}")
        shr = 0.6
        p0 = dict(ids=prior["ids"], m={k: v * shr for k, v in prior["m"].items()},
                  o={k: v * shr for k, v in prior["o"].items()}, d={k: v * shr for k, v in prior["d"].items()},
                  t={k: v * shr for k, v in prior["t"].items()})
        # walk forward: predict each day's games from earlier games this season
        preds = {}
        resid1, resid2 = [], []
        days = sorted({g["day"] for g in cur})
        for dd in days:
            before = [g for g in cur if g["day"] < dd]
            r = _fit(np, before, p0, 4.0, prior["hm"]) if before else None
            if r is None:
                continue
            for g in cur:
                if g["day"] == dd:
                    m1, m2, poss = _predict(r, g)
                    act = g["h"]["score"] - g["a"]["score"]
                    preds[id(g)] = (m1, m2, poss)
                    resid1.append(act - m1)
                    resid2.append((act - m2) / math.sqrt(max(40, poss)))
        s1 = (sum(x * x for x in resid1) / max(1, len(resid1))) ** 0.5
        k2 = (sum(x * x for x in resid2) / max(1, len(resid2))) ** 0.5
        out(f"PROBE fit {league}: games predicted {len(resid1)}, margin miss sd {s1:.1f}, pace-scaled k {k2:.2f}")
        allposs = sorted(v[2] for v in preds.values())
        lo_p = allposs[len(allposs) // 3] if allposs else 0
        hi_p = allposs[2 * len(allposs) // 3] if allposs else 0

        # Kalshi snapshots for this league
        snaps = defaultdict(list)
        for row in db.q("""SELECT fetched_at, ticker, event_ticker, label, yes_bid, yes_ask FROM market_snapshots
                           WHERE category='sports' AND series=?""", (series,)):
            snaps[row["event_ticker"]].append(row)
        odds = defaultdict(list)
        for o in db.q("SELECT fetched_at, commence_time, home, away, home_prob FROM sports_odds WHERE league=?", (league,)):
            try:
                ct = datetime.fromisoformat(str(o["commence_time"]).replace("Z", "+00:00"))
            except ValueError:
                continue
            odds[ct.astimezone(ET).date()].append((ct, o))
        byday = defaultdict(list)
        for g in cur:
            byday[g["day"]].append(g)
        rows = []
        miss = 0
        for ev, ss in snaps.items():
            kd = game_date(ev)
            labels = sorted({s["label"] for s in ss})
            if len(labels) != 2 or kd is None:
                continue
            hits = []
            for g in byday[kd - timedelta(days=1)] + byday[kd] + byday[kd + timedelta(days=1)]:
                if _match(labels[0], g["h"]["names"]) and _match(labels[1], g["a"]["names"]):
                    hits.append((g, labels[0], labels[1]))
                elif _match(labels[1], g["h"]["names"]) and _match(labels[0], g["a"]["names"]):
                    hits.append((g, labels[1], labels[0]))
            if len(hits) != 1 or id(hits[0][0]) not in preds:
                miss += 1
                continue
            g, hl, al = hits[0]
            st = g["start"]
            pre = [s for s in ss if st - timedelta(hours=8) <= datetime.fromisoformat(s["fetched_at"]) <= st - timedelta(minutes=5)]
            live = [s for s in ss if st + timedelta(minutes=10) <= datetime.fromisoformat(s["fetched_at"]) <= st + timedelta(hours=3)]
            if not pre:
                miss += 1
                continue
            lastt = max(s["fetched_at"] for s in pre)
            cur_s = {s["label"]: s for s in pre if s["fetched_at"] == lastt}
            hs, as_ = cur_s.get(hl), cur_s.get(al)
            if not hs or not as_ or not hs["yes_ask"] or not as_["yes_ask"]:
                miss += 1
                continue
            mids = []
            for s, flip in ((hs, False), (as_, True)):
                if s["yes_bid"] is not None and s["yes_ask"]:
                    m = (s["yes_bid"] + s["yes_ask"]) / 2
                    mids.append(1 - m if flip else m)
            if not mids:
                continue
            mid = sum(mids) / len(mids)
            if not 0.02 < mid < 0.98:
                continue
            cands = []
            sd = st.astimezone(ET).date()
            for ct, o in odds[sd - timedelta(days=1)] + odds[sd] + odds[sd + timedelta(days=1)]:
                if abs((ct - st).total_seconds()) > 6 * 3600 or o["fetched_at"] > st.isoformat():
                    continue
                if team_matches(hl, o["home"]) and team_matches(al, o["away"]):
                    cands.append((o["fetched_at"], o["home_prob"]))
                elif team_matches(hl, o["away"]) and team_matches(al, o["home"]):
                    cands.append((o["fetched_at"], 1 - o["home_prob"]))
            book = max(cands) if cands else None
            m1, m2, poss = preds[id(g)]
            p1 = _phi(m1 / s1)
            p2 = _phi(m2 / (k2 * math.sqrt(max(40, poss))))
            y = g["h"]["score"] > g["a"]["score"]
            small = g["h"]["conf"] not in POWER and g["a"]["conf"] not in POWER
            # in-game: first live snapshot where the pregame favorite's ask fell low
            fav_l = hl if mid >= 0.5 else al
            fav_mid = mid if mid >= 0.5 else 1 - mid
            fav_won = y if mid >= 0.5 else not y
            mfav_l = hl if p2 >= 0.5 else al
            mfav_won = y if p2 >= 0.5 else not y
            lv = sorted((s for s in live if s["label"] in (fav_l, mfav_l) and s["yes_ask"]), key=lambda s: s["fetched_at"])
            rows.append(dict(mid=mid, p1=p1, p2=p2, y=y, book=book[1] if book else None, small=small,
                             ha=hs["yes_ask"], aa=as_["yes_ask"], poss=poss, fav_mid=fav_mid, fav_won=fav_won,
                             live=[(s["label"] == fav_l, s["label"] == mfav_l, s["yes_ask"]) for s in lv],
                             mfav_won=mfav_won, mfav_p=max(p2, 1 - p2)))
        out(f"PROBE kalshi {league}: games with pregame price {len(rows)}, not matched {miss}")
        if not rows:
            continue
        _report(league, rows, out, lo_p, hi_p)
    _app_picks(db, out)


def _report(league, rows, out, lo_p, hi_p):
    def ll(sel, f):
        xs = [r for r in rows if sel(r)]
        return len(xs), (sum(_ll(f(r), r["y"]) for r in xs) / len(xs) if xs else 0)
    for name, sel in (("all", lambda r: True), ("small", lambda r: r["small"]), ("power", lambda r: not r["small"]),
                      ("books", lambda r: r["book"] is not None), ("nobooks", lambda r: r["book"] is None)):
        n, a = ll(sel, lambda r: r["mid"])
        _, b = ll(sel, lambda r: r["p1"])
        _, c = ll(sel, lambda r: r["p2"])
        line = f"PROBE ll {league} {name} n={n} kalshi={a:.4f} margin={b:.4f} pace={c:.4f}"
        if name == "books":
            _, d = ll(sel, lambda r: r["book"])
            line += f" books={d:.4f}"
        out(line)
        if n >= 30:
            best = []
            for w in (0, 0.1, 0.2, 0.3, 0.4, 0.5):
                _, v = ll(sel, lambda r: 1 / (1 + math.exp(-(_lg(r["mid"]) + w * (_lg(r["p2"]) - _lg(r["mid"]))))))
                best.append((v, w))
            out(f"PROBE blend {league} {name}: " + " ".join(f"w{w}={v:.4f}" for v, w in best))
    # betting at the ask after the fee
    for model in ("p1", "p2"):
        for bar in (0.03, 0.05, 0.08, 0.12):
            acc = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
            for r in rows:
                p = r[model]
                opts = [(p, r["ha"], r["y"]), (1 - p, r["aa"], not r["y"])]
                best = None
                for pp, ask, won in opts:
                    if not 0.03 <= ask <= 0.97:
                        continue
                    fee = fee_per_contract(ask, 10)
                    ev = pp - ask - fee
                    if ev >= bar and (best is None or ev > best[0]):
                        best = (ev, pp, ask, fee, won)
                if not best:
                    continue
                ev, pp, ask, fee, won = best
                pnl = (1 - ask - fee) if won else (-ask - fee)
                for k in ("all", "small" if r["small"] else "power", "books" if r["book"] is not None else "nobooks",
                          "fav" if ask >= 0.5 else "dog"):
                    a = acc[k]
                    a[0] += 1
                    a[1] += won
                    a[2] += ask
                    a[3] += pp
                    a[4] += pnl
            for k, a in sorted(acc.items()):
                out(f"PROBE bet {league} {model} bar{int(bar*100)} {k}: n={a[0]} won={a[1]} price={a[2]:.1f} "
                    f"model={a[3]:.1f} pnl/share=${a[4]:+.2f} ({a[4]/a[0]*100:+.1f}c each)")
    # pace: do underdogs win more than price in slow games?
    for name, sel in (("slow", lambda r: r["poss"] <= lo_p), ("mid", lambda r: lo_p < r["poss"] < hi_p),
                      ("fast", lambda r: r["poss"] >= hi_p)):
        xs = [r for r in rows if sel(r)]
        if xs:
            out(f"PROBE pace {league} {name}: games={len(xs)} favs won {sum(r['fav_won'] for r in xs)} "
                f"vs price {sum(r['fav_mid'] for r in xs):.1f}")
    # live comebacks
    for who, idx, won_k in (("kalshi fav", 0, "fav_won"), ("model fav", 1, "mfav_won")):
        for cut in (0.40, 0.25):
            n = w = 0
            cost = pnl = 0.0
            for r in rows:
                if who == "model fav" and r["mfav_p"] < 0.65:
                    continue
                if who == "kalshi fav" and r["fav_mid"] < 0.65:
                    continue
                hit = next((x[2] for x in r["live"] if x[idx] and x[2] <= cut), None)
                if hit is None or hit < 0.03:
                    continue
                fee = fee_per_contract(hit, 10)
                n += 1
                w += r[won_k]
                cost += hit
                pnl += (1 - hit - fee) if r[won_k] else (-hit - fee)
            if n:
                out(f"PROBE live {league} {who} 65c+ pregame, later ask <= {int(cut*100)}c: n={n} won={w} "
                    f"price={cost:.1f} pnl/share=${pnl:+.2f}")


def _app_picks(db, out):
    for r in db.q("""SELECT substr(ticker,1,instr(ticker,'-')-1) ser, side, COUNT(*) n, SUM(result='won') w,
                     SUM(price) imp, SUM(pnl_dollars) pnl FROM picks
                     WHERE result IN ('won','lost') AND (ticker LIKE 'KXNCAAMBGAME%' OR ticker LIKE 'KXNCAAWBGAME%'
                     OR ticker LIKE 'KXNCAAFGAME%') GROUP BY 1,2"""):
        out(f"PROBE apppicks {r['ser']} {r['side']} n={r['n']} won={r['w']} price={r['imp']:.1f} "
            f"pnl(10sh)=${r['pnl']:+.2f}")
