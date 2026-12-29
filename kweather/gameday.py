"""Game day: your open bets, matched to the games they're on.

Each run matches the sports bets in your Kalshi account (and the legs of your
combos) to ESPN's scoreboard, so the page can ask for live scores and player
stats for just those games. Weather bets get their city's station, so the page
can read the high so far. The live part happens in the page, through
/api/gameday, every 30 seconds while it's open. Read-only: nothing here can
place, change or cancel a bet.
"""
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from .fees import taker_fee_total
from .kinds import SPORTS_STARTS, is_combo_ticker, same_market, series_of
from .sources import espn
from .sports import EASTERN, _norm, game_date, team_matches

SCHEMA = """
CREATE TABLE IF NOT EXISTS gameday (built_at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS combo_legs (
  combo TEXT, leg TEXT, side TEXT, event_ticker TEXT, title TEXT, seen_at TEXT,
  PRIMARY KEY (combo, leg)
);
"""

# Kalshi game-winner series -> (ESPN sport path, ESPN group or None, league name for people).
GAME_SERIES = {
    "KXNBAGAME": ("basketball/nba", None, "NBA"),
    "KXNFLGAME": ("football/nfl", None, "NFL"),
    "KXNHLGAME": ("hockey/nhl", None, "NHL"),
    "KXNCAAFGAME": ("football/college-football", "80", "College football"),
    "KXNCAAMBGAME": ("basketball/mens-college-basketball", "50", "Men's college bball"),
    "KXNCAAWBGAME": ("basketball/womens-college-basketball", "50", "Women's college bball"),
}
# Kalshi player-prop series -> (ESPN sport path, stat, league name).
PROP_SERIES = {
    "KXNBAPTS": ("basketball/nba", "points", "NBA"),
    "KXNBAREB": ("basketball/nba", "rebounds", "NBA"),
    "KXNBAAST": ("basketball/nba", "assists", "NBA"),
    "KXNBA3PT": ("basketball/nba", "threes", "NBA"),
    "KXNFLPASSYDS": ("football/nfl", "passing_yards", "NFL"),
    "KXNFLRSHYDS": ("football/nfl", "rushing_yards", "NFL"),
    "KXNFLRECYDS": ("football/nfl", "receiving_yards", "NFL"),
    "KXNFLREC": ("football/nfl", "receptions", "NFL"),
}
GROUPS = {s: g for s, g, _ in GAME_SERIES.values()}
LEAGUE_NAME = {s: n for s, _, n in GAME_SERIES.values()}
STAT_WORDS = {"points": "points", "rebounds": "rebounds", "assists": "assists", "threes": "threes",
              "passing_yards": "passing yards", "rushing_yards": "rushing yards",
              "receiving_yards": "receiving yards", "receptions": "catches"}
# Kalshi's team codes where ESPN uses another one.
ALIASES = {"WAS": {"WSH"}, "WSH": {"WAS"}, "GSW": {"GS"}, "GS": {"GSW"}, "NYK": {"NY"}, "NY": {"NYK"},
           "SAS": {"SA"}, "SA": {"SAS"}, "NOP": {"NO"}, "NO": {"NOP"}, "UTA": {"UTAH"}, "UTAH": {"UTA"},
           "JAC": {"JAX"}, "JAX": {"JAC"}, "LA": {"LAR"}, "LAR": {"LA"}, "PHO": {"PHX"}, "PHX": {"PHO"},
           "BRK": {"BKN"}, "BKN": {"BRK"}, "CHO": {"CHA"}, "CHA": {"CHO"}}
EVENT_RE = re.compile(r"^\d{2}[A-Z]{3}\d{2}(?:\d{4})?([A-Z0-9]+)$")


def setup(db):
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            db.x(stmt)


