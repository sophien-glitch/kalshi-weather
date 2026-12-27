"""Practice only: during live games, what the app thinks a market's chance is now, saved next to
Kalshi's price at that moment, so it can be graded once the market settles.

Dec 14 (her yes to building in-game practice tracking): Game day shows a "Chance now (practice)"
tile from the score, the clock and the player's pace. This module saves the same number each
update for open bets and unsettled app picks whose game is under way. Later, once Kalshi settles
the market, it checks whether the moments the app's chance was well above Kalshi's price would
have made money at 1 share after Kalshi's fee. It changes no pick, nothing goes on Bet now, and
nothing places an order: the app stays read-only. Graded about Jan 8 before anything is used
(Dec 18: moved from Dec 28, since player markets had no saved price and app prop picks were
never matched to a player until the fixes that day).

The model is the one the Game day page uses (gameday_page.py, GD_JS), so the page and the saved
numbers agree: game share played from the period and clock; for a player stat, pace
x + rem * (x + rem * line), then a Poisson chance for counts and a normal one for points
(yards: no chance); for a game winner, ESPN's own win chance when it has one, otherwise the lead
against the time left.
"""
import math
from datetime import datetime, timedelta, timezone

from .fees import fee_per_contract
from .kinds import is_combo_ticker, same_market
from .sports import EASTERN

SCHEMA = """CREATE TABLE IF NOT EXISTS ingame_snaps (
  ticker TEXT, side TEXT, snapped_at TEXT, kind TEXT, sport TEXT, game_id TEXT,
  period INTEGER, secs REAL, frac REAL, home_score REAL, away_score REAL,
  stat TEXT, have REAL, line REAL, chance_yes REAL, yes_bid REAL, yes_ask REAL, source TEXT,
  mins REAL, fouls REAL,
  PRIMARY KEY (ticker, snapped_at)
)"""
# Dec 27 (her "Yes"): each basketball player's minutes and fouls so far, saved with every in-game
# moment, so a later practice test can start from Kalshi's live price and act only on what the box
# score shows (foul trouble, a benching, a blowout). Saved only; nothing reads them yet.
EXTRA = (("mins", "REAL"), ("fouls", "REAL"))
COLS = ("ticker", "side", "snapped_at", "kind", "sport", "game_id", "period", "secs", "frac", "home_score",
        "away_score", "stat", "have", "line", "chance_yes", "yes_bid", "yes_ask", "source", "mins", "fouls")

LEN = {"basketball/nba": (4, 12), "basketball/mens-college-basketball": (2, 20),
       "basketball/womens-college-basketball": (4, 10), "football/nfl": (4, 15),
       "football/college-football": (4, 15), "hockey/nhl": (3, 20)}
