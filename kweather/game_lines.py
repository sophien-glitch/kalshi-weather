"""NBA and NFL game spreads and totals at Kalshi's real price (Dec 26, her "Yes and yes and yes").

A practice test, nothing on Bet now. The player-odds read from SportsGameOdds already brings each
game's sportsbook spread and total (vig removed), so the app saves them. Within a few hours of the
start, for every game it takes 1 share on the side the sportsbooks favor in Kalshi's main spread
market and main total market, at Kalshi's buy price after the fee, when the sportsbooks' chance beats
that price at all. Each kind (NBA spreads, NBA totals, NFL spreads, NFL totals) is judged on its own,
and the picks 5c or more ahead after the fee are shown apart, since those are the ones Bet now would
use. NFL is saved the same way but won't reach 100 before its season ends.

The chance comes from the sportsbooks' line with a normal spread of outcomes around it: a team
favored by 4 is about 63% to win by more than 0.5 in the NBA (SD 12 points), and a total of 224 is
50% to go over 224.
"""
import re
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

from .fees import taker_fee_total

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS sgo_game_lines (
      fetched_at TEXT, league TEXT, event_id TEXT, start TEXT, home TEXT, away TEXT,
      home_spread REAL, total REAL, spread_books INTEGER, total_books INTEGER)""",
    """CREATE TABLE IF NOT EXISTS game_line_picks (
      league TEXT, kind TEXT, game TEXT, ticker TEXT, side TEXT, price REAL, fee REAL, prob REAL,
      ev_cents REAL, line REAL, shown_at TEXT, start TEXT, result TEXT, pnl REAL,
      PRIMARY KEY (league, kind, game))""",
)
KINDS = (("spread", "spreads"), ("total", "totals"))
N = NormalDist()


def setup(db):
    for s in SCHEMA:
        db.x(s)


def settings(cfg):
    return cfg.get("game_lines") or {}


def _num(v):
    try:
        return float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None


def event_lines(ev):
    """{event_id, start, home, away, home_spread, total, spread_books, total_books} from one
    SportsGameOdds event, or None when it has neither line. home_spread is negative when the home
    team is favored (fairSpread, vig removed; bookSpread when fair is missing)."""
    odds = ev.get("odds") or {}
    sp, tot = odds.get("points-home-game-sp-home") or {}, odds.get("points-all-game-ou-over") or {}
    hs = _num(sp.get("fairSpread")) if sp.get("fairSpread") is not None else _num(sp.get("bookSpread"))
    t = _num(tot.get("fairOverUnder")) if tot.get("fairOverUnder") is not None else _num(tot.get("bookOverUnder"))
    if hs is None and t is None:
        return None
    teams = ev.get("teams") or {}

    def name(side):
        n = ((teams.get(side) or {}).get("names") or {})
        return n.get("long") or n.get("medium") or n.get("short")
    st = (ev.get("status") or {}).get("startsAt") or ev.get("startsAt")
    return {"event_id": ev.get("eventID"), "start": st, "home": name("home"), "away": name("away"),
            "home_spread": hs, "total": t, "spread_books": len(sp.get("byBookmaker") or {}),
            "total_books": len(tot.get("byBookmaker") or {})}


def save_lines(db, league, events, now_iso):
    """Saves each game's sportsbook spread and total from a player-odds read. Returns how many."""
    setup(db)
    rows = [l for l in (event_lines(e) for e in events or []) if l and l["home"] and l["away"]]
    db.many("INSERT INTO sgo_game_lines VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(now_iso, league, r["event_id"], r["start"], r["home"], r["away"], r["home_spread"], r["total"],
              r["spread_books"], r["total_books"]) for r in rows])
    return len(rows)


def _norm(s):
    return re.sub(r"[^a-z ]", "", (s or "").lower()).strip()


def _when(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _et_day(t):
    from zoneinfo import ZoneInfo
    return t.astimezone(ZoneInfo("America/New_York")).date()


MONTHS = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}