def name_key(s):
    """'Moussa Diabaté' and 'Moussa Diabate' -> 'moussa diabate'; drops Jr., III and dots."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    return " ".join(w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def prop_line(ticker):
    """KXNBAPTS-26NOV28BKNCHA-CHACWHITE3-25 -> 25.0 (the bet is on 25 or more)."""
    tail = (ticker or "").rsplit("-", 1)[-1]
    try:
        return float(tail)
    except ValueError:
        return None


def _label_player(label):
    """'Jalen Brunson: 20+' -> 'Jalen Brunson'. A waiting order's title can carry the label in
    brackets at the end. Dec 18 fix: an app pick's label, 'Norman Powell (Chicago) 10+ points,
    Chicago at San Antonio, Fri 8:00 PM ET', gave 'Norman Powell (Chicago) 10+ points, ... Fri 8'
    (the text before the time's colon), so app prop picks never matched a player in a live game."""
    label = (label or "").strip()
    m = re.search(r"\(([^()]*:[^()]*)\)\s*$", label)
    if m:
        label = m.group(1)
    m = re.match(r"([^:(),]+?):\s*\d", label)
    if m:
        return m.group(1).strip()
    m = re.match(r"([^:(),]+?)(?: \([^()]*\))? \d+(?:\.\d+)?\+ ", label)
    if m:
        return m.group(1).strip()
    return label.split(":")[0].strip() if ":" in label else ""


def _ticker_player(part, codes):
    """'NERSTEVENSON38' in game 'MINNE' -> 'R Stevenson': the team code comes off the front and the
    number off the end, leaving the first initial and last name. Game day matches players on
    first initial and last name, so that's enough."""
    core = re.sub(r"\d+$", "", part or "").upper()
    for n in (4, 3, 2):
        tc = core[:n]
        rest = core[n:]
        if len(rest) >= 3 and codes and (codes.startswith(tc) or codes.endswith(tc)):
            return rest[0] + " " + rest[1:].capitalize()
    return ""


def parse_bet(ticker, label):
    """What a sports ticker is about: {kind, sport, league, date, codes, team|player, stat, line}, or None.
    A bet on Kalshi's twin listing (KXNBAPTSPROT-...) reads as the same market (Dec 10)."""
    ticker = same_market(ticker)
    s = series_of(ticker)
    parts = (ticker or "").split("-")
    if len(parts) < 3:
        return None
    m = EVENT_RE.match(parts[1])
    d = game_date(f"{s}-{parts[1]}")
    if s in GAME_SERIES:
        sport, _, league = GAME_SERIES[s]
        return {"kind": "winner", "sport": sport, "league": league, "date": d,
                "codes": m.group(1) if m else "", "team": (label or "").strip(), "code": parts[2]}
    if s in PROP_SERIES:
        sport, stat, league = PROP_SERIES[s]
        codes = m.group(1) if m else ""
        player = _label_player(label) or _ticker_player(parts[2], codes)
        line = prop_line(ticker)
        if not player or line is None:
            return None
        return {"kind": "prop", "sport": sport, "league": league, "date": d,
                "codes": m.group(1) if m else "", "player": player, "stat": stat, "line": line}
    return None


def _codes(c):
    return {c} | ALIASES.get(c, set())


def codes_match(codes, away, home):
    """Kalshi's event code is the away team's code then the home team's: 'BKNCHA'."""
    if not codes or not away or not home:
        return False
    return any(a + h == codes for a in _codes(away.upper()) for h in _codes(home.upper()))


def board_games(board):
    """ESPN scoreboard -> [{id, start, home{...}, away{...}}]."""
    out = []
    for e in board.get("events") or []:
        comp = (e.get("competitions") or [{}])[0]
        g = {"id": str(e.get("id") or ""), "start": e.get("date")}
        for c in comp.get("competitors") or []:
            t = c.get("team") or {}
            g[c.get("homeAway")] = {"id": str(t.get("id") or c.get("id") or ""), "abbr": t.get("abbreviation") or "",
                                    "name": t.get("displayName") or "", "short": t.get("shortDisplayName") or "",
                                    "loc": t.get("location") or ""}
        if g["id"] and g.get("home") and g.get("away"):
            out.append(g)
    return out


def _team_is(label, t):
    if not label or not t:
        return False
    names = [t.get("name"), t.get("short"), t.get("loc")]
    return any(n and (_norm(label) == _norm(n) or team_matches(label, n)) for n in names)


def find_game(info, games, player_team=None):
    """The one ESPN game a bet is on, and for a game-winner bet which team is yours."""
    hits = [g for g in games if codes_match(info["codes"], g["away"]["abbr"], g["home"]["abbr"])]
    if len(hits) != 1 and info["kind"] == "winner":
        hits = [g for g in games if _team_is(info["team"], g["home"]) or _team_is(info["team"], g["away"])]
    if len(hits) != 1 and info["kind"] == "prop" and player_team:
        hits = [g for g in games if _team_is(player_team, g["home"]) or _team_is(player_team, g["away"])]
    if len(hits) != 1:
        return None, None
    g = hits[0]
    if info["kind"] != "winner":
        return g, None
    code = (info.get("code") or "").upper()
    for side in ("home", "away"):
        if code and code in _codes(g[side]["abbr"].upper()):
            return g, side
    mine = [s for s in ("home", "away") if _team_is(info["team"], g[s])]
    return (g, mine[0]) if len(mine) == 1 else (None, None)


def _player_team(db, league, player):
    """The player's team from the box scores the app keeps, or None."""
    try:
        from .sources.sgo import norm_name
        r = db.q("""SELECT team_name FROM player_games WHERE league=? AND norm=?
                    ORDER BY game_date DESC LIMIT 1""", (league, norm_name(player)))
    except Exception:
        return None
    return r[0]["team_name"] if r else None


def recent_average(db, league, player, stat, before, games=10, least=5):
    """Dec 19 (her yes): the player's average for this stat over the last `games` games played before
    `before`, from the app's box scores; None with fewer than `least` games. Game day's pace and the
    in-game practice chance use it in place of the line (a slow start isn't a lost bet)."""
    try:
        from .sources.sgo import norm_name
        rows = db.q("""SELECT stats FROM player_games WHERE league=? AND norm=? AND played=1
                       AND substr(game_date, 1, 10) < ? ORDER BY game_date DESC LIMIT ?""",
                    (league, norm_name(player), str(before)[:10], games))
    except Exception:
        return None
    vals = []
    for r in rows:
        try:
            v = json.loads(r["stats"] or "{}").get(stat)
            if v is not None:
                vals.append(float(v))
        except (TypeError, ValueError):
            pass
    return round(sum(vals) / len(vals), 1) if len(vals) >= least else None


def _open_bets(db):
    """Your open bets by (ticker, side): contracts held, average price, and buy orders waiting."""
    out = {}
    try:
        rows = db.q("""SELECT ticker, side, label, price, contracts, status, followed_pick, fees FROM bet_results
                       WHERE status IN ('open','waiting','partial') AND ticker IS NOT NULL
                       AND side IN ('yes','no')""")
    except Exception:
        rows = []
    for r in rows:
        b = out.setdefault((r["ticker"], r["side"]), {"tk": r["ticker"], "side": r["side"], "label": r["label"] or "",
                                                     "n": 0.0, "cost": 0.0, "wait": 0.0, "pick": 0})
        n = float(r["contracts"] or 0)
        b["n"] += n
        b["cost"] += n * float(r["price"] or 0)
        # Dec 14 (on her yes): the fee paid on the buy, so the gain here matches My bets.
        f = r["fees"] if r["fees"] is not None else (taker_fee_total(float(r["price"]), max(1, int(round(n))))
                                                      if r["price"] is not None and n else 0)
        b["fees"] = b.get("fees", 0.0) + float(f or 0)
        b["pick"] = max(b["pick"], int(r["followed_pick"] or 0))
    try:
        orders = db.q("""SELECT ticker, title, side, price, remaining FROM waiting_orders
                         WHERE action='buy' AND ticker IS NOT NULL AND side IN ('yes','no')""")
    except Exception:
        orders = []
    for r in orders:
        b = out.setdefault((r["ticker"], r["side"]), {"tk": r["ticker"], "side": r["side"], "label": "",
                                                     "n": 0.0, "cost": 0.0, "wait": 0.0, "pick": 0})
        b["wait"] += float(r["remaining"] or 0)
        b.setdefault("title", r["title"] or "")
    for b in out.values():
        if not b["label"]:
            try:
                m = db.q("SELECT label FROM bet_markets WHERE ticker=?", (b["tk"],))
            except Exception:
                m = []
            b["label"] = (m[0]["label"] if m else "") or _label_player(b.get("title")) and b.get("title") or ""
        b.pop("title", None)
        b["paid"] = round(b["cost"] / b["n"], 4) if b["n"] else None
        b["bfee"] = round(b.pop("fees", 0.0) / b["n"], 4) if b["n"] else 0
        b["n"] = round(b["n"], 2)
        b["wait"] = round(b["wait"], 2)
    return out


def save_combo_legs(db, combos, legs_by_ticker, now_iso):
    """Remembers the legs of your open combos, so Game day can follow each one."""
    setup(db)
    rows = []
    for t, m in combos.items():
        if not m.get("_mine"):
            continue
        for l in m.get("legs") or []:
            lm = legs_by_ticker.get(l["market_ticker"]) or {}
            rows.append((t, l["market_ticker"], l.get("side") or "yes", l.get("event_ticker") or "",
                         lm.get("label") or "", now_iso))
    if rows:
        db.many("INSERT OR REPLACE INTO combo_legs VALUES (?,?,?,?,?,?)", rows)
    return len(rows)


def _leg_labels(db, combo):
    """'yes Paul Reed: 6+,yes AJ Dybantsa: 6+' (the combo's own title) -> ['Paul Reed: 6+', ...]."""
    r = db.q("SELECT label FROM bet_markets WHERE ticker=?", (combo,))
    if not r or not r[0]["label"]:
        return []
    return [re.sub(r"^(yes|no)\s+", "", p.strip(), flags=re.I) for p in r[0]["label"].split(",")]


def _weather(up, bet):
    """A weather bet's city, station and line, with the high so far and the forecast."""
    s = series_of(bet["tk"])
    city = next((c for c in up.cfg.get("cities") or [] if c.get("series", "").upper() == s), None)
    if not city:
        return None
    m = up.db.q("SELECT strike_type, floor, cap, market_date, label FROM bet_markets WHERE ticker=?", (bet["tk"],))
    if not m:
        return None
    m = m[0]
    from .pipeline import city_today, lst_midnight_utc
    today = city_today(city, up.now)
    if m["market_date"] and m["market_date"] != today.isoformat():
        return None  # only today's high is followed live
    return {"city": city["name"], "station": city["station"], "station_name": city.get("station_name") or "",
            "since": lst_midnight_utc(city, today).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "offset": city.get("utc_offset_standard", -5),
            "strike": m["strike_type"], "floor": m["floor"], "cap": m["cap"], "label": m["label"] or bet["label"],
            "high": up.obs_max(city, today), "forecast": up.nws_high(city, today)}


def _looks_sports(ticker):
    s = series_of(same_market(ticker))
    return s in GAME_SERIES or s in PROP_SERIES or s.startswith(SPORTS_STARTS)


def refresh(up):
    """Matches your open bets to games and saves what the page needs. Returns counts."""
    db = up.db
    setup(db)
    bets = _open_bets(db)
    today = up.now.astimezone(EASTERN).date()
    near = {today - timedelta(days=1), today, today + timedelta(days=1)}
    items, weather, unmatched = [], [], []
    combos = []
    for b in bets.values():
        t = b["tk"]
        if is_combo_ticker(t):
            legs = db.q("SELECT leg, side, title FROM combo_legs WHERE combo=? ORDER BY rowid", (t,))
            labels = _leg_labels(db, t)
            parsed = []
            for i, l in enumerate(legs):
                lab = l["title"] or (labels[i] if i < len(labels) else "")
                parsed.append({"tk": l["leg"], "side": l["side"], "label": lab, "info": parse_bet(l["leg"], lab)})
            combos.append((b, parsed))
            continue
        if any(series_of(t) == (c.get("series") or "").upper() for c in up.cfg.get("cities") or []):
            w = _weather(up, b)
            if w:
                weather.append(dict(b, **w))
            continue
        info = parse_bet(t, b["label"])
        if info:
            items.append((b, info))
        elif _looks_sports(t):
            # A sports bet the app can't read yet: list it under "couldn't match" so it never
            # drops off silently (Dec 10: twin listings were vanishing).
            d = game_date(f"{series_of(t)}-{(t.split('-') + [''])[1]}")
            if d is None or d >= today - timedelta(days=1):
                unmatched.append({"tk": t, "side": b["side"], "label": b["label"], "kind": "other"})
    need = {}
    for b, info in items + [(l, l["info"]) for _, legs in combos for l in legs if l["info"]]:
        if info["date"] in near:
            need.setdefault((info["sport"], info["date"]), []).append(info)
    # Dec 15 (on her yes): today's games and players the app priced this run, so a bet placed
    # between updates shows on Game day as soon as My bets sees it (the page matches it here).
    live_new = (up.cfg.get("game_day") or {}).get("new_bets_live", True)
    cat_rows = _catalog_markets(db, today) if live_new else []
    for _tk, info in cat_rows:
        need.setdefault((info["sport"], info["date"]), [])
    try:  # Dec 28: Watchlist / Practice games too (only when strict Bet now is on)
        from .betnow import strict
        if strict(up.cfg):
            for p in db.q("""SELECT ticker, label FROM picks WHERE result IS NULL AND tier='smaller'
                             AND category IN ('props','sports')"""):
                wi = parse_bet(p["ticker"], p["label"] or "")
                if wi and wi["date"] == today:
                    need.setdefault((wi["sport"], wi["date"]), [])
    except Exception:
        pass
    boards = {}
    for (sport, d) in need:
        try:
            params = {"dates": d.strftime("%Y%m%d"), "limit": 400}
            if GROUPS.get(sport):
                params["groups"] = GROUPS[sport]
            boards[(sport, d)] = board_games(espn.scoreboard(up.http, sport, **params))
        except Exception as e:
            up.problems.append(f"Game day: ESPN's {LEAGUE_NAME.get(sport, sport)} games unavailable ({str(e)[:100]})")
            boards[(sport, d)] = []
    games = {}

    def place(info, into=None):
        into = games if into is None else into
        if info["date"] not in near:
            return None, None
        pt = _player_team(db, info["league"], info["player"]) if info["kind"] == "prop" else None
        g, side = find_game(info, boards.get((info["sport"], info["date"])) or [], pt)
        if not g:
            return None, None
        if info["kind"] == "prop":
            sides = [x for x in ("home", "away") if _team_is(pt, g[x])]
            side = sides[0] if len(sides) == 1 else None
        key = f"{info['sport']}|{g['id']}"
        into.setdefault(key, {"key": key, "sport": info["sport"], "id": g["id"], "start": g["start"],
                               "date": info["date"].strftime("%Y%m%d"),
                               "league": LEAGUE_NAME.get(info["sport"], info["league"]),
                               "home": g["home"], "away": g["away"]})
        return key, side

    def bet_row(b, info, key, side):
        r = {"tk": b["tk"], "side": b["side"], "n": b.get("n", 0), "paid": b.get("paid"), "wait": b.get("wait", 0),
             # Dec 15: the buy fee too, so Game day's "if sold" matches My bets (it showed -$0.19 for
             # Xavier where My bets' math, with the 2c buy fee, gives -$0.21 at the same 45c price).
             "bfee": b.get("bfee", 0), "pick": b.get("pick", 0), "label": b.get("label") or "",
             "kind": info["kind"] if info else "other",
             "game": key}
        if info and info["kind"] == "winner":
            r.update(team=info["team"], mine=side)
        elif info and info["kind"] == "prop":
            r.update(player=info["player"], stat=info["stat"], stat_words=STAT_WORDS.get(info["stat"], info["stat"]),
                     line=info["line"], mine=side,
                     avg=recent_average(up.db, info["league"], info["player"], info["stat"], info["date"] or today))
        return r

    out_bets = []
    for b, info in items:
        if info["date"] and info["date"] < today - timedelta(days=1):
            continue
        key, side = place(info)
        row = bet_row(b, info, key, side)
        if key:
            out_bets.append(row)
        elif info["date"] in near:
            unmatched.append(row)
    out_combos = []
    for b, legs in combos:
        rows = []
        for l in legs:
            key, side = place(l["info"]) if l["info"] else (None, None)
            rows.append(bet_row(dict(l, n=0, paid=None), l["info"], key, side))
        out_combos.append({"tk": b["tk"], "side": b["side"], "n": b["n"], "paid": b["paid"], "wait": b["wait"],
                           "label": b["label"], "legs": rows})
    data = {"built_at": up.now_iso, "games": list(games.values()), "bets": out_bets, "combos": out_combos,
            "weather": weather, "unmatched": unmatched, "prices": price_trail(db, [b["tk"] for b in out_bets], up.now)}
    try:
        from .betnow import strict
        if strict(up.cfg):
            # Dec 28 (her yes): Watchlist / Practice, its own list and its own games, so nothing in it
            # reaches the bets above, their counts or totals.
            wgames = {}
            data["watch"] = watch_rows(db, up.cfg, today, bets, place, bet_row, wgames, up.now)
            data["wgames"] = [g for k, g in wgames.items() if k not in games]
    except Exception as e:  # the Watchlist never stops Game day from building
        up.problems.append(f"Game day: couldn't list Watchlist picks ({str(e)[:100]})")
    try:
        if live_new:
            data["cat"] = _catalog(cat_rows, place, games)
    except Exception as e:  # the catalog never stops Game day from building
        up.problems.append(f"Game day: couldn't list today's games for new bets ({str(e)[:100]})")
    db.x("DELETE FROM gameday")
    db.x("INSERT INTO gameday VALUES (?,?)", (up.now_iso, json.dumps(data, default=str)))
    db.commit()
    return {"games": len(games), "bets": len(out_bets), "combos": len(out_combos), "weather": len(weather),
            "unmatched": len(unmatched)}


WATCH_SCHEMA = """CREATE TABLE IF NOT EXISTS watch_shown (
  ticker TEXT, side TEXT, first_at TEXT, off_at TEXT, off_why TEXT, PRIMARY KEY (ticker, side))"""


def _off_words(db, p):
    """Why a Watchlist pick is off the list now, in a few words, from the newest evaluation."""
    try:
        r = db.q("""SELECT price, ev_cents, skip_reason, contracts_available FROM evaluations
                    WHERE ticker=? AND side=? ORDER BY run_id DESC LIMIT 1""", (p["ticker"], p["side"]))
    except Exception:
        r = []
    if not r:
        return "price or odds changed"
    e = r[0]
    c = round(float(e["price"]) * 100) if e["price"] is not None else None
    why = str(e["skip_reason"] or "")
    m = re.search(r"only (\d+) shares", why)
    if m and c is not None:
        return f"only {m.group(1)} share{'' if m.group(1) == '1' else 's'} for sale at {c}¢"
    if c is not None and e["ev_cents"] is not None:
        ev = float(e["ev_cents"])
        return f"price now {c}¢, no gain left" if ev <= 0 else f"price now {c}¢, about {ev:.1f}¢ a share"
    return "price or odds changed"


def watch_rows(db, cfg, today, bets, place, bet_row, into, now=None):
    """Dec 28 (her yes): today's open small picks that strict Bet now keeps off, for Game day's
    Watchlist / Practice section. Practice-only kinds stay off it, and a pick you hold leaves it
    (it shows once, with your bets). Each row is 1 share at the price when it was first shown.
    Dec 28 evening (her yes to "all 3 fixes"): once shown here, a pick stays until its game ends
    and settles, even when its price or odds move; one line says what moved and when. Picks that
    were never shown here (they left Bet now before 1:45 PM ET) don't come back."""
    from .betnow import off_bet_now
    from .closing import practice_only
    try:
        rows = db.q("""SELECT * FROM picks WHERE result IS NULL AND tier='smaller'
                       AND category IN ('props','sports') ORDER BY created_at""")
        db.x(WATCH_SCHEMA)
        shown = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM watch_shown")}
    except Exception:
        return []
    stamp = now.isoformat(timespec="seconds") if now is not None else None
    out = []
    for p in rows:
        k = (p["ticker"], p["side"])
        if not off_bet_now(p, cfg) or k in bets:
            continue
        was = shown.get(k)
        if not was:
            try:
                if practice_only(dict(p), cfg):
                    continue
            except Exception:
                pass
        info = parse_bet(p["ticker"], p["label"] or "")
        if not info or info["date"] != today:
            continue
        key, side = place(info, into=into)
        if not key:
            continue
        listed = now is None or _still_listed(p, (into.get(key) or {}).get("start"), now)
        moved = None
        if listed:
            if stamp and not was:
                db.x("INSERT OR IGNORE INTO watch_shown (ticker, side, first_at) VALUES (?,?,?)", (*k, stamp))
            elif stamp and was["off_at"]:
                db.x("UPDATE watch_shown SET off_at=NULL, off_why=NULL WHERE ticker=? AND side=?", k)
        elif was:
            try:
                st = datetime.fromisoformat(str((into.get(key) or {}).get("start")).replace("Z", "+00:00"))
                started = now >= (st if st.tzinfo else st.replace(tzinfo=timezone.utc))
            except (TypeError, ValueError):
                started = False
            if not started:   # a game under way isn't evaluated any more; that isn't a move
                off_at, off_why = was["off_at"], was["off_why"]
                if not off_at:
                    off_at, off_why = stamp, _off_words(db, p)
                    db.x("UPDATE watch_shown SET off_at=?, off_why=? WHERE ticker=? AND side=?", (off_at, off_why, *k))
                moved = [off_at, off_why]
            elif was["off_at"]:
                moved = [was["off_at"], was["off_why"]]
        else:
            continue   # it left Bet now before it was ever shown here
        r = bet_row({"tk": p["ticker"], "side": p["side"], "label": p["label"] or ""}, info, key, side)
        r.update(n=0, paid=None, wait=0, bfee=0, pick=1, watch=1,
                 price=round(float(p["price"]), 2) if p["price"] is not None else None,
                 prob=round(float(p["prob"]), 4) if p["prob"] is not None else None)
        if moved:
            r["moved"] = moved
        out.append(r)
    return out


def _still_listed(p, start, now, slack_min=75):
    """Dec 28: a small pick is followed on the Watchlist while it would be on Bet now: before its game,
    when this update still lists it; once the game starts, when the last update before the start
    listed it (updates run every 30 to 60 minutes). One that dropped off before the start is in
    Picks › Skipped, not here."""
    try:
        seen = datetime.fromisoformat(str(p["last_flagged_at"]).replace("Z", "+00:00"))
        seen = seen if seen.tzinfo else seen.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, KeyError, IndexError):
        return False
    try:
        st = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        st = st if st.tzinfo else st.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        st = None
    if st is None or now < st:
        return seen >= now - timedelta(minutes=10)
    return seen >= st - timedelta(minutes=slack_min)