SPREAD = {"basketball": 12, "football": 13.5, "hockey": 1.5}
BASKET = {"points": "points", "rebounds": "rebounds", "assists": "assists",
          "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "threes"}
FOOT = {("passing", "passingYards"): "passing_yards", ("rushing", "rushingYards"): "rushing_yards",
        ("receiving", "receivingYards"): "receiving_yards", ("receiving", "receptions"): "receptions"}
EDGE = 0.05          # the app's chance at least 5 points above what a share costs, after fee
MAX_GAMES = 15       # live games looked up per update (Dec 18: 8 -> 15, so app picks fit after her bets)


def settings(cfg):
    return ((cfg.get("picks") or {}).get("ingame_practice")) or {}


def phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def frac(sport, period, secs):
    """Share of the game played, from the period and seconds left in it (same as the page)."""
    n, mins = LEN.get(sport, (4, 12))
    period = period or 1
    left = secs / 60 if secs is not None else mins / 2
    if period > n:
        return 0.99
    return max(0.0, min(0.99, ((period - 1) * mins + (mins - left)) / (n * mins)))


def pace_chance(stat, x, line, more):
    """Chance the stat reaches the line with `more` expected to come. None for yards."""
    if x >= line:
        return 1.0
    if more <= 0:
        return 0.0
    need = line - x
    if "yards" in stat:
        return None
    if stat == "points":
        sd = math.sqrt(2.2 * more)
        return 1 - phi((need - 0.5 - more) / sd)
    p, cdf = math.exp(-more), 0.0
    for k in range(int(math.ceil(need))):
        cdf += p
        p *= more / (k + 1)
    return max(0.0, min(1.0, 1 - cdf))


def prop_chance(stat, x, line, f, avg=None):
    """Dec 19 (her yes): with the player's last-10 average, the rest of the game is expected at that
    average's rate; without one, the old pace from the line. Same as the Game day page."""
    rem = 1 - f
    if avg is not None and avg > 0:
        return pace_chance(stat, x, line, rem * avg)
    proj = x + rem * (x + rem * line)
    return pace_chance(stat, x, line, proj - x)


def winner_chance(sport, mine, home, away, f, wp):
    """Chance your team wins: ESPN's when it has one, else the lead against the time left."""
    if wp is not None:
        return wp if mine == "home" else 1 - wp
    lead = (home - away) if mine == "home" else (away - home)
    rem = 1 - f
    if rem <= 0.001:
        return 1.0 if lead > 0 else 0.0 if lead < 0 else 0.5
    sp = SPREAD.get(sport.split("/")[0], 10)
    return phi(lead / (sp * math.sqrt(rem)))


def _minutes(v):
    """ESPN's minutes played: "34", or "34:12" in some feeds. None for "--" or blank (didn't play)."""
    t = str(v or "").strip()
    try:
        if ":" in t:
            m, sec = t.split(":", 1)
            return round(float(m) + float(sec) / 60, 2)
        return float(t)
    except ValueError:
        return None


def _num(v):
    try:
        return float(str(v).split("-")[0].split("/")[0])
    except (TypeError, ValueError):
        return None


def live_state(summary):
    """{state, period, secs, home, away, wp} from ESPN's game summary."""
    comp = ((summary.get("header") or {}).get("competitions") or [{}])[0]
    st = comp.get("status") or {}
    t = st.get("type") or {}
    s = {"state": t.get("state"), "period": st.get("period") or 0,
         "secs": st.get("clock") if isinstance(st.get("clock"), (int, float)) else None}
    for c in comp.get("competitors") or []:
        s[c.get("homeAway")] = _num(c.get("score")) or 0.0
    w = summary.get("winprobability") or []
    last = w[-1] if w else None
    s["wp"] = last.get("homeWinPercentage") if isinstance(last, dict) and isinstance(
        last.get("homeWinPercentage"), (int, float)) else None
    return s


def box(summary, sport):
    """[(name, {stat: value})] for every player in the box score so far."""
    basket = sport.startswith("basketball/")
    out = {}
    for team in (summary.get("boxscore") or {}).get("players") or []:
        for grp in team.get("statistics") or []:
            keys = grp.get("keys") or []
            for a in grp.get("athletes") or []:
                ath = a.get("athlete") or {}
                pid = str(ath.get("id") or "")
                if not pid:
                    continue
                name, stats = out.setdefault(pid, (ath.get("displayName") or "", {}))
                for k, v in zip(keys, a.get("stats") or []):
                    if basket and k == "minutes":
                        m = _minutes(v)
                        if m is not None:
                            stats["_mins"] = m
                        continue
                    if basket and k == "fouls":
                        f = _num(v)
                        if f is not None:
                            stats["_fouls"] = f
                        continue
                    n = BASKET.get(k) if basket else FOOT.get((grp.get("name") or "", k))
                    val = _num(v)
                    if n and val is not None:
                        stats[n] = val
    return list(out.values())


def find_player(rows, player):
    """Same match as the page: the full name, or one player with that first initial and last name."""
    from .gameday import name_key
    k = name_key(player)
    for n, st in rows:
        if name_key(n) == k:
            return st
    parts = k.split()
    if not parts:
        return None
    hits = [st for n, st in rows if name_key(n).split()[-1:] == parts[-1:]
            and name_key(n)[:1] == parts[0][:1]]
    return hits[0] if len(hits) == 1 else None


def _subjects(db, now):
    """Open bets (her own, from bet_results/waiting orders) and unsettled app picks on sports or
    props from the last day and a half: [(ticker, side, label, source)]."""
    from .gameday import _open_bets
    out = {}
    try:
        for b in _open_bets(db).values():
            if not is_combo_ticker(b["tk"]):
                out[(b["tk"], b["side"])] = (b["tk"], b["side"], b["label"], "bet")
    except Exception:
        pass
    since = (now - timedelta(hours=36)).isoformat(timespec="seconds")
    try:
        rows = db.q("""SELECT ticker, side, label FROM picks WHERE category IN ('sports','props')
                       AND result IS NULL AND created_at>=?""", (since,))
    except Exception:
        rows = []
    for r in rows:
        out.setdefault((r["ticker"], r["side"]), (r["ticker"], r["side"], r["label"], "pick"))
    return list(out.values())


def _fresh(stamp, since):
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)) >= since


