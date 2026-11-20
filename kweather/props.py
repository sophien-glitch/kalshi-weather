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

from .flag import about, evaluate
from .sources.kalshi import parse_market
from .sports import game_date
from .sources.sgo import STATS, fetch_events, norm_name, prop_lines, sgo_key

MODEL_VERSION = "sportsbook-props-v1"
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
                for x in raw:
                    m = parse_market(x)
                    if (m["status"] or "") not in ("active", "open") or m["floor"] is None:
                        continue
                    if m["strike_type"] not in (None, "greater"):
                        continue
                    c["markets"] += 1
                    player = kalshi_player(x)
                    hit = book.get((norm_name(player), stat, m["floor"]))
                    if not hit or (hit["books"] < min_books and hit["books"] != 0):
                        continue
                    c["compared"] += 1
                    start = datetime.fromisoformat(hit["start"]) if hit["start"] else None
                    started = start is not None and start <= up.now + timedelta(minutes=10)
                    ctx = {"fresh": not started and age_h <= every + 1,
                           "stale_reason": "the game has started" if started else "sportsbook odds are out of date"}
                    words = STAT_WORDS.get(stat_key, stat_key)
                    over = int(m["floor"] + 0.5)
                    label = f"{player} {over}+ {words}"
                    m2 = dict(m, label=label, no_ask_size=m.get("yes_bid_size"))
                    src = (f"{hit['books']} sportsbooks" if hit["books"] else "the sportsbooks' consensus line")

                    def describe(side, prob, price, fee, ev_c, label=label, src=src, over=over, who=player,
                                 words=words):
                        what = f"{who} gets {over}+ {words}" if side == "yes" else f"{who} stays under {over} {words}"
                        return (f"Going by {src} (odds read {when} ET, their cut removed), {what} "
                                f"{about(prob)} of the time. Kalshi sells {side.title()} at {price * 100:.0f}¢. "
                                f"After the {fee * 100:.1f}¢ fee, that's about {ev_c:.1f}¢ expected gain per "
                                "contract. Check the injury report and minutes before trusting it.")

                    gd = game_date(m["event_ticker"])
                    date = gd.isoformat() if gd else up.now.date().isoformat()
                    for e in evaluate(m2, hit["p_over"], ctx, up.cfg["picks"], describe_fn=describe,
                                      min_ev_cents=float(pc.get("min_ev_cents", 5))):
                        c["picks"] += up.record(run_id, "props", name, m2, date, e, MODEL_VERSION)
        up.db.commit()
    return out