def _catalog_markets(db, today):
    """[(ticker, parse_bet info)] for game and prop markets the newest run priced, today or
    tomorrow, one market per game (winners) or per player (props). Games come from the run's
    market snapshots. Props come from its evaluations: the props step never saves prop markets as
    snapshots (Dec 15: so no prop bet placed between updates reached Game day until the next one)."""
    series = sorted(set(GAME_SERIES) | set(PROP_SERIES))
    try:
        rid = db.q("SELECT MAX(run_id) r FROM market_snapshots")[0]["r"]
        rows = db.q(f"""SELECT ticker, label FROM market_snapshots WHERE run_id=?
                        AND series IN ({','.join('?' * len(series))})""", [rid] + series)
    except Exception:
        return []
    try:
        # The props step's labels read like "Nikola Jokić (Denver) 15+ points, Denver at Portland,
        # Tue 11:00 PM ET"; the player is the part before the team in brackets.
        rows = list(rows) + [{"ticker": r["ticker"], "label": _eval_player(r["label"])} for r in db.q(
            """SELECT DISTINCT ticker, label FROM evaluations WHERE run_id=? AND category='props'""", (rid,))]
    except Exception:
        pass
    out, seen = [], set()
    for r in rows:
        t = r["ticker"] or ""
        parts = t.split("-")
        if len(parts) < 3:
            continue
        s = parts[0]
        key = (s, parts[1], parts[2]) if s in GAME_SERIES else ("p", parts[1], parts[2])
        if key in seen:
            continue
        info = parse_bet(t, r["label"])
        if not info or info["date"] is None or info["date"] < today or info["date"] > today + timedelta(days=1):
            continue
        seen.add(key)
        out.append((t, info))
    return out