def _price(db, ticker, now):
    """Kalshi's Yes bid and ask from the last 90 minutes: the game prices every update saves
    (market_snapshots), else the app pick's own mark this update (pick_marks), else the app's
    latest check of that market (evaluations: Yes at its ask, and the No ask gives the Yes bid).
    Dec 18 fix: player markets are only in the last two, so prop snaps used to have no price."""
    since = now - timedelta(minutes=90)
    own = _price_one(db, ticker, since)
    twin = same_market(ticker)
    if own == (None, None) and twin != ticker:
        # Dec 19 fix: her bets on Kalshi's twin listing (KXNBAPTSPROT-...) had no price saved.
        # The twin is the same player, stat and line, so the main market's price stands in for it.
        return _price_one(db, twin, since)
    return own


def _price_one(db, ticker, since):
    for sql in ("""SELECT fetched_at AS at, yes_bid, yes_ask FROM market_snapshots WHERE ticker=?
                   ORDER BY fetched_at DESC LIMIT 1""",
                """SELECT fetched_at AS at, yes_bid, yes_ask FROM pick_marks WHERE ticker=?"""):
        try:
            r = db.q(sql, (ticker,))
        except Exception:
            r = []
        if r and _fresh(r[0]["at"], since) and (r[0]["yes_bid"] is not None or r[0]["yes_ask"] is not None):
            return r[0]["yes_bid"], r[0]["yes_ask"]
    try:
        rows = db.q("""SELECT evaluated_at AS at, run_id, side, price FROM evaluations WHERE ticker=?
                       ORDER BY evaluated_at DESC LIMIT 2""", (ticker,))
    except Exception:
        rows = []
    rows = [r for r in rows if r["run_id"] == rows[0]["run_id"] and _fresh(r["at"], since)
            and r["price"] is not None]
    if rows:
        by = {r["side"]: r["price"] for r in rows}
        no = by.get("no")
        return (round(1 - no, 4) if no is not None else None), by.get("yes")
    return None, None


def record(up):
    """Save a practice snapshot for every tracked market whose game is live. Returns counts."""
    from .gameday import board_games, find_game, parse_bet, _player_team, GROUPS
    from .sources import espn
    db = up.db
    db.x(SCHEMA)
    have_cols = {r[1] for r in db.q("PRAGMA table_info(ingame_snaps)")}
    for col, typ in EXTRA:
        if col not in have_cols:
            db.x(f"ALTER TABLE ingame_snaps ADD COLUMN {col} {typ}")
    st = settings(up.cfg)
    if st.get("enabled") is False:
        return {"off": 1}
    now = up.now
    today = now.astimezone(EASTERN).date()
    items = []
    for tk, side, label, src in _subjects(db, now):
        info = parse_bet(tk, label)
        if info and info.get("date") in (today, today - timedelta(days=1)):
            items.append((tk, side, src, info))
    if not items:
        return {"live": 0, "saved": 0}
    boards, sums = {}, {}
    saved = live = 0
    stamp = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    max_games = int(st.get("max_games") or MAX_GAMES)
    for tk, side, src, info in items:
        key = (info["sport"], info["date"])
        if key not in boards:
            try:
                params = {"dates": info["date"].strftime("%Y%m%d"), "limit": 400}
                if GROUPS.get(info["sport"]):
                    params["groups"] = GROUPS[info["sport"]]
                raw = espn.scoreboard(up.http, info["sport"], **params)
                live_ids = {str(e.get("id")) for e in raw.get("events") or []
                            if ((e.get("status") or {}).get("type") or {}).get("state") == "in"}
                boards[key] = (board_games(raw), live_ids)
            except Exception as e:
                up.problems.append(f"In-game practice: ESPN games unavailable ({str(e)[:80]})")
                boards[key] = ([], set())
        games, live_ids = boards[key]
        pt = _player_team(db, info["league"], info["player"]) if info["kind"] == "prop" else None
        g, mine = find_game(info, games, pt)
        if not g or g["id"] not in live_ids:
            continue
        gid = f"{info['sport']}|{g['id']}"
        if gid not in sums:
            if len(sums) >= max_games:
                continue
            try:
                sums[gid] = espn.summary(up.http, info["sport"], g["id"])
            except Exception as e:
                up.problems.append(f"In-game practice: ESPN game {g['id']} unavailable ({str(e)[:80]})")
                sums[gid] = None
        s = sums[gid]
        if not s:
            continue
        ls = live_state(s)
        if ls["state"] != "in":
            continue
        live += 1
        f = frac(info["sport"], ls["period"], ls["secs"])
        have = line = mins = fouls = None
        stat = info.get("stat")
        if info["kind"] == "prop":
            p = find_player(box(s, info["sport"]), info["player"])
            if p is None:
                continue
            have, line = p.get(stat, 0.0), info["line"]
            mins, fouls = p.get("_mins"), p.get("_fouls")
            from .gameday import recent_average
            cy = prop_chance(stat, have, line, f,
                             recent_average(db, info["league"], info["player"], stat, info["date"]))
        else:
            if mine is None:
                continue
            cy = winner_chance(info["sport"], mine, ls.get("home", 0), ls.get("away", 0), f, ls["wp"])
        if cy is None:
            continue
        yb, ya = _price(db, tk, now)
        db.x(f"INSERT OR REPLACE INTO ingame_snaps ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
             (tk, side, stamp, info["kind"], info["sport"], g["id"], ls["period"], ls["secs"], round(f, 3),
              ls.get("home"), ls.get("away"), stat, have, line, round(cy, 4), yb, ya, src, mins, fouls))
        saved += 1
    db.commit()
    return {"live": live, "saved": saved, "games": len(sums)}


