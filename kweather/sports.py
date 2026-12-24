"""Sports, single games: Kalshi's price for each team to win, compared with what
the sportsbooks' prices say, once their cut is taken out.

Be clear about what this is. The app has no sports model of its own. Big
sportsbooks' lines are about the best public estimate of a team's chances, so
when Kalshi sells a team noticeably cheaper than the books' no-cut chance, that
gap (minus Kalshi's fee) is the pick. Those gaps are usually small and close
fast, and the books' lines here can be a few hours old, so expect few picks.

Needs a free key from the-odds-api.com, saved as the ODDS_API_KEY secret.
Without it, the app still saves Kalshi's game prices but makes no sports picks.
Everything is read-only, and every pick is a practice bet.
"""
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

from . import college, hockey, rest
from .flag import about, evaluate
from .sources.kalshi import MONTHS, parse_market
from . import odds_budget, pinnacle
from .sources.odds import consensus, fetch_h2h, fetch_pinnacle, odds_key

MODEL_VERSION = "sportsbook-consensus-v1"
SECOND_SCHEMA = """CREATE TABLE IF NOT EXISTS second_opinions (
  run_id INTEGER, ticker TEXT, extra_cents REAL, note TEXT, PRIMARY KEY (run_id, ticker)
)"""
GAME_DATE_RE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})")
EASTERN = timezone(timedelta(hours=-5))


def game_time(start):
    """A game's start for people, Eastern time: 'Fri 7:30 PM'."""
    if not start:
        return ""
    t = start.astimezone(EASTERN)
    return f"{t.strftime('%a')} {t.strftime('%I:%M %p').lstrip('0')} ET"


def game_date(event_ticker):
    """KXNFLGAME-25OCT06KCJAC -> date(2025, 10, 6)."""
    m = GAME_DATE_RE.search(event_ticker or "")
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return date(2000 + int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)))
    except ValueError:
        return None


def _norm(s):
    # Accents off first, so the books' "Montréal" matches Kalshi's "Montreal".
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    # Kalshi writes "Miami (FL)"; the books write "Miami Hurricanes".
    s = re.sub(r"\(fl\)", " ", s.lower())
    s = re.sub(r"[^a-z0-9 ]", " ", s.replace("&", " and "))
    words = ["state" if w in ("st", "st.") else w for w in s.split()]
    return " ".join(words)


def team_matches(label, team):
    """Kalshi names a team by its city or school ("Kansas City"); books use the
    full name ("Kansas City Chiefs"). Also accepts the nickname alone."""
    l, t = _norm(label), _norm(team)
    if not l or not t:
        return False
    if l == t or t.endswith(" " + l):
        return True
    # "Kansas City" -> "Kansas City Chiefs"; "Los Angeles L" -> "Los Angeles Lakers"
    lw, tw = l.split(), t.split()
    return (len(lw) <= len(tw) and lw[:-1] == tw[:len(lw) - 1]
            and tw[len(lw) - 1].startswith(lw[-1]))