def _eval_player(label):
    """'Nikola Jokić (Denver) 15+ points, Denver at Portland, Tue 11:00 PM ET' -> 'Nikola Jokić:', the
    form parse_bet reads a player from; '' when there's no player in front."""
    name = re.split(r"\s\(|:", (label or "").strip(), maxsplit=1)[0].strip()
    return f"{name}:" if name and "," not in name else ""


def _catalog(rows, place, games):
    """{"e": {series-event: {"g": game key, "c": {team code: home|away}}}, "p": {event|player code:
    [game key, player, home|away|None]}, "g": {game key: game} for games not already listed,
    "gs": [game series], "ps": {prop series: [stat, words]}}. Public market data only."""
    extra = {}
    ev, pl = {}, {}
    for t, info in rows:
        parts = t.split("-")
        key, side = place(info, into=extra)
        if not key:
            continue
        if info["kind"] == "winner":
            e = ev.setdefault(f"{parts[0]}-{parts[1]}", {"g": key, "c": {}})
            if side:
                e["c"][parts[2]] = side
        else:
            pl[f"{parts[1]}|{parts[2]}"] = [key, info["player"], side]
    return {"e": ev, "p": pl, "g": {k: v for k, v in extra.items() if k not in games},
            "gs": sorted(GAME_SERIES), "ps": {k: [v[1], STAT_WORDS.get(v[1], v[1])] for k, v in PROP_SERIES.items()}}


