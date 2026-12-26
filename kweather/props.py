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

from . import playerstats
from .flag import about, evaluate
from .sources.kalshi import parse_market
from .sports import game_date, game_time
from .sources.sgo import STATS, fetch_events, norm_name, prop_lines, sgo_key

MODEL_VERSION = "sportsbook-props-v1"
ESTIMATE_VERSION = "sportsbook-props-estimate-v1"
# A book's own price for Kalshi's exact line, from its alternate-line ladder (Nov 29).
ALT_VERSION = "sportsbook-props-alt-v1"
# With recent games and injury news (v2): exact book lines get a small share from
# recent games; stretched lines are half recent games; no line at all = recent
# games blended with Kalshi's price.
# v3 adds tonight's game: blowout risk, game total, rest, NFL weather, teammates out
# (context.py), and centers recent-games curves on the middle game.
STATS_VERSION = "props-books-recent-games-v3"
STATS_ESTIMATE_VERSION = "props-estimate-recent-games-v3"
RECENT_ONLY_VERSION = "props-recent-games-kalshi-v3"
N01 = NormalDist()
# How much a player's total typically swings around the usual number, as
# spread = k * sqrt(line). Rough rules of thumb, used only to stretch a book's
# line to Kalshi's nearby rungs (config.yaml can override them).
SPREAD_K = {"points": 1.45, "rebounds": 1.05, "assists": 1.0, "threes": 0.95,
            "passing_yards": 4.2, "rushing_yards": 3.9, "receiving_yards": 4.0, "receptions": 0.95}



def late_words(names):
    """'News after these odds were read: Chase Brown is out' (closing.late_mate reads it back)."""
    names = list(names)[:3]
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"News after these odds were read: {who} {'is' if len(names) == 1 else 'are'} out"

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


def shift_for_news(p_over, line, floor, k, f, cap):
    """Moves a sportsbook's chance for news the books haven't caught up with (a teammate
    ruled out after their odds were read): the player's usual number times `f`, on the same
    bell curve used to stretch lines. Never by more than `cap`."""
    if f == 1.0 or line is None:
        return p_over
    sd = max(0.5, k * max(line, 0.5) ** 0.5)
    mu = line + sd * N01.inv_cdf(min(max(p_over, 0.02), 0.98))
    p_new = 1 - N01.cdf((floor - mu * f) / sd)
    return p_over + max(-cap, min(cap, p_new - p_over))


def against(e, priced, cut):
    """True when what sportsbooks already know about tonight works against this side:
    fewer expected for an over (Yes), more for an under (No)."""
    return (e["side"] == "yes" and priced <= 1 - cut) or (e["side"] == "no" and priced >= 1 + cut)


def player_key(ticker):
    """KXNBAPTS-26NOV23SASSAC-SASSCASTLE5-25 -> ('26NOV23SASSAC', 'SASSCASTLE5'): one player in one
    game, the same across points, rebounds, assists and threes."""
    parts = ticker.split("-")
    return (parts[1], parts[2]) if len(parts) >= 4 else (ticker, "")


def record_per_player(up, run_id, league, pending, c, most=1):
    """Saves at most `most` prop picks per player per game. Picks on the same player (20+, 25+
    and 30+ points No, say) mostly win or lose together, so several of them are one bet made
    several times. Prefers a line the sportsbooks list exactly over a stretched guess, then the
    bigger expected gain. Picks from earlier runs count toward the limit and are kept. The rest
    are saved as skipped evaluations. Earlier practice-only picks (closing.practice_only, such
    as ones shown on old odds) don't count, so a fresh pick on that player can still be made."""
    from .closing import practice_only
    taken = {}
    for g in {player_key(m["ticker"])[0] for m, *_ in pending}:
        for r in up.db.q("""SELECT ticker, side, category, price, created_at, odds_at FROM picks
                            WHERE category='props' AND event_ticker LIKE ?""", (f"%-{g}",)):
            if practice_only(r, up.cfg, r["created_at"]):
                continue
            taken.setdefault(player_key(r["ticker"]), set()).add((r["ticker"], r["side"]))
    keep, by_player = set(), {}
    for i, (m, _, e, _, _, est) in enumerate(pending):
        k = player_key(m["ticker"])
        if (m["ticker"], e["side"]) in taken.get(k, set()):
            keep.add(i)   # the same pick again: keeps it current
        else:
            by_player.setdefault(k, []).append(i)
    for k, idx in by_player.items():
        room = most - len(taken.get(k, set()))
        idx.sort(key=lambda i: (not pending[i][5], pending[i][2]["ev_cents"]), reverse=True)
        keep.update(idx[:max(0, room)])
    n = 0
    for i, (m, date, e, version, player, _) in enumerate(pending):
        if i not in keep:
            e = dict(e, flagged=0, reason=None, skip_reason=f"already a pick on {player} in this game")
            c["same_player_skipped"] = c.get("same_player_skipped", 0) + 1
        n += up.record(run_id, "props", league, m, date, e, version)
    return n

