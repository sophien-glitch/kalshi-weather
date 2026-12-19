"""Practice only (Dec 19, her "Both"): basketball second halves when ESPN's chance beats the price.

A look back over Nov 25 to Dec 19 (Kalshi's saved in-game prices next to ESPN's live win chance
for the same moment) found ESPN about even with Kalshi overall: 322 games, +$1.44 at 1 share
after fees. Second-half moments came out +$3.90 on 112, but that slice was found after the fact,
so this tests it going forward from Dec 19 on every live NBA and college basketball game.

Each update, for a game in its second half (NBA and women's college: 3rd quarter on, men's
college: 2nd half on, overtime included), the app reads ESPN's live win chance, then Kalshi's
price for that team right after. The first time ESPN's chance is at least 5 points above the
cost of a share, Kalshi's fee included, it logs 1 share at that price. Kalshi's result grades it
after the fee. Nothing goes on Bet now and nothing is ordered: the app stays read-only.
"""
from datetime import timedelta

from .fees import taker_fee_total

SCHEMA = """CREATE TABLE IF NOT EXISTS ingame_half (
  id INTEGER PRIMARY KEY, ticker TEXT UNIQUE, side TEXT, series TEXT, label TEXT, game_id TEXT,
  market_date TEXT, logged_at TEXT, period INTEGER, clock TEXT, espn_chance REAL, price REAL, fee REAL,
  result TEXT, settled_at TEXT, pnl_dollars REAL)"""

SERIES = ("KXNBAGAME", "KXNCAAMBGAME", "KXNCAAWBGAME")
# First period of the second half: NBA and women's college play quarters, men's college halves.
HALF_FROM = {"KXNBAGAME": 3, "KXNCAAMBGAME": 2, "KXNCAAWBGAME": 3}
EDGE = 0.05                  # ESPN's chance at least 5 points above price + fee
MAX_GAMES = 40               # ESPN game reads per update (busy college Saturdays)
SINCE = "2026-12-19"
VERDICT = "Jan 9"            # 3 weeks from Dec 19
NAME = "Basketball second halves when ESPN's chance beats the price"


def settings(cfg):
    return ((cfg or {}).get("picks") or {}).get("ingame_half") or {}


def second_half(series, period):
    try:
        return int(period or 0) >= HALF_FROM[series]
    except (KeyError, TypeError, ValueError):
        return False


def record(up):
    """Logs each basketball game-winner market the first second-half moment ESPN's live chance
    is 5+ points above Kalshi's price after the fee. Returns counts for the run log."""
    from .gameday import find_game, parse_bet
    from .ingame import live_state
    from .ingame_fav import _boards
    from .sources import espn
    from .sports import EASTERN
    db = up.db
    db.x(SCHEMA)
    st = settings(up.cfg)
    if st.get("enabled") is False:
        return {"off": 1}
    since = (up.now - timedelta(minutes=30)).isoformat(timespec="seconds")
    marks = ",".join("?" * len(SERIES))
    rows = db.q(f"""SELECT ticker, label, yes_ask, market_date, MAX(fetched_at) AS at FROM market_snapshots
                    WHERE category='sports' AND series IN ({marks}) AND fetched_at >= ?
                    GROUP BY ticker""", SERIES + (since,))
    have = {r["ticker"] for r in db.q("SELECT ticker FROM ingame_half")}
    today = up.now.astimezone(EASTERN).date()
    max_games = int(st.get("max_games") or MAX_GAMES)
    cache, sums, cands = {}, {}, []
    for r in rows:
        if r["ticker"] in have:
            continue
        series = r["ticker"].split("-")[0]
        info = parse_bet(r["ticker"], r["label"])
        if not info or info.get("kind") != "winner" or info.get("date") not in (today, today - timedelta(days=1)):
            continue
        games, live, clock = _boards(up, info["sport"], info["date"], cache)
        g, mine = find_game(info, games)
        if not g or mine is None or g["id"] not in live:
            continue
        period, shown = clock.get(g["id"], (None, None))
        if not second_half(series, period):
            continue
        key = f"{info['sport']}|{g['id']}"
        if key not in sums:
            if len(sums) >= max_games:
                continue
            try:
                sums[key] = live_state(espn.summary(up.http, info["sport"], g["id"]))
            except Exception as ex:
                up.problems.append(f"Second-half practice: ESPN game {g['id']} unavailable ({str(ex)[:80]})")
                sums[key] = None
        ls = sums[key]
        if not ls or ls.get("state") != "in" or ls.get("wp") is None or not second_half(series, ls.get("period")):
            continue
        chance = ls["wp"] if mine == "home" else 1 - ls["wp"]
        cands.append((r, series, g["id"], ls.get("period"), shown, float(chance)))
    if not cands:
        return {"games": len(sums), "logged": 0}
    # Kalshi's price read right after ESPN's chance, so the two belong to the same moment.
    fresh = {}
    try:
        from .sources.kalshi import parse_market
        fresh = {t: parse_market(m).get("yes_ask") for t, m in
                 up.kalshi.markets_by_ticker([c[0]["ticker"] for c in cands]).items()}
    except Exception as ex:
        up.problems.append(f"Second-half practice: Kalshi prices unavailable ({str(ex)[:80]})")
    stamp = up.now.isoformat(timespec="seconds")
    logged = 0
    for r, series, gid, period, shown, chance in cands:
        ask = fresh.get(r["ticker"])
        if ask is None:
            continue
        price = round(float(ask), 2)
        if not (0.03 <= price <= 0.97):
            continue
        fee = taker_fee_total(price, 1)
        if chance - price - fee < EDGE:
            continue
        db.x("""INSERT OR IGNORE INTO ingame_half (ticker, side, series, label, game_id, market_date, logged_at,
                period, clock, espn_chance, price, fee) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
             (r["ticker"], "yes", series, r["label"], gid, str(r["market_date"])[:10], stamp, period, shown,
              round(chance, 4), price, round(fee, 4)))
        logged += 1
    db.commit()
    return {"games": len(sums), "checked": len(cands), "logged": logged}


def stats(db):
    """1 share each, after Kalshi's fee: finished, won, money, still waiting, by league too."""
    try:
        db.x(SCHEMA)
        rows = db.q("SELECT * FROM ingame_half")
    except Exception:
        return {}
    out = {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "logged": len(rows), "by": {}, "first": None,
           "espn_exp": 0.0, "price_exp": 0.0}
    for r in rows:
        d = out["by"].setdefault(r["series"], {"n": 0, "won": 0, "pnl": 0.0, "open": 0})
        day = str(r["logged_at"] or "")[:10]
        out["first"] = day if not out["first"] or day < out["first"] else out["first"]
        if r["result"] in ("won", "lost"):
            for x in (out, d):
                x["n"] += 1
                x["won"] += r["result"] == "won"
                x["pnl"] += r["pnl_dollars"] or 0
            out["espn_exp"] += r["espn_chance"] or 0
            out["price_exp"] += r["price"] or 0
        elif r["result"] is None:
            out["open"] += 1
            d["open"] += 1
    return out
