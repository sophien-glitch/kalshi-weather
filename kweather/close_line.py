"""NBA points Yes lines close to the player's recent average (Dec 19, her yes to 1 and 2).

Her Dec 19 bench-player question led to a study of every finished NBA points Yes pick since
Nov 20 (1 share each, after Kalshi's fee). Bench players were not behind, but picks whose line
sat close to what the player has been scoring were: when the player's average over the last 10
games was under 1.3 times the line (say, averaging 12 points for a 10+ line), 58 picks won 28
where the app expected 36, -$4.44 (-7.6c a share); on Bet now over the last 3 weeks, 27 picks,
-$2.08. Every other points Yes pick was ahead.

That is under her 100-pick bar, so the kind stays on Bet now, but these picks count as a
warning: 1 share instead of the 2 an Ahead points Yes pick gets, and a "Close to average" flag.
Record gets its own row for them, counted from Nov 20, judged at 100 finished picks.

The average comes from the box scores the app already saves (player_games): the player's last
10 games played before the pick's game day. Fewer than 3 games known means no call.
Read-only: nothing is ordered.
"""
import json
import re

SINCE = "2026-11-20"
NAME = "NBA points Yes close to the player's average"


def settings(cfg):
    s = ((cfg or {}).get("picks") or {}).get("close_line") or {}
    return {"enabled": s.get("enabled", True) is not False, "ratio": float(s.get("ratio", 1.3)),
            "games": int(s.get("games", 10)), "series": tuple(s.get("series") or ("KXNBAPTS",)),
            "practice_from": s.get("practice_from")}


AVG = re.compile(r"Last (\d+) games: [\d.]+\+ in \d+ of \d+, averaging ([\d.]+)")


def practice_close(row, cfg):
    """Dec 21 (her "3) yes": far behind, so practice now): True for a points Yes pick first logged from
    close_line.practice_from on whose reason gives the player's recent average under `ratio` times the
    line. Picks logged before then keep counting as they were shown (Bet now, 1 share, flagged)."""
    s = settings(cfg)
    if not s["practice_from"] or not applies(row, cfg):
        return False
    keys = row.keys() if hasattr(row, "keys") else []
    when = (row["created_at"] if "created_at" in keys else None) or (row["logged_at"] if "logged_at" in keys else None)
    if when and str(when) < str(s["practice_from"]):
        return False
    m = AVG.search(str(row["reason"] if "reason" in keys else "") or "")
    line = _line(row["ticker"])
    if not m or not line or int(m.group(1)) < 3:
        return False
    return float(m.group(2)) / line < s["ratio"]


def _line(ticker):
    try:
        return float(str(ticker or "").rsplit("-", 1)[-1])
    except ValueError:
        return None


def applies(row, cfg):
    """True for a points Yes pick in one of the covered series."""
    s = settings(cfg)
    keys = row.keys() if hasattr(row, "keys") else []
    series = str(row["ticker"] or "").split("-")[0]
    return (s["enabled"] and "category" in keys and row["category"] == "props" and row["side"] == "yes"
            and series in s["series"])


def average_ratio(db, row, cfg, cache=None):
    """The player's average points over the last `games` games played before the pick's day, divided by
    the line; None when the player, the line or at least 3 games aren't known."""
    from .gameday import _label_player
    from .sources.sgo import norm_name
    s = settings(cfg)
    line = _line(row["ticker"])
    norm = norm_name(_label_player(row["label"]))
    if not line or not norm:
        return None
    day = str(row["market_date"] or "")[:10]
    key = (norm, day)
    if cache is not None and key in cache:
        games = cache[key]
    else:
        rows = db.q("""SELECT game_date, stats FROM player_games WHERE league='NBA' AND norm=? AND played=1
                       AND substr(game_date, 1, 10) < ? ORDER BY game_date DESC LIMIT ?""", (norm, day, s["games"]))
        games = []
        for g in rows:
            try:
                games.append(float(json.loads(g["stats"] or "{}").get("points")))
            except (TypeError, ValueError):
                pass
        if cache is not None:
            cache[key] = games
    if len(games) < 3:
        return None
    return sum(games) / len(games) / line


def is_close(db, row, cfg, cache=None):
    if not applies(row, cfg):
        return False
    r = average_ratio(db, row, cfg, cache)
    return r is not None and r < settings(cfg)["ratio"]


def close_keys(db, rows, cfg):
    """{(ticker, side)} of the rows whose line is close to the player's average."""
    cache, out = {}, set()
    for r in rows or []:
        try:
            if is_close(db, r, cfg, cache):
                out.add((r["ticker"], r["side"]))
        except Exception:
            continue
    return out


def stats(db, cfg):
    """Every logged points Yes pick since Nov 20 whose line was close to the player's average,
    1 share each after Kalshi's fee: finished, won, expected wins, money, still waiting."""
    out = {"n": 0, "won": 0, "exp": 0.0, "pnl": 0.0, "open": 0, "logged": 0}
    s = settings(cfg)
    rows = db.q(f"""SELECT * FROM picks WHERE category='props' AND side='yes' AND market_date >= ?
                    AND ({' OR '.join('ticker LIKE ?' for _ in s['series'])})""",
                (SINCE, *[x + "-%" for x in s["series"]]))
    cache = {}
    for r in rows:
        if not is_close(db, r, cfg, cache):
            continue
        out["logged"] += 1
        if r["result"] in ("won", "lost"):
            out["n"] += 1
            out["won"] += r["result"] == "won"
            out["exp"] += r["prob"] or 0
            out["pnl"] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)
        elif not r["result"]:
            out["open"] += 1
    out["pnl"], out["exp"] = round(out["pnl"], 2), round(out["exp"], 1)
    return out