CUT_SCHEMA = """CREATE TABLE IF NOT EXISTS cut_practice (
  id INTEGER PRIMARY KEY, created_at TEXT, ticker TEXT, event_ticker TEXT, market_date TEXT,
  label TEXT, side TEXT, prob REAL, price REAL, fee REAL, ev_cents REAL, kind TEXT,
  result TEXT, settled_at TEXT, pnl_dollars REAL, UNIQUE (ticker, side))"""


def cut_pick(sev, real, cfg):
    """True when stretching the books' main line would have made this No a pick or a smaller
    bet, but the books' own price for the line doesn't: one of the picks the real prices cut."""
    pc = cfg.get("picks") or {}
    sc = pc.get("smaller") or {}
    min_ev = float(sc.get("min_ev_cents", 1))
    p, price, fee = sev["prob"], sev["price"], sev["fee"]
    if price is None or fee is None or sev["ev_cents"] is None:
        return False
    top = float((pc.get("likely") or {}).get("max_trusted_prob", 0.97))
    ok = (sev["ev_cents"] >= min_ev and p >= float(sc.get("min_prob", 0.5)) and p > price
          and float(pc.get("min_price_cents", 10)) / 100 <= price <= float(sc.get("max_price_cents", 95)) / 100
          and (sev["contracts_available"] or 0) >= int(pc.get("min_contracts_available", 20))
          and min(p, top) - price - fee > 0)
    return ok and (real["ev_cents"] is None or real["ev_cents"] < min_ev)


