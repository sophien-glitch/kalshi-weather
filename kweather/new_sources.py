"""Practice only (Dec 15, on her "Add all 5"): five outside sources saved next to the app's
picks, to learn whether any of them picks winners. None of them changes Bet now.

1. Kalshi trade flow: in the hour before a pick first shows up, were more contracts bought on
   the pick's side or the other side? Kalshi's public trade list, free, read only.
2. Novig: the price Novig (a sports exchange) shows for the same player prop, from the
   SportsGameOdds reads the app already makes for props. No extra key or cost.
3. NBA referee crews: the crew working each NBA game, from the league's daily assignments page,
   kept for her private page only (the league allows private, non-commercial use) and never
   printed in the public run log.
4. Forecaster notes: the National Weather Service's Area Forecast Discussion for each weather
   city, read for words that say the forecast is unsure or that forecasters lean warmer or
   cooler than the computer guidance. Free, public domain.
5. NFL usage: each NFL player's share of the team's plays and passes over the last 3 games
   against the season, from nflverse's free weekly files.

Each source notes its verdict the first time an open pick can be matched, and the Record tab
splits the picks' own practice results by that verdict.
"""
import csv
import io
import re
from datetime import date, datetime, timedelta, timezone

from .fees import fee_per_contract
from .kinds import same_market
from .sources.sgo import STATS as SGO_STATS, american_to_prob, norm_name, _player_name

try:
    from zoneinfo import ZoneInfo
    EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    EASTERN = timezone(timedelta(hours=-5))

SCHEMA = """
CREATE TABLE IF NOT EXISTS src_check (
  source TEXT, ticker TEXT, side TEXT, checked_at TEXT, kalshi_price REAL, value REAL,
  verdict TEXT, detail TEXT, PRIMARY KEY (source, ticker, side));
CREATE TABLE IF NOT EXISTS novig_lines (
  fetched_at TEXT, league TEXT, player TEXT, stat TEXT, line REAL, p_over REAL);
CREATE TABLE IF NOT EXISTS nba_refs (
  day TEXT, game TEXT, chief TEXT, crew TEXT, fetched_at TEXT, PRIMARY KEY (day, game));
CREATE TABLE IF NOT EXISTS wx_afd (
  office TEXT, city TEXT, product TEXT, issued TEXT, unsure INTEGER, lean TEXT, words TEXT,
  fetched_at TEXT, PRIMARY KEY (office, product));
CREATE TABLE IF NOT EXISTS nfl_usage (
  player TEXT PRIMARY KEY, season INTEGER, weeks INTEGER, snap_season REAL, snap_last3 REAL,
  tgt_season REAL, tgt_last3 REAL, fetched_day TEXT);
"""

SOURCES = ("flow", "novig", "refs", "nflverse")
_MONTHS = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
_TICKER_DAY = re.compile(r"-(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d{2})([A-Z]*)")
_LABEL_PLAYER = re.compile(r"^(.*?)(?:\s*\([^)]*\))?\s+\d+\+\s")


def setup(db):
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            db.x(stmt)


def settings(cfg):
    return cfg.get("new_sources") or {}


def enabled(cfg, name=None):
    st = settings(cfg)
    if not st.get("enabled"):
        return False
    return name is None or (st.get(name) or {}).get("enabled", True)


def _since(cfg):
    return str(settings(cfg).get("since") or "2026-12-15")


def _num(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def ticker_day(ticker):
    """'KXNBAPTS-26DEC15ATLNYK-...' -> ('2026-12-15', 'ATLNYK')."""
    m = _TICKER_DAY.search(same_market(ticker))
    if not m:
        return None, ""
    try:
        d = date(2000 + int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3)))
    except (ValueError, KeyError):
        return None, ""
    return d.isoformat(), m.group(4)


def prop_key(ticker, label, series_stats):
    """(player, Kalshi stat name, sportsbook line) for a player prop pick, or None.
    'KXNBAPTS-...-25' with 'Marcus Hale (New York) 25+ points, ...' -> ('marcus hale', 'points', 24.5)."""
    t = same_market(ticker)
    parts = t.split("-")
    stat = series_stats.get(parts[0])
    who = _LABEL_PLAYER.match(label or "")
    if not stat or not who:
        return None
    try:
        floor = float(parts[-1])
    except ValueError:
        return None
    return norm_name(who.group(1)), stat, floor - 0.5