def _ticker_day(event_ticker):
    m = re.search(r"-(\d\d)([A-Z]{3})(\d\d)", event_ticker or "")
    if not m or m.group(2) not in MONTHS:
        return None
    from datetime import date
    return date(2000 + int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)))


SPREAD_RE = re.compile(r"(.+?) wins by over ([\d.]+)")
TOTAL_RE = re.compile(r"[Oo]ver ([\d.]+) points")


def _is(team, full):
    """Kalshi's short team name ("Los Angeles C", "Brooklyn") at the start of the full one."""
    a, b = _norm(team), _norm(full)
    return bool(a) and (b == a or b.startswith(a))


def _price(m, key):
    v = m.get(key + "_dollars")
    if v in (None, ""):
        v = m.get(key)
        return None if v in (None, "") else float(v) / 100
    return float(v)


def best_side(prob_yes, m):
    """(side, price, prob) on the side the sportsbooks favor at Kalshi's buy price, or None when
    neither side's chance beats its price, or a side has no seller."""
    ya, yb = _price(m, "yes_ask"), _price(m, "yes_bid")
    out = []
    if ya and 0.03 <= ya <= 0.97:
        out.append((prob_yes - ya, "yes", ya, prob_yes))
    if yb and 0.03 <= 1 - yb <= 0.97:
        out.append(((1 - prob_yes) - (1 - yb), "no", round(1 - yb, 4), 1 - prob_yes))
    out = [x for x in out if x[0] > 0]
    if not out:
        return None
    _, side, price, prob = max(out)
    return side, price, prob


def choose(kind, game, markets, sd):
    """The main line (the market the sportsbooks put closest to 50%) and the side to take, as
    (market, line, side, price, prob), or None."""
    best = None
    for m in markets:
        sub = m.get("yes_sub_title") or ""
        if kind == "spread":
            mm = SPREAD_RE.match(sub)
            if not mm or game["home_spread"] is None:
                continue
            team, line = mm.group(1), float(mm.group(2))
            if _is(team, game["home"]):
                mu = -game["home_spread"]
            elif _is(team, game["away"]):
                mu = game["home_spread"]
            else:
                continue
            p = 1 - N.cdf((line - mu) / sd)
        else:
            mm = TOTAL_RE.search(sub)
            if not mm or game["total"] is None:
                continue
            line = float(mm.group(1))
            p = 1 - N.cdf((line - game["total"]) / sd)
        d = abs(p - 0.5)
        if best is None or d < best[0]:
            best = (d, m, line, p)
    if not best:
        return None
    _, m, line, p = best
    side = best_side(p, m)
    return (m, line) + side if side else None


def _games(db, league, now, gc):
    """The latest saved line for each game starting within the window, read recently enough."""
    since = (now - timedelta(hours=float(gc.get("max_line_age_hours", 3.5)))).isoformat(timespec="seconds")
    out = {}
    for r in db.q("""SELECT * FROM sgo_game_lines WHERE league=? AND fetched_at >= ?
                     ORDER BY fetched_at""", (league, since)):
        st = _when(r["start"])
        if not st or not (now + timedelta(minutes=5) < st <= now + timedelta(hours=float(gc.get("window_hours", 3)))):
            continue
        out[r["event_id"] or (r["home"], r["away"], r["start"])] = dict(r, _start=st)
    return list(out.values())