def record_cut_practice(up, cands):
    """Logs cut picks as practice only (never on Bet now), one per player per game, at the
    first price the app saw: what you'd have paid. Graded with the other picks (settle.py)."""
    up.db.x(CUT_SCHEMA)
    best = {}
    for m, date, e in cands:
        k = player_key(m["ticker"])
        if k not in best or e["ev_cents"] > best[k][2]["ev_cents"]:
            best[k] = (m, date, e)
    taken = {player_key(r["ticker"]) for r in up.db.q("SELECT ticker FROM cut_practice")}
    n = 0
    bar = float(((up.cfg.get("props") or {}).get("estimate_min_ev_cents", 8)))
    for k, (m, date, e) in best.items():
        if k in taken:
            continue
        up.db.x("""INSERT OR IGNORE INTO cut_practice (created_at, ticker, event_ticker, market_date, label,
                   side, prob, price, fee, ev_cents, kind) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (up.now_iso, m["ticker"], m["event_ticker"], date, m["label"], e["side"], e["prob"],
                 e["price"], e["fee"], e["ev_cents"], "pick" if e["ev_cents"] >= bar else "smaller"))
        n += 1
    return n


SAFER_SCHEMA = """CREATE TABLE IF NOT EXISTS safer_practice (
  id INTEGER PRIMARY KEY, created_at TEXT, pick_ticker TEXT, pick_price REAL, pick_fee REAL,
  ticker TEXT, event_ticker TEXT, market_date TEXT, label TEXT, side TEXT, price REAL, fee REAL,
  result TEXT, settled_at TEXT, pnl_dollars REAL, UNIQUE (pick_ticker, side))"""


def _line_of(ticker):
    """KXNBA3PT-26DEC01ATLMIA-ATLJJOHNSON1-3 -> ('KXNBA3PT-26DEC01ATLMIA-ATLJJOHNSON1', 3.0), or
    (ticker, None) when the last part isn't a number."""
    base, _, suf = ticker.rpartition("-")
    try:
        return base, float(suf)
    except ValueError:
        return ticker, None


def safer_line(pick_ticker, markets):
    """The next safer line for a No pick: the same player and stat at the next higher number
    Kalshi lists (No on 5+ threes for a No on 3+), from {ticker: market}, priced for No. None
    when there isn't one."""
    base, n = _line_of(pick_ticker)
    if n is None:
        return None
    best = None
    for t, m in markets.items():
        b2, n2 = _line_of(t)
        if b2 != base or n2 is None or n2 <= n:
            continue
        price = m.get("no_ask")
        if price is None or not 0 < price < 1:
            continue
        if best is None or n2 < best[0]:
            best = (n2, m)
    return best[1] if best else None


def record_safer_lines(up):
    """Practice only: logs each open No prop pick's next safer line once, at its No price now
    (what you'd have paid for the safer bet instead), 1 share, graded like the picks (settle.py).
    Never on Bet now. Returns how many were logged."""
    pc = (up.cfg.get("picks") or {}).get("safer_practice") or {}
    markets = getattr(up, "prop_markets", None) or {}
    if not pc.get("enabled") or not markets:
        return 0
    from .fees import fee_per_contract
    up.db.x(SAFER_SCHEMA)
    rate = float(up.cfg["picks"].get("fee_rate", 0.07))
    stake = int(up.cfg["picks"].get("paper_stake", 10))
    done = {r["pick_ticker"] for r in up.db.q("SELECT pick_ticker FROM safer_practice")}
    n = 0
    for p in up.db.q("""SELECT ticker, price, fee, label FROM picks
                        WHERE category='props' AND side='no' AND result IS NULL"""):
        if p["ticker"] in done:
            continue
        m = safer_line(p["ticker"], markets)
        if not m:
            continue
        _, was = _line_of(p["ticker"])
        _, now = _line_of(m["ticker"])
        label = (p["label"] or "").replace(f" {was:g}+ ", f" {now:g}+ ", 1) or m["label"]
        price = m["no_ask"]
        up.db.x("""INSERT OR IGNORE INTO safer_practice (created_at, pick_ticker, pick_price, pick_fee, ticker,
                   event_ticker, market_date, label, side, price, fee) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (up.now_iso, p["ticker"], p["price"], p["fee"], m["ticker"], m["event_ticker"],
                 m["market_date"].isoformat() if hasattr(m["market_date"], "isoformat") else m["market_date"],
                 label, "no", price, fee_per_contract(price, stake, rate)))
        n += 1
    return n


def last_read_time(now, times):
    """The latest of the day's set odds-read times (props leagues' odds_at_et, "HH:MM" US Eastern)
    at or before `now`, today or yesterday, as an aware datetime; None when no times are set."""
    if not times:
        return None
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:
        et = timezone(timedelta(hours=-5))
    local = now.astimezone(et)
    best = None
    for back in (0, 1):
        day = (local - timedelta(days=back)).date()
        for t in times:
            hh, mm = (int(x) for x in str(t).split(":"))
            at = datetime(day.year, day.month, day.day, hh, mm, tzinfo=et)
            if at <= local and (best is None or at > best):
                best = at
        if best is not None:
            return best
    return best


def read_times(db, lg, now):
    """The league's set odds-read times for today ("HH:MM" US Eastern): odds_at_et, plus
    early_read_et when today's first game starts before early_game_before_et (Dec 25, her yes:
    on Christmas the first NBA game tipped at noon, the same time as the first read, so the
    morning's picks sat on last night's odds). Game starts come from the last saved sportsbook
    lines, which look 30 hours ahead."""
    times = list(lg.get("odds_at_et") or [])
    early, before = lg.get("early_read_et"), lg.get("early_game_before_et")
    if not (early and before and times) or db is None:
        return times
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:
        et = timezone(timedelta(hours=-5))
    today = now.astimezone(et).date()
    try:
        rows = db.q("""SELECT DISTINCT start FROM props_lines WHERE league=? AND start IS NOT NULL AND fetched_at=(
                         SELECT MAX(fetched_at) FROM props_lines WHERE league=?)""", (lg.get("name"), lg.get("name")))
    except Exception:
        return times
    bh, bm = (int(x) for x in str(before).split(":"))
    for r in rows:
        try:
            t = datetime.fromisoformat(str(r["start"]).replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        t = t.astimezone(et)
        if t.date() == today and (t.hour, t.minute) < (bh, bm):
            return sorted(set(times) | {str(early)})
    return times


def odds_since(now, lg, every):
    """The oldest saved fetch of a league's prop odds still worth reusing, as a UTC ISO string
    (props_lines.fetched_at is UTC and compared as text): odds read in the last `every` hours
    and not before the latest of the league's odds_at_et times that has passed."""
    cutoff = now - timedelta(hours=every)
    at = last_read_time(now, lg.get("odds_today_et") or lg.get("odds_at_et"))
    if at is not None and at > cutoff:
        cutoff = at
    return cutoff.astimezone(timezone.utc).isoformat(timespec="seconds")


