"""Player props: Kalshi's "Player: N+ points" style markets next to what the
sportsbooks' over/under odds say, once their cut is taken out.

Same idea as single games, and the same honesty applies: the app has no player
model of its own. It only compares when a sportsbook offers the exact same line
as Kalshi (Kalshi's "25+ points" is an over/under at 24.5), so many rungs on
Kalshi's ladder have nothing to compare with and are skipped. Expect few picks.

Kalshi's prop events share the game's code (KXNBAGAME-26NOV20PHXUTA ->
KXNBAPTS-26NOV20PHXUTA), so the games found by the sports step say which prop
events to read.

Needs a free key from sportsgameodds.com, saved as the SPORTSGAMEODDS_API_KEY
secret. Without it, nothing here runs. Everything is read-only, and every pick
is a practice bet.
"""
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

from .flag import about, evaluate
from .sources.kalshi import parse_market
from .sports import game_date, game_time
from .sources.sgo import STATS, fetch_events, norm_name, prop_lines, sgo_key

MODEL_VERSION = "sportsbook-props-v1"
ESTIMATE_VERSION = "sportsbook-props-estimate-v1"
N01 = NormalDist()
# How much a player's total typically swings around the usual number, as
# spread = k * sqrt(line). Rough rules of thumb, used only to stretch a book's
# line to Kalshi's nearby rungs (config.yaml can override them).
SPREAD_K = {"points": 1.45, "rebounds": 1.05, "assists": 1.0, "threes": 0.95,
            "passing_yards": 4.2, "rushing_yards": 3.9, "receiving_yards": 4.0, "receptions": 0.95}


def estimate_over(line, p_over, floor, k):
    """The chance of going over `floor`, stretched from a book's chance of going
    over `line`, treating the player's total as a bell curve around the player's
    usual number. Returns (chance, how many spreads away the rung is)."""
    sd = max(0.5, k * max(line, 0.5) ** 0.5)
    p = min(max(p_over, 0.02), 0.98)
    mu = line + sd * N01.inv_cdf(p)
    return 1 - N01.cdf((floor - mu) / sd), abs(floor - line) / sd


def nearby_line(rows, floor, min_books, min_line):
    """The book line to stretch to Kalshi's rung `floor`, or None. Only lines that
    at least `min_books` real sportsbooks list (the odds site's own consensus line
    can be a placeholder, like 0.5 assists at 50%), and none below `min_line`, where
    a player's total is too lumpy for a bell curve."""
    real = [r for r in rows if r["books"] >= min_books and r["line"] >= min_line]
    if not real:
        return None
    return min(real, key=lambda r: (abs(r["line"] - floor), -r["books"]))


def too_far_from_kalshi(p_over, market, max_gap):
    """True when a rough guess lands more than `max_gap` from Kalshi's own price:
    then the guess is likelier wrong than a real find."""
    ya, yb = market.get("yes_ask"), market.get("yes_bid")
    if ya is None or yb is None:
        return False
    return abs(p_over - (ya + yb) / 2) > max_gap


def game_info(db, run_id, series):
    """This run's games for a league from the sports step:
    {suffix: {"codes": {code: team}, "away": team, "home": team}}."""
    out = {}
    for r in db.q("""SELECT ticker, event_ticker, label FROM market_snapshots
                     WHERE run_id=? AND category='sports' AND series=?""", (run_id, series)):
        if "-" not in r["event_ticker"]:
            continue
        suf = r["event_ticker"].split("-", 1)[1]
        code = r["ticker"].rsplit("-", 1)[1]
        g = out.setdefault(suf, {"codes": {}})
        g["codes"][code] = r["label"]
    for suf, g in out.items():
        teams = suf[7:]  # after the date: away code then home code
        for code, team in g["codes"].items():
            if teams.startswith(code):
                g["away"] = team
            elif teams.endswith(code):
                g["home"] = team
    return out


def player_team(ticker, codes):
    """KXNBAPTS-26NOV20PHXUTA-PHXCGILLESPIE12-5 -> the team whose code starts 'PHXCGILLESPIE12'."""
    parts = (ticker or "").split("-")
    if len(parts) < 3:
        return None
    for code in sorted(codes, key=len, reverse=True):
        if parts[2].startswith(code):
            return codes[code]
    return None