def match_game(labels, kdate, odds_events):
    """Finds the one sportsbook game for a Kalshi game with two teams.
    Both teams have to match, on the same day give or take one (time zones).
    Returns (event, {label: team}) or (None, why)."""
    a, b = labels
    hits = []
    for ev in odds_events:
        try:
            start = datetime.fromisoformat(str(ev.get("commence_time")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if kdate and abs((start.astimezone(EASTERN).date() - kdate).days) > 1:
            continue
        h, w = ev.get("home_team"), ev.get("away_team")
        straight = team_matches(a, h) and team_matches(b, w)
        crossed = team_matches(a, w) and team_matches(b, h)
        if straight != crossed:  # exactly one way round
            hits.append((ev, {a: h, b: w} if straight else {a: w, b: h}))
    if len(hits) == 1:
        return hits[0]
    return None, ("no sportsbook game matched" if not hits else "more than one sportsbook game matched")


def _leagues(cfg):
    return [lg for lg in ((cfg.get("sports") or {}).get("leagues") or []) if lg.get("enabled")]


DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def schedule_day(now):
    """The Eastern day a run counts toward: runs before 3 AM belong to the night before,
    so a Sunday-night check at 12:30 AM still counts as Sunday."""
    return (now.astimezone(EASTERN) - timedelta(hours=3)).date()


def odds_interval(lg, base_every, game_dates, now):
    """Hours between sportsbook odds checks for a league right now, or None for no check.

    A league without odds_by_day is checked every odds_every_hours, as before. With it,
    the day's entry sets the gap (24 means once that day), and a day Kalshi lists one of
    the league's games on (a holiday game, say) is checked at least every
    game_day_every_hours. Any other day gets no check at all."""
    by_day = lg.get("odds_by_day")
    if not by_day:
        return base_every
    day = schedule_day(now)
    every = by_day.get(DAYS[day.weekday()])
    every = float(every) if every else None
    if day in game_dates and lg.get("game_day_every_hours"):
        g = float(lg["game_day_every_hours"])
        every = min(every, g) if every else g
    return every


def latest_odds(db, league, since_iso):
    rows = db.q("""SELECT * FROM sports_odds WHERE league=? AND fetched_at=(
                     SELECT MAX(fetched_at) FROM sports_odds WHERE league=?) AND fetched_at>=?""",
                (league, league, since_iso))
    return [dict(r) for r in rows]


def recently_checked(db, league, since_iso):
    """True when the league's sportsbook odds were asked for at or after since_iso,
    whether or not any game came back with enough books."""
    r = db.q("SELECT fetched_at FROM sports_meta WHERE league=?", (league,))
    return bool(r and r[0]["fetched_at"] and r[0]["fetched_at"] >= since_iso)


def _odds_as_events(rows):
    """Saved rows back into the shape match_game reads."""
    return [{"id": r["event_id"], "commence_time": r["commence_time"], "home_team": r["home"],
             "away_team": r["away"], "_probs": {r["home"]: r["home_prob"], r["away"]: r["away_prob"]},
             "_books": r["books"], "_fetched_at": r["fetched_at"]} for r in rows]


def run_sports(up, run_id, environ=None):
    """One pass over every enabled league. Returns counts for the run log."""
    sc = up.cfg.get("sports") or {}
    out = {"leagues": {}, "key": False}
    if not sc.get("enabled"):
        return out
    key = odds_key(sc, environ)
    out["key"] = bool(key)
    every_default = float(sc.get("odds_every_hours", 4))
    lookahead = timedelta(hours=float(sc.get("lookahead_hours", 48)))
    min_books = int(sc.get("min_books", 3))
    today_et = up.now.astimezone(EASTERN).date()
    budget = odds_budget.status(sc, up.db, up.now) if key else None
    told_out = False
    for lg in _leagues(up.cfg):
        name = lg["name"]
        every = float(lg.get("odds_every_hours", every_default))
        c = out["leagues"].setdefault(name, {"games": 0, "matched": 0, "picks": 0})
        try:
            raw = up.kalshi.open_markets(lg["kalshi_series"])
        except Exception as e:
            up.problems.append(f"{name}: Kalshi game prices unavailable ({e})")
            continue
        up.db.save_raw(run_id, up.now_iso, "kalshi", lg["kalshi_series"], raw)
        games = {}
        for m in (parse_market(x) for x in raw):
            d = game_date(m["event_ticker"])
            if d is None or d < today_et - timedelta(days=1) or d > (up.now + lookahead).astimezone(EASTERN).date():
                continue
            m["market_date"] = d
            m["no_ask_size"] = m["yes_bid_size"]  # buying No matches a Yes bid
            games.setdefault(m["event_ticker"], []).append(m)
        up.db.many("INSERT INTO market_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   [(run_id, up.now_iso, "sports", name, lg["kalshi_series"], m["ticker"], m["event_ticker"],
                     m["market_date"].isoformat(), m["label"], None, None, None, m["yes_bid"], m["yes_ask"],
                     m["no_bid"], m["no_ask"], m["yes_ask_size"], m["yes_bid_size"], m["volume"], m["status"])
                    for ms in games.values() for m in ms])
        c["games"] = len(games)
        if not key or not games:
            continue

        # Sportsbook odds: reuse the last fetch if it's recent enough (saves credits).
        # Leagues on a game-day schedule (NFL) skip quiet days and check more often on game days.
        fresh_h = every + 1
        slack = 0.0
        if lg.get("odds_by_day"):
            dates = {m["market_date"] for ms in games.values() for m in ms}
            every = odds_interval(lg, every, dates, up.now)
            if every is None:
                c["odds"] = "no check today"
                continue
            # Odds older than the league's usual gap are never trusted, even on a once-a-day check.
            fresh_h = min(every, float(lg.get("odds_every_hours", every_default))) + 1
            slack = 1 / 3  # runs start a few minutes late; don't let that skip a check
        since = (up.now - timedelta(hours=every - slack)).isoformat(timespec="seconds")
        rows = latest_odds(up.db, name, since)
        if not rows and recently_checked(up.db, name, since):
            # Checked recently and no game had enough books (women's college games, say):
            # don't spend another credit asking again every run.
            c["odds"] = "no game had enough sportsbooks at the last check"
            continue
        if not rows and budget and budget["out"]:
            # Dec 24: the month's credits are used up; asking again only gets refused.
            c["odds"] = "credits used up this month"
            if not told_out:
                up.problems.append(odds_budget.out_note(up.now))
                told_out = True
            continue
        if not rows and budget and budget["over"] and odds_budget.practice_league(lg, up.cfg):
            # Dec 24 (her yes): ahead of the month's pace, so practice-only leagues wait and
            # the leagues that can show on Bet now keep the credits.
            c["odds"] = "waiting to save credits for Bet now leagues"
            continue
        if not rows:
            try:
                events, left = fetch_h2h(up.http, key, lg["odds_sport"], sc.get("odds_regions", "us"))
            except Exception as e:
                msg = str(e)
                if odds_budget.out_of_credits(e):
                    odds_budget.record(up.db, up.now_iso, 0)
                    if budget is not None:
                        budget["out"] = True
                    c["odds"] = "credits used up this month"
                    if not told_out:
                        up.problems.append(odds_budget.out_note(up.now))
                        told_out = True
                    continue
                if getattr(e, "status", None) in (401, 403):
                    msg = "the odds key was refused; check the ODDS_API_KEY secret"
                up.problems.append(f"{name}: sportsbook odds unavailable ({msg})")
                continue
            odds_budget.record(up.db, up.now_iso, left)
            up.db.save_raw(run_id, up.now_iso, "odds_api", lg["odds_sport"], events)
            for ev in events:
                probs, n = consensus(ev, min_books)
                if probs:
                    up.db.x("INSERT INTO sports_odds VALUES (?,?,?,?,?,?,?,?,?)",
                            (up.now_iso, name, ev.get("id"), ev.get("commence_time"), ev["home_team"],
                             ev["away_team"], probs[ev["home_team"]], probs[ev["away_team"]], n))
            if (pinnacle.enabled(sc) and lg.get("pinnacle", True) and pinnacle.credits_ok(sc, left)
                    and not (budget and budget["over"])):
                # Practice only: Pinnacle's prices, read at the same moment (1 more credit).
                try:
                    pev, pleft = fetch_pinnacle(up.http, key, lg["odds_sport"])
                    up.db.save_raw(run_id, up.now_iso, "odds_api_pinnacle", lg["odds_sport"], pev)
                    c["pinnacle_games"] = pinnacle.save_odds(up.db, up.now_iso, name, pev)
                    left = pleft or left
                    odds_budget.record(up.db, up.now_iso, left)
                except Exception as e:
                    up.problems.append(f"{name}: Pinnacle odds unavailable ({e})")
            up.db.x("INSERT OR REPLACE INTO sports_meta VALUES (?,?,?,?)",
                    (name, up.now_iso, left, None))
            up.db.commit()
            rows = latest_odds(up.db, name, since)
        odds_events = _odds_as_events(rows)
        if not odds_events:
            continue
        pin_events = pinnacle.latest(up.db, name, since) if pinnacle.enabled(sc) else []
        fetched = datetime.fromisoformat(odds_events[0]["_fetched_at"])
        age_h = (up.now - fetched).total_seconds() / 3600
        when = fetched.astimezone(EASTERN).strftime("%I:%M %p").lstrip("0")

        # Hockey: starting goalies and injury news, which often land after the odds were read.
        news = None
        hc = lg.get("news") or {}
        if hc.get("enabled") and lg.get("name") == "NHL":
            days = {m["market_date"] for ms in games.values() for m in ms
                    if today_et - timedelta(days=1) <= m["market_date"] <= today_et + timedelta(days=1)}
            try:
                c["news"] = hockey.refresh(up, hc, days)
                news = hockey.News(up.db, hc, up.now)
            except Exception as e:
                up.problems.append(f"{name}: goalie and injury news unavailable ({str(e)[:160]})")
            c.setdefault("late_news", 0)

        # NHL back-to-backs, and ESPN's own prediction for college games: second opinions
        # that never change the chance, only ask a bigger edge before backing a team.
        rc = lg.get("rest") or {}
        tired = None
        if rc.get("enabled") and name == "NHL":
            try:
                c["schedule"] = rest.refresh(up, float(rc.get("every_hours", 6)))
                tired = lambda team, day: rest.status(up.db, team, day)
            except Exception as e:
                up.problems.append(f"{name}: NHL schedule unavailable, back-to-backs not checked ({str(e)[:120]})")
        ec = lg.get("espn") or {}
        espn_op = None
        if ec.get("enabled") and name in college.SPORTS:
            espn_op = college.Opinions(up, name, ec)

        for evt, ms in games.items():
            if len(ms) != 2:
                continue  # a draw option or something unusual: skipped
            ev, mapping = match_game([m["label"] for m in ms], ms[0]["market_date"], odds_events)
            if ev is None:
                continue
            c["matched"] += 1
            start = datetime.fromisoformat(str(ev["commence_time"]).replace("Z", "+00:00"))
            started = start <= up.now + timedelta(minutes=10)
            other = {ms[0]["label"]: ms[1]["label"], ms[1]["label"]: ms[0]["label"]}
            gn = news.game(ev["home_team"], ev["away_team"], start, fetched) if news else None
            if gn and gn["late"] and not started:
                c["late_news"] += 1
            seconds = {}
            if tired and not started:
                rested = {t: tired(t, ms[0]["market_date"]) for t in (ev["home_team"], ev["away_team"])}
                for m in ms:
                    mine, theirs = rested[mapping[m["label"]]], rested[mapping[other[m["label"]]]]
                    if mine and not theirs:
                        extra = float(rc.get("travel_bar_cents" if mine["travel"] else "bar_cents", 2))
                        seconds[m["label"]] = (extra, (
                            f"{m['label']} played last night{' in another city' if mine['travel'] else ''} "
                            f"and {other[m['label']]} didn't. Teams on the second night of back-to-back games "
                            "have won less often than usual, so this needed "
                            f"{extra:.0f}¢ more edge than usual."))
                    elif theirs and not mine:
                        seconds[m["label"]] = (0.0, f"{other[m['label']]} played last night and "
                                                    f"{m['label']} didn't.")
            if espn_op and not started:
                hp = espn_op.chance(ev["home_team"], ev["away_team"], ms[0]["market_date"])
                if hp is not None:
                    for m in ms:
                        team = mapping[m["label"]]
                        ep = hp if team == ev["home_team"] else 1 - hp
                        books = ev["_probs"][team]
                        gap = books - ep
                        if gap * 100 >= float(ec.get("disagree_points", 10)):
                            extra = float(ec.get("bar_cents", 3))
                            seconds[m["label"]] = (extra, (
                                f"ESPN's model gives {m['label']} only {ep:.0%}, so this needed "
                                f"{extra:.0f}¢ more edge than usual."))
                        else:
                            seconds[m["label"]] = (0.0, f"ESPN's model gives {m['label']} {ep:.0%}.")
            if seconds:
                # Kept for smaller bets, which must clear the same extra edge and carry the note.
                up.db.x(SECOND_SCHEMA)
                up.db.many("INSERT OR REPLACE INTO second_opinions VALUES (?,?,?,?)",
                           [(run_id, m["ticker"], seconds[m["label"]][0], seconds[m["label"]][1])
                            for m in ms if m["label"] in seconds])
            if pin_events:
                pev, pmap = match_game([m["label"] for m in ms], ms[0]["market_date"], pin_events)
                if pev is not None:
                    pk = pinnacle.practice_pick(ms, pmap, pev, ev, up.cfg, up.now, start)
                    if pk:
                        c["pinnacle_practice"] = c.get("pinnacle_practice", 0) + pinnacle.record(
                            up.db, up.now_iso, name, ms[0]["market_date"].isoformat(), pk)
            for m in ms:
                p = ev["_probs"][mapping[m["label"]]]
                extra, second = seconds.get(m["label"], (0.0, ""))
                ctx = {"fresh": not started and age_h <= fresh_h,
                       "stale_reason": "the game has started" if started else "sportsbook odds are out of date"}
                if gn and gn["late"] and ctx["fresh"]:
                    ctx = {"fresh": False, "stale_reason": "news since the sportsbook odds were read: "
                           + "; ".join(gn["late"])}
                team, opp = m["label"], other[m["label"]]
                label = f"{team} to beat {opp}, {game_time(start)}"
                m2 = dict(m, label=label, starts_at=start.isoformat())  # for the closing price check

                def describe(side, prob, price, fee, ev_c, team=team, opp=opp, n=ev["_books"], gn=gn,
                             second=second):
                    who = team if side == "yes" else opp
                    head = (f"Sportsbooks ({n} books, odds read {when} ET, their cut removed) give "
                            f"{who} {about(prob)} to win. Kalshi sells {side.title()} on {team} at "
                            f"{price * 100:.0f}¢. After the {fee * 100:.1f}¢ fee, that's about {ev_c:.1f}¢ "
                            "a share on average. " + (second + " " if second else ""))
                    if gn is None:
                        return head + ("Check for late news (injuries, lineups) before trusting it: "
                                       "the books may have moved since.")
                    told = ". ".join(gn["notes"])
                    return head + (f"{told}. " if told else "No goalie or injury news found yet. ") + \
                        ("Nothing important came out after the odds were read. A goalie change right "
                         "before the game can still move it, so check the starters before you bet.")

                # Yes on each team only: No on one team is the same bet as Yes on the other.
                for e in evaluate(m2, p, ctx, up.cfg["picks"], describe_fn=describe,
                                  min_ev_cents=float(sc.get("min_ev_cents", 4)) + extra)[:1]:
                    c["picks"] += up.record(run_id, "sports", name, m2, m["market_date"].isoformat(), e,
                                            MODEL_VERSION)
    return out