def run_props(up, run_id, environ=None):
    pc = up.cfg.get("props") or {}
    out = {"leagues": {}, "key": False}
    if not pc.get("enabled"):
        return out
    key = sgo_key(pc, environ)
    out["key"] = bool(key)
    if not key:
        return out
    sc = pc.get("stats") or {}
    every = float(pc.get("odds_every_hours", 8))
    lookahead = timedelta(hours=float(pc.get("lookahead_hours", 30)))
    min_books = int(pc.get("min_books", 2))
    min_alt_books = int(pc.get("min_alt_books", 1))
    # Picks the books' own far-line prices cut (Nov 30) are tracked as practice, and a kind
    # that beats its price for long enough is priced the old way again (closing.cut_ready).
    cpc = (up.cfg.get("picks") or {}).get("cut_practice") or {}
    # Every open prop market seen this run, for the safer-line test (record_safer_lines).
    seen = getattr(up, "prop_markets", None)
    if seen is None:
        seen = {}
        up.prop_markets = seen
    cut_on = bool(cpc.get("enabled", False)) and bool(pc.get("use_alt_lines", True))
    try:
        from .closing import cut_ready
        cut_back = set(cut_ready(up.db, up.cfg)) if cut_on else set()
    except Exception:
        cut_back = set()

    for lg in [x for x in (pc.get("leagues") or []) if x.get("enabled")]:
        name = lg["name"]
        # Dec 4: NBA prop odds read at set times before games (odds_at_et) as well as every
        # odds_every_hours; picks first flagged on odds 3 to 8 hours old lost the most.
        lg_every = float(lg.get("odds_every_hours", every))
        lg["odds_today_et"] = read_times(up.db, lg, up.now)   # the page's "next read" uses these too
        since = odds_since(up.now, lg, lg_every)
        c = out["leagues"].setdefault(name, {"markets": 0, "compared": 0, "picks": 0})
        info = None
        if sc.get("enabled") and lg.get("stats", True) and name in playerstats.SPORT:
            lsc = {**sc, **((sc.get("by_league") or {}).get(name) or {})}
            c["stats"] = playerstats.refresh(up, name, lsc)
            info = playerstats.LeagueInfo(up.db, name, lsc, up.now)
        # This run's games for the league, from the sports step.
        games = [r["event_ticker"] for r in up.db.q(
            """SELECT DISTINCT event_ticker FROM market_snapshots
               WHERE run_id=? AND category='sports' AND series=?""", (run_id, lg["game_series"]))]
        if not games:
            continue
        suffixes = {g.split("-", 1)[1] for g in games if "-" in g}
        ginfo = game_info(up.db, run_id, lg["game_series"])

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
                events = None
            if events is not None:
                try:   # Dec 26 (her yes): game spreads and totals for the practice test (game_lines.py)
                    from .game_lines import save_lines
                    save_lines(up.db, name, events, up.now_iso)
                except Exception as e:
                    up.problems.append(f"{name}: game spreads and totals not saved ({str(e)[:80]})")
                try:   # practice only: Novig's own price for the same props (new_sources.py)
                    from .new_sources import save_novig
                    save_novig(up, name, events)
                except Exception as e:
                    up.problems.append(f"{name} props: Novig practice prices not saved ({str(e)[:80]})")
                batch = []
                use_alts = bool(pc.get("use_alt_lines", True))
                for ev in events:
                    got = prop_lines(ev, alts=use_alts)
                    lines, start, alt_keys = got if use_alts else (got[0], got[1], set())
                    for lk, (p, n) in lines.items():   # not `key`: that name holds the odds key for the next league
                        who, stat, line = lk
                        batch.append((up.now_iso, name, who, stat, line, p, n,
                                      start.isoformat() if start else None, 1 if lk in alt_keys else 0))
                up.db.many("""INSERT INTO props_lines (fetched_at, league, player, stat, line, p_over, books,
                              start, alt) VALUES (?,?,?,?,?,?,?,?,?)""", batch)
                up.db.x("INSERT OR REPLACE INTO sports_meta VALUES (?,?,?,?)",
                        (f"{name} props", up.now_iso, None, f"{len(events)} games"))
                up.db.commit()
                rows = latest_lines(up.db, name, since)
        if not rows and info is None:
            continue
        book = {(r["player"], r["stat"], r["line"]): r for r in rows}
        by_player = {}
        for r in rows:
            if r["books"] >= min_books and not ("alt" in r.keys() and r["alt"]):
                by_player.setdefault((r["player"], r["stat"]), []).append(r)  # stretch only from main lines
        est_on = bool(pc.get("estimate_nearby", True))
        est_max = float(pc.get("estimate_max_spreads", 1.5))
        est_bar = float(pc.get("estimate_min_ev_cents", 8))
        est_min_line = float(pc.get("estimate_min_line", 2.5))
        est_max_gap = float(pc.get("estimate_max_gap", 0.25))
        # How much of the app's edge on a No (under) to trust; None leaves it as is.
        no_trust = pc.get("no_trust")
        no_trust = None if no_trust is None else float(no_trust)
        ks = dict(SPREAD_K, **(pc.get("spread_k") or {}))
        fetched = datetime.fromisoformat(rows[0]["fetched_at"]) if rows else up.now
        age_h = (up.now - fetched).total_seconds() / 3600
        when = fetched.astimezone(timezone(timedelta(hours=-5))).strftime("%I:%M %p").lstrip("0")
        ew = float(sc.get("exact_line_weight", 0.1))
        sw = float(sc.get("stretched_line_weight", 0.25))
        kw = float(sc.get("kalshi_weight", 0.4))
        ecap = float(sc.get("exact_max_shift", 0.03))
        scap = float(sc.get("stretched_max_shift", 0.05))
        r_gap = float(sc.get("recent_only_max_gap", 0.2))
        r_extra = float(sc.get("recent_only_extra_cents", 2))
        full_n = float(sc.get("full_weight_games", 12))

        def nudge(base, form, w, cap):
            """Moves a price toward the recent-games rate, by less when there are fewer games
            to go on, and never by more than `cap`: books already know most of what recent
            games say (and things they don't, like a new role)."""
            shift = w * min(1.0, form["n"] / full_n) * (form["p"] - base)
            return base + max(-cap, min(cap, shift))
        min_minutes = float(sc.get("min_minutes", 12))
        q_extra = float(sc.get("questionable_extra_cents", 4))
        tm_extra = float(sc.get("teammate_out_extra_cents", 3))
        ctx_on = bool(sc.get("tonight", True))
        ctx_extra = float(sc.get("tonight_extra_cents", 2))
        ctx_cut = float(sc.get("tonight_min_effect", 0.03))
        news_cap = float(sc.get("late_news_max_shift", 0.08))
        lines_read = rows[0]["fetched_at"] if rows else None
        starts = {r["player"]: r["start"] for r in rows}

        pending = []   # picks wait here so each player gets only one (see record_one_per_player)
        cut_cands = []  # practice-only: what stretching the books' main line would have picked
        for kseries, stat_key in (lg.get("kalshi_series") or {}).items():
            stat = STATS.get(stat_key)
            for suf in sorted(suffixes):
                try:
                    raw = up.kalshi.event_markets(f"{kseries}-{suf}")
                except Exception as e:
                    up.problems.append(f"{name} props: Kalshi {kseries} unavailable ({e})")
                    break
                g = ginfo.get(suf) or {}
                matchup = (f"{g['away']} at {g['home']}" if g.get("away") and g.get("home") else "")
                for x in raw:
                    m = parse_market(x)
                    if (m["status"] or "") not in ("active", "open") or m["floor"] is None:
                        continue
                    if m["strike_type"] not in (None, "greater"):
                        continue
                    seen[m["ticker"]] = m
                    c["markets"] += 1
                    player = kalshi_player(x)
                    who = norm_name(player)
                    # Injury news first: nothing to price for a player who won't play.
                    inj, inj_words = info.status(who) if info else (None, "")
                    if inj == "out":
                        c["injury_skipped"] = c.get("injury_skipped", 0) + 1
                        continue
                    hit = book.get((who, stat, m["floor"]))
                    from_alt = bool(hit and "alt" in hit.keys() and hit["alt"])
                    if hit and hit["books"] < (min_alt_books if from_alt else min_books):
                        # Lines with no book behind them (the odds site's own consensus) can be
                        # placeholders, like 0.5 assists at 50%, so they aren't used. A book's own
                        # price for Kalshi's exact line (its "40+ yards" ladder) counts from one book.
                        hit = None
                        from_alt = False
                    gd = game_date(m["event_ticker"])
                    tn = info.tonight(who, stat_key, gd, lines_read) if (info and ctx_on) else None
                    scale = tn["scale"] if tn else 1.0
                    form = info.form(who, stat_key, m["floor"], ks.get(stat_key, 1.0), scale) if info else None
                    if form and stat_key in ("points", "rebounds", "assists", "threes") and \
                            (form["minutes"] or 0) < min_minutes:
                        form = None  # deep bench: a few minutes either way swings everything
                    estimated, kind = False, "book"
                    near = None
                    if not hit and est_on and by_player.get((who, stat)):
                        # No book has this exact number: stretch the nearest line the books do have.
                        # Only from lines real books list (the odds site's own consensus line can be a
                        # placeholder, like 0.5 assists at 50%), and not from tiny lines, where a
                        # player's total is too lumpy for a bell curve.
                        near = nearby_line(by_player[(who, stat)], m["floor"], min_books, est_min_line)
                        if near is not None:
                            p_est, dist = estimate_over(near["line"], near["p_over"], m["floor"],
                                                        ks.get(stat_key, 1.0))
                            if dist > est_max:
                                near = None
                    shadow = None
                    if hit and from_alt and cut_on and est_on and by_player.get((who, stat)):
                        # A book's own price for this far line beats stretching its main line, but
                        # the stretch is still worked out: as practice, or as the price itself for a
                        # kind that has earned its way back.
                        nr = nearby_line(by_player[(who, stat)], m["floor"], min_books, est_min_line)
                        if nr is not None:
                            p_s, dist = estimate_over(nr["line"], nr["p_over"], m["floor"], ks.get(stat_key, 1.0))
                            if dist <= est_max:
                                if (m["ticker"].split("-")[0], "no") in cut_back:
                                    hit, from_alt, near, p_est = None, False, nr, p_s
                                else:
                                    if tn and tn["late"] != 1.0:
                                        p_s = shift_for_news(p_s, m["floor"], m["floor"], ks.get(stat_key, 1.0),
                                                             tn["late"], news_cap)
                                    shadow = nudge(p_s, form, sw, scap) if form else p_s
                    if hit:
                        p_over, line, nbooks, start_s = hit["p_over"], hit["line"], hit["books"], hit["start"]
                        if tn and tn["late"] != 1.0:
                            p_over = shift_for_news(p_over, line, m["floor"], ks.get(stat_key, 1.0), tn["late"],
                                                    news_cap)
                        if form:
                            p_over = nudge(p_over, form, ew, ecap)
                    elif near is not None:
                        line, nbooks, start_s, estimated, kind = near["line"], near["books"], near["start"], True, "stretched"
                        if tn and tn["late"] != 1.0:
                            p_est = shift_for_news(p_est, m["floor"], m["floor"], ks.get(stat_key, 1.0),
                                                   tn["late"], news_cap)
                        p_over = nudge(p_est, form, sw, scap) if form else p_est
                    elif form:
                        # No sportsbook line at all (common for bench players): recent games, leaning
                        # on Kalshi's own price because 12 games is a small sample.
                        line, nbooks, estimated, kind = None, 0, True, "recent"
                        start_s = starts.get(who)
                        if not start_s:
                            st = info.start_for(info.team(who))
                            if st is None:
                                continue  # can't tell whether the game has started
                            start_s = st.isoformat()
                        ya, yb = m.get("yes_ask"), m.get("yes_bid")
                        if ya is None or yb is None:
                            continue
                        model, mid = form["p"], (ya + yb) / 2
                        if abs(model - mid) > r_gap:
                            # Far from Kalshi's price: more likely a role change than a find.
                            c["estimate_skipped"] = c.get("estimate_skipped", 0) + 1
                            continue
                        p_over = mid + (1 - kw) * min(1.0, form["n"] / full_n) * (model - mid)
                    else:
                        continue
                    if estimated and kind == "stretched" and too_far_from_kalshi(p_over, m, est_max_gap):
                        # A rough guess that lands far from Kalshi's price is more likely wrong than a find.
                        c["estimate_skipped"] = c.get("estimate_skipped", 0) + 1
                        continue
                    c["compared"] += 1
                    c["estimated"] = c.get("estimated", 0) + (1 if estimated else 0)
                    if form:
                        c["with_recent_games"] = c.get("with_recent_games", 0) + 1
                    if kind == "recent":
                        c["recent_games_only"] = c.get("recent_games_only", 0) + 1
                    start = datetime.fromisoformat(start_s) if start_s else None
                    started = start is not None and start <= up.now + timedelta(minutes=10)
                    ctx = {"fresh": not started and (kind == "recent" or age_h <= lg_every + 1),
                           "stale_reason": "the game has started" if started else "sportsbook odds are out of date"}
                    words = STAT_WORDS.get(stat_key, stat_key)
                    over = int(m["floor"] + 0.5)
                    team = player_team(m["ticker"], g.get("codes") or {})
                    where = ", ".join(x for x in (matchup, game_time(start)) if x)
                    label = f"{player}{f' ({team})' if team else ''} {over}+ {words}" + (f", {where}" if where else "")
                    m2 = dict(m, label=label, no_ask_size=m.get("yes_bid_size"), starts_at=start_s)
                    src = (f"{nbooks} sportsbooks" if nbooks else "the sportsbooks' consensus line")
                    if kind == "recent":
                        how = "No sportsbook line close to this one yet. Leaning on recent games and Kalshi's own price"
                    elif estimated:
                        how = (f"Estimated from the sportsbooks' line of {line:g} {words} (no book has {over}+ "
                               "exactly, so this is a rougher guess)")
                    elif from_alt:
                        how = (f"Going by {nbooks} sportsbook{'s' if nbooks != 1 else ''}' own price for {over}+ "
                               f"{words} (their alternate line)")
                    else:
                        how = f"Going by {src}"
                    if kind != "recent":
                        how += f" (odds read {when} ET, their cut removed)"

                    # What recent games and injury news add.
                    notes, shaky, missed = [], inj == "questionable", None
                    if form:
                        notes.append(f"Last {form['n']} games: {over}+ in {form['hits']} of {form['n']}, "
                                     f"averaging {form['avg']:.1f}" +
                                     (f" in {form['minutes']:.0f} minutes" if form["minutes"] else ""))
                    if info:
                        missed = info.missed_lately(who)
                        if missed and missed >= 2 and inj != "out":
                            shaky = True
                            notes.append(f"{player} sat out {missed} of the team's last 3 games, so minutes may be limited")
                    if inj_words:
                        notes.append(f"{player} is {inj_words}")
                    # Teammates whose effect was measured are described under tonight's game below.
                    mates = (tn["mates_unmeasured"] if tn else info.key_teammates_out(who, stat_key)) if info else []
                    if mates:
                        notes.append(f"Out for {player}'s team: {', '.join(mates[:3])}, which can mean more chances for {player}")
                    if tn and tn["notes"]:
                        c["tonight_flagged"] = c.get("tonight_flagged", 0) + 1
                        notes.append("Tonight: " + "; ".join(tn["notes"]))
                        if kind == "recent":
                            notes.append("Those are built into this estimate")
                        elif tn["late"] != 1.0:
                            notes.append("The sportsbook odds were read before that news, so the price is adjusted for it")
                        else:
                            notes.append("Sportsbooks already price these in, so a bet against them needs a bigger gap")
                    if shaky:
                        c["injury_flagged"] = c.get("injury_flagged", 0) + 1
                    if mates:
                        c["teammate_flagged"] = c.get("teammate_flagged", 0) + 1
                    extra = (". ".join(notes) + ".") if notes else "Check the injury report and minutes before trusting it."

                    def describe(side, prob, price, fee, ev_c, how=how, over=over, who=player, words=words,
                                 extra=extra):
                        what = f"{who} gets {over}+ {words}" if side == "yes" else f"{who} stays under {over} {words}"
                        return (f"{how}, {what} {about(prob)} of the time. On Kalshi it's \"{who}: {over}+\". "
                                f"Kalshi sells {side.title()} at {price * 100:.0f}¢. After the {fee * 100:.1f}¢ fee, "
                                f"that's about {ev_c:.1f}¢ a share on average. {extra}")

                    date = gd.isoformat() if gd else up.now.date().isoformat()
                    bar = est_bar if estimated else float(pc.get("min_ev_cents", 5))
                    if shaky:
                        bar += q_extra
                    if kind == "recent":
                        bar += r_extra
                        version = RECENT_ONLY_VERSION
                    elif from_alt:
                        version = ALT_VERSION   # tracked on its own, so the record shows if these work
                    elif form:
                        version = STATS_ESTIMATE_VERSION if estimated else STATS_VERSION
                    else:
                        version = ESTIMATE_VERSION if estimated else MODEL_VERSION
                    evs = evaluate(m2, p_over, ctx, up.cfg["picks"], describe_fn=describe, min_ev_cents=bar,
                                   likely=not (estimated or shaky), no_trust=no_trust)
                    for e in evs:
                        # When the sportsbook odds behind it were read (closing.practice_only
                        # keeps NBA picks on old odds off Bet now). None: no book odds used.
                        e["odds_at"] = None if kind == "recent" else lines_read
                        if (tn and kind != "recent" and e["flagged"] == 1 and against(e, tn["priced"], ctx_cut)
                                and e["ev_cents"] < bar + ctx_extra):
                            # Books already know about tonight's game, and it cuts against this side.
                            e.update(flagged=0, reason=None,
                                     skip_reason=f"tonight's game works against it; needs {bar + ctx_extra:g}¢")
                        late = (info.late_mates_out(who, stat_key, lines_read)
                                if (info and kind != "recent" and e["side"] == "no" and e["flagged"] == 1) else [])
                        if late:
                            # Dec 26 (her "Yes to all"): a key teammate ruled out after these odds were read.
                            # Practice only (closing.late_mate) until the next odds read.
                            e["reason"] = (e.get("reason") or "") + f" {late_words(late)}."
                            c["late_mate"] = c.get("late_mate", 0) + 1
                        if mates and e["side"] == "no" and e["flagged"] == 1 and e["ev_cents"] < bar + tm_extra:
                            # An under with a key teammate out needs a bigger cushion.
                            e.update(flagged=0, reason=None,
                                     skip_reason=f"a key teammate is out; under needs {bar + tm_extra:g}¢")
                        if e["flagged"]:
                            pending.append((m2, date, e, version, player, estimated))
                        else:
                            c["picks"] += up.record(run_id, "props", name, m2, date, e, version)
                    if shadow is not None and ctx["fresh"] and not too_far_from_kalshi(shadow, m, est_max_gap):
                        real = next((e for e in evs if e["side"] == "no"), None)
                        sev = next((e for e in evaluate(m2, shadow, ctx, up.cfg["picks"], describe_fn=describe,
                                                        min_ev_cents=est_bar,
                                                        likely=False, no_trust=no_trust) if e["side"] == "no"), None)
                        if sev and real and cut_pick(sev, real, up.cfg):
                            cut_cands.append((m2, date, sev))
        c["picks"] += record_per_player(up, run_id, name, pending, c, int(pc.get("max_picks_per_player", 1)))
        if cut_cands:
            c["cut_practice"] = record_cut_practice(up, cut_cands)
        up.db.commit()
    return out