def price_trail(db, tickers, now):
    """{ticker: [[ms, yes_bid, no_bid], ...]}: Kalshi's price at each update since midnight Eastern, for
    the open bet's detail on Game day (Dec 14 redesign). Updates run about hourly, so a few points a game."""
    out = {}
    start = datetime.combine(now.astimezone(EASTERN).date(), datetime.min.time(), EASTERN).astimezone(timezone.utc)
    for t in dict.fromkeys(tickers):
        try:
            rows = db.q("""SELECT fetched_at, yes_bid, no_bid FROM market_snapshots WHERE ticker=? AND fetched_at>=?
                           ORDER BY fetched_at""", (t, start.isoformat(timespec="seconds")))
        except Exception:
            rows = []
        pts = []
        for r in rows:
            try:
                ms = int(datetime.fromisoformat(str(r["fetched_at"]).replace("Z", "+00:00")).timestamp() * 1000)
            except ValueError:
                continue
            if r["yes_bid"] is None and r["no_bid"] is None:
                continue
            pts.append([ms, r["yes_bid"], r["no_bid"]])
        if len(pts) >= 2:
            out[t] = pts[-24:]
    return out


def load(db):
    """What the last run saved for Game day, or None."""
    try:
        r = db.q("SELECT data FROM gameday ORDER BY built_at DESC LIMIT 1")
    except Exception:
        return None
    if not r:
        return None
    try:
        return json.loads(r[0]["data"])
    except (TypeError, ValueError):
        return None


