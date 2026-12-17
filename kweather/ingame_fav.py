"""Practice only (Dec 17, her yes): basketball favorites during the game at 86 to 93c.

Her own-bets study (Dec 17) found her best kind of bet was buying the team that's winning a
basketball game while it's under way, at 86 to 93c: 80 of 83 won since Nov 20, about +6.7c a
share at 1 share each, after fees. This tests that idea on every live NBA and college basketball
game, not just the ones she bets: each update, the first time a game-winner market's Yes price
is 86 to 93c while its game is live (ESPN says it's under way), the app logs 1 share at that
price. Kalshi's result grades it after the fee. Nothing goes on Bet now and nothing is ordered:
the app stays read-only. Verdict Jan 8.

It reads only the game prices every update already saves (market_snapshots, from
sports.run_sports) and ESPN's free scoreboard (one call per sport and day), so there is no
limit on how many games it watches.
"""
from datetime import timedelta

from .fees import taker_fee_total

SCHEMA = """CREATE TABLE IF NOT EXISTS ingame_fav (
  id INTEGER PRIMARY KEY, ticker TEXT UNIQUE, side TEXT, series TEXT, label TEXT, game_id TEXT,
  market_date TEXT, logged_at TEXT, period INTEGER, clock TEXT, price REAL, fee REAL,
  result TEXT, settled_at TEXT, pnl_dollars REAL)"""

SERIES = ("KXNBAGAME", "KXNCAAMBGAME", "KXNCAAWBGAME")
LO, HI = 0.86, 0.93          # 86c up to (not including) 93c, the band in her study
SINCE = "2026-12-17"
VERDICT = "Jan 8"
NAME = "Basketball favorites during the game at 86 to 93¢"


def settings(cfg):
    return ((cfg or {}).get("picks") or {}).get("ingame_fav") or {}


def _boards(up, sport, day, cache):
    """ESPN's games for one sport and day: (games, ids under way, {id: (period, clock)})."""
    from .gameday import GROUPS, board_games
    from .sources import espn
    key = (sport, day)
    if key not in cache:
        try:
            params = {"dates": day.strftime("%Y%m%d"), "limit": 400}
            if GROUPS.get(sport):
                params["groups"] = GROUPS[sport]
            raw = espn.scoreboard(up.http, sport, **params)
            live, clock = set(), {}
            for e in raw.get("events") or []:
                st = e.get("status") or {}
                if (st.get("type") or {}).get("state") == "in":
                    live.add(str(e.get("id")))
                    clock[str(e.get("id"))] = (st.get("period"), st.get("displayClock"))
            cache[key] = (board_games(raw), live, clock)
        except Exception as ex:
            up.problems.append(f"Basketball favorites practice: ESPN games unavailable ({str(ex)[:80]})")
            cache[key] = ([], set(), {})
    return cache[key]


def record(up):
    """Logs each basketball game-winner market the first time its Yes price is 86 to 93c while
    its game is live. Returns counts for the run log (no her-bet data in them)."""
    from .gameday import find_game, parse_bet
    from .sports import EASTERN
    db = up.db
    db.x(SCHEMA)
    if settings(up.cfg).get("enabled") is False:
        return {"off": 1}
    since = (up.now - timedelta(minutes=30)).isoformat(timespec="seconds")
    marks = ",".join("?" * len(SERIES))
    rows = db.q(f"""SELECT ticker, label, yes_ask, market_date, MAX(fetched_at) AS at FROM market_snapshots
                    WHERE category='sports' AND series IN ({marks}) AND fetched_at >= ?
                    GROUP BY ticker""", SERIES + (since,))
    have = {r["ticker"] for r in db.q("SELECT ticker FROM ingame_fav")}
    today = up.now.astimezone(EASTERN).date()
    cache, seen, logged = {}, 0, 0
    stamp = up.now.isoformat(timespec="seconds")
    for r in rows:
        ask = r["yes_ask"]
        if r["ticker"] in have or ask is None or not (LO - 1e-9 <= float(ask) < HI - 1e-9):
            continue
        info = parse_bet(r["ticker"], r["label"])
        if not info or info.get("kind") != "winner" or info.get("date") not in (today, today - timedelta(days=1)):
            continue
        seen += 1
        games, live, clock = _boards(up, info["sport"], info["date"], cache)
        g, mine = find_game(info, games)
        if not g or mine is None or g["id"] not in live:
            continue
        price = round(float(ask), 2)
        period, shown = clock.get(g["id"], (None, None))
        db.x("""INSERT OR IGNORE INTO ingame_fav (ticker, side, series, label, game_id, market_date, logged_at,
                period, clock, price, fee) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
             (r["ticker"], "yes", r["ticker"].split("-")[0], r["label"], g["id"], str(r["market_date"])[:10],
              stamp, period, shown, price, round(taker_fee_total(price, 1), 4)))
        logged += 1
    db.commit()
    return {"in_band": seen, "logged": logged}


def stats(db):
    """1 share each, after Kalshi's fee: finished, won, money, still waiting, by league too."""
    try:
        db.x(SCHEMA)
        rows = db.q("SELECT * FROM ingame_fav")
    except Exception:
        return {}
    out = {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "logged": len(rows), "by": {}, "first": None}
    for r in rows:
        d = out["by"].setdefault(r["series"], {"n": 0, "won": 0, "pnl": 0.0, "open": 0})
        day = str(r["logged_at"] or "")[:10]
        out["first"] = day if not out["first"] or day < out["first"] else out["first"]
        if r["result"] in ("won", "lost"):
            for x in (out, d):
                x["n"] += 1
                x["won"] += r["result"] == "won"
                x["pnl"] += r["pnl_dollars"] or 0
        elif r["result"] is None:
            out["open"] += 1
            d["open"] += 1
    return out
