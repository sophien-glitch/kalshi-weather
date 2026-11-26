"""Tennis ratings check (practice only, never a pick).

Tennis Abstract publishes free Elo ratings for every ATP and WTA player, overall
and on each surface (hard, clay, grass), updated about weekly. Its author notes
the ratings miss injuries and recent news, which is often why the market
disagrees. So the app doesn't bet on these: before a match, when the ratings give
a player at least `min_gap` more than Kalshi's price, it logs a pretend bet and
grades it, to see whether the gaps mean anything. Read-only.
"""
import html
import re
from datetime import datetime, timedelta

from .settle import pick_pnl

URL = "https://tennisabstract.com/reports/{tour}_elo_ratings.html"
TOURS = {"KXATPMATCH": "atp", "KXWTAMATCH": "wta"}
SURFACE_COL = {"hard": "helo", "clay": "celo", "grass": "gelo"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tennis_elo (
  tour TEXT, norm TEXT, name TEXT, elo REAL, helo REAL, celo REAL, gelo REAL, fetched_at TEXT,
  PRIMARY KEY (tour, norm)
);
CREATE TABLE IF NOT EXISTS tennis_gaps (
  ticker TEXT PRIMARY KEY, event_ticker TEXT, player TEXT, opponent TEXT, surface TEXT,
  elo_prob REAL, price REAL, logged_at TEXT, stake INTEGER, result TEXT, pnl_dollars REAL, settled_at TEXT
);
"""

_TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")


def setup(db):
    for stmt in SCHEMA.strip().split(";"):
        if stmt.strip():
            db.x(stmt)


def norm(name):
    from .tennis import _norm
    return " ".join(_norm(name))


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse_ratings(page):
    """[(name, elo, helo, celo, gelo)] from a Tennis Abstract Elo page. Columns are
    found by their header names, so a reordered table still reads right."""
    cols, out = None, []
    for row in _TR.findall(page or ""):
        cells = [html.unescape(_TAG.sub("", c)).strip() for c in _CELL.findall(row)]
        if cols is None:
            if "Player" in cells and "Elo" in cells:
                cols = {name: cells.index(name) for name in ("Player", "Elo", "hElo", "cElo", "gElo")
                        if name in cells}
            continue
        if len(cells) <= max(cols.values()):
            continue
        name, elo = cells[cols["Player"]], _num(cells[cols["Elo"]])
        if not name or elo is None:
            continue
        get = lambda k: _num(cells[cols[k]]) if k in cols else None
        out.append((name, elo, get("hElo"), get("cElo"), get("gElo")))
    return out


def refresh(up, tours, every_hours=24):
    """Re-reads each tour's ratings at most once a day. Returns players saved."""
    setup(up.db)
    n = 0
    for tour in tours:
        r = up.db.q("SELECT MAX(fetched_at) t FROM tennis_elo WHERE tour=?", (tour,))
        try:
            fresh = r and r[0]["t"] and up.now - datetime.fromisoformat(r[0]["t"]) < timedelta(hours=every_hours)
        except (TypeError, ValueError):
            fresh = False
        if fresh:
            continue
        page = up.http.get_raw(URL.format(tour=tour))
        if isinstance(page, bytes):
            page = page.decode("utf-8", "replace")
        rows = parse_ratings(page)
        if not rows:
            raise ValueError(f"no {tour.upper()} ratings found on the page")
        up.db.x("DELETE FROM tennis_elo WHERE tour=?", (tour,))
        up.db.many("INSERT OR REPLACE INTO tennis_elo VALUES (?,?,?,?,?,?,?,?)",
                   [(tour, norm(nm), nm, e, h, c, g, up.now_iso) for nm, e, h, c, g in rows])
        n += len(rows)
    return n


def rating(db, tour, player, surface):
    """The player's rating for this surface (half overall, half surface), or None."""
    k = norm(player)
    rows = db.q("SELECT * FROM tennis_elo WHERE tour=? AND norm=?", (tour, k))
    if not rows and k:
        last = k.split()[-1]
        rows = [r for r in db.q("SELECT * FROM tennis_elo WHERE tour=?", (tour,))
                if r["norm"].split()[-1:] == [last]
                and (len(k.split()) < 2 or r["norm"][:1] == k[:1])]
        if len(rows) != 1:
            return None
    r = rows[0]
    s = r[SURFACE_COL.get(surface, "helo")]
    return r["elo"] if s is None else (r["elo"] + s) / 2


def surface_of(*texts):
    t = " ".join(x or "" for x in texts).lower()
    if "clay" in t or "roland" in t or "french open" in t:
        return "clay"
    if "grass" in t or "wimbledon" in t:
        return "grass"
    return "hard"


def win_chance(a, b):
    return 1 / (1 + 10 ** ((b - a) / 400))


def check_gaps(up, ev, ms, cfg, now_iso):
    """Before a match: logs a pretend bet when the ratings give a player at least
    min_gap more than Kalshi's price. Returns how many were logged."""
    tour = TOURS.get(ev.split("-")[0])
    if not tour or len(ms) != 2:
        return 0
    surface = surface_of(*(m.get("title") for m in ms), *(m.get("rules_primary") for m in ms))
    ra = [rating(up.db, tour, m["label"], surface) for m in ms]
    if None in ra:
        return 0
    n = 0
    for i, m in enumerate(ms):
        p = win_chance(ra[i], ra[1 - i])
        ask = m["yes_ask"]
        if ask is None or not (0.05 <= ask <= 0.95) or p - ask < float(cfg.get("min_gap", 0.15)):
            continue
        before = up.db.conn.total_changes
        up.db.x("""INSERT OR IGNORE INTO tennis_gaps
                   (ticker, event_ticker, player, opponent, surface, elo_prob, price, logged_at, stake)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (m["ticker"], ev, m["label"], ms[1 - i]["label"], surface, round(p, 3), ask, now_iso,
                 int(cfg.get("stake", 10))))
        n += up.db.conn.total_changes - before
    return n


def grade_gaps(db, kalshi, now_iso, rate=0.07):
    from .sources.kalshi import parse_market
    setup(db)
    n = 0
    for r in db.q("SELECT * FROM tennis_gaps WHERE result IS NULL"):
        try:
            m = parse_market(kalshi.market(r["ticker"]))
        except Exception:
            continue
        if m["result"] not in ("yes", "no"):
            continue
        won, pnl = pick_pnl("yes", r["price"], r["stake"], m["result"], rate)
        db.x("UPDATE tennis_gaps SET result=?, pnl_dollars=?, settled_at=? WHERE ticker=?",
             ("won" if won else "lost", round(pnl, 2), now_iso, r["ticker"]))
        n += 1
    return n