def _series_stats(cfg):
    out = {}
    for lg in (cfg.get("props") or {}).get("leagues") or []:
        out.update(lg.get("kalshi_series") or {})
    return out


def _new_picks(db, cfg, source, categories=("props", "sports", "weather")):
    marks = ",".join("?" * len(categories))
    return db.q(f"""SELECT p.ticker, p.side, p.price, p.label, p.category, p.created_at FROM picks p
                    LEFT JOIN src_check c ON c.source=? AND c.ticker=p.ticker AND c.side=p.side
                    WHERE p.result IS NULL AND c.ticker IS NULL AND p.created_at >= ?
                      AND p.category IN ({marks})""", (source, _since(cfg)) + tuple(categories))


def _note(db, source, p, now_iso, value, verdict, detail=""):
    db.x("""INSERT OR IGNORE INTO src_check VALUES (?,?,?,?,?,?,?,?)""",
         (source, p["ticker"], p["side"], now_iso, p["price"], value, verdict, detail))


# ---------------------------------------------------------------- 1. Kalshi trade flow
def flow_verdict(trades, side, min_contracts=10):
    """(share of contracts bought on `side`, verdict) from Kalshi's public trades:
    'with' when 60%+ were bought on the pick's side, 'against' at 40% or less, else 'mixed';
    'quiet' when fewer than `min_contracts` traded."""
    yes = no = 0.0
    for t in trades:
        n = _num(t.get("count_fp"))
        n = _num(t.get("count")) if n is None else n
        who = str(t.get("taker_outcome_side") or t.get("taker_side") or "").lower()
        if not n or who not in ("yes", "no"):
            continue
        if who == "yes":
            yes += n
        else:
            no += n
    total = yes + no
    if total < min_contracts:
        return None, "quiet"
    share = (yes if side == "yes" else no) / total
    return round(share, 3), "with" if share >= 0.6 else "against" if share <= 0.4 else "mixed"


def check_flow(up):
    from .waiting_practice import market_trades
    st = settings(up.cfg).get("flow") or {}
    mins, cap = float(st.get("minutes", 60)), int(st.get("max_checks", 40))
    end = up.now.timestamp()
    n = 0
    for p in _new_picks(up.db, up.cfg, "flow")[:cap]:
        try:
            trades = market_trades(up.kalshi, same_market(p["ticker"]), end - mins * 60, end, pages=2)
        except Exception:
            continue
        share, v = flow_verdict(trades, p["side"], int(st.get("min_contracts", 10)))
        _note(up.db, "flow", p, up.now_iso, share, v)
        n += 1
    return n


# ---------------------------------------------------------------- 2. Novig
def novig_lines(event, book="novig"):
    """{(player, sportsbook stat, line): Novig's over chance, cut removed} for one game."""
    odds = event.get("odds") or {}
    out = {}
    for oid, o in odds.items():
        if o.get("betTypeID") != "ou" or o.get("sideID") != "over" or o.get("periodID") != "game":
            continue
        ent = o.get("statEntityID") or o.get("playerID")
        if not ent or ent in ("all", "home", "away"):
            continue
        under = odds.get(o.get("opposingOddID") or oid.replace("-over", "-under")) or {}
        b = (o.get("byBookmaker") or {}).get(book) or {}
        u = (under.get("byBookmaker") or {}).get(book) or {}
        if not b or not u or not b.get("available", True) or not u.get("available", True):
            continue
        line, uline = _num(b.get("overUnder")), _num(u.get("overUnder"))
        po, pu = american_to_prob(b.get("odds")), american_to_prob(u.get("odds"))
        if line is None or line != uline or not po or not pu:
            continue
        who = norm_name(_player_name(event, o.get("playerID") or ent))
        out[(who, o.get("statID"), line)] = po / (po + pu)
    return out


def save_novig(up, league, events):
    """Called from the props step with the SportsGameOdds games it just read."""
    if not enabled(up.cfg, "novig"):
        return 0
    setup(up.db)
    up.db.x("DELETE FROM novig_lines WHERE fetched_at < ?", ((up.now - timedelta(days=2)).isoformat(),))
    rows = []
    for ev in events or []:
        for (who, stat, line), p in novig_lines(ev).items():
            rows.append((up.now_iso, league, who, stat, line, round(p, 4)))
    up.db.many("INSERT INTO novig_lines VALUES (?,?,?,?,?,?)", rows)
    return len(rows)


