"""Dec 27 (audit fix 3, her yes): the score at the moment you bought, for bets bought during a
game. ESPN's game summary lists every play with its clock time (wallclock) and the score after
it, for the NBA, NFL, men's college basketball and college football (checked Dec 27 on one
finished game each). The app finds the last play before your first buy and saves that score.

Each bet is looked up once. A bet whose game or plays can't be found is saved as not found, so
My bets leaves the score line out instead of showing a dash. Read-only: ESPN's public data."""
from datetime import datetime, timedelta, timezone

from . import closing
from .kinds import is_combo_ticker
from .sources import espn

SCHEMA = """
CREATE TABLE IF NOT EXISTS bet_scores (
  ticker TEXT, bought_at TEXT, sport TEXT, home TEXT, away TEXT, home_score INTEGER,
  away_score INTEGER, period INTEGER, clock TEXT, checked_at TEXT,
  PRIMARY KEY (ticker, bought_at)
);
"""


def _setup(db):
    db.x(SCHEMA)
    # Dec 27 (her yes): the game's start from ESPN, for games the app has no start for (NHL).
    have = {r["name"] for r in db.q("PRAGMA table_info(bet_scores)")}
    if "game_start" not in have:
        db.x("ALTER TABLE bet_scores ADD COLUMN game_start TEXT")
MAX_GAMES = 25        # game summaries read per update, at most
GAME_HOURS = 5        # a buy this long after the start is after the game
MAX_BOARDS = 30       # ESPN scoreboards read per update, at most (older bets fill in over a few updates)


