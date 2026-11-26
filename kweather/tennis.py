"""Tennis comeback test (practice only, never a pick).

The idea from the playbook: when the favorite (60% or more before the match)
loses the first set, their price drops, but favorites often come back. This
module logs a pretend bet on the favorite at that moment and grades it when
Kalshi settles the match, so the record can show whether the idea works.

It only reads: Kalshi's public match prices and ESPN's public scoreboard.
Runs are about hourly (every half hour in the evening), so the app only
catches some of the first-set drops: a set often takes 30 to 60 minutes.
"""
import re
import unicodedata

from . import tennis_elo
from .settle import pick_pnl
from .sources.kalshi import parse_market

ESPN = "https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/scoreboard"

DEFAULTS = {"enabled": True, "series": ["KXATPMATCH", "KXWTAMATCH"], "tours": ["atp", "wta"],
            "min_favorite": 0.60, "max_price": 0.95, "stake": 10}


def _cfg(cfg):
    out = dict(DEFAULTS)
    out.update((cfg or {}).get("tennis") or {})
    return out


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", " ", s).split()


def _last(name):
    w = _norm(name)
    return w[-1] if w else ""


def _name(c):
    for k in ("athlete", "roster", "team"):
        n = (c.get(k) or {}).get("displayName")
        if n:
            return n
    return None


def set_done(a, b):
    """True when a set with these game counts is over."""
    if a is None or b is None:
        return False
    hi, lo = max(a, b), min(a, b)
    return (hi >= 6 and hi - lo >= 2) or hi == 7


def espn_matches(http, tours):
    """Singles matches on ESPN: [{'state', 'players': [name, name], 'sets': [[a1, b1], ...]}]."""
    out = []
    for tour in tours:
        try:
            d = http.get_json(ESPN.format(tour=tour))
        except Exception:
            continue
        for ev in d.get("events") or []:
            for grp in ev.get("groupings") or [ev]:
                label = ((grp.get("grouping") or {}).get("displayName") or "").lower()
                if "double" in label:
                    continue
                for c in grp.get("competitions") or []:
                    cs = c.get("competitors") or []
                    if len(cs) != 2:
                        continue
                    names = [_name(x) for x in cs]
                    if not all(names):
                        continue
                    ls = [[s.get("value") for s in (x.get("linescores") or [])] for x in cs]
                    sets = [[ls[0][i], ls[1][i]] for i in range(min(len(ls[0]), len(ls[1])))]
                    state = ((c.get("status") or {}).get("type") or {}).get("state")
                    out.append({"state": state, "players": names, "sets": sets})
    return out


def find_match(players, matches):
    """The ESPN match with these two players, by last name."""
    want = {_last(p) for p in players}
    for m in matches:
        if {_last(p) for p in m["players"]} == want:
            return m
    return None


def comeback_spot(match, fav):
    """True when the favorite lost the first set and the second isn't over yet."""
    if match["state"] != "in" or not match["sets"]:
        return False
    i = 0 if _last(match["players"][0]) == _last(fav) else 1
    s1 = match["sets"][0]
    if not set_done(*s1) or s1[i] > s1[1 - i]:
        return False
    if len(match["sets"]) >= 2 and set_done(*match["sets"][1]):
        return False
    return True


def _mid(m):
    if m["yes_bid"] is None or m["yes_ask"] is None:
        return None
    return round((m["yes_bid"] + m["yes_ask"]) / 2, 3)


def run_tennis(up, now_iso):
    t = _cfg(up.cfg)
    if not t["enabled"]:
        return {"skipped": "turned off"}
    db, kalshi = up.db, up.kalshi
    markets = []
    for s in t["series"]:
        try:
            markets += [parse_market(m) for m in kalshi.open_markets(s)]
        except Exception:
            continue
    events = {}
    for m in markets:
        events.setdefault(m["event_ticker"], []).append(m)
    events = {e: ms for e, ms in events.items() if len(ms) == 2}
    matches = espn_matches(up.http, t["tours"]) if events else []
    seen = logged = gaps = 0
    ec = t.get("elo") or {}
    use_elo = bool(ec.get("enabled")) and bool(events)
    if use_elo:
        try:
            tennis_elo.refresh(up, [tennis_elo.TOURS[s] for s in t["series"] if s in tennis_elo.TOURS],
                               float(ec.get("every_hours", 24)))
        except Exception as e:
            up.problems.append(f"Tennis ratings unavailable ({str(e)[:140]})")
            use_elo = False
    for ev, ms in events.items():
        if len(ms) != 2:
            continue
        found = find_match([m["label"] for m in ms], matches)
        if not found:
            continue
        seen += 1
        if found["state"] == "pre" and use_elo:
            gaps += tennis_elo.check_gaps(up, ev, ms, ec, now_iso)
        if found["state"] == "pre":
            # Keep the latest price from before the match starts.
            for m in ms:
                p = _mid(m)
                if p is not None:
                    db.x("""INSERT INTO tennis_watch (ticker, event_ticker, player, pre_price, seen_at)
                            VALUES (?,?,?,?,?) ON CONFLICT(ticker) DO UPDATE
                            SET pre_price=excluded.pre_price, seen_at=excluded.seen_at""",
                         (m["ticker"], ev, m["label"], p, now_iso))
            continue
        for m in ms:
            w = db.q("SELECT pre_price FROM tennis_watch WHERE ticker=?", (m["ticker"],))
            if not w or (w[0]["pre_price"] or 0) < t["min_favorite"]:
                continue
            ask = m["yes_ask"]
            if ask is None or ask > t["max_price"] or not comeback_spot(found, m["label"]):
                continue
            other = next(x["label"] for x in ms if x is not m)
            s1 = found["sets"][0]
            i = 0 if _last(found["players"][0]) == _last(m["label"]) else 1
            score = f"{int(s1[i])}-{int(s1[1 - i])}"
            if db.q("SELECT 1 FROM tennis_trials WHERE ticker=?", (m["ticker"],)):
                continue
            db.x("""INSERT INTO tennis_trials
                (ticker, event_ticker, player, opponent, pre_price, price, first_set, logged_at, stake)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                 (m["ticker"], ev, m["label"], other, w[0]["pre_price"], ask, score, now_iso,
                  int(t["stake"])))
            logged += 1
    rate = float(up.cfg["picks"].get("fee_rate", 0.07))
    graded = grade_trials(db, kalshi, now_iso, rate)
    if ec.get("enabled"):
        graded += tennis_elo.grade_gaps(db, kalshi, now_iso, rate)
    return {"markets": len(markets), "matched": seen, "logged": logged, "rating_gaps": gaps, "graded": graded}


def grade_trials(db, kalshi, now_iso, rate=0.07):
    n = 0
    for r in db.q("SELECT * FROM tennis_trials WHERE result IS NULL"):
        try:
            m = parse_market(kalshi.market(r["ticker"]))
        except Exception:
            continue
        if m["result"] not in ("yes", "no"):
            continue
        won, pnl = pick_pnl("yes", r["price"], r["stake"], m["result"], rate)
        db.x("UPDATE tennis_trials SET result=?, pnl_dollars=?, settled_at=? WHERE ticker=?",
             ("won" if won else "lost", round(pnl, 2), now_iso, r["ticker"]))
        n += 1
    return n