def _fee(price):
    try:
        return fee_per_contract(price, 1)
    except Exception:
        return 0.07 * price * (1 - price)


def stats(db):
    """Graded practice: for each market, the first in-game moment the app's chance was at least
    EDGE above the cost of a share (Yes at the ask, No at 1 - bid), plus Kalshi's fee. 1 share,
    graded when Kalshi settles it. Also how often the app's chance came true, by band."""
    try:
        rows = db.q("""SELECT s.*, t.result FROM ingame_snaps s LEFT JOIN settlements t
                       ON t.ticker=s.ticker ORDER BY s.snapped_at""")
    except Exception:
        return {}
    if not rows:
        return {}
    first, snaps, open_ = {}, 0, set()
    bands = {}
    for r in rows:
        snaps += 1
        res = (r["result"] or "").lower()
        if res not in ("yes", "no"):
            open_.add(r["ticker"])
        cy = r["chance_yes"]
        b = min(4, int(cy * 5)) if cy is not None else None
        if b is not None and res in ("yes", "no"):
            x = bands.setdefault(b, [0, 0, 0.0])
            x[0] += 1
            x[1] += res == "yes"
            x[2] += cy
        for buy, chance, cost in (("yes", cy, r["yes_ask"]),
                                  ("no", 1 - cy if cy is not None else None,
                                   1 - r["yes_bid"] if r["yes_bid"] is not None else None)):
            if chance is None or cost is None or not (0.02 <= cost <= 0.98):
                continue
            if chance - cost - _fee(cost) < EDGE or (r["ticker"], buy) in first:
                continue
            first[(r["ticker"], buy)] = (r, cost, res, chance)
    out = {"snaps": snaps, "markets": len({r["ticker"] for r in rows}), "open": len(open_),
           "n": 0, "w": 0, "pnl": 0.0, "waiting": 0, "by_kind": {}, "bands": []}
    for (tk, buy), (r, cost, res, chance) in first.items():
        k = out["by_kind"].setdefault(r["kind"], {"n": 0, "w": 0, "pnl": 0.0})
        if res not in ("yes", "no"):
            out["waiting"] += 1
            continue
        won = res == buy
        pnl = (1 - cost if won else -cost) - _fee(cost)
        for d in (out, k):
            d["n"] += 1
            d["w"] += won
            d["pnl"] += pnl
    out["pnl"] = round(out["pnl"], 2)
    for k in out["by_kind"].values():
        k["pnl"] = round(k["pnl"], 2)
    for b in sorted(bands):
        n, y, s = bands[b]
        out["bands"].append({"lo": b * 20, "hi": b * 20 + 20, "n": n, "said": s / n, "came": y / n})
    return out