def _t(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def all_plays(summary):
    """Every play in an ESPN game summary: basketball keeps them in 'plays', football in drives."""
    plays = list(summary.get("plays") or [])
    for d in ((summary.get("drives") or {}).get("previous") or []):
        plays += d.get("plays") or []
    for d in ((summary.get("drives") or {}).get("current") or {}).get("plays") or []:
        plays.append(d)
    return plays


def score_at(summary, when):
    """(home_score, away_score, period, clock) after the last play before `when`, or None when the
    buy came before the first play or after the last one."""
    best = None
    last = None
    for p in all_plays(summary):
        t = _t(p.get("wallclock"))
        if t is None or p.get("homeScore") is None or p.get("awayScore") is None:
            continue
        last = t if last is None or t > last else last
        if t <= when and (best is None or t >= best[0]):
            best = (t, p)
    if best is None or last is None or when > last + timedelta(minutes=20):
        return None
    p = best[1]
    per = (p.get("period") or {}).get("number")
    clock = (p.get("clock") or {}).get("displayValue")
    return int(p["homeScore"]), int(p["awayScore"]), per, clock


def period_words(sport, n):
    """'3rd quarter', '2nd half', '1st period', 'overtime'."""
    if not n:
        return ""
    regular, unit = ((2, "half") if "college-basketball" in sport else
                     (3, "period") if "hockey" in sport else (4, "quarter"))
    if n > regular:
        return "overtime"
    return f"{n}{({1: 'st', 2: 'nd', 3: 'rd'}).get(n, 'th')} {unit}"


def score_words(r):
    """'Score then: Miami 10, Cincinnati 7, 3rd quarter, 14:21 left' (away team first), or ''."""
    r = dict(r) if r else {}
    if r.get("home_score") is None or not r.get("home") or not r.get("away"):
        return ""
    out = f"Score then: {r['away']} {r['away_score']}, {r['home']} {r['home_score']}"
    pw = period_words(r.get("sport") or "", r.get("period"))
    if pw:
        c = str(r.get("clock") or "")
        try:
            secs = (int(c.split(":")[0]) * 60 + float(c.split(":")[1])) if ":" in c else float(c)
        except ValueError:
            secs = None
        if secs is not None and "hockey" in (r.get("sport") or "") and pw != "overtime":
            # ESPN's hockey clock counts up (time played in the period), so turn it into time left.
            secs = max(0, 20 * 60 - secs)
            c = f"{int(secs // 60)}:{int(secs % 60):02d}"
        if pw == "overtime" or not c or secs is None:
            out += f", {pw}"
        elif secs == 0:
            out += f", end of the {pw}"
        elif ":" in c:
            out += f", {pw}, {c} left"
        else:
            # ESPN writes the last minute in seconds ("34.5").
            out += f", {pw}, {round(secs)} sec left"
    return out


def run(up):
    """Look up the score for bets bought during a game that don't have one yet."""
    from .gameday import GROUPS, _player_team, board_games, find_game, parse_bet
    db = up.db
    _setup(db)
    have = {(r["ticker"], r["bought_at"]) for r in db.q("SELECT ticker, bought_at FROM bet_scores")}
    todo = []
    for r in db.q("SELECT ticker, label, bought_at FROM bet_results WHERE bought_at IS NOT NULL"):
        tk, at = r["ticker"], r["bought_at"]
        if not tk or is_combo_ticker(tk) or (tk, at) in have:
            continue
        info = parse_bet(tk, r["label"])
        if not info:
            continue
        bought, start = _t(at), closing.game_start(tk)
        if not bought or bought > up.now:
            continue
        if start and bought <= start:
            continue   # bought before the game: no score to show
        if start and bought > start + timedelta(hours=GAME_HOURS):
            continue
        # No start saved (NHL, Dec 27): find the game on ESPN for its start, then the score.
        todo.append((tk, at, bought, info))
    boards, sums, counts = {}, {}, {"found": 0, "missed": 0, "games": 0}
    for tk, at, bought, info in todo:
        key = (info["sport"], info["date"])
        if key not in boards:
            if len(boards) >= MAX_BOARDS:
                continue
            try:
                params = {"dates": info["date"].strftime("%Y%m%d"), "limit": 400}
                if GROUPS.get(info["sport"]):
                    params["groups"] = GROUPS[info["sport"]]
                boards[key] = board_games(espn.scoreboard(up.http, info["sport"], **params))
            except Exception:
                boards[key] = None
        if boards[key] is None:
            continue   # ESPN didn't answer: try again next update
        pt = _player_team(db, info["league"], info["player"]) if info["kind"] == "prop" else None
        g, _ = find_game(info, boards[key], pt)
        hit = None
        gstart = _t(g.get("start")) if g else None
        if g and not closing.game_start(tk) and gstart and bought > up.now - timedelta(days=60):
            if bought <= gstart or bought > gstart + timedelta(hours=GAME_HOURS):
                # Bought before (or long after) the game: save its start only, no score.
                db.x("INSERT OR REPLACE INTO bet_scores (ticker, bought_at, sport, home, away, checked_at, "
                     "game_start) VALUES (?,?,?,?,?,?,?)",
                     (tk, at, info["sport"], None, None, up.now_iso, gstart.isoformat()))
                counts["missed"] += 1
                continue
        if g:
            if g["id"] not in sums:
                if counts["games"] >= MAX_GAMES:
                    continue
                counts["games"] += 1
                try:
                    sums[g["id"]] = espn.summary(up.http, info["sport"], g["id"])
                except Exception:
                    sums[g["id"]] = None
            if sums[g["id"]] is None:
                continue
            hit = score_at(sums[g["id"]], bought)
        name = lambda side: (g[side].get("short") or g[side].get("name") or g[side].get("abbr")) if g else None
        db.x("""INSERT OR REPLACE INTO bet_scores (ticker, bought_at, sport, home, away, home_score,
                away_score, period, clock, checked_at, game_start) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
             (tk, at, info["sport"], name("home"), name("away"),
              hit[0] if hit else None, hit[1] if hit else None, hit[2] if hit else None,
              hit[3] if hit else None, up.now_iso, gstart.isoformat() if gstart else None))
        counts["found" if hit else "missed"] += 1
    db.commit()
    return counts


def load(db):
    """{(ticker, bought_at): row} for the page."""
    try:
        _setup(db)
        return {(r["ticker"], r["bought_at"]): r for r in db.q("SELECT * FROM bet_scores")}
    except Exception:
        return {}