def run(up, run_id=None):
    """Logs this update's picks and grades finished ones. Returns {"picks", "graded"}."""
    gc = settings(up.cfg)
    out = {"picks": 0, "graded": 0}
    if not gc.get("enabled"):
        return out
    setup(up.db)
    out["graded"] = grade(up.db, up.kalshi, up.now)
    if str(_et_day(up.now)) < str(gc.get("start", "2026-12-28")):
        return out
    rate = float((up.cfg.get("picks") or {}).get("fee_rate", 0.07))
    for league, lc in (gc.get("leagues") or {}).items():
        games = _games(up.db, league, up.now, gc)
        if not games:
            continue
        for kind, _ in KINDS:
            series = lc.get(kind + "_series")
            if not series:
                continue
            try:
                ms = up.kalshi._paged_markets({"series_ticker": series, "status": "open"})
            except Exception as e:
                up.problems.append(f"Spreads and totals test: couldn't read {series} ({str(e)[:80]})")
                continue
            by_ev = {}
            for m in ms:
                by_ev.setdefault(m.get("event_ticker"), []).append(m)
            # Spreads name the teams; totals share the spread event's date and team codes.
            names = {}
            if kind == "total":
                try:
                    sm = up.kalshi._paged_markets({"series_ticker": lc.get("spread_series"), "status": "open"})
                except Exception:
                    sm = []
                for m in sm:
                    mm = SPREAD_RE.match(m.get("yes_sub_title") or "")
                    if mm:
                        names.setdefault(str(m.get("event_ticker")).split("-", 1)[-1], set()).add(mm.group(1))
            for ev, mlist in by_ev.items():
                suffix = str(ev).split("-", 1)[-1]
                if kind == "spread":
                    teams = {SPREAD_RE.match(m.get("yes_sub_title") or "").group(1)
                             for m in mlist if SPREAD_RE.match(m.get("yes_sub_title") or "")}
                else:
                    teams = names.get(suffix, set())
                day = _ticker_day(ev)
                hit = [g for g in games if day == _et_day(g["_start"]) and teams and all(
                    _is(t, g["home"]) or _is(t, g["away"]) for t in teams)]
                if len(hit) != 1:
                    continue
                g = hit[0]
                got = choose(kind, g, mlist, float(lc.get("sd_" + kind, 12)))
                if not got:
                    continue
                m, line, side, price, prob = got
                fee = taker_fee_total(price, 1, rate)
                ev_c = round((prob - price - fee) * 100, 2)
                up.db.x("""INSERT OR IGNORE INTO game_line_picks (league, kind, game, ticker, side, price,
                                 fee, prob, ev_cents, line, shown_at, start) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (league, kind, suffix, m.get("ticker"), side, price, fee, round(prob, 4), ev_c, line,
                               up.now_iso, g["start"]))
                out["picks"] += up.db.q("SELECT changes()")[0][0]
    return out


def grade(db, kalshi, now, limit=60):
    """Looks up picks whose games ended (3 hours after the start) and saves the result."""
    setup(db)
    cut = (now - timedelta(hours=3)).isoformat(timespec="seconds")
    done = 0
    for r in db.q("""SELECT * FROM game_line_picks WHERE result IS NULL ORDER BY start LIMIT ?""", (limit,)):
        st = _when(r["start"])
        if not st or st.isoformat(timespec="seconds") > cut:
            continue
        try:
            m = kalshi.market(r["ticker"]) or {}
        except Exception:
            continue
        res = m.get("result")
        if res not in ("yes", "no"):
            continue
        won = res == r["side"]
        pnl = round((1 if won else 0) - r["price"] - r["fee"], 4)
        db.x("UPDATE game_line_picks SET result=?, pnl=? WHERE league=? AND kind=? AND game=?",
             ("won" if won else "lost", pnl, r["league"], r["kind"], r["game"]))
        done += 1
    return done


def stats(db, cfg):
    """{league: {kind: {"n", "won", "pnl", "open", "big": {"n", "won", "pnl"}}}, "_start": ...}."""
    setup(db)
    gc = settings(cfg)
    bar = float(gc.get("bar_cents", 5))
    out = {"_start": gc.get("start")}
    for lg in (gc.get("leagues") or {}):
        out[lg] = {k: {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "big": {"n": 0, "won": 0, "pnl": 0.0}}
                   for k, _ in KINDS}
    for r in db.q("SELECT * FROM game_line_picks"):
        x = (out.get(r["league"]) or {}).get(r["kind"])
        if x is None:
            continue
        if r["result"] not in ("won", "lost"):
            x["open"] += 1
            continue
        for y in ([x, x["big"]] if (r["ev_cents"] or 0) >= bar else [x]):
            y["n"] += 1
            y["won"] += r["result"] == "won"
            y["pnl"] += float(r["pnl"] or 0)
    return out