def check_novig(up):
    rate = float((up.cfg.get("picks") or {}).get("fee_rate", 0.07))
    since = (up.now - timedelta(hours=20)).isoformat()
    book = {}
    for r in up.db.q("SELECT * FROM novig_lines WHERE fetched_at >= ? ORDER BY fetched_at", (since,)):
        book[(r["player"], r["stat"], r["line"])] = r["p_over"]   # newest wins
    if not book:
        return 0
    ss = _series_stats(up.cfg)
    n = 0
    for p in _new_picks(up.db, up.cfg, "novig", ("props",)):
        key = prop_key(p["ticker"], p["label"], ss)
        if not key:
            continue
        po = book.get((key[0], SGO_STATS.get(key[1], key[1]), key[2]))
        if po is None:
            continue
        chance = po if p["side"] == "yes" else 1 - po
        price = p["price"] or 0
        v = "higher" if chance >= price + fee_per_contract(price, 1, rate) else "lower"
        _note(up.db, "novig", p, up.now_iso, round(chance, 4), v)
        n += 1
    return n


# ---------------------------------------------------------------- 3. NBA referee crews
NBA_TEAMS = {
    "ATL": ("atlanta", "hawks"), "BOS": ("boston", "celtics"), "BKN": ("brooklyn", "nets"),
    "CHA": ("charlotte", "hornets"), "CHI": ("chicago", "bulls"), "CLE": ("cleveland", "cavaliers"),
    "DAL": ("dallas", "mavericks"), "DEN": ("denver", "nuggets"), "DET": ("detroit", "pistons"),
    "GSW": ("golden state", "warriors"), "HOU": ("houston", "rockets"), "IND": ("indiana", "pacers"),
    "LAC": ("clippers",), "LAL": ("lakers",), "MEM": ("memphis", "grizzlies"), "MIA": ("miami", "heat"),
    "MIL": ("milwaukee", "bucks"), "MIN": ("minnesota", "timberwolves"), "NOP": ("new orleans", "pelicans"),
    "NYK": ("new york", "knicks"), "OKC": ("oklahoma city", "thunder"), "ORL": ("orlando", "magic"),
    "PHI": ("philadelphia", "76ers"), "PHX": ("phoenix", "suns"), "POR": ("portland", "trail blazers"),
    "SAC": ("sacramento", "kings"), "SAS": ("san antonio", "spurs"), "TOR": ("toronto", "raptors"),
    "UTA": ("utah", "jazz"), "WAS": ("washington", "wizards"),
}
_ALIAS = {"GS": "GSW", "NY": "NYK", "NO": "NOP", "SA": "SAS", "BRK": "BKN", "PHO": "PHX", "UTAH": "UTA",
          "WSH": "WAS", "CHO": "CHA"}


