"""Practice only: Pinnacle's game-winner odds next to Kalshi's prices (Nov 30).

Pinnacle is the sportsbook other bettors treat as the sharpest, and The Odds API's
free plan carries its moneylines (one extra credit per league check, asked only when
the app reads the US books anyway). Each game where Pinnacle's chance, its cut
removed, beats Kalshi's price by at least `min_ev_cents` after the fee is logged once,
at the first price the app saw, 1 share, and graded like the other practice bets.
Nothing here ever shows on Bet now. It answers one question: do Pinnacle's prices
find Kalshi game prices that win more often than they cost?
"""
from datetime import datetime, timedelta

from .fees import fee_per_contract
from .sources.odds import consensus

ODDS_SCHEMA = """CREATE TABLE IF NOT EXISTS pinnacle_odds (
  fetched_at TEXT, league TEXT, event_id TEXT, commence_time TEXT, home TEXT, away TEXT,
  home_prob REAL, away_prob REAL, books INTEGER)"""

PRACTICE_SCHEMA = """CREATE TABLE IF NOT EXISTS pinnacle_practice (
  id INTEGER PRIMARY KEY, created_at TEXT, league TEXT, ticker TEXT, event_ticker TEXT,
  market_date TEXT, label TEXT, side TEXT, prob REAL, books_prob REAL, price REAL, fee REAL,
  ev_cents REAL, result TEXT, settled_at TEXT, pnl_dollars REAL, UNIQUE (event_ticker))"""


def enabled(sc):
    return bool((sc.get("pinnacle") or {}).get("enabled"))


def credits_ok(sc, left):
    """False when the odds plan is running low, so the US books (which real picks need)
    keep their credits. An unknown balance counts as fine."""
    floor = int((sc.get("pinnacle") or {}).get("keep_credits", 100))
    try:
        return left is None or int(float(left)) >= floor
    except (TypeError, ValueError):
        return True


def save_odds(db, now_iso, league, events):
    """Pinnacle's no-vig chance for each game it priced. Returns how many games."""
    db.x(ODDS_SCHEMA)
    n = 0
    for ev in events:
        probs, books = consensus(ev, 1)
        if not probs:
            continue
        db.x("INSERT INTO pinnacle_odds VALUES (?,?,?,?,?,?,?,?,?)",
             (now_iso, league, ev.get("id"), ev.get("commence_time"), ev["home_team"], ev["away_team"],
              probs[ev["home_team"]], probs[ev["away_team"]], books))
        n += 1
    return n


def latest(db, league, since_iso):
    """Pinnacle's odds from its newest check for the league, if that check is recent enough,
    in the shape match_game reads."""
    db.x(ODDS_SCHEMA)
    rows = db.q("""SELECT * FROM pinnacle_odds WHERE league=? AND fetched_at=(
                     SELECT MAX(fetched_at) FROM pinnacle_odds WHERE league=?) AND fetched_at>=?""",
                (league, league, since_iso))
    return [{"id": r["event_id"], "commence_time": r["commence_time"], "home_team": r["home"],
             "away_team": r["away"], "_probs": {r["home"]: r["home_prob"], r["away"]: r["away_prob"]},
             "_books": r["books"], "_fetched_at": r["fetched_at"]} for r in rows]


def practice_pick(ms, mapping, pin_ev, books_ev, cfg, now, start):
    """The one bet on a game that Pinnacle's price would make, or None: Yes on whichever
    team beats Kalshi's Yes price by more after the fee, if that clears the bar."""
    sc = (cfg.get("sports") or {}).get("pinnacle") or {}
    pc = cfg.get("picks") or {}
    if start <= now + timedelta(minutes=10):
        return None
    bar = float(sc.get("min_ev_cents", 2))
    lo, hi = pc.get("min_price_cents", 3) / 100, pc.get("max_price_cents", 97) / 100
    need = int(pc.get("min_contracts_available", 20))
    rate = float(pc.get("fee_rate", 0.07))
    best = None
    for m in ms:
        price = m.get("yes_ask")
        if price is None or not lo <= price <= hi or (m.get("yes_ask_size") or 0) < need:
            continue
        team = mapping[m["label"]]
        p = pin_ev["_probs"].get(team)
        if p is None:
            continue
        fee = fee_per_contract(price, 1, rate)
        ev_c = (p - price - fee) * 100
        if ev_c >= bar and (best is None or ev_c > best["ev_cents"]):
            bp = books_ev["_probs"].get(team) if books_ev else None
            best = {"ticker": m["ticker"], "event_ticker": m["event_ticker"], "label": m["label"],
                    "side": "yes", "prob": p, "books_prob": bp, "price": price, "fee": fee, "ev_cents": ev_c}
    return best


def record(db, now_iso, league, market_date, pick):
    """Logs a game's practice bet the first time Pinnacle's price finds one. Returns 1 or 0."""
    db.x(PRACTICE_SCHEMA)
    db.x("""INSERT OR IGNORE INTO pinnacle_practice (created_at, league, ticker, event_ticker,
                  market_date, label, side, prob, books_prob, price, fee, ev_cents)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
               (now_iso, league, pick["ticker"], pick["event_ticker"], market_date, pick["label"],
                pick["side"], pick["prob"], pick["books_prob"], pick["price"], pick["fee"],
                pick["ev_cents"]))
    return int(db.q("SELECT changes() AS c")[0]["c"] or 0)


def stats(db):
    """Practice record by league: bets, wins, the win rate needed to break even (average
    price plus fee), money after fees at 1 share, first and last game day, and how many wait."""
    db.x(PRACTICE_SCHEMA)
    acc = {}
    for r in db.q("SELECT league, price, fee, result, pnl_dollars, market_date FROM pinnacle_practice"):
        d = acc.setdefault(r["league"], {"n": 0, "won": 0, "need": 0.0, "pnl": 0.0, "open": 0,
                                         "first": None, "last": None})
        if r["result"] is None:
            d["open"] += 1
            continue
        if r["result"] not in ("won", "lost"):
            continue  # settled at a set price (player out, game cancelled): not counted
        d["n"] += 1
        d["won"] += r["result"] == "won"
        d["need"] += (r["price"] or 0) + (r["fee"] or 0)
        d["pnl"] += r["pnl_dollars"] or 0
        day = r["market_date"]
        d["first"] = day if not d["first"] or day < d["first"] else d["first"]
        d["last"] = day if not d["last"] or day > d["last"] else d["last"]
    for d in acc.values():
        n = d["n"]
        d["win_rate"] = d["won"] / n if n else None
        d["break_even"] = d["need"] / n if n else None
    return acc


def days_tracked(d):
    if not d.get("first"):
        return 0
    return (datetime.fromisoformat(d["last"]) - datetime.fromisoformat(d["first"])).days + 1