def game_key(ticker):
    """The part of a sports ticker that names one game, shared by its winner and player
    markets: KXNBAPTS-26NOV28BKNCHA-CHALBALL-25 -> '26NOV28BKNCHA'. None for anything else."""
    from .look import game_codes
    a, h = game_codes(ticker)
    if not a:
        return None
    return (ticker or "").split("-")[1].upper()


def game_names(db, since):
    """{game key: 'Brooklyn at Charlotte'} from Kalshi's own team names on its winner markets."""
    from .look import game_codes
    names = {}
    try:
        rows = db.q("""SELECT ticker, label FROM market_snapshots WHERE category='sports' AND market_date>=?
                       GROUP BY ticker""", (since,))
    except Exception:
        rows = []
    try:
        rows = list(rows) + list(db.q("SELECT ticker, label FROM bet_markets WHERE ticker LIKE 'KX%GAME-%'"))
    except Exception:
        pass
    teams = {}
    for r in rows:
        t = r["ticker"] or ""
        k = game_key(t)
        if k and r["label"]:
            teams.setdefault(k, {})[t.rsplit("-", 1)[-1].upper()] = r["label"]
    for k, by in teams.items():
        a, h = game_codes(f"X-{k}-{next(iter(by))}")
        if a and a in by and h in by:
            names[k] = f"{by[a]} at {by[h]}"
    return names