def _cell_text(html):
    s = re.sub(r"<br\s*/?>", " ", html, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#039;", "'")
    return re.sub(r"\s+", " ", s).strip()


def parse_refs(html):
    """[(game, crew chief, [whole crew])] from the league's assignments page: a table whose
    rows are game, crew chief, referee, umpire (and an alternate, left out)."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html or "", flags=re.S | re.I):
        cells = [_cell_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S | re.I)]
        if len(cells) < 4 or not re.search(r"@| at ", cells[0]):
            continue
        crew = [re.sub(r"\s*\(#?\d+\)", "", c).strip() for c in cells[1:4]]
        if crew[0]:
            out.append((cells[0], crew[0], [c for c in crew if c]))
    return out


def game_for(code, games):
    """The assignments page's game for a Kalshi game code like 'ATLNYK', or None."""
    teams = [code[:3], code[3:]] if len(code) == 6 else []
    if not teams:
        return None
    teams = [_ALIAS.get(t, t) for t in teams]
    for g in games:
        low = g.lower()
        if all(any(w in low for w in NBA_TEAMS.get(t, ())) for t in teams):
            return g
    return None


def fetch_refs(up):
    st = settings(up.cfg).get("refs") or {}
    et = up.now.astimezone(EASTERN)
    today = et.date().isoformat()
    after = str(st.get("after_et") or "09:30")
    if et.strftime("%H:%M") < after:
        return 0
    if up.db.q("SELECT 1 FROM nba_refs WHERE day=? LIMIT 1", (today,)):
        return 0
    url = st.get("url") or "https://official.nba.com/referee-assignments/"
    html = up.http.get_raw(url).decode("utf-8", "replace")
    rows = parse_refs(html)
    for game, chief, crew in rows:
        up.db.x("INSERT OR REPLACE INTO nba_refs VALUES (?,?,?,?,?)",
                (today, game, chief, ", ".join(crew), up.now_iso))
    return len(rows)


def check_refs(up):
    games = {}
    for r in up.db.q("SELECT * FROM nba_refs WHERE day >= ?", ((up.now - timedelta(days=2)).date().isoformat(),)):
        games.setdefault(r["day"], {})[r["game"]] = r
    n = 0
    for p in _new_picks(up.db, up.cfg, "refs", ("props", "sports")):
        if not same_market(p["ticker"]).startswith("KXNBA"):
            continue
        day, code = ticker_day(p["ticker"])
        g = game_for(code, list((games.get(day) or {}).keys()))
        if not g:
            continue
        r = games[day][g]
        _note(up.db, "refs", p, up.now_iso, None, r["chief"], r["crew"])
        n += 1
    return n


# ---------------------------------------------------------------- 4. Forecaster notes (AFD)
UNSURE = ("low confidence", "uncertain", "uncertainty", "tricky", "bust potential", "challenging forecast",
          "spread in guidance", "spread among", "model disagreement", "lower confidence")
SURE = ("high confidence", "confidence is high", "higher confidence", "confident")
WARM = ("warmer than guidance", "above guidance", "warmer than the nbm", "above the nbm", "nudged temperatures up",
        "nudged highs up", "raised highs", "bumped up", "trended warmer", "on the warm side", "warmer than forecast")
COOL = ("cooler than guidance", "below guidance", "cooler than the nbm", "below the nbm", "nudged temperatures down",
        "nudged highs down", "lowered highs", "trended cooler", "on the cool side", "cooler than forecast")


def read_afd(text):
    """(unsure, lean, words) from a forecast discussion: unsure when its words about doubt
    outnumber its words about confidence; lean is 'warm' or 'cool' when forecasters say they
    went above or below the computer guidance, else None."""
    low = re.sub(r"\s+", " ", (text or "").lower())
    hits = lambda words: [w for w in words if w in low]
    u, s, w, c = hits(UNSURE), hits(SURE), hits(WARM), hits(COOL)
    lean = "warm" if len(w) > len(c) else "cool" if len(c) > len(w) else None
    return int(len(u) > len(s)), lean, ", ".join(u + w + c)[:200]


def fetch_afd(up):
    st = settings(up.cfg).get("afd") or {}
    offices = st.get("offices") or {}
    sess_headers = {"Accept": "application/geo+json"}
    n = 0
    for city, office in offices.items():
        try:
            lst = up.http.get_json(f"https://api.weather.gov/products/types/AFD/locations/{office}",
                                   headers=sess_headers) or {}
        except Exception:
            continue
        items = lst.get("@graph") or []
        if not items:
            continue
        top = items[0]
        pid = top.get("id")
        if not pid or up.db.q("SELECT 1 FROM wx_afd WHERE office=? AND product=?", (office, pid)):
            continue
        try:
            prod = up.http.get_json(f"https://api.weather.gov/products/{pid}", headers=sess_headers) or {}
        except Exception:
            continue
        unsure, lean, words = read_afd(prod.get("productText"))
        up.db.x("INSERT OR IGNORE INTO wx_afd VALUES (?,?,?,?,?,?,?,?)",
                (office, city, pid, top.get("issuanceTime") or prod.get("issuanceTime"), unsure, lean, words,
                 up.now_iso))
        n += 1
    return n


def afd_stats(db, cfg):
    """Kalshi's favorite bracket at each saved weather hour (from the new weather sources test),
    split by what the latest forecaster note before it said: unsure or not, and whether a
    warm or cool lean matched where the high landed against the favorite."""
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    out = {"unsure": {"n": 0, "won": 0, "pnl": 0.0}, "sure": {"n": 0, "won": 0, "pnl": 0.0},
           "lean": {"n": 0, "right": 0}, "notes": 0}
    try:
        out["notes"] = db.q("SELECT COUNT(*) AS n FROM wx_afd")[0]["n"]
        rows = db.q("""SELECT city, day, hour, lo, hi, yes_ask, result, recorded_at FROM wx_practice
                       WHERE source='nbm' AND result IS NOT NULL""")
    except Exception:
        return out
    notes = {}
    for a in db.q("SELECT city, issued, unsure, lean FROM wx_afd ORDER BY issued"):
        notes.setdefault(a["city"], []).append(a)
    groups = {}
    for r in rows:
        groups.setdefault((r["city"], r["day"], r["hour"]), []).append(r)
    for (city, _, _), rs in groups.items():
        fav = max((r for r in rs if r["yes_ask"]), key=lambda r: r["yes_ask"], default=None)
        won = next((r for r in rs if r["result"] == "yes"), None)
        if not fav:
            continue
        before = [a for a in notes.get(city, []) if a["issued"] and a["issued"] <= fav["recorded_at"]]
        if not before:
            continue
        a = before[-1]
        g = out["unsure" if a["unsure"] else "sure"]
        g["n"] += 1
        g["won"] += fav["result"] == "yes"
        fee = fee_per_contract(fav["yes_ask"], 1, rate)
        g["pnl"] += (1 - fav["yes_ask"] - fee) if fav["result"] == "yes" else (-fav["yes_ask"] - fee)
        if a["lean"] and won and won is not fav:
            out["lean"]["n"] += 1
            above = (won["lo"] if won["lo"] is not None else -999) > (fav["lo"] if fav["lo"] is not None else -999)
            out["lean"]["right"] += (a["lean"] == "warm") == above
    for k in ("unsure", "sure"):
        out[k]["pnl"] = round(out[k]["pnl"], 2)
    return out


# ---------------------------------------------------------------- 5. NFL usage (nflverse)
NFL_BASE = "https://github.com/nflverse/nflverse-data/releases/download"


def _season(now):
    return now.year if now.month >= 8 else now.year - 1


def usage_from_csv(snaps_csv, stats_csv):
    """{player: (weeks, snap season, snap last 3, target share season, target share last 3)}
    from nflverse's weekly snap counts and weekly player stats (regular season)."""
    snaps, tgts = {}, {}
    for r in csv.DictReader(io.StringIO(snaps_csv or "")):
        if (r.get("game_type") or "REG") != "REG":
            continue
        pct, wk = _num(r.get("offense_pct")), _num(r.get("week"))
        if pct is None or wk is None:
            continue
        snaps.setdefault(norm_name(r.get("player")), {})[int(wk)] = pct * (100 if pct <= 1 else 1)
    for r in csv.DictReader(io.StringIO(stats_csv or "")):
        if (r.get("season_type") or "REG") != "REG":
            continue
        ts, wk = _num(r.get("target_share")), _num(r.get("week"))
        if ts is None or wk is None:
            continue
        name = r.get("player_display_name") or r.get("player_name")
        tgts.setdefault(norm_name(name), {})[int(wk)] = ts

    def pair(by_week):
        if not by_week:
            return None, None
        wks = sorted(by_week)
        season = sum(by_week.values()) / len(wks)
        last = [by_week[w] for w in wks[-3:]]
        return round(season, 4), round(sum(last) / len(last), 4)
    out = {}
    for who in set(snaps) | set(tgts):
        s, s3 = pair(snaps.get(who))
        t, t3 = pair(tgts.get(who))
        out[who] = (len(snaps.get(who) or tgts.get(who) or {}), s, s3, t, t3)
    return out


def fetch_nfl_usage(up):
    """Reads nflverse's files once a day while NFL prop picks are open."""
    today = up.now.astimezone(EASTERN).date().isoformat()
    if up.db.q("SELECT 1 FROM nfl_usage WHERE fetched_day=? LIMIT 1", (today,)):
        return 0
    if not up.db.q("""SELECT 1 FROM picks WHERE category='props' AND result IS NULL AND ticker LIKE 'KXNFL%'
                      AND created_at >= ? LIMIT 1""", (_since(up.cfg),)):
        return 0
    season = _season(up.now)
    snaps = up.http.get_raw(f"{NFL_BASE}/snap_counts/snap_counts_{season}.csv").decode("utf-8", "replace")
    stats = None
    for path in (f"stats_player/stats_player_week_{season}.csv", f"player_stats/player_stats_{season}.csv"):
        try:
            stats = up.http.get_raw(f"{NFL_BASE}/{path}").decode("utf-8", "replace")
            break
        except Exception:
            continue
    use = usage_from_csv(snaps, stats)
    up.db.x("DELETE FROM nfl_usage")
    up.db.many("INSERT INTO nfl_usage VALUES (?,?,?,?,?,?,?,?)",
               [(who, season, w, s, s3, t, t3, today) for who, (w, s, s3, t, t3) in use.items()])
    return len(use)


def usage_verdict(side, stat, row, band=0.10):
    """'with' when the player's last 3 games point the pick's way (more targets or snaps for
    a Yes, fewer for a No), 'against' when they point the other way, 'steady' in between.
    Catches and receiving yards go by target share, rushing by snap share."""
    if not row:
        return None, "none"
    if stat in ("receiving_yards", "receptions"):
        season, last = row["tgt_season"], row["tgt_last3"]
    elif stat == "rushing_yards":
        season, last = row["snap_season"], row["snap_last3"]
    else:
        return None, "none"
    if not season or last is None:
        return None, "none"
    ratio = last / season
    trend = "up" if ratio >= 1 + band else "down" if ratio <= 1 - band else "flat"
    if trend == "flat":
        return round(ratio, 3), "steady"
    good = (trend == "up") == (side == "yes")
    return round(ratio, 3), "with" if good else "against"


def check_nfl(up):
    ss = _series_stats(up.cfg)
    n = 0
    for p in _new_picks(up.db, up.cfg, "nflverse", ("props",)):
        if not same_market(p["ticker"]).startswith("KXNFL"):
            continue
        key = prop_key(p["ticker"], p["label"], ss)
        if not key:
            continue
        rows = up.db.q("SELECT * FROM nfl_usage WHERE player=?", (key[0],))
        if not rows:
            continue
        ratio, v = usage_verdict(p["side"], key[1], rows[0])
        _note(up.db, "nflverse", p, up.now_iso, ratio, v)
        n += 1
    return n


# ---------------------------------------------------------------- the run's step and the page
def run(up):
    """One run's step: read each source and note verdicts on new picks. Never raises; a
    source that fails shows as an error in the run's counts and the others carry on."""
    if not enabled(up.cfg):
        return {}
    until = str(settings(up.cfg).get("until") or "")
    if until and up.now.astimezone(EASTERN).date().isoformat() > until:
        return {"ended": until}
    setup(up.db)
    out = {}
    steps = (("flow", check_flow), ("novig", check_novig), ("refs_read", fetch_refs), ("refs", check_refs),
             ("afd", fetch_afd), ("nfl_read", fetch_nfl_usage), ("nflverse", check_nfl))
    for name, fn in steps:
        base = name.split("_")[0].replace("nfl", "nflverse") if name.endswith("_read") else name
        if not enabled(up.cfg, "nflverse" if name.startswith("nfl") else base):
            continue
        try:
            out[name] = fn(up)
        except Exception as e:
            out[name] = f"error {type(e).__name__} {getattr(e, 'status', '') or ''}".strip()
    return out


def stats(db, cfg):
    """{source: {verdict: {n, won, pnl, open}}} from the picks' own practice results, plus
    the forecaster-note split. Referee crews are grouped by crew chief."""
    setup(db)
    out = {s: {} for s in SOURCES}
    for r in db.q("""SELECT c.source, c.verdict, p.result, p.pnl_dollars, p.stake FROM src_check c
                     JOIN picks p ON p.ticker=c.ticker AND p.side=c.side"""):
        d = out.setdefault(r["source"], {}).setdefault(r["verdict"] or "none",
                                                      {"n": 0, "won": 0, "pnl": 0.0, "open": 0})
        if r["result"] in ("won", "lost"):
            d["n"] += 1
            d["won"] += r["result"] == "won"
            d["pnl"] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)  # Dec 16: 1 share, like the rest of Record
        elif not r["result"]:
            d["open"] += 1
    for groups in out.values():
        for d in groups.values():
            d["pnl"] = round(d["pnl"], 2)
    out["afd"] = afd_stats(db, cfg)
    try:
        out["refs_games"] = db.q("SELECT COUNT(*) AS n FROM nba_refs")[0]["n"]
    except Exception:
        out["refs_games"] = 0
    return out