STAT_WORDS = {"points": "points", "rebounds": "rebounds", "assists": "assists", "threes": "threes",
              "passing_yards": "passing yards", "rushing_yards": "rushing yards",
              "receiving_yards": "receiving yards", "receptions": "receptions"}


def kalshi_player(m):
    """'Collin Gillespie: 5+ points' -> 'Collin Gillespie'."""
    t = m.get("title") or m.get("label") or ""
    return t.split(":")[0].strip() if ":" in t else ""


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def latest_lines(db, league, since_iso):
    rows = db.q("""SELECT * FROM props_lines WHERE league=? AND fetched_at=(
                     SELECT MAX(fetched_at) FROM props_lines WHERE league=?) AND fetched_at>=?""",
                (league, league, since_iso))
    return rows


def run_props(up, run_id, environ=None):
    pc = up.cfg.get("props") or {}
    out = {"leagues": {}, "key": False}
    if not pc.get("enabled"):
        return out
    key = sgo_key(pc, environ)
    out["key"] = bool(key)
    if not key:
        return out
    every = float(pc.get("odds_every_hours", 8))
    lookahead = timedelta(hours=float(pc.get("lookahead_hours", 30)))
    min_books = int(pc.get("min_books", 2))
    since = (up.now - timedelta(hours=every)).isoformat(timespec="seconds")

    for lg in [x for x in (pc.get("leagues") or []) if x.get("enabled")]:
        name = lg["name"]
        c = out["leagues"].setdefault(name, {"markets": 0, "compared": 0, "picks": 0})
        # This run's games for the league, from the sports step.
        games = [r["event_ticker"] for r in up.db.q(
            """SELECT DISTINCT event_ticker FROM market_snapshots
               WHERE run_id=? AND category='sports' AND series=?""", (run_id, lg["game_series"]))]
        if not games:
            continue
        suffixes = {g.split("-", 1)[1] for g in games if "-" in g}
        info = game_info(up.db, run_id, lg["game_series"])

        # Sportsbook prop lines: reuse the last fetch if it's recent enough.
        rows = latest_lines(up.db, name, since)
        if not rows:
            try:
                events = fetch_events(up.http, key, lg["sgo_league"], _iso(up.now), _iso(up.now + lookahead))
            except Exception as e:
                msg = str(e)
                if getattr(e, "status", None) in (401, 403):
                    msg = "the props key was refused; check the SPORTSGAMEODDS_API_KEY secret"
                up.problems.append(f"{name} props: sportsbook odds unavailable ({msg})")
                continue
            batch = []
            for ev in events:
                lines, start = prop_lines(ev)
                for (who, stat, line), (p, n) in lines.items():
                    batch.append((up.now_iso, name, who, stat, line, p, n,
                                  start.isoformat() if start else None))
            up.db.many("INSERT INTO props_lines VALUES (?,?,?,?,?,?,?,?)", batch)
            up.db.x("INSERT OR REPLACE INTO sports_meta VALUES (?,?,?,?)",
                    (f"{name} props", up.now_iso, None, f"{len(events)} games"))
            up.db.commit()
            rows = latest_lines(up.db, name, since)
        if not rows:
            continue
        book = {(r["player"], r["stat"], r["line"]): r for r in rows}
        by_player = {}
        for r in rows:
            if r["books"] >= min_books:
                by_player.setdefault((r["player"], r["stat"]), []).append(r)
        est_on = bool(pc.get("estimate_nearby", True))
        est_max = float(pc.get("estimate_max_spreads", 1.5))
        est_bar = float(pc.get("estimate_min_ev_cents", 8))
        est_min_line = float(pc.get("estimate_min_line", 2.5))
        est_max_gap = float(pc.get("estimate_max_gap", 0.25))
        ks = dict(SPREAD_K, **(pc.get("spread_k") or {}))
        fetched = datetime.fromisoformat(rows[0]["fetched_at"])
        age_h = (up.now - fetched).total_seconds() / 3600
        when = fetched.astimezone(timezone(timedelta(hours=-5))).strftime("%I:%M %p").lstrip("0")

        for kseries, stat_key in (lg.get("kalshi_series") or {}).items():
            stat = STATS.get(stat_key)
            for suf in sorted(suffixes):
                try:
                    raw = up.kalshi.event_markets(f"{kseries}-{suf}")
                except Exception as e:
                    up.problems.append(f"{name} props: Kalshi {kseries} unavailable ({e})")
                    break
                g = info.get(suf) or {}
                matchup = (f"{g['away']} at {g['home']}" if g.get("away") and g.get("home") else "")
                for x in raw:
                    m = parse_market(x)
                    if (m["status"] or "") not in ("active", "open") or m["floor"] is None:
                        continue
                    if m["strike_type"] not in (None, "greater"):
                        continue
                    c["markets"] += 1
                    player = kalshi_player(x)
                    who = norm_name(player)
                    hit = book.get((who, stat, m["floor"]))
                    if hit and hit["books"] < min_books:
                        # Lines with no book behind them (the odds site's own consensus) can be
                        # placeholders, like 0.5 assists at 50%, so they aren't used.
                        hit = None
                    estimated = False
                    if hit:
                        p_over, line, nbooks, start_s = hit["p_over"], hit["line"], hit["books"], hit["start"]
                    elif est_on and by_player.get((who, stat)):
                        # No book has this exact number: stretch the nearest line the books do have.
                        # Only from lines real books list (the odds site's own consensus line can be a
                        # placeholder, like 0.5 assists at 50%), and not from tiny lines, where a
                        # player's total is too lumpy for a bell curve.
                        near = nearby_line(by_player[(who, stat)], m["floor"], min_books, est_min_line)
                        if near is None:
                            continue
                        p_over, dist = estimate_over(near["line"], near["p_over"], m["floor"], ks.get(stat_key, 1.0))
                        if dist > est_max:
                            continue
                        line, nbooks, start_s, estimated = near["line"], near["books"], near["start"], True
                        # A rough guess that lands far from Kalshi's price is more likely wrong than a find.
                        if too_far_from_kalshi(p_over, m, est_max_gap):
                            c["estimate_skipped"] = c.get("estimate_skipped", 0) + 1
                            continue
                    else:
                        continue
                    c["compared"] += 1
                    c["estimated"] = c.get("estimated", 0) + (1 if estimated else 0)
                    start = datetime.fromisoformat(start_s) if start_s else None
                    started = start is not None and start <= up.now + timedelta(minutes=10)
                    ctx = {"fresh": not started and age_h <= every + 1,
                           "stale_reason": "the game has started" if started else "sportsbook odds are out of date"}
                    words = STAT_WORDS.get(stat_key, stat_key)
                    over = int(m["floor"] + 0.5)
                    team = player_team(m["ticker"], g.get("codes") or {})
                    where = ", ".join(x for x in (matchup, game_time(start)) if x)
                    label = f"{player}{f' ({team})' if team else ''} {over}+ {words}" + (f", {where}" if where else "")
                    m2 = dict(m, label=label, no_ask_size=m.get("yes_bid_size"))
                    src = (f"{nbooks} sportsbooks" if nbooks else "the sportsbooks' consensus line")
                    how = (f"Estimated from the sportsbooks' line of {line:g} {words} (no book has {over}+ "
                           "exactly, so this is a rougher guess)" if estimated else f"Going by {src}")

                    def describe(side, prob, price, fee, ev_c, how=how, over=over, who=player, words=words):
                        what = f"{who} gets {over}+ {words}" if side == "yes" else f"{who} stays under {over} {words}"
                        return (f"{how} (odds read {when} ET, their cut removed), {what} "
                                f"{about(prob)} of the time. On Kalshi it's \"{who}: {over}+\". Kalshi sells "
                                f"{side.title()} at {price * 100:.0f}¢. After the {fee * 100:.1f}¢ fee, that's about "
                                f"{ev_c:.1f}¢ expected gain per contract. Check the injury report and minutes "
                                "before trusting it.")

                    gd = game_date(m["event_ticker"])
                    date = gd.isoformat() if gd else up.now.date().isoformat()
                    bar = est_bar if estimated else float(pc.get("min_ev_cents", 5))
                    for e in evaluate(m2, p_over, ctx, up.cfg["picks"], describe_fn=describe, min_ev_cents=bar,
                                      likely=not estimated):
                        c["picks"] += up.record(run_id, "props", name, m2, date, e,
                                                ESTIMATE_VERSION if estimated else MODEL_VERSION)
        up.db.commit()
    return out

