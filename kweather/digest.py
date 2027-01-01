"""The morning summary: a phone-sized page (output/today.html) and the same
picks as a short email. Email stays off until you turn it on in config.yaml."""
import html
import json
import os
import re
import smtplib
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

try:
    from zoneinfo import ZoneInfo
    EASTERN = ZoneInfo("America/New_York")
except Exception:  # no time zone data installed
    EASTERN = timezone(timedelta(hours=-5))

E = html.escape


def _c(x):
    return "" if x is None else f"{x * 100:.0f}¢"


def _n(x):
    """A contract count: 6, or 2.65 for a partial."""
    return f"{round(x, 2):g}"


from .fees import break_even_sell, fee_per_contract, taker_fee_total
from .kinds import same_market
from .flag import pct as _pct
from .icon import APP_NAME, APP_TAGLINE, LOGO_SVG, head_tags, write_icons
from .bets import summary as bets_summary
from .builds import build_combos, build_safer, likely_winners, max_price as _max_price, sure_things
from . import closing
from . import betnow
from .market_check import scorecard as market_scorecard
from .kinds import series_of
from .look import LEAGUE_ICONS, LEAGUE_SHORT, day_word, describe, game_codes, league_chip, nice_day
from .gameday import game_key, game_names, load as gameday_load
from .gameday_page import GD_CSS, GD_JS, render_gameday
from .learning import BACK, MOVE, ON_BET_NOW, PRACTICE_ONLY, STILL

CATEGORY_NAMES = {"weather": "Weather", "sports": "Sports", "props": "Player props", "combo": "Combos",
                  "likely": "Likely, small gain"}


def gather_tests(db):
    """The practice-only tests added in Nov 2026: long-shot No and the tennis ratings check."""
    out = {}
    try:
        from .longshot import summary as longshot_summary
        out["longshot"] = longshot_summary(db)
    except Exception:
        out["longshot"] = None
    try:
        out["tennis_gaps"] = db.q("SELECT * FROM tennis_gaps ORDER BY logged_at DESC")
    except Exception:
        out["tennis_gaps"] = []
    # Single games' closing price check. It uses the closing price check built for
    # player props, and stays empty until that's part of the app too.
    try:
        from . import closing
        now = db.q("SELECT started_at FROM runs ORDER BY id DESC LIMIT 1")[0]["started_at"]
        out["closing_games"] = closing.grade(db, now, category="sports", kind_fn=lambda v: "game")
    except Exception:
        out["closing_games"] = {}
    return out


def _nice(dstr):
    d = date.fromisoformat(dstr)
    return f"{d.strftime('%a %b')} {d.day}"


def gather(db, cfg):
    run = db.q("SELECT * FROM runs WHERE kind IN ('update','demo') ORDER BY id DESC LIMIT 1")
    if not run:
        return None
    run = run[0]
    rid = run["id"]
    global _SCORES
    from .bet_scores import load as _load_scores
    _SCORES = _load_scores(db)
    notes = json.loads(run["notes"] or "{}")
    pick_sql = """SELECT e.*, p.price AS logged_price, p.prob AS logged_prob, p.created_at AS logged_at,
                    p.run_id AS logged_run, p.tier AS tier, w.app_yes, w.market_yes,
                    k.yes_bid AS k_yes_bid, k.yes_ask AS k_yes_ask, k.no_bid AS k_no_bid,
                    k.no_ask AS k_no_ask, k.volume AS k_volume, k.twin_yes_ask AS k_twin_ask
                    FROM evaluations e JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                    LEFT JOIN weather_blend w ON w.run_id=e.run_id AND w.ticker=e.ticker
                    LEFT JOIN pick_marks k ON k.ticker=e.ticker
                    WHERE e.run_id=? AND """
    picks = db.q(pick_sql + "e.flagged=1 ORDER BY e.ev_cents DESC", (rid,))
    earlier = earlier_picks(db, rid, picks, pick_sql)
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    except Exception:
        starts = {}
    # Dec 18 (her yes): a pick that was on Bet now before its game stays there for the first 30
    # minutes while Kalshi's price holds within 3 cents of the last price before the game
    # (started_keep.py). Its row moves from the dropped list back to the picks.
    try:
        from . import started_keep as _sk
        keep = _sk.kept(db, cfg, run, earlier, starts)
    except Exception as e:
        print(f"  note: kept-after-start picks skipped: {type(e).__name__}")
        keep = []
    if keep:
        back = {(p["ticker"], p["side"]) for p in keep}
        earlier = [p for p in earlier if (p["ticker"], p["side"]) not in back]
        picks = list(picks) + [p for p in keep if p["flagged"] == 1]
    lk = cfg["picks"].get("likely") or {}
    likely, likely_more = cap_likely(db.q("""SELECT * FROM evaluations WHERE run_id=? AND flagged=2
                     ORDER BY prob DESC, ev_cents DESC""", (rid,)), cfg, my_positions(db), int(lk.get("show", 8)))
    # Dec 19 fix: a likely pick kept after its start goes back with the likely picks.
    likely = list(likely) + [p for p in keep if p["flagged"] == 2]
    # Dec 19 (her yes): points Yes lines close to the player's recent average get 1 share.
    try:
        from . import close_line as _cl
        close = _cl.close_keys(db, list(picks) + list(likely), cfg)
    except Exception as e:
        print(f"  note: close-line check skipped: {type(e).__name__}")
        close = set()
    near = db.q("""SELECT * FROM evaluations WHERE run_id=? AND flagged=0 AND ev_cents IS NOT NULL
                   AND category='weather' ORDER BY ev_cents DESC LIMIT ?""",
                (rid, int(cfg["picks"]["near_misses_to_show"])))
    # The closest sports games and combos this run, picks or not, so the section
    # shows what was compared even on a day with no picks.
    closest = {c: db.q("""SELECT * FROM evaluations WHERE run_id=? AND category=? AND ev_cents IS NOT NULL
                          ORDER BY ev_cents DESC LIMIT 5""", (rid, c)) for c in ("sports", "props", "combo")}
    detail = db.q("""SELECT e.*, s.yes_ask, s.yes_bid FROM evaluations e
                     JOIN market_snapshots s ON s.run_id=e.run_id AND s.ticker=e.ticker
                     WHERE e.run_id=? AND e.side='yes' AND e.category='weather'
                     ORDER BY e.city, e.market_date, s.floor IS NULL DESC, s.floor, s.cap""", (rid,))
    results = db.q("""SELECT * FROM picks WHERE result IN ('won','lost')
                      ORDER BY market_date DESC, city LIMIT 20""")
    totals = db.q("""SELECT COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl,
                     SUM(price*stake) staked FROM picks WHERE result IN ('won','lost')""")[0]
    open_n = db.q("SELECT COUNT(*) n FROM picks WHERE result IS NULL")[0]["n"]
    try:
        waiting = db.q("""SELECT p.*, m.yes_bid AS m_yes_bid, m.no_bid AS m_no_bid, m.yes_ask AS m_yes_ask,
                          m.no_ask AS m_no_ask, m.settles_at,
                          m.fetched_at AS marked_at, m.result AS m_result
                          FROM picks p LEFT JOIN pick_marks m ON m.ticker = p.ticker
                          WHERE p.result IS NULL ORDER BY COALESCE(m.settles_at, p.market_date)""")
    except Exception:
        waiting = []
    by_band = db.q("""SELECT CASE WHEN prob < 0.3 THEN 0 WHEN prob < 0.5 THEN 1
                                  WHEN prob < 0.8 THEN 2 ELSE 3 END AS band,
                      COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                      FROM picks WHERE result IN ('won','lost') GROUP BY 1 ORDER BY 1""")
    # Dec 17 (her yes): thin-day picks count under their own kind, so no rows of their own here.
    by_cat = db.q("""SELECT CASE WHEN tier='likely' THEN tier ELSE category END AS category,
                     COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                     FROM picks WHERE result IN ('won','lost') GROUP BY 1 ORDER BY 1""")
    by_kind = db.q("""SELECT CASE WHEN category='props' THEN 'props-' || side ELSE category END AS kind,
                      COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                      FROM picks WHERE result IN ('won','lost') GROUP BY 1""")
    yes_props = db.q("""SELECT ticker, price, side, category, tier, result, pnl_dollars FROM picks
                        WHERE result IN ('won','lost') AND category='props' AND side='yes'""")
    # Dec 14: Record splits No props and games by market, so each row matches its picks' tags.
    kind_rows = db.q("""SELECT ticker, price, side, category, tier, result, pnl_dollars FROM picks
                        WHERE result IN ('won','lost') AND category IN ('props', 'sports')""")
    my_combos = db.q("""SELECT c.*, b.price AS paid, b.side AS my_side, b.contracts AS my_contracts
                        FROM combo_checks c JOIN bet_results b ON b.ticker=c.ticker
                        WHERE c.run_id=? AND c.mine=1 ORDER BY c.legs_prob DESC""", (rid,))
    odds_meta = {r["league"]: dict(r) for r in db.q("SELECT * FROM sports_meta")}
    bets = bets_summary(db)
    bets["advice"] = sell_advice(db, rid, bets["rows"], cfg)
    mine = my_positions(db)
    bet_dates = open_bet_dates(db, bets["rows"])
    try:
        vs_market = market_scorecard(db)
    except Exception:
        vs_market = {}
    try:
        closing_grade = closing.grade(db, run["started_at"])
    except Exception:
        closing_grade = {}
    try:
        paused = closing.paused_types(db, cfg, run["started_at"])
    except Exception:
        paused = {}
    # Dec 17 (her yes): thin-day picks step up by their kind's label (Ahead), not a rule of their own.
    proven = {}
    try:
        cut = closing.cut_stats(db)
        cut_back = closing.cut_met(db, cfg)
    except Exception:
        cut, cut_back = {}, {}
    try:
        safer = closing.safer_stats(db)
    except Exception:
        safer = {}
    try:
        from . import sure5 as _sure5
        sure5 = _sure5.stats(db, datetime.fromisoformat(run["started_at"]).astimezone(EASTERN).date().isoformat())
    except Exception:
        sure5 = {}
    try:
        from . import pinnacle
        pin = pinnacle.stats(db)
    except Exception:
        pin = {}
    try:
        from . import polymarket
        poly = polymarket.stats(db, cfg) if polymarket.enabled(cfg) else {}
        if poly:
            poly["_late"] = polymarket.stats(db, cfg, late=True)
        _POLY.clear()
        _POLY.update(polymarket.page_prices(db))
    except Exception:
        poly = {}
    try:
        from . import ingame as _ingame
        ingame = _ingame.stats(db)
    except Exception:
        ingame = {}
    try:
        from . import ingame_fav as _fav
        ingame_fav = _fav.stats(db)
    except Exception:
        ingame_fav = {}
    try:
        from . import ingame_half as _half
        ingame_half = _half.stats(db)
    except Exception:
        ingame_half = {}
    try:
        from . import college_form as _cf
        college_form = _cf.practice_stats(db)
    except Exception:
        college_form = {}
    try:
        from . import reb_yes as _reb
        reb_yes = _reb.stats(db)
    except Exception:
        reb_yes = {}
    try:
        from . import threes_one as _t1
        threes_one = _t1.stats(db)
    except Exception:
        threes_one = {}
    try:
        startk = _sk.stats(db)
    except Exception:
        startk = {}
    try:
        closek = _cl.stats(db, cfg)
    except Exception:
        closek = {}
    try:
        from . import home_away as _ha
        homeaway = _ha.stats(db)
    except Exception:
        homeaway = {}
    try:
        from . import early_late as _el
        early_late = _el.stats(db, cfg)
    except Exception:
        early_late = {}
    try:
        tennis = db.q("SELECT * FROM tennis_trials ORDER BY logged_at DESC")
    except Exception:
        tennis = []
    try:
        orders = db.q("SELECT * FROM waiting_orders")
    except Exception:
        orders = []
    try:
        unfilled = db.q("SELECT * FROM unfilled_orders")
    except Exception:
        unfilled = []
    try:
        lwin = likely_winners(db, rid, cfg, hidden_kinds(cfg))
    except Exception:
        lwin = []
    try:
        sure = sure_things(db, rid, cfg, hidden_kinds(cfg))
    except Exception:
        sure = []
    try:
        from .waiting_practice import waiting_stats
        waitp = waiting_stats(db, float(cfg["picks"].get("fee_rate", 0.07)))
    except Exception:
        waitp = {}
    try:  # Dec 28 (her yes): buy now vs post 2c lower
        from .exec_test import summary as exec_summary
        exect = exec_summary(db, cfg)
    except Exception:
        exect = {}
    try:
        from .hourly_practice import hourly_stats, live_stats as hourly_live_stats
        hourlyp = hourly_stats(db, cfg)
        hourly_live = hourly_live_stats(db, cfg)
    except Exception:
        hourlyp, hourly_live = {}, {}
    try:
        from .wx_practice import stats as wx_stats
        wxp = wx_stats(db, cfg)
    except Exception:
        wxp = {}
    try:
        from .new_sources import stats as ns_stats, enabled as ns_enabled
        newsrc = ns_stats(db, cfg) if ns_enabled(cfg) else {}
    except Exception:
        newsrc = {}
    try:
        from .split_tests import stats as sp_stats
        splitt = sp_stats(db, cfg)
    except Exception:
        splitt = {}
    try:
        from .kind_tests import stats as kt_stats, enabled as kt_enabled
        kindt = kt_stats(db, cfg) if kt_enabled(cfg) else {}
    except Exception:
        kindt = {}
    try:
        from . import combo_test as _ct
        combot = _ct.stats(db)
    except Exception as e:
        print(f"  note: combo test skipped: {type(e).__name__}")
        combot = {}
    try:
        from . import game_lines as _gls
        glines = _gls.stats(db, cfg) if _gls.settings(cfg).get("enabled") else {}
    except Exception as e:
        print(f"  note: spreads and totals test skipped: {type(e).__name__}")
        glines = {}
    return {"glines": glines, "kindt": kindt, "splitt": splitt, "combot": combot, "closing": closing_grade, "waitp": waitp, "exect": exect, "hourlyp": hourlyp, "hourly_live": hourly_live, "wxp": wxp, "newsrc": newsrc, "safer": safer, "sure5": sure5, "paused": paused, "proven": proven, "cut": cut, "cut_back": cut_back, "pinnacle": pin, "poly": poly, "ingame": ingame, "ingame_fav": ingame_fav, "ingame_half": ingame_half, "college_form": college_form, "reb_yes": reb_yes, "threes_one": threes_one, "startk": startk, "close": close, "closek": closek, "homeaway": homeaway, "early_late": early_late, "likely_winners": lwin, "sure_things": sure, "orders": orders, "unfilled": unfilled, "tennis": tennis, "vs_market": vs_market, "bet_dates": bet_dates, "run": run, "notes": notes, "picks": picks, "likely": likely, "near": near, "detail": detail,
            "results": results, "totals": totals, "open": open_n, "calibration": calibration(db),
            "bets": bets, "by_cat": by_cat, "by_kind": by_kind, "yes_props": yes_props, "kind_rows": kind_rows, "by_band": by_band, "my_combos": my_combos, "odds_meta": odds_meta,
            "closest": closest, "mine": mine, "waiting": waiting, "earlier": earlier, "starts": starts,
            "likely_more": likely_more,
            "finished_picks": db.q("SELECT ticker, side, pnl_dollars FROM picks WHERE result IN ('won','lost')"),
            # Dec 17: picks Kalshi settled at a set price (player out, game cancelled), left out of records.
            "void_n": db.q("SELECT COUNT(*) n FROM picks WHERE result='void'")[0]["n"],
            # Dec 8: results of the last few weeks' picks, so the page can grade the picks she saw.
            "seen_results": db.q("""SELECT ticker, side, result FROM picks WHERE result IN ('won','lost')
                                    AND category != 'weather' AND market_date >= date('now', '-45 day')""")}


def _fee_cents(price):
    """Kalshi's fee on 1 share at this price, in whole cents (Kalshi rounds it up), or 0."""
    try:
        from .fees import fee_per_contract
        return int(round(fee_per_contract(float(price), 1) * 100))
    except (TypeError, ValueError):
        return 0


def earlier_status(p, cfg, held=False):
    """(flag, line) for a pick that was shown earlier and isn't on the list now: where it
    stands at Kalshi's latest price, and what to do. held: it's in your Kalshi account."""
    keys = p.keys()
    prob, price = p["prob"], p["price"]
    ev = p["ev_cents"] if "ev_cents" in keys else None
    at = f"{prob * 100:.0f}% at Kalshi's {price * 100:.0f}¢"
    need = int(cfg["picks"].get("min_contracts_available", 20))
    size = p["contracts_available"] if "contracts_available" in keys else None
    if ev is None or ev <= 0:
        # Dec 27 (her yes to design fix 3): name Kalshi's fee and the cost with it, so "87% at 86¢"
        # doesn't read as if it still beats the price.
        fee_c = _fee_cents(price)
        why = (f"The app now gives it {at}. With Kalshi's {fee_c}¢ fee that costs {round(price * 100) + fee_c}¢, "
               "so it no longer beats the price." if price is not None and fee_c
               else f"The app now gives it {at}, so it no longer beats the price.")
    else:
        why = f"Still slightly ahead: the app gives it {at}, about {ev:.1f}¢ a share after the fee"
        if size is not None and size < need:
            why += f", but only {size:.0f} share{' is' if round(size) == 1 else 's are'} for sale at that price and the app wants {need}."
        else:
            why += f", and a pick needs {_need_cents(p, cfg):g}¢ at this chance."
    if held:
        return ("Don't buy more", f"You have this. It left Bet now: {why} Keeping or selling is up to you.")
    return ("Don't buy now", f"Missed: {why}")


# Dec 20 (her "Build all four"): a pick that was on Bet now and is now kept off it by a practice-only
# rule stays in Missed (named Skipped until Dec 28) until its game starts, with the reason, instead of disappearing.
_DROP_PHRASES = {
    "odds": ("its sportsbook odds are over 3 hours old", "their sportsbook odds are over 3 hours old"),
    "pricey": ("its price is now {c}¢ or more with the fee", "their price is now {c}¢ or more with the fee"),
    "coin": ("its No price is now 40 to 60¢", "their No price is now 40 to 60¢"),
    "form": ("the player's latest games now point the other way", "the players' latest games now point the other way"),
    "mate": ("a key teammate was ruled out after its odds were read",
             "a key teammate was ruled out after their odds were read"),
    "kind": ("its kind is practice only now", "their kind is practice only now"),
}


def practice_drop(p, cfg):
    """(key, short reason, longer reason) for a pick that was on Bet now and is now practice only."""
    from . import closing
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    cents = f"{float(po.get('max_entry_cents', 93)):g}"
    try:
        if p["category"] == "props" and closing.stale_odds(p, po):
            read, nxt = odds_read_words(p, cfg)
            return ("odds", "Missed: sportsbook odds over 3 hours old",
                    f"Its sportsbook odds were read{' at ' + read if read else ''} and are now over 3 hours old, so "
                    f"the app's chance may be out of date. The next odds read is {nxt or 'at the next update'}, and it "
                    "comes back to Bet now then if it still beats the price.")
        if po and p["category"] in ("props", "sports") and closing.too_pricey(p, po):
            return ("pricey", f"Missed: price now {cents}¢ or more with the fee, a practice-only price",
                    f"Kalshi's price plus the fee is now {cents}¢ or more, where picks have lost in practice, so it's "
                    "practice only at this price. It comes back to Bet now if the price falls.")
        if closing.coin_flip(p, cfg):
            return ("coin", "Missed: No price now 40 to 60¢, a practice-only range",
                    "A No priced 40 to 60¢ is practice only, because those have lost in practice. It comes back to "
                    "Bet now if the price moves out of that range.")
        mate = closing.late_mate(p, po) if p["category"] == "props" else ""
        if mate:
            # Dec 26 (her "Yes to all"): the coordinator's wording for Samaje Perine and Chase Brown.
            verb = "were" if " and " in mate else "was"
            return ("mate", f"Missed: {mate} {verb} ruled out after these odds were read",
                    f"{mate} {verb} ruled out after these odds were read. Back after the next odds read if it "
                    "still passes.")
        if p["category"] == "props" and closing.form_against(p, po):
            return ("form", "Missed: the player's latest games now point the other way",
                    "The player's latest games now point against this pick, and picks like that are practice "
                    "only.")
    except (KeyError, IndexError, TypeError, ValueError):
        pass
    return ("kind", "Missed: its kind is practice only now (see Record)",
            "Its kind of pick is practice only now, so it can't be on Bet now. Record has the kind's row.")


def drop_note(cards):
    """'4 picks moved to Missed because their sportsbook odds are over 3 hours old.' for the
    Missed cards that left Bet now for a practice-only reason, or ''."""
    from collections import Counter
    n = Counter(p["_why"][0] for p in cards if p["_why"][0] in _DROP_PHRASES)
    if not n:
        return ""
    cents = next((p["_why"][1].split("price now ")[1].split("¢")[0] for p in cards
                  if p["_why"][0] == "pricey"), "93")
    def because(k, c):
        return "because " + _DROP_PHRASES[k][0 if c == 1 else 1].format(c=cents)
    total = sum(n.values())
    if len(n) == 1:
        k, c = next(iter(n.items()))
        return f"{_pl(total, 'pick')} moved to Missed {because(k, c)}."
    parts = "; ".join(f"{c} {because(k, c)}" for k, c in n.most_common())
    return f"{_pl(total, 'pick')} moved to Missed: {parts}."


def _need_cents(p, cfg):
    """The gain a share a pick needs at its chance: a likely bet (80%+ to win) needs 1.5¢, any other 5¢."""
    pc = cfg.get("picks") or {}
    lk = pc.get("likely") or {}
    try:
        if lk.get("enabled", True) and float(p["prob"]) >= float(lk.get("min_prob", 0.8)):
            return float(lk.get("min_ev_cents", 1.5))
    except (TypeError, ValueError, KeyError, IndexError):
        pass
    return float(pc.get("min_ev_cents", 5))


def _need_bars(cfg):
    """[likely chance, likely gain, plain gain] for the page script's Missed line."""
    pc = cfg.get("picks") or {}
    lk = pc.get("likely") or {}
    return [float(lk.get("min_prob", 0.8)) if lk.get("enabled", True) else 2,
            float(lk.get("min_ev_cents", 1.5)), float(pc.get("min_ev_cents", 5))]


def saved_drop(p, cfg):
    """Dec 28 (her yes to the Missed fix): why a pick left Bet now, from the reason this update saved
    for it, in plain words: (key, the card's line, the open card's sentence), or None when there's no
    saved reason. Before this the card guessed from the gain, so Neemias Queta's 4+ rebounds read
    "less than a pick needs" when an earlier pick on the player held its place."""
    keys = p.keys() if hasattr(p, "keys") else []
    r = str(p["skip_reason"] or "") if "skip_reason" in keys else ""
    if not r:
        return None
    m = re.match(r"already a pick on (.+) in this game$", r)
    if m:
        return ("player", f"Missed: an earlier pick on {m.group(1)} in this game holds the one pick a player gets",
                f"The app makes one pick a player in each game, and an earlier pick on {m.group(1)} holds that "
                "place, even after it drops off.")
    m = re.match(r"expected gain (-?[\d.]+)¢ is under ([\d.]+)¢$", r)
    if m:
        got, need = float(m.group(1)), float(m.group(2))
        lk = (cfg.get("picks") or {}).get("likely") or {}
        lkp = float(lk.get("min_prob", 0.8))
        try:
            prob = float(p["prob"])
        except (TypeError, ValueError, KeyError, IndexError):
            prob = None
        if got <= 0:
            return ("gain", "Missed: no gain at this price now",
                    "At this price the app's chance no longer beats the price after the fee.")
        if prob is not None and prob < lkp and lk.get("enabled", True):
            return ("gain", f"Missed: chance now {_pct(prob)}, under {lkp:.0%}, so it needs {need:g}¢ a share and has "
                    f"{_cents_words(got)}", f"The app's chance is now {_pct(prob)}. Under {lkp:.0%} a pick needs "
                    f"{need:g}¢ a share after the fee, and this has about {_cents_words(got)}.")
        need = _need_cents(p, cfg)
        return ("gain", f"Missed: about {_cents_words(got)} a share now; it needs {need:g}¢",
                f"It's about {_cents_words(got)} a share ahead after the fee now, and a pick at this chance needs "
                f"{need:g}¢.")
    m = re.match(r"only (\S+) shares available at that price$", r)
    if m:
        need = int((cfg.get("picks") or {}).get("min_contracts_available", 20))
        one = m.group(1) == "1"
        return ("shares", f"Missed: only {m.group(1)} share{'' if one else 's'} for sale at this price; the app wants {need}",
                f"Only {m.group(1)} share{' is' if one else 's are'} for sale at this price, and the app wants {need}.")
    m = re.match(r"price (\S+) is outside (\S+) to (\S+)$", r)
    if m:
        return ("range", f"Missed: price now {m.group(1)}, outside the {m.group(2)} to {m.group(3)} it buys at",
                f"Kalshi's price is now {m.group(1)}, and the app buys this kind at {m.group(2)} to {m.group(3)}.")
    if r == "no one is selling at the moment":
        return ("none", "Missed: no one is selling right now", "No one is selling this on Kalshi right now.")
    m = re.match(r"(tonight's game works against it|a key teammate is out); (?:under )?needs ([\d.]+)¢$", r)
    if m:
        return ("ctx", f"Missed: {m.group(1)}, so it needs {m.group(2)}¢ a share",
                f"{m.group(1)[0].upper() + m.group(1)[1:]}, so it needs {m.group(2)}¢ a share after the fee.")
    t = r[0].upper() + r[1:]
    return ("other", f"Missed: {r}", t if t.endswith(".") else t + ".")


def earlier_picks(db, rid, picks, pick_sql):
    """Picks shown earlier that this run no longer flags, for markets it still priced
    (a closed market, or a game that has started, is left out). A pick shown once
    doesn't silently vanish: it stays on the list for its day with where it stands now,
    and it stays in the app's record at the price it was first shown. Each row carries
    `held`: True when you hold it or have a buy order waiting on it."""
    shown = {(p["ticker"], p["side"]) for p in picks}
    try:
        rows = db.q(pick_sql + "e.flagged=0 AND p.result IS NULL AND e.ev_cents IS NOT NULL "
                    "AND e.price > 0 ORDER BY e.ticker, e.side", (rid,))
    except Exception:
        return []
    try:
        mine = my_positions(db)
    except Exception:
        mine = {}
    out = []
    for r in rows:
        if (r["ticker"], r["side"]) in shown or r["tier"] == "paused":
            continue  # a paused smaller bet was never on show, so it can't have dropped off
        m = mine.get((r["ticker"], r["side"])) or {}
        d = dict(r)
        d["held"] = bool(m.get("open") or m.get("waiting"))
        out.append(d)
    return out


def my_positions(db):
    """Your own bets by (ticker, side), from your Kalshi account or bets.csv:
    {'open': contracts still held, 'price': average paid, 'done': sold or settled,
    'waiting': contracts in buy orders that haven't filled yet, 'wprice': their price}."""
    out = {}
    try:
        rows = db.q("""SELECT ticker, side, price, contracts, status FROM bet_results
                       WHERE ticker IS NOT NULL AND side IN ('yes','no')""")
    except Exception:
        return out
    for r in rows:
        k = (same_market(r["ticker"]), r["side"])  # a bet on Kalshi's twin market counts as the pick's
        m = out.setdefault(k, {"open": 0.0, "paid": 0.0, "done": False})
        n = r["contracts"] or 0
        if r["status"] in ("open", "waiting", "partial"):
            m["open"] += n
            m["paid"] += n * (r["price"] or 0)
        elif r["status"] in ("sold", "won", "lost"):
            m["done"] = True
    # Buy orders still waiting in Kalshi: you've placed the bet, it just hasn't filled.
    try:
        orders = db.q("""SELECT ticker, side, price, remaining FROM waiting_orders
                         WHERE action='buy' AND ticker IS NOT NULL AND side IN ('yes','no')""")
    except Exception:
        orders = []
    for r in orders:
        m = out.setdefault((same_market(r["ticker"]), r["side"]), {"open": 0.0, "paid": 0.0, "done": False})
        n = r["remaining"] or 0
        m["waiting"] = m.get("waiting", 0.0) + n
        m["wpaid"] = m.get("wpaid", 0.0) + n * (r["price"] or 0)
    for m in out.values():
        m["price"] = m["paid"] / m["open"] if m["open"] else None
        m.setdefault("waiting", 0.0)
        m["wprice"] = m.pop("wpaid", 0.0) / m["waiting"] if m["waiting"] else None
    return out


def _mine_note(ticker, side, mine, short=False):
    """'You bet this' for a pick you already hold (or held), or a note that you
    bet the other side. Empty when your account shows neither."""
    if not mine:
        return ""
    same, other = mine.get((ticker, side)), mine.get((ticker, "no" if side == "yes" else "yes"))

    def cnt(n):
        return f"{n:.0f}" if abs(n - round(n)) < 0.01 else f"{n:.2f}"
    wait = (same or {}).get("waiting") or 0
    if same and same["open"]:
        extra = "" if short else f" · {cnt(same['open'])} at {_c(same['price'])}"
        if wait and not short:
            extra += f" · {cnt(wait)} more waiting to fill"
        return f"<span class='mine'>✓ You bet this{extra}</span>"
    if wait:
        extra = "" if short else f" · {cnt(wait)} at {_c(same['wprice'])}"
        return (f"<span class='mine wait'>⏳ You bet this: order waiting to fill{extra}</span>")
    if same and same["done"]:
        return "<span class='mine done'>✓ You bet this (sold or settled)</span>"
    if other and (other["open"] or other["done"] or other.get("waiting")):
        return f"<span class='mine other'>You bet the other side ({('no' if side == 'yes' else 'yes').upper()})</span>"
    near = _nearby_bet(ticker, mine)
    if near:
        return f"<span class='mine other'>{E(near)}</span>"
    return ""


def _line_name(suffix):
    """'25' -> '25+', 'B73.5' -> '73-74°', 'T73' -> 'past 73°'; None if unclear."""
    if re.fullmatch(r"\d+(\.\d+)?", suffix):
        return f"{float(suffix):g}+"
    m = re.fullmatch(r"B(\d+)\.5", suffix)
    if m:
        return f"{m.group(1)}-{int(m.group(1)) + 1}°"
    return None


def _nearby_bet(ticker, mine):
    """A still-open bet of yours on another line of the same player or day, like
    No on 25+ receiving yards when the pick is 20+. Kalshi gives each line its own
    market, so 'You bet this' can't see it."""
    base, _, _ = (ticker or "").rpartition("-")
    if not base:
        return ""
    held = sorted((t, s) for (t, s), m in mine.items()
                  if (m["open"] or m.get("waiting")) and t != ticker and t.rpartition("-")[0] == base)
    if not held:
        return ""
    t, s = held[0]
    suf = t.rpartition("-")[2]
    name = _line_name(suf)
    more = f" and {len(held) - 1} more" if len(held) > 1 else ""
    if name and name.endswith("+"):
        return f"You bet {s.upper()} on {name}{more} for this player"
    if name:
        return f"You bet {s.upper()} on {name}{more} for this day"
    if suf.isalpha():
        return f"You bet {s.upper()} on {suf}{more} in this game"
    return f"You bet another line{more} here"


def _side_prob(e, side):
    return e["prob"] if e["side"] == side else 1 - e["prob"]


def sell_advice(db, rid, rows, cfg):
    """For each open bet: what it sells for now and a call.

    Holding is worth the chance of winning; selling is worth the price you'd
    get minus Kalshi's fee. The app's own chance is often a pre-game or
    morning number, while Kalshi's price moves with the score or today's
    temperatures, so the app only says Sell when:
      * it priced this market this run and is within max_gap of Kalshi (a
        bigger gap usually means the app is missing live news), and
      * the buyer's price isn't already near-sure (bid under near_sure), and
      * selling beats holding by at least sell_margin_cents a contract.
    Near-sure bets say Hold: holding to the end pays the rest of the dollar.
    'Take profit' is a risk call, not a value call: you're well up, the bet
    can still swing either way, and the app sees no real reason to hold.
    Returns {ticker: {...}}."""
    bc = cfg.get("bets") or {}
    margin = float(bc.get("sell_margin_cents", 3)) / 100
    near_sure = float(bc.get("near_sure", 0.85))
    max_gap = float(bc.get("max_gap", 0.2))
    tp = bc.get("take_profit") or {}
    tp_gain = float(tp.get("min_gain", 0.4))
    tp_lo, tp_hi = float(tp.get("min_bid", 0.3)), float(tp.get("max_bid", 0.85))
    tp_edge = float(tp.get("max_hold_edge", 0.05))
    rate = float(cfg["picks"].get("fee_rate", 0.07))
    out = {}
    for r in rows:
        if r["status"] != "open" or not r["ticker"]:
            continue
        a = {"bid": r["bid_now"], "prob": None, "call": None, "gain": None, "fee": None, "why": None,
             "rule": (near_sure, max_gap, margin), "bfee": 0.0}
        n = r["contracts"] or 0
        bid = r["bid_now"]
        # Dec 14 (on her yes): "if sold" counts the fee paid on the buy too, the same way the
        # break-even does, so the two always agree.
        keys = r.keys() if hasattr(r, "keys") else []
        if n and r["price"] is not None:
            paid_fee = r["fees"] if "fees" in keys and r["fees"] is not None else None
            if paid_fee is None:
                paid_fee = taker_fee_total(r["price"], max(1, int(round(n))), rate)
            a["bfee"] = round(float(paid_fee) / n, 4)
        if bid is not None and bid > 0 and n:
            fee = fee_per_contract(bid, max(1, int(round(n))), rate)
            a["fee"] = fee
            if r["price"] is not None:
                a["gain"] = round((bid - fee - r["price"] - a["bfee"]) * n, 2)
        ev = db.q("SELECT prob, side FROM evaluations WHERE run_id=? AND ticker=? ORDER BY side=? DESC LIMIT 1",
                  (rid, r["ticker"], r["side"]))
        if ev:
            a["prob"] = _side_prob(ev[0], r["side"])
        if a["fee"] is not None:
            sell = bid - a["fee"]
            app = a["prob"]
            if bid >= near_sure:
                a["call"], a["why"] = "hold", "near_sure"
            elif app is not None and round(abs(app - bid), 6) > max_gap:
                # The app is far from Kalshi: likely a stale pre-game number. Go by Kalshi,
                # where selling only costs you the fee and the buyer's discount.
                a["call"], a["why"] = "even", "stale"
            elif app is not None:
                a["call"] = "sell" if sell > app + margin else "hold" if app > sell + margin else "even"
            # Risk call: well up, still swingy, and no real reason to hold.
            paid = r["price"]
            if (a["call"] != "sell" and paid and sell >= paid * (1 + tp_gain) and tp_lo <= bid < tp_hi
                    and (app is None or a["why"] == "stale" or app - sell < tp_edge)):
                a["call"], a["why"] = "take", "take_profit"
        try:
            dec = db.q("SELECT yes_result, obs_max_f FROM decided_today WHERE run_id=? AND ticker=?",
                       (rid, r["ticker"]))
        except Exception:
            dec = []
        if dec and r["side"] in ("yes", "no"):
            a["decided"] = "won" if dec[0]["yes_result"] == r["side"] else "lost"
            a["seen"] = dec[0]["obs_max_f"]
            if a["decided"] == "lost":
                # Anything a buyer still pays beats the nothing it pays at the end.
                a["call"] = "sell" if a["bid"] and a["bid"] - (a["fee"] or 0) > 0 else "dead"
            else:
                a["call"], a["why"] = "hold", None
        out[r["ticker"]] = a
    return out


def calibration(db):
    """For every settled range, take the last probability the app gave it and
    check how often ranges in each 10% band actually happened."""
    rows = db.q("""SELECT e.prob, s.result FROM evaluations e
                   JOIN (SELECT ticker, MAX(evaluated_at) ts FROM evaluations
                         WHERE side='yes' AND category='weather' GROUP BY ticker) l
                     ON l.ticker=e.ticker AND l.ts=e.evaluated_at
                   JOIN settlements s ON s.ticker=e.ticker
                   WHERE e.side='yes' AND e.category='weather'""")
    bands = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        b = min(int(r["prob"] * 10), 9)
        bands[b][0] += 1
        bands[b][1] += 1 if r["result"] == "yes" else 0
        bands[b][2] += r["prob"]
    out = []
    for b in sorted(bands):
        n, hits, psum = bands[b]
        out.append({"band": f"{b * 10}-{b * 10 + 10}%", "n": n,
                    "said": psum / n, "happened": hits / n})
    return out


CSS = """
:root{--bg:#f4f2ee;--card:#fff;--ink:#17171a;--mute:#6b6b72;--line:#e7e4de;--good:#16794a;
--goodbg:#e2f4ea;--bad:#b03a32;--badbg:#fbe7e4;--accent:#3557d6;--accentbg:#e8edfc;--bar:#3557d6;
--mkt:#17171a;--warn:#8a5a00;--warnbg:#fff3d6;--shadow:0 1px 2px rgba(0,0,0,.04),0 4px 14px rgba(0,0,0,.05)}
@media (prefers-color-scheme:dark){:root{--bg:#121214;--card:#1c1c20;--ink:#f2f2f4;--mute:#a1a1aa;
--line:#2e2e34;--good:#5fd39a;--goodbg:#15302a;--bad:#ff8f86;--badbg:#3a1e1c;--accent:#8fa8ff;--accentbg:#1f2747;
--bar:#8fa8ff;--mkt:#f2f2f4;--warn:#ffcf66;--warnbg:#3a2f12;--shadow:none}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:600px;margin:0 auto;padding:10px 16px calc(96px + env(safe-area-inset-bottom))}
body{font-variant-numeric:tabular-nums}[hidden]{display:none!important}
.top{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--bg) 88%,transparent);
-webkit-backdrop-filter:saturate(1.4) blur(12px);backdrop-filter:saturate(1.4) blur(12px);
border-bottom:1px solid var(--line);padding-top:env(safe-area-inset-top)}
.topin{max-width:600px;margin:0 auto;padding:10px 16px;display:flex;justify-content:space-between;align-items:center;gap:10px}
.topin b{font-size:18px;letter-spacing:-.01em}
.brand{display:flex;align-items:center;gap:9px;min-width:0}.brand svg{width:34px;height:34px;flex:none}
.brand div{display:flex;flex-direction:column;line-height:1.15}.brand small{font-size:12px;color:var(--mute)}
.live{font-size:12px;font-weight:650;color:var(--mute);background:var(--card);border:1px solid var(--line);
border-radius:999px;padding:4px 10px;white-space:nowrap}
.live.on{color:var(--good)}.live.on::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;
background:var(--good);margin-right:6px;vertical-align:1px}.live.old{color:var(--warn)}.live.old::before{background:var(--warn)}
.fold{cursor:pointer;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
.fold{position:relative;padding-right:30px}
.fold::after{content:"";position:absolute;right:8px;top:50%;width:8px;height:8px;margin-top:-2px;border-right:2px solid var(--mute);
border-bottom:2px solid var(--mute);transform:rotate(-135deg);transition:transform .15s}
.dayh.fold{padding-right:46px}.dayh.fold::after{right:24px}.dayh>span:first-child{flex:1}
.fold.shut::after{transform:rotate(45deg);margin-top:-7px}.fold:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}
.fz2,.fz3,.fzd{display:none!important}
.foldbar{display:flex;gap:14px;justify-content:flex-start;margin:6px 0 0;font-size:15px;border-top:1px solid var(--line)}
.tools{display:flex;justify-content:flex-end;margin:2px 0 -6px}
details.menu{position:relative;background:none;border:0;padding:0;margin:0}
details.menu>summary{font-size:15px;font-weight:600;color:var(--accent);display:flex;align-items:center;gap:6px;padding:0 24px 0 8px}
details.menu>summary::after{border-color:var(--accent);right:6px}
.menupop{position:absolute;right:0;top:46px;z-index:15;background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:0 8px 24px rgba(0,0,0,.18);padding:12px 14px 6px;width:250px}
.menupop .sortbar{margin:0 0 8px}
.foldbar button{background:none;border:0;color:var(--accent);font:inherit;font-weight:600;padding:8px 0;cursor:pointer}
section{scroll-margin-top:58px}.sech,.dayh{scroll-margin-top:58px}
.tabs{position:fixed;left:0;right:0;bottom:0;z-index:20;display:flex;justify-content:center;
background:color-mix(in srgb,var(--card) 92%,transparent);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);
border-top:1px solid var(--line);padding:4px 6px calc(4px + env(safe-area-inset-bottom))}
.tabs a{flex:1;max-width:120px;min-height:52px;display:flex;flex-direction:column;align-items:center;justify-content:center;
gap:2px;text-decoration:none;color:var(--mute);font-size:12px;font-weight:650;border-radius:12px}
.tabs svg{width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.tabs a.cur{color:var(--accent)}
.dayh{position:sticky;top:50px;z-index:5;display:flex;justify-content:space-between;align-items:baseline;gap:8px;
background:var(--bg);margin:18px -16px 0;padding:8px 16px 6px;font-size:18px}
.dsub{color:var(--mute);font-weight:500;font-size:15px}.dcount{color:var(--mute);font-weight:500;font-size:12px;white-space:nowrap}
.sech{font-size:18px;margin:28px 0 4px}
.newb{display:inline-block;background:var(--accent);color:var(--card);border-radius:999px;padding:2px 8px;
font-size:12px;font-weight:800;letter-spacing:.03em;text-transform:uppercase;margin-left:6px;vertical-align:1px}
.chip-ls{background:var(--warnbg);color:var(--warn)}
.chip-small{background:var(--accentbg);color:var(--accent)}.risk{font-size:15px;color:var(--mute);margin:2px 0 6px}
.livenote{font-size:12px;color:var(--mute);margin-top:8px}.livenote.bad{color:var(--warn);font-weight:600}
.pick.stale{border-color:var(--warn)}.pick.stale .stats,.pick.stale .vs{opacity:.55}
details>summary{min-height:44px;display:block;padding-top:2px;list-style:none;position:relative;padding-right:30px}
details>summary::-webkit-details-marker{display:none}
details>summary::after{content:"";position:absolute;right:8px;top:50%;width:8px;height:8px;margin-top:-7px;border-right:2px solid var(--mute);border-bottom:2px solid var(--mute);transform:rotate(45deg);transition:transform .15s}
details[open]>summary::after{transform:rotate(-135deg);margin-top:-2px}
details>summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:8px}
h1{font-size:26px;margin:2px 0 2px;letter-spacing:-.01em}
h2{font-size:26px;margin:38px 0 4px;letter-spacing:-.02em}main>section>h2:first-child{margin-top:14px}h3{font-size:15px;margin:16px 0 6px}
.sub{color:var(--mute);font-size:15px;margin:0 0 12px}
.banner{background:var(--goodbg);color:var(--good);border-radius:12px;padding:10px 12px;font-size:15px;margin:10px 0}
.nav{display:flex;gap:8px;overflow-x:auto;padding:4px 0 2px;margin:10px 0 4px;scrollbar-width:none}
.nav a{white-space:nowrap;text-decoration:none;color:var(--ink);background:var(--card);border:1px solid var(--line);
border-radius:999px;padding:6px 12px;font-size:15px;font-weight:550}
.summary{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:12px 0}
.summary a{display:block;text-decoration:none;color:var(--ink);background:var(--card);border:1px solid var(--line);
border-radius:14px;padding:10px;box-shadow:var(--shadow);min-height:64px}
.summary b{display:block;font-size:18px}.summary span{font-size:12px;color:var(--mute)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin:12px 0;box-shadow:var(--shadow)}
.head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.chip{display:inline-flex;align-items:center;gap:4px;background:var(--accentbg);color:var(--accent);
border-radius:999px;padding:3px 10px;font-size:12px;font-weight:650}
.chip-wx{background:#fdeee0;color:#a4510e}
@media (prefers-color-scheme:dark){.chip-wx{background:#3a2615;color:#ffb57a}}
.date{font-size:15px;color:var(--mute)}.date b{color:var(--ink)}
.matchup{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:12px 0 2px;font-weight:600;font-size:15px}
.matchup .at{color:var(--mute);font-weight:400;margin:0 2px}
.logo{width:28px;height:28px;object-fit:contain}
.logo-wrap .ini{display:none}.logo-wrap.nologo img{display:none}.logo-wrap.nologo .ini{display:inline-flex}
.ini{width:28px;height:28px;border-radius:50%;background:var(--line);color:var(--ink);font-size:12px;
font-weight:700;display:inline-flex;align-items:center;justify-content:center}
.title{font-size:18px;font-weight:700;margin:10px 0 6px;letter-spacing:-.01em}
.betline{display:flex;gap:10px;align-items:flex-start}
.side{flex:none;display:inline-block;border-radius:8px;padding:2px 9px;font-size:12px;font-weight:800;letter-spacing:.02em}
.yes{background:var(--goodbg);color:var(--good)}.no{background:var(--badbg);color:var(--bad)}
.win{font-size:15px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0 6px}.stats.two{grid-template-columns:repeat(2,1fr)}.pill.pquiet{background:none;color:var(--mute);font-weight:500;padding-left:0;padding-right:0}.lims{margin:6px 0 0;padding-left:18px}.lims li{margin:2px 0}.dcount .dc:not([hidden])~.dc:not([hidden])::before{content:' · '}.why .stats{margin-top:8px}
.stats div{background:var(--bg);border-radius:12px;padding:8px 10px}
.stats b{display:block;font-size:18px}.stats span{font-size:12px;color:var(--mute)}
.stats .gain b{color:var(--good)}
.vs{position:relative;height:10px;background:var(--line);border-radius:5px;margin:10px 0 4px}
.vs .app{position:absolute;left:0;top:0;bottom:0;background:var(--bar);border-radius:5px}
.vs .k{position:absolute;top:-4px;bottom:-4px;width:3px;border-radius:2px;background:var(--mkt)}
.vslegend{display:flex;justify-content:space-between;font-size:12px;color:var(--mute)}
.caution{background:var(--warnbg);color:var(--warn);border-radius:10px;padding:8px 10px;font-size:15px;margin:10px 0 4px}
.why{font-size:15px;margin-top:10px;border:0;padding:0;background:none;box-shadow:none}
.why>summary{color:var(--accent);font-weight:600;font-size:15px;display:inline-block;padding-top:10px}
.why>summary::after{border-color:var(--accent)}
.why p{margin:6px 0 0;color:var(--mute)}
.nums{display:flex;gap:14px;font-size:15px;color:var(--mute);flex-wrap:wrap}.nums b{color:var(--ink)}
.gain{color:var(--good);font-weight:700}
.muted{color:var(--mute);font-size:15px}
.plain{font-size:15px;margin:6px 0}
table{width:100%;border-collapse:collapse;font-size:15px}td,th{padding:8px 4px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
tr:last-child td{border-bottom:0}
th{color:var(--mute);font-weight:500;font-size:12px}td.r,th.r{text-align:right}
.barwrap{position:relative;height:8px;background:var(--line);border-radius:4px;min-width:70px}
.barfill{position:absolute;left:0;top:0;bottom:0;background:var(--bar);border-radius:4px}
.mkt{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--mkt)}
details{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px 16px;margin:12px 0}
summary{cursor:pointer;font-weight:600}
.won{color:var(--good);font-weight:650}.lost{color:var(--bad);font-weight:650}
.verdict{font-size:12px;font-weight:650}.ok{color:var(--good)}.off{color:var(--warn)}
.foot{color:var(--mute);font-size:12px;margin-top:32px}
.btn{display:inline-block;background:var(--accent);color:#fff;border-radius:10px;padding:8px 14px;
font-weight:600;text-decoration:none;font-size:15px;margin:4px 0}
@media (prefers-color-scheme:dark){.btn{color:#121214}}
.split{font-size:15px;margin:6px 0 2px}.split div{display:flex;justify-content:space-between;padding:3px 0}
.tag{font-size:12px;color:var(--accent);font-weight:600}
.tag-own{color:var(--mute);font-weight:500}
.sortbar{font-size:15px;color:var(--mute);margin:0 0 12px;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.sortbar button{font:inherit;font-size:12px;font-weight:600;padding:5px 12px;border-radius:14px;cursor:pointer;
border:1px solid var(--line);background:var(--card);color:var(--ink)}
.sortbar button.on{background:var(--accent);border-color:var(--accent);color:#fff}
.grp{font-size:15px;font-weight:650;margin:14px 0 8px;display:flex;justify-content:space-between}
.minerow{margin:10px 0 0}
.mine{display:inline-block;background:var(--goodbg);color:var(--good);border-radius:999px;padding:2px 10px;
font-size:12px;font-weight:700}
.mine.done{background:var(--line);color:var(--mute)}.mine.other{background:var(--warnbg);color:var(--warn)}
.mine.wait{background:var(--accentbg);color:var(--accent)}
.kind{font-size:12px;color:var(--mute);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.pickline{display:flex;gap:6px;align-items:baseline}
.betrow{display:flex;justify-content:space-between;gap:12px;padding:11px 0;border-bottom:1px solid var(--line)}
.legs{margin:4px 0;padding-left:18px}.legs li{margin:3px 0}
.betrow:last-child{border-bottom:0}.betrow .bl{min-width:0;flex:1}
.betrow .bh{font-weight:650;font-size:15px;line-height:1.3;margin:2px 0;overflow-wrap:anywhere}
.betrow .bd{font-size:15px;overflow-wrap:anywhere}.betrow .br{flex:none;text-align:right;max-width:42%;font-size:15px}
.betrow .br .muted{font-size:12px}
.pill{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:700;margin-top:2px}
.pwon{background:var(--goodbg);color:var(--good)}.plost{background:var(--badbg);color:var(--bad)}
.psold{background:var(--line);color:var(--mute)}.phold{background:var(--accentbg);color:var(--accent)}.plive{background:var(--accentbg);color:var(--accent)}.ptake{background:var(--warnbg);color:var(--warn)}.chip-weak{background:var(--warnbg);color:var(--warn)}.warnline{background:var(--warnbg);color:var(--warn);border-radius:12px;padding:10px 12px;font-size:15px}.warnline a{color:inherit;font-weight:650}
.stats .loss b{color:var(--bad)}
details.more{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:0 14px;margin:10px 0}
details.more>summary{color:var(--ink);font-size:15px;font-weight:600;padding:12px 30px 12px 0;min-height:48px}
details.more[open]{padding-bottom:10px}.card details.more{background:var(--bg);border:0}
.rangebest td{font-weight:650}
.mini{font-size:12px;color:var(--mute)}
.seg{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:4px;background:var(--line);border-radius:14px;padding:4px;margin:12px 0}
.seg button{font:inherit;border:0;border-radius:10px;background:transparent;color:var(--mute);padding:7px 4px;cursor:pointer;
display:flex;flex-direction:column;align-items:center;line-height:1.2;min-height:44px;justify-content:center}
.seg button b{font-size:18px;color:var(--ink)}.seg button span{font-size:12px;font-weight:650}
.seg button.on{background:var(--card);color:var(--ink);box-shadow:0 1px 3px rgba(0,0,0,.12)}
.seg.slim button{flex-direction:row;gap:6px}.seg.slim button span{font-size:15px}.seg.slim button b{font-size:15px;order:2;color:var(--mute)}
.seg button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.day.segoff{display:none}
.sortable,.list{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:0 14px;margin:8px 0;box-shadow:var(--shadow)}
.sortable:empty{display:none}details.longterm .list{border:0;box-shadow:none;padding:0;margin:0}
details.prow,details.brow{background:none;border:0;border-bottom:1px solid var(--line);border-radius:0;padding:0;margin:0;box-shadow:none}
details.prow:last-child,details.brow:last-child{border-bottom:0}
.prs{list-style:none;display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:10px;row-gap:1px;align-items:start;padding:10px 26px 10px 0;min-height:0!important;cursor:pointer}
.prm{display:contents}.prs>.prm>.prt{grid-column:1;grid-row:1}.prs>.prr{grid-column:2;grid-row:1}.prs>.prm>:not(.prt){grid-column:1/-1}
.brow>.prs{padding-left:17px}.brow>.prs>.dot{position:absolute;left:0;top:16px}
.prs::after{right:4px;top:20px}
.prs::-webkit-details-marker{display:none}
.prk{font-size:12px;color:var(--mute);font-weight:500}.prl3{font-size:12px;color:var(--mute)}.prl3 .edge{color:var(--good)}.prt .newb{margin-left:6px;padding:0 7px;font-size:12px;vertical-align:2px}
.prt{font-weight:650;font-size:15px;line-height:1.3;overflow-wrap:anywhere}
.prsub{font-size:12px;color:var(--mute);font-weight:400}
.prord{font-size:12px;font-weight:600;color:var(--ink)}.plim{font-size:12px;color:var(--mute)}
.buyb{display:none;flex-direction:column;align-items:flex-end;line-height:1.3}.buy,.buy.yes,.buy.no{font-size:15px;font-weight:700;background:none}.buy.yes{color:var(--good)}.buy.no{color:var(--bad)}
.sortable.notbet .buyb{display:flex}.sortable.notbet .sidealt{display:none}
.prs>.prm>.prk{grid-column:1;grid-row:2}.prs>.prr{grid-row:1/span 2}
details.prow[data-kb]{position:relative;padding-left:12px}details.prow[data-kb]::before{content:'';position:absolute;left:0;top:10px;bottom:10px;width:4px;border-radius:2px;background:var(--line)}
details.prow[data-kb=ahead]::before{background:var(--good)}details.prow[data-kb=behind]::before{background:var(--warn)}details.prow[data-kb=even]::before{background:var(--mute)}
.kbkey{display:inline-block;width:4px;height:12px;border-radius:2px;vertical-align:-1px;margin:0 4px 0 2px}
.prkr{font-size:12px;color:var(--mute)}.prkr.behind{color:var(--warn)}.sortable.bet .prkr,.sortable.skip .prkr{display:none}.prmine{margin-top:3px}.prmine .mine{font-size:12px;padding:1px 8px}
.prr{display:flex;flex-direction:column;align-items:flex-end;gap:4px;text-align:right;font-weight:400}
.prr .side{white-space:nowrap}
.edge{font-size:12px;font-weight:700;color:var(--good);white-space:nowrap}.leavg{flex-basis:100%;font-size:12px;font-weight:400;color:var(--mute)}.twin{flex-basis:100%;font-size:12px;color:var(--mute)}.twover{color:var(--warn);font-weight:600}.lexp{font-size:12px;color:var(--mute);margin:6px 0 0}
.pick.stale .edge{color:var(--warn)}.pick.stale .lc{text-decoration:line-through}
.pbody{padding:2px 0 14px}.pbody .stats{margin-top:10px}
.flags{display:flex;gap:4px;flex-wrap:wrap;margin-top:3px}.prl3 .flags{display:inline-flex;margin:0 0 0 6px;vertical-align:1px}
.flag{display:inline-block;font-size:12px;font-weight:750;border-radius:999px;padding:1px 8px}
.flag-small,.flag-have,.flag-early,.flag-add{background:var(--accentbg);color:var(--accent)}.flag-have{background:var(--goodbg);color:var(--good)}
.flag-ls,.flag-weak,.flag-stop,.flag-drop,.flag-close{background:var(--warnbg);color:var(--warn)}
.prk .newb{margin-left:6px;padding:0 7px;font-size:12px}
.tgrp{font-size:12px;font-weight:700;color:var(--mute);text-transform:uppercase;letter-spacing:.04em;padding:12px 0 2px;border-bottom:1px solid var(--line)}
.tgrp.tgame{color:var(--mute);text-transform:none;letter-spacing:0;font-size:12px;font-weight:650;padding:10px 0 2px}
.lbl{font-size:18px;font-weight:700;letter-spacing:-.01em;color:var(--ink);margin:26px 2px 8px}
.lbl span{font-weight:500;margin-left:6px;color:var(--mute);font-size:15px}
.kpis{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:12px 0}
.kpis div{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--shadow)}
.kpis b{display:block;font-size:26px}.kpis span{font-size:12px;color:var(--mute)}
.dot{width:9px;height:9px;border-radius:50%;flex:none;background:var(--accent)}.dot.own{background:transparent;border:1.5px solid var(--mute)}
.pill.loud{font-size:12px;padding:4px 11px}.pill.loud.pwon{background:var(--good);color:var(--card)}
.pill.loud.ptake{background:var(--warn);color:var(--card)}
.vrow{display:flex;gap:12px;align-items:center;padding:11px 0;border-bottom:1px solid var(--line)}.vrow:last-child{border-bottom:0}
.pkinds .vrow{align-items:flex-start;padding:8px 0}.pkn{flex:1;min-width:0;font-size:12px;font-weight:600;color:var(--ink)}.pkl{flex:none;width:40%;font-size:12px;color:var(--mute)}
.vp{flex:none;font-size:12px;font-weight:700;border-radius:999px;padding:4px 10px;white-space:nowrap}
.vp-good{background:var(--good);color:var(--card)}.vp-bad{background:var(--bad);color:var(--card)}
.vp-quiet{border:1px solid var(--line);color:var(--mute)}
.bigtot{display:flex;flex-direction:column;gap:4px}.bigtot b{font-size:26px;line-height:1.1}.bigtot>span:last-child{font-size:15px;color:var(--mute)}
.vtop{display:flex;flex-direction:column;gap:2px;margin-bottom:10px}.vtop span{font-size:15px;color:var(--mute)}.vtop b{font-size:26px;line-height:1.1}.vtop small{font-size:12px;color:var(--mute)}
b.prac,.prac b{color:var(--mute)!important}
.bigtot>.seensub{font-size:15px;color:var(--mute)}.seensplit{border-top:1px solid var(--line);margin-top:8px;padding-top:6px}.seensplit b{font-size:15px}.seensplit small{color:var(--mute);font-size:12px}
.allprac{display:flex;justify-content:space-between;align-items:center;gap:12px}.allprac>span{display:flex;flex-direction:column;font-size:15px}.allprac small{color:var(--mute);font-size:12px}.allprac>b{font-size:18px;white-space:nowrap}
.bars{margin:10px 0}.barrow{margin:8px 0}.barhd{display:flex;justify-content:space-between;font-size:15px}
.hbar{height:6px;background:var(--line);border-radius:3px;margin-top:4px}.hbar span{display:block;height:6px;border-radius:3px}
.hbar .up{background:var(--good)}.hbar .down{background:var(--bad)}
.slip{padding:0;overflow:hidden}.sliph{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line)}
.legn{list-style:none;margin:0;padding:8px 14px}.legn li{display:flex;gap:10px;align-items:center;padding:5px 0}
.legn .ln{flex:none;width:22px;height:22px;border-radius:50%;background:var(--accentbg);color:var(--accent);font-size:12px;font-weight:700;
display:flex;align-items:center;justify-content:center}.legn .lt{flex:1;min-width:0;font-size:15px;overflow-wrap:anywhere}
.cells{display:grid;grid-template-columns:repeat(3,1fr);border-top:1px solid var(--line)}
.cells div{padding:10px 6px;text-align:center;border-right:1px solid var(--line)}.cells div:last-child{border-right:0}
.cells b{display:block;font-size:18px}.cells b.act{color:var(--good)}.cells span{font-size:12px;color:var(--mute)}
.sliptail{padding:8px 14px 12px}
details.fold2{padding:14px 16px}details.fold2>summary{display:flex;flex-direction:column;gap:2px;min-height:0}
details.fold2>summary span{font-weight:400;font-size:12px;color:var(--mute)}
details.fold2 .card{border:0;box-shadow:none;padding:0;background:none}details.ptests details.fold2{margin:8px 0;background:var(--bg);border:0}
details.warnline{border:0;margin:8px 0}details.warnline>summary{min-height:0;font-weight:650}details.warnline ul{margin:6px 0 0;padding-left:18px}
@media (max-width:380px){main{padding:14px 12px 48px}.card{padding:14px}.stats b{font-size:18px}
.summary b{font-size:18px}td,th{padding:7px 3px}table{font-size:12px}.title{font-size:18px}}
"""


# Dec 14 redesign, on her yes: each tab leads with what you came to do there. These rules sit after
# CSS so they win, and keep every class the live scripts and tests already use.
REDESIGN_CSS = """
:root{--ink2:#4a4a52}@media (prefers-color-scheme:dark){:root{--ink2:#c9c9d1}}
.sortbar button,.foldbar button{min-height:44px}
.seg button{color:var(--ink2)}
/* Picks: one card per game; a row is the pick, the gain and one note, with an order box like Kalshi's. */
#picks .sortable.bytime{background:none;border:0;box-shadow:none;padding:0}
#picks .sortable.bytime>.tgrp{display:flex;flex-direction:column;gap:1px;background:var(--card);border:1px solid var(--line);
border-bottom:1px solid var(--line);border-radius:16px 16px 0 0;margin:14px 0 0;padding:12px 14px 10px;text-transform:none;letter-spacing:0}
#picks .sortable.bytime>.tgrp b{font-size:15px;font-weight:700;color:var(--ink)}
#picks .sortable.bytime>.tgrp span{font-size:12px;font-weight:500;color:var(--mute)}
#picks .sortable.bytime>details.prow{background:var(--card);border-left:1px solid var(--line);border-right:1px solid var(--line);padding:0 14px 0 26px}
#picks .sortable.bytime>details.prow[data-kb]::before{left:12px}
#picks .sortable.bytime>details.prow.glast{border-bottom:1px solid var(--line);border-radius:0 0 16px 16px;box-shadow:var(--shadow)}
#picks .sortable.bytime>details.prow[data-gname] .prk{display:none}
.prt{font-size:15px;font-weight:650}
.prt .newb{font-size:0;width:9px;height:9px;padding:0;margin-left:7px;vertical-align:2px;border-radius:50%}
.prk{font-size:12px}
.prl3{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:8px;row-gap:2px;font-size:12px}
.prl3 .edge{flex-basis:100%;font-size:15px;font-weight:600;white-space:normal}
details.prow.was .prl3 .edge{color:var(--mute);font-weight:500}
.ktag{display:inline-block;margin-left:6px;font-size:12px;font-weight:650;border-radius:999px;padding:0 7px;border:1px solid currentColor;line-height:1.5}
.kt-ahead{color:var(--good)}.kt-behind,.kt-call{color:var(--warn)}.kt-new{color:var(--mute)}
/* Dec 15 (her audit): one size for every small line, and a row's name never breaks mid-word. */
small{font-size:12px}
.vrow>.prm{display:flex;flex-direction:column;flex:1;min-width:0}.vrow>.prm>.prt{overflow-wrap:normal;word-break:normal}
.vrow>.ktag,.vrow>.vp,.vrow>.prr{flex:none}.prsub.callw{color:var(--warn)}
.vrow.kbar{align-items:flex-start}.pbar{display:block;height:8px;border-radius:4px;background:var(--line);margin:8px 0 3px;overflow:hidden}
.pbar i{display:block;height:100%;border-radius:4px;background:var(--accent)}span.brow{display:grid;grid-template-columns:5.8em 1fr auto 1.1em;align-items:center;gap:8px;font-size:12px;margin-top:4px}.brow .pbar{margin:0}.brow .bl{color:var(--mute)}.brow .bv{font-variant-numeric:tabular-nums;white-space:nowrap}.brow .bf{grid-column:2/4;font-weight:600}.ck{text-align:center;font-weight:700}.ckm{color:var(--ink)}.prsub.pace{color:var(--mute);margin-top:6px}.klegend{font-size:12px;color:var(--mute);margin:2px 0 8px}.klegend .ck{margin-left:6px}.brow .ck,.brow .bf{font-size:12px}.khead{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}.khead>.ktag{flex:none}.ghead{font-size:15px;font-weight:650;margin:18px 0 2px}.ghead+.sub{margin-top:0}
.prsub.won{color:var(--good);font-weight:600}.prsub.lost{color:var(--bad);font-weight:600}
.kkeys{display:flex;flex-direction:column;gap:6px;margin:4px 0 14px}.kkey{display:flex;gap:10px;align-items:baseline;font-size:12px;color:var(--mute)}
.kkey .ktag{flex:none;min-width:112px}
.lbl2{font-size:12px;font-weight:600;color:var(--mute);margin:12px 0 4px;text-transform:uppercase;letter-spacing:.04em}
.vtab.lately{width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed}.vtab.lately th,.vtab.lately td{font-size:12px}
.vtab.lately tbody th{font-weight:600;padding-right:8px;width:40%}.vtab.lately thead th{text-align:right;line-height:1.35;vertical-align:bottom}
.vtab.lately thead th:first-child{text-align:left;width:40%}.vtab.lately td{width:30%}
.vtab.lately td small{white-space:nowrap}.vtab.lately tr.lmore td{text-align:left;width:auto}
.vtab.lately tr.lmore details table{margin:0}
.vdue{font-style:normal;font-size:12px;font-weight:600;color:var(--accent);margin-left:6px;white-space:nowrap}
.prl3 .flags,.prl3 .fdrop{display:inline-flex;margin:0}
.prs .flag{background:none!important;padding:0;border-radius:0;font-size:12px;font-weight:650}
body.kwn .prs .flag:not(.top){display:none}
.prs .flag::before{margin-right:4px}
.prs .flag-early{color:var(--accent)}.prs .flag-early::before{content:'\\23F2\\FE0E'}
.prs .flag-drop,.prs .flag-ls,.prs .flag-weak,.prs .flag-stop,.prs .flag-close{color:var(--warn)}
.prs .flag-drop::before{content:'\\2193'}.prs .flag-ls::before,.prs .flag-weak::before,.prs .flag-stop::before,.prs .flag-close::before{content:'!'}
.prs .flag-add,.prs .flag-have{color:var(--good)}.prs .flag-add::before,.prs .flag-have::before{content:'\\2713'}
.prs .flag-small{color:var(--accent)}.prs .flag-small::before{content:'\\2022'}
.prl3 .fstart{display:inline-flex;margin:0}.sortable.bet .prs .flag-add,.sortable.bet .prs .flag-have{display:none!important}dl.gloss{margin:6px 0;font-size:15px}dl.gloss dt{font-weight:600;margin-top:6px}dl.gloss dd{margin:0 0 0 0;color:var(--mute)}.addrow .prsub{color:var(--good);font-weight:600}.prs .flag-started{color:var(--accent)}.prs .flag-started::before{content:'\\25B6\\FE0E'}
.flag-started{background:var(--accentbg);color:var(--accent)}.pick.inplay .edge{color:var(--mute)}
.nmore{font-size:12px;color:var(--mute)}
.allnotes{font-size:12px;color:var(--mute);margin:8px 0 0}
.buyb{min-width:92px;min-height:44px;justify-content:center;border:1.5px solid var(--line);border-radius:12px;padding:5px 10px;background:var(--card)}
.buyb.yes{border-color:var(--good)}.buyb.no{border-color:var(--bad)}
.buyb .prord{font-size:15px}.buyb .plim{font-size:12px;color:var(--ink2)}
.buyb .plim.pmax{font-size:15px;font-weight:700;color:var(--ink)}
details.prow.pastmax{background:var(--bg)}details.prow.pastmax .buyb{display:none}
.flag-pmax{background:var(--warnbg);color:var(--warn)}.pchk{display:block;font-size:12px;color:var(--warn)}
details.prow.wait .buyb{opacity:.45}
.pbody .prkr{font-size:12px;margin:8px 0 0}
/* My bets: the total, then what needs a decision, then what you're holding. */
.mtot{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px 14px;margin:12px 0;box-shadow:var(--shadow)}
.mtot .mtop,.mtot .mday{display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.mtot .mtop span{font-size:15px;color:var(--mute)}.mtot .mtop b{font-size:26px;font-weight:700}
.mtot .mday{font-size:15px;color:var(--mute);margin-top:2px}.mtot .mday b{font-size:15px}
.actlist{border:1.5px solid var(--warn)}
details.brow .prr{min-width:96px}details.brow .prr .bnow{font-size:15px;font-weight:600;white-space:nowrap}
details.brow .prr .lgain{font-size:15px;white-space:nowrap}details.brow .prr .pill{font-size:12px}
details.brow .prsub{font-size:12px}
.callwhy{font-size:15px;margin:4px 0 0}.bfacts{grid-template-columns:repeat(3,1fr)}.bfacts b{font-size:15px}
.bfacts:has(div:nth-child(2):last-child){grid-template-columns:repeat(2,1fr)}
#mine .tgrp.tgame{font-size:15px;font-weight:700;color:var(--ink);padding:14px 0 4px}
/* Combos: the price to pay leads; legs are a checklist with Yes and No in color. */
.slip .sliph{align-items:flex-start}.slipl{display:flex;flex-direction:column;gap:2px;min-width:0}.slipl b{font-size:15px}
.payb{flex:none;display:flex;flex-direction:column;align-items:flex-end;border:1.5px solid var(--good);border-radius:12px;padding:5px 10px;min-height:44px;justify-content:center}
.payb b{font-size:15px;color:var(--good);white-space:nowrap}.payb span{font-size:12px;color:var(--mute)}
.legn{padding:4px 14px}.legn li{padding:0;border-bottom:1px solid var(--line)}.legn li:last-child{border-bottom:0}
.legn label{display:flex;gap:10px;align-items:center;min-height:48px;padding:6px 0;cursor:pointer;width:100%}
.legn .lck{flex:none;width:22px;height:22px;margin:0;accent-color:var(--good)}
.legn .lt{display:flex;flex-direction:column;font-size:15px}.legn .lt .mini{font-size:12px}
.legn li:has(.lck:checked) .lt{color:var(--mute);text-decoration:line-through}
.lsd{flex:none;font-size:15px;font-weight:750}.lsd.yes{color:var(--good)}.lsd.no{color:var(--bad)}
/* Record: your money in one lined-up table; folds open to a short answer first. */
.verdict .vtab{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.vtab th,.vtab td{padding:9px 0;border-bottom:1px solid var(--line);vertical-align:top}
.vtab thead th{font-size:12px;font-weight:600;color:var(--mute);text-align:right;padding-top:0}
.vtab tbody th{text-align:left;font-size:15px;font-weight:600;color:var(--ink)}
.vtab td{text-align:right;width:31%}.vtab td b{display:block;font-size:18px;font-weight:700}
.vtab td small{display:block;font-size:12px;color:var(--mute)}
.vtab tr.vsum th,.vtab tr.vsum td{border-bottom:0;padding-top:11px}.vtab tr.vsum td b{font-size:18px}
.vtab tr.vsub th{padding-left:14px;font-size:12px}.vtab tr.vsub th small{display:block;font-weight:400;color:var(--mute);font-size:12px}.vtab tr.vsub td b{font-size:15px}
.rwhy{display:block;font-size:12px;font-weight:650;color:var(--warn);margin-bottom:2px}.rflag .prsub+.prsub{margin-top:2px}
.fsum .tcount{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;text-align:center}
.fsum .tcount b{display:block;font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
.fsum .tcount span{font-size:12px;color:var(--mute)}
.fsum .lbl2{font-size:12px;font-weight:600;color:var(--mute);margin:14px 0 4px}
.nums div{display:flex;justify-content:space-between;align-items:baseline;padding:7px 0;border-bottom:1px solid var(--line)}
.nums div:last-child{border-bottom:0}.nums span{font-size:15px}.nums small{display:block;font-size:12px;color:var(--mute)}
.nums b{font-size:18px;font-variant-numeric:tabular-nums;text-align:right;min-width:72px}
#record .split div b{font-variant-numeric:tabular-nums;text-align:right;min-width:72px}
"""

def _money(v):
    v = v or 0
    return f"{'+' if v >= 0 else '−'}${abs(v):,.2f}"


CRYPTO_STARTS = ("KXBTC", "KXETH", "KXSOL", "KXXRP", "KXDOGE", "BTC", "ETH", "INX", "KXINX", "KXNASDAQ")


def _kind_word(r):
    """A short word for what kind of market a bet is on."""
    s, k = series_of(r["ticker"] or ""), r["kind"] or "other"
    if k == "weather":
        if s.startswith("KXLOW"):
            return "Low temp"
        if s.startswith("KXRAIN"):
            return "Rain"
        if s.startswith("KXSNOW"):
            return "Snow"
        if s.startswith("KXTEMP"):
            return "Hourly temp"
        return "High temp" if r["city"] or s.startswith(("KXHIGH", "HIGH")) else "Weather"
    if k == "other" and s.startswith(CRYPTO_STARTS):
        return "Crypto" if not s.startswith(("INX", "KXINX", "KXNASDAQ")) else "Stocks"
    return {"sports": "Sports", "combo": "Combo"}.get(k, "Other")


def _bet_words(r):
    """(what the market is, what you bet) in plain words, e.g.
    ("Chicago high temperature", "Yes: 66° to 67°")."""
    r = dict(r)
    label = (r.get("label") or "").strip()
    title = (r.get("title") or "").strip().rstrip("?").strip()
    if re.fullmatch(r"[A-Z0-9_.-]+", title or "-"):
        title = ""  # a bare ticker or series code says nothing
    side = (r.get("side") or "").lower()
    yn = "Yes" if side == "yes" else "No" if side == "no" else ""
    if r.get("kind") == "combo":
        n = r.get("legs")
        return (f"{n}-leg combo" if n else "Combo"), (
            "Yes: every leg hits" if side == "yes" else "No: at least one leg misses")
    if r.get("city") and label and label != r.get("ticker"):
        return f"{r['city']} high temperature", f"{yn}: {label}"
    head = title or (f"{_kind_word(r)} market" if label and label != r.get("ticker") else
                     label or r.get("ticker") or "")
    if label and label not in (r.get("ticker"), title) and label.rstrip("?") != title:
        return head, f"{yn}: {label}"
    return head, yn


def _when(r):
    """When a bet ended (or you last traded it): 'Nov 20, 3:15 PM'."""
    at = dict(r).get("at")
    if at:
        try:
            t = datetime.fromisoformat(at).astimezone(EASTERN)
            return f"{t.strftime('%b')} {t.day}, {t.strftime('%I:%M %p').lstrip('0')}"
        except ValueError:
            pass
    if r["day"]:
        d = date.fromisoformat(r["day"])
        return f"{d.strftime('%b')} {d.day}"
    return ""


def _paid(r):
    """'Paid $4.50 (10 at 45¢)'."""
    if r["price"] is None or not r["contracts"]:
        return ""
    n = r["contracts"]
    cnt = f"{n:.0f}" if abs(n - round(n)) < 0.01 else f"{n:.2f}"
    return f"Paid ${n * r['price']:,.2f} ({cnt} at {_c(r['price'])})"


_SCORES = {}   # (ticker, bought_at) -> bet_scores row, loaded in gather()


def _score_line(r):
    """Dec 27 (audit fix 3): 'Score then: ...' for a bet bought during its game, or '' (no dash)."""
    from .bet_scores import score_words
    d = dict(r)
    return score_words(_SCORES.get((d.get("ticker"), d.get("bought_at"))))


def _bet_left(r, extra=""):
    head, bet = _bet_words(r)
    sc = _score_line(r)
    tags = f"<span class='kind'>{E(_kind_word(r))}</span>"
    tags += (" <span class='tag'>From app pick</span>" if r["followed_pick"]
             else " <span class='tag tag-own'>Your own</span>")
    return (f"<div class='bl'>{tags}<div class='bh'>{E(head)}</div>"
            f"<div class='bd'>You bet <b>{E(bet)}</b></div>"
            f"<div class='muted'>{E(_paid(r))}{' · ' if _paid(r) and extra else ''}{extra}</div>"
            + (f"<div class='muted'>{E(sc)}</div>" if sc else "") + "</div>")


def _bought_words(r):
    """Dec 27 (audit fix 3): 'Bought Dec 26, 4:58 PM ET, 28 min after the start', or '' when the
    time isn't known. The start part is left out when the game's start isn't known."""
    at = dict(r).get("bought_at")
    if not at:
        return ""
    try:
        t = datetime.fromisoformat(str(at)).astimezone(EASTERN)
    except ValueError:
        return ""
    out = f"Bought {t.strftime('%b')} {t.day}, {t.strftime('%I:%M %p').lstrip('0')} ET"
    try:
        st = closing.game_start(r["ticker"])
    except Exception:
        st = None
    if not st:
        # Dec 27 (her yes): NHL and other games with no saved start use ESPN's, kept with the score.
        sr = _SCORES.get((dict(r).get("ticker"), at))
        gs = dict(sr).get("game_start") if sr else None
        if gs:
            try:
                st = datetime.fromisoformat(str(gs).replace("Z", "+00:00"))
            except ValueError:
                st = None
    if st:
        mins = round((t - st).total_seconds() / 60)
        h, m = divmod(abs(mins), 60)
        span = (f"{h} hr {m} min" if h and m else f"{h} hr" if h else f"{m} min")
        out += f", {span} {'after' if mins > 0 else 'before'} the start" if mins else ", at the start"
    return out


def _finished_row(r):
    from .bets import set_price
    st, pnl = r["status"], r["pnl"] or 0
    paid = set_price(r)
    if paid is not None and st in ("won", "lost"):
        # Dec 24 (her yes): Kalshi paid it out at a set price, so it's neither a win nor a loss.
        return (f"<div class='betrow'>{_bet_left(r, E(_bought_words(r) or _when(r)))}<div class='br'>"
                f"<b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b><br>"
                f"<span class='pill psold'>Set price</span>"
                f"<div class='muted'>Paid out {round(paid * 100)}¢</div></div></div>")
    if st == "won":
        pill, word = "pwon", "Won"
    elif st == "lost":
        pill, word = "plost", "Lost"
    else:
        at = f" at {_c(r['sold_price'])}" if r["sold_price"] is not None else ""
        if pnl > 0:
            pill, word = "pwon", f"Sold for a profit{at}"
        elif pnl < 0:
            pill, word = "plost", f"Sold at a loss{at}"
        else:
            pill, word = "psold", f"Sold{at}"
    val = ""
    if st in ("won", "lost") and r["city"] and r["settled_value"]:
        val = f"<div class='muted'>High was {E(_deg(r['settled_value']))}</div>"
    return (f"<div class='betrow'>{_bet_left(r, E(_bought_words(r) or _when(r)))}<div class='br'>"
            f"<b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b><br>"
            f"<span class='pill {pill}'>{E(word)}</span>{val}</div></div>")


def render_bets(b, cfg, part="all"):
    """Your finished bets: every bet in your account that has won, lost or been sold.
    Dec 14 (UX, on her yes): all your results live in one place, Record. part="summary" is the
    totals card (Record's How you're doing), part="list" every finished bet (a fold under it), and
    part="today" what My bets keeps: today's finished bets and a link to Record."""
    acct = b.get("source") == "account"
    url = ((cfg.get("bets") or {}).get("edit_url") or "").strip()
    a, rows = b["all"], b["rows"]
    checked = ""
    if b.get("updated_at"):
        try:
            t = datetime.fromisoformat(b["updated_at"]).astimezone(EASTERN)
            checked = f" Checked {t.strftime('%a')} {t.strftime('%I:%M %p').lstrip('0')}."
        except ValueError:
            pass
    src = "your Kalshi account" if acct else "bets.csv"
    h = [f"<p class='sub' id='your-bets'>Every bet in {src} that's over: won, lost or sold early. A sale for "
         "more than you paid counts as coming out ahead. The ones that matched an app pick say so."
         f"{E(checked)}</p>"]
    finished = [r for r in rows if r["status"] in ("won", "lost", "sold")]
    today = datetime.now(EASTERN).date()
    if part == "today":
        done = [r for r in finished if r["day"] and r["day"] == today.isoformat()]
        v = round(sum(r["pnl"] or 0 for r in done), 2)
        out = ["<p class='sub'>Bets that finished today: won, lost or sold early." + E(checked) + "</p>"]
        if done:
            out.append(f"<div class='card'><p class='plain'>{len(done)} bet{'' if len(done) == 1 else 's'} today, "
                       f"<b class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</b> after fees.</p>"
                       + "".join(_finished_row(r) for r in done[:20]) + "</div>")
        else:
            out.append("<div class='card'><p class='muted'>None of your bets finished today yet.</p></div>")
        # Dec 27 (her yes to design fix 5): no "See all", same link and place.
        out.append("<p class='muted'><a href='#record'>Every finished bet is on Record, this week and all time.</a></p>")
        return "".join(out)
    if part == "summary":
        h = []
    if not finished:
        h.append("<div class='card'>")
        if acct:
            h.append("<p class='muted'>No finished bets in your Kalshi account for the last few months.</p>")
        else:
            h.append("<p class='muted'>No finished bets yet. Add a line to bets.csv after you place one, "
                     "and it shows up here once it's over.</p>")
    else:
        rate = f"{a['ahead'] / a['n']:.0%}" if a["n"] else "–"
        f, o = b["followed"], b["own"]
        h.append(f"<div class='card'><p class='plain'><b>{a['ahead']:,} of {a['n']:,}</b> came out ahead ({rate}), "
                 f"<b class='{'won' if a['pnl'] >= 0 else 'lost'}'>{_money(a['pnl'])}</b> after fees.</p>")
        sides = [(f"App picks you bet ({f['ahead']:,} of {f['n']:,} came out ahead)", f["pnl"]) if f["n"] else None,
                 (f"Your own bets ({o['ahead']:,} of {o['n']:,} came out ahead)", o["pnl"]) if o["n"] else None]
        sides = [s for s in sides if s]
        top = max([abs(v) for _, v in sides] + [0.01])
        if sides:
            h.append("<div class='bars'>")
            for name, v in sides:
                h.append(f"<div class='barrow'><div class='barhd'><span>{E(name)}</span>"
                         f"<b class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</b></div>"
                         f"<div class='hbar'><span class='{'up' if v >= 0 else 'down'}' "
                         f"style='width:{max(3, abs(v) / top * 100):.0f}%'></span></div></div>")
            h.append("</div>")
        def made(days):
            rs = [r for r in finished if r["day"] and (today - date.fromisoformat(r["day"])).days < days]
            return len(rs), round(sum(r["pnl"] or 0 for r in rs), 2)
        (n1, p1), (n7, p7) = made(1), made(7)
        h.append("<div class='split'>"
                 f"<div><span>Today ({n1} bet{'' if n1 == 1 else 's'})</span><b class='{'won' if p1 >= 0 else 'lost'}'>{_money(p1)}</b></div>"
                 f"<div><span>Last 7 days ({n7} bet{'' if n7 == 1 else 's'})</span><b class='{'won' if p7 >= 0 else 'lost'}'>{_money(p7)}</b></div>"
                 "</div></div>")
        if part == "summary":
            return "".join(h)
        if part == "bytype":
            # Dec 16 (her ask: no fold inside a fold): its own section on Record, not inside the list.
            return (render_by_kind(b.get("by_kind") or [])
                    + f"<p class='muted'>All bets added together come to ${a['staked']:,.2f}, counting the same "
                    "money again each time you reused it, so it's more than you deposited.</p>")
        if part == "list":
            h = [h[0]]
        # Dec 16 (her ask: no "Show N older"): one list; the fold's heading says how many it shows.
        h.append("<div class='lbl'>Newest first</div><div class='card'>")
        h.extend(_finished_row(r) for r in finished[:LIST_MAX])
        h.append("</div><div class='card'>")
    if b.get("partial"):
        h.append(f"<p class='muted'>{b['partial']} older bet(s) are left out: some of their trades are "
                 "further back than Kalshi lets the app read.</p>")
    if b["problems"]:
        h.append("<p class='muted'><b>Couldn't read:</b></p><ul class='muted'>")
        for p in b["problems"][:8]:
            h.append(f"<li>{E(p)}</li>")
        h.append("</ul>")
    if url.startswith("https://") and not acct:
        h.append(f"<a class='btn' href='{E(url)}'>Log a bet</a>")
    h.append("</div>")
    out = "".join(h)
    return out.replace("<div class='card'></div>", "")


LIST_MAX = 72   # finished bets listed on Record, newest first


MONTHS_3 = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
TICKER_DATE_RE = re.compile(r"-(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d{2})")


def ticker_date(ticker):
    """The game or event day written into a Kalshi ticker:
    KXNBA3PT-26NOV21BOSSAC-BOSJWALSH27-2 -> '2026-11-21'. None if there isn't one."""
    m = TICKER_DATE_RE.search(ticker or "")
    if not m:
        return None
    try:
        return date(2000 + int(m.group(1)), MONTHS_3[m.group(2)], int(m.group(3))).isoformat()
    except ValueError:
        return None


def open_bet_dates(db, rows):
    """{ticker: 'YYYY-MM-DD'} for your bets: the saved market day, else the day in
    the ticker (games and props), else a combo's last leg day."""
    out = {}
    try:
        saved = {r["ticker"]: r for r in db.q("SELECT ticker, market_date, legs_json FROM bet_markets")}
    except Exception:
        saved = {}
    for r in rows:
        t = r["ticker"]
        if not t:
            continue
        m = saved.get(t)
        d = (m["market_date"] if m else None) or ticker_date(t)
        if not d and m and m["legs_json"]:
            try:
                legs = json.loads(m["legs_json"]) or []
            except ValueError:
                legs = []
            days = [x for x in (ticker_date(l.get("market_ticker")) for l in legs) if x]
            d = max(days) if days else None
        if d:
            out[t] = d
    return out


def render_orders(rows):
    """Orders in your Kalshi account that haven't filled yet. Buys first, since
    those can still spend money; copies of the same order are flagged."""
    if not rows:
        return ""
    groups = {}
    for r in rows:
        k = (r["ticker"], r["side"], r["action"], r["price"])
        g = groups.setdefault(k, {"r": r, "n": 0, "left": 0.0})
        g["n"] += 1
        g["left"] += r["remaining"] or 0
    buys = [g for k, g in groups.items() if k[2] == "buy"]
    sells = [g for k, g in groups.items() if k[2] == "sell"]
    could = sum((g["r"]["price"] or 0) * g["left"] for g in buys)
    h = ["<h3 id='orders' class='sech'>Orders waiting to fill</h3>"
         "<p class='sub'>Orders you placed in Kalshi that haven't gone through yet, so they aren't bets "
         "yet. They fill only if someone takes your price. Change or cancel them in Kalshi.</p><div class='card'>"]
    if buys:
        h.append(f"<p class='plain'><b>{len(buys)} buy order{'s' if len(buys) != 1 else ''}</b> could still "
                 f"spend <b>${could:,.2f}</b> if {'they fill' if len(buys) != 1 else 'it fills'}.</p><table>")
        for g in sorted(buys, key=lambda g: -g["n"]):
            r, side = g["r"], g["r"]["side"].upper()
            lines = [f"Buy {side} at {_c(r['price'])} · {_n(g['left'])} share{'s' if g['left'] != 1 else ''}"]
            if r["ask_now"] is not None and r["price"] is not None:
                if r["ask_now"] > r["price"] + 1e-9:
                    lines.append(f"Sellers want {_c(r['ask_now'])} now, so it waits until the price comes "
                                 "down to yours.")
                else:
                    lines.append(f"Sellers are at {_c(r['ask_now'])} now, so it may fill soon.")
            dup = ""
            if g["n"] > 1:
                dup = (f"<div class='caution'>⚠️ {g['n']} copies of the same order. If you meant one, "
                       "cancel the extras in Kalshi.</div>")
            h.append(f"<tr><td>{E(r['title'] or r['ticker'])}<br><span class='muted'>"
                     f"{E(' '.join(lines))}</span>{dup}</td></tr>")
        h.append("</table>")
    if sells:
        h.append(f"<details><summary>{len(sells)} sell order{'s' if len(sells) != 1 else ''} on bets you "
                 "hold. These only cash you out, at your price or better.</summary><table>")
        for g in sorted(sells, key=lambda g: g["r"]["title"] or ""):
            r = g["r"]
            now = f" · buyers pay {_c(r['bid_now'])} now" if r["bid_now"] is not None else ""
            dup = f" · {g['n']} copies" if g["n"] > 1 else ""
            h.append(f"<tr><td>{E(r['title'] or r['ticker'])}<br><span class='muted'>Sell "
                     f"{r['side'].upper()} at {_c(r['price'])}{E(now)}{E(dup)}</span></td></tr>")
        h.append("</table></details>")
    h.append("</div>")
    return "".join(h)


def _newbets_box(b):
    """Empty box the page fills from /api/mybets: bets placed since the last run read
    your account. It stays hidden if that route isn't set up or you aren't signed in."""
    ms = ""
    if (b or {}).get("updated_at"):
        try:
            ms = str(int(datetime.fromisoformat(b["updated_at"]).timestamp() * 1000))
        except ValueError:
            ms = ""
    return f"<div id='newbets' class='card' data-asof='{ms}' hidden></div>"


def _game_rows(g, rows, row_html, now_ms):
    """Rows in game-time order, with one header for each game so its bets sit together."""
    def key(r):
        k, _ = _game_of(g, r["ticker"])
        ms = _game_start_ms(g, r["ticker"]) if k else None
        return (ms if ms is not None else float("inf"), k or "~", -(r["contracts"] or 0))
    out, last = [], None
    for r in sorted(rows, key=key):
        k, name = _game_of(g, r["ticker"])
        if k and k != last:
            ms = _game_start_ms(g, r["ticker"])
            when = ""
            if ms is not None:
                t = datetime.fromtimestamp(ms / 1000, timezone.utc).astimezone(EASTERN)
                when = " · Started" if now_ms and ms <= now_ms else f" · {t.strftime('%a %I:%M %p').replace(' 0', ' ')} ET"
            out.append(f"<div class='tgrp tgame'>{E(name)}{E(when)}</div>")
        elif not k and last is not None and last != "~":
            out.append("<div class='tgrp'>Other bets</div>")
        last = k or "~"
        out.append(row_html(r))
    return "".join(out)


def _add_more_rows(g):
    """Dec 15 (on her yes): picks you hold fewer shares of than the pick suggests, as rows for My
    bets' Needs a decision (Picks is drawn first, so its cards' plan is in the audit)."""
    out = []
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    for c in ((g or {}).get("_audit") or {}).get("cards") or []:
        n, held = c.get("n_now"), c.get("held") or 0
        if c.get("pane") != "have" or not n or not held or n <= held or not c.get("tk"):
            continue
        if c.get("start") and c["start"] <= now_ms:
            continue
        more = n - held
        key = E(f"{c['tk']}|{c['side']}")
        out.append(f"<div class='vrow addrow' data-key='{key}'><span class='prm'><span class='prt'>{E(c.get('title') or '')}"
                   f" · <span class='side {c['side']}'>{c['side'].upper()}</span></span><span class='prsub addw'>Add {more:g} more "
                   f"at {c.get('limit')}¢ or less · you have {held:g} of {n}</span></span>"
                   "<span class='prr'><a href='#picks'>On Picks</a></span></div>")
    return out


def render_open_bets(b, dates=None, today=None, g=None):
    """Your bets still running on Kalshi: the ones the app says to sell on top, as
    colored calls, then the ones to hold. Each row opens to the detail."""
    rows = [r for r in b["rows"] if r["status"] in ("open", "waiting")]
    adv = b.get("advice") or {}
    dates = dates or {}
    today = today or datetime.now(EASTERN).date()
    h = [f"<p class='sub' id='open-bets'>{E(_bets_short(b))}</p>"]
    h.append(_newbets_box(b))
    if not rows:
        h.append("<div class='card'><p class='muted'>Nothing open right now.</p></div>")
        return "".join(h)
    order = {"sell": 0, "take": 1, "hold": 2, "even": 3, "live": 3, None: 4}
    # Dec 14 (on her yes): once a bet's game has started, the app's number is from before the game
    # and doesn't know the score, so Sell, Take profit, Hold and Either way come off. The bet shows
    # Live; Game day's practice Chance now is graded first (~Jan 8) before it makes any call.
    if g:
        now_ms = None
        if g.get("run"):
            now_ms = int(datetime.fromisoformat(g["run"]["started_at"]).timestamp() * 1000)
        adv = dict(adv)
        for r in rows:
            a = adv.get(r["ticker"])
            ms = _game_start_ms(g, r["ticker"])
            if a is None or ms is None:
                continue
            a = dict(a, start=ms)
            if (now_ms and ms <= now_ms and a.get("call") in ("sell", "take", "hold", "even")
                    and a.get("why") != "near_sure" and not a.get("decided")):
                a["call"], a["why"] = "live", "live"
            adv[r["ticker"]] = a

    def day(r):
        d = _day_of(dates.get(r["ticker"]), today)
        return d or date.max
    rows.sort(key=lambda r: (order.get((adv.get(r["ticker"]) or {}).get("call"), 3), day(r),
                             -(r["contracts"] or 0)))
    shown = rows[:40]
    look = [r for r in shown if (adv.get(r["ticker"]) or {}).get("call") in ("sell", "take")]
    rest = [r for r in shown if r not in look]
    # Dec 7 (UX): bets decided more than a week out, and ones with no date that aren't games or
    # weather (season-long and other futures), fold into "Long-term bets" so tonight's are on top.
    # Dec 16 (her yes): renamed "Settles after next week" so the fold says why they're tucked away.
    def later(r):
        d = _day_of(dates.get(r["ticker"]), today)
        if d is not None:
            return (d - today).days > 7
        keys = r.keys() if hasattr(r, "keys") else []
        return ("kind" in keys and r["kind"] == "other"
                and not (r["ticker"] or "").startswith(CRYPTO_STARTS))
    longer = [r for r in rest if later(r)]
    rest = [r for r in rest if r not in longer]
    adds = _add_more_rows(g)
    if look or adds:
        h.append(f"<div class='lbl'>Needs a decision <span class='ndc'>{len(look) + len(adds)}</span></div>"
                 "<div class='card list actlist'>" + "".join(adds)
                 + "".join(_open_row(r, adv, dates, today) for r in look) + "</div>")
    if rest:
        now_ms = None
        if g and g.get("run"):
            now_ms = int(datetime.fromisoformat(g["run"]["started_at"]).timestamp() * 1000)
        body = (_game_rows(g, rest, lambda r: _open_row(r, adv, dates, today), now_ms) if g
                else "".join(_open_row(r, adv, dates, today) for r in rest))
        h.append(f"<div class='lbl'>{'Tonight and this week' if longer else 'Holding'} <span>{len(rest)}</span>"
                 "</div><div class='card list'>" + body + "</div>")
    if longer:
        longer.sort(key=lambda r: (day(r), -(r["contracts"] or 0)))
        h.append(f"<details class='more longterm'><summary>Settles after next week · {len(longer)}</summary>"
                 "<div class='list'>" + "".join(_open_row(r, adv, dates, today) for r in longer)
                 + "</div></details>")
    if len(rows) > len(shown):
        h.append(f"<p class='muted'>{len(rows) - len(shown)} more open bet(s) not shown.</p>")
    # Dec 14 (UX, on her yes): no dot key (each row says From app pick or Your own), one help fold.
    h.append("<details class='more'><summary>How this works</summary><p class='muted'>Tap a bet for the detail. "
             "<b>Hold</b>: holding is worth more than selling. Anything Kalshi already prices at 85¢ or "
             "more says Hold, because holding to the end pays the rest of the dollar. "
             "<b>Sell</b>: Kalshi pays clearly more right now than the app thinks the bet is worth. "
             "<b>Live</b>: the game has started, so the app's number from before the game is out of date "
             "and it makes no call. Game day shows the chance now from the score (practice). "
             "<b>Either way</b>: no real difference, or the app's number is far from Kalshi's, which "
             "usually means it's missing live news like the score, so it goes by Kalshi. "
             "<b>Can't judge</b>: the app has no number for it. Only Sell, Take profit and Lost show on the "
             "row, under Needs a decision, so the calls that need you stand out; Live shows on the row once "
             "the game starts. Open any bet for its call and why. "
             "<b>Take profit</b>: you're up at least 40%, the bet could still swing either way, and the "
             "app sees no real reason to hold, so selling locks in most of the gain for a small cost. "
             "\"If sold\" is your profit or loss if you sold all of it now, after Kalshi's fees on the buy and the sell. "
             "<b>Break-even</b> is the lowest price you can sell at and still come out ahead once "
             "Kalshi's fees on the buy and the sell are paid. Selling for a penny more than you paid "
             "usually loses money. You sell on "
             "Kalshi yourself; this app can't.</p></details>")
    return "".join(h)


def _call_why(a, r):
    """Why the call says what it says, in one plain sentence, for the open bet's detail."""
    call, why, prob = a.get("call"), a.get("why"), a.get("prob")
    if a.get("decided") == "lost":
        return f"Ruled out: today's high has already hit {a['seen']:.0f}°. Anything a buyer pays beats the nothing it pays at the end."
    if a.get("decided") == "won":
        return f"Already won: today's high has hit {a['seen']:.0f}°. It pays $1 a share when Kalshi settles."
    if why == "near_sure" and a.get("bid"):
        return (f"Kalshi already prices it near-sure, so holding to the end pays up to "
                f"{_c(1 - a['bid'] + (a.get('fee') or 0))} more a share than selling.")
    if why == "stale":
        return ("The app's number is from before the game and is far from Kalshi's, so it goes by Kalshi. "
                "Selling only costs the fee, so either is fine.")
    if why == "live":
        return ("The game has started. The app's number"
                + (f" ({_pct(prob)})" if prob is not None else "")
                + " is from before the game and doesn't know the score, so it makes no call. Game day shows "
                "the chance now from the score, as practice until it's graded (about Jan 8).")
    if why == "take_profit":
        return ("You're up a lot, it could still swing either way, and the app sees no real reason to hold, "
                "so selling locks in most of the gain.")
    if call == "sell":
        return (f"Kalshi pays more right now than the app thinks it's worth"
                + (f" (about {_pct(prob)} to win)." if prob is not None else "."))
    if call == "hold":
        return f"The app thinks holding is worth more" + (f" (about {_pct(prob)} to win)." if prob is not None else ".")
    if call == "even":
        return "Selling and holding come out about the same."
    if call == "dead":
        return "It can't win now and no one is buying."
    return "The app has no number for this one. Hold unless something changed."


CALL_WORD = {"sell": "Sell", "take": "Take profit", "hold": "Hold", "even": "Either way", "dead": "Lost",
             "live": "In play"}


def _open_row(r, adv, dates=None, today=None):
    """One open bet. Dec 14 redesign, on her yes: the right side is what it's worth now and your gain or
    loss. Only a call you'd act on (Sell, Take profit, Lost) gets a colored word; holding is the default,
    so Hold, Either way and Can't judge sit in the open detail with the reason."""
    a = adv.get(r["ticker"]) or {}
    call = a.get("call")
    loud = " loud" if call in ("sell", "take") else ""
    pill = {"sell": "<span class='pill cpill pwon{l}'>Sell</span>", "hold": "<span class='pill cpill phold'{h}>Hold</span>",
            "even": "<span class='pill cpill pquiet'{h}>Either way</span>",
            "take": "<span class='pill cpill ptake{l}'>Take profit</span>",
            "live": "<span class='pill cpill plive'>Live</span>",
            "dead": "<span class='pill cpill plost'>Lost</span>"}.get(
                call, "<span class='pill cpill pquiet'{h}>Can't judge</span>")
    act = call in ("sell", "take", "dead")
    pill = pill.format(l=loud, h="" if act or call == "live" else " hidden")
    now = "No buyers now" if not a.get("bid") else f"Sells for {_c(a['bid'])}"
    keys = r.keys() if hasattr(r, "keys") else []
    be = break_even_sell(r["price"], r["contracts"] or 0, r["fees"] if "fees" in keys else None)
    gain = "" if a.get("gain") is None else (
        f"<span class='{'won' if a['gain'] >= 0 else 'lost'}'>{_money(a['gain'])} if sold</span>")
    rule = a.get("rule") or ("", "", "")
    attrs = (f" data-live='bet' data-tk='{E(r['ticker'] or '')}' data-side='{E(r['side'] or '')}' "
             f"data-n='{r['contracts'] or 0}' data-paid='{r['price'] if r['price'] is not None else ''}' "
             f"data-bfee='{a.get('bfee') or 0}' data-call='{E(call or '')}' "
             f"data-why='{E(a.get('why') or '')}' data-decided='{E(a.get('decided') or '')}' "
             f"data-prob='{'' if a.get('prob') is None else round(a['prob'], 4)}' "
             f"data-start='{a.get('start') or ''}' data-rule='{','.join(str(x) for x in rule)}'")
    head, bet = _bet_words(r)
    n = r["contracts"] or 0
    cnt = f"{n:.0f}" if abs(n - round(n)) < 0.01 else f"{n:.2f}"
    paid = f" · {cnt} at {_c(r['price'])}" if r["price"] is not None and n else ""
    d = _day_of((dates or {}).get(r["ticker"]), today or datetime.now(EASTERN).date())
    dword = ""
    if d is not None and today is not None:
        big, _ = _day_label(d, today)
        dword = f" · {E(big)}"
    who = "From app pick" if r["followed_pick"] else "Your own"
    if r["status"] == "waiting":
        who += " · order waiting to fill"
    when = E(_bought_words(r)) or ('Last traded ' + E(_when(r)) if _when(r) else '')
    facts = [f"<div><b>{E(_paid(r).replace('Paid ', '')) or '–'}</b><span>You paid</span></div>",
             f"<div><b class='ls'>{now}</b><span class='lgain'>{gain or 'now'}</span></div>"]
    if be is not None and a.get("decided") != "won":
        facts.append(f"<div class='be'><b>{_c(be)}</b><span>Break-even: sell at this or more</span></div>")
    return (f"<details class='brow{' act' if act else ''}'{attrs}><summary class='prs'>"
            f"<span class='dot{'' if r['followed_pick'] else ' own'}'></span><span class='prm'>"
            f"<span class='prt'>{E(head)}</span>"
            f"<span class='prsub'>{E(bet)}{paid}{dword} · {E(who)}</span>"
            f"</span><span class='prr'>" + pill
            + f"<span class='ls bnow'>{now}</span><span class='lgain'>{gain}</span>"
            "</span></summary>"
            f"<div class='pbody'><p class='callwhy'><b>{CALL_WORD.get(call, 'No call')}:</b> "
            f"{E(_call_why(a, r))}</p><div class='stats bfacts'>{''.join(facts)}</div>"
            f"<div class='betrow'>{_bet_left(r, when)}</div></div></details>")


# Dec 16 (text audit #19): My bets' By type names. "sports" holds player props too.
BET_TYPE_NAMES = {"weather": "Weather", "sports": "Games and player props", "combo": "Kalshi combos",
                  "other": "Other (politics, crypto, awards)"}


def render_by_kind(kinds):
    """Your finished bets split by type, with the one comparison that tells you
    whether a type pays: how often it won against the price you paid."""
    if not kinds:
        return ""
    h = ["<table><tr><th>Type</th><th class='r'>Bets</th><th class='r'>Won / price</th>"
         "<th class='r'>Result</th></tr>"]
    for k in kinds:
        name = E(BET_TYPE_NAMES.get(k["kind"], k["kind"]))
        if k["kind"] == "combo" and k.get("avg_legs"):
            name += f"<br><span class='muted'>{k['avg_legs']:.1f} legs on average</span>"
        cls = _gl(k["pnl"])
        won = "–" if k["win_rate"] is None else f"{k['win_rate']:.0%}"
        paid = "–" if k["avg_price"] is None else _c(k["avg_price"])
        h.append(f"<tr><td>{name}</td><td class='r'>{k['n']:,}</td>"
                 f"<td class='r'>{won} / {paid}</td>"
                 f"<td class='r'><b class='{cls}'>{_money(k['pnl'])}</b></td></tr>")
    h.append("</table><p class='muted'>Won / price compares how often a type's shares paid out with "
             "the average price you paid for them. A type makes money over time only when the first "
             "number beats the second by more than the fees. Bets sold early count in Bets and Result "
             "only.</p>")
    return "".join(h)


# Keeps the page current on a phone: Kalshi's prices every minute through
# /api/prices (a Cloudflare Pages Function that reads public market data, no
# key), the whole page every 20 minutes, and "New" badges kept on this phone.
# Email apps ignore scripts, so the emailed copy is unaffected.
FOLD_BAR = ("<div class='foldbar'><button type='button' data-act='shut'>Fold all days</button>"
            "<button type='button' data-act='open'>Open all</button></div>")

SEEN_JS = r"""<script>(function(){
/* Dec 8: notes each Bet now pick that stays on screen 2 seconds, on this phone only, with the
   shares and price it showed then. The Record's first card grades those, plus app picks you bet. */
var KEY='kw-seen-v1',RATE=__RATE__,st;
try{st=JSON.parse(localStorage.getItem(KEY)||'null');}catch(e){st=null;}
if(!st||!st.seen){st={start:new Date().toISOString(),seen:{}};}
function save(){try{localStorage.setItem(KEY,JSON.stringify(st));}catch(e){}}
save();
function feeTot(p,n){return Math.ceil(Number((RATE*n*p*(1-p)*100).toFixed(6)))/100;}
function mark(el){var k=el.dataset.tk+'|'+el.dataset.side;if(!el.dataset.tk||st.seen[k])return;
 var od=el.querySelector('.prord'),lc=el.querySelector('.lc');
 var n=od?parseInt(od.textContent,10):1,p=lc?parseInt(lc.textContent,10)/100:Number(el.dataset.price);
 if(!(n>0))n=1;if(!(p>0&&p<1))p=Number(el.dataset.price);
 st.seen[k]={t:new Date().toISOString(),n:n,p:p};save();}
if('IntersectionObserver' in window){
 var io=new IntersectionObserver(function(es){es.forEach(function(e){var el=e.target;
  if(e.isIntersecting&&e.intersectionRatio>=0.5){if(!el._seenT)el._seenT=setTimeout(function(){
    el._seenT=0;var r=el.getBoundingClientRect();if(r.bottom>0&&r.top<innerHeight&&el.offsetParent)mark(el);},2000);}
  else if(el._seenT){clearTimeout(el._seenT);el._seenT=0;}});},{threshold:[0,0.5]});
 document.querySelectorAll("[data-pane='picks:now'] [data-live='pick']").forEach(function(el){io.observe(el);});}
function money(v){return (v>=0?'+':'−')+'$'+Math.abs(v).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g,',');}
var card=document.getElementById('seencard'),dn=document.getElementById('seendata');
if(!card||!dn)return;
var D;try{D=JSON.parse(dn.textContent);}catch(e){return;}
var day=st.start.slice(0,10),bk={};
(D.bets||[]).forEach(function(b){if(String(b.at).slice(0,10)<day)return;(bk[b.k]=bk[b.k]||[]).push(b);});
var keys={},k;for(k in st.seen)keys[k]=1;for(k in bk)keys[k]=1;
var B={n:0,pnl:0,paid:0},S={n:0,pnl:0,paid:0},wait=0;
for(k in keys){var bs=bk[k];
 if(bs){if(bs.some(function(b){return !b.done;})){wait++;continue;}
  B.n++;bs.forEach(function(b){B.pnl+=b.pnl||0;B.paid+=b.paid||0;});continue;}
 var s=st.seen[k],r=D.res[k];if(r===undefined){wait++;continue;}
 S.n++;S.pnl+=s.n*(r-s.p)-feeTot(s.p,s.n);S.paid+=s.n*s.p;}
var since=new Date(st.start).toLocaleDateString('en-US',{month:'short',day:'numeric'});
var tot=B.pnl+S.pnl,n=B.n+S.n,tb=card.querySelector('.seentot'),sub=card.querySelector('.seensub');
if(!n){if(st.start.slice(0,10)!==new Date().toISOString().slice(0,10))tb.textContent='Nothing finished yet';sub.textContent='Counting since '+since+'. '+(wait?wait+' still waiting to finish. ':'')+'Bet now picks that stay on your screen for 2 seconds count here once their games finish, along with any app pick you bet.';return;}
card.hidden=false;/* Dec 16: shown only once a pick has finished */
tb.textContent=money(tot);tb.className='seentot '+(tot>=0?'won':'lost');
sub.textContent=n+' finished since '+since+' · $'+(B.paid+S.paid).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g,',')+' paid · after fees'+(wait?' · '+wait+' waiting':'');
var sp=card.querySelector('.seensplit');sp.hidden=false;
card.querySelector('.sbn').textContent=B.n;card.querySelector('.ssn').textContent=S.n;
var bv=card.querySelector('.sbv'),sv=card.querySelector('.ssv');
bv.textContent=money(B.pnl);bv.className='sbv '+(B.pnl>=0?'won':'lost');
sv.textContent=money(S.pnl);sv.className='ssv '+(S.pnl>=0?'won':'lost');
})();</script>"""


FOLD_JS = r"""<script>(function(){
/* Tap a heading to fold its part away; the page remembers what you folded. */
var KEY='kw-shut-v1',shut={};try{shut=JSON.parse(localStorage.getItem(KEY)||'{}')||{};}catch(e){}
function save(){try{localStorage.setItem(KEY,JSON.stringify(shut));}catch(e){}}
function txt(el){var s=el.querySelector('span');return ((s||el).textContent||'').replace(/\s+/g,' ').trim();}
function body(h){var out=[],n=h.nextElementSibling,stop=h.classList.contains('sech');
 while(n){if(stop&&(n.matches('h2,h3.sech')))break;out.push(n);n=n.nextElementSibling;}return out;}
var heads=[];
/* Dec 7: each tab is its own screen now, so the screen titles no longer fold. */
/* Dec 8: a list with only one day never folds, since there'd be no Open all to bring it back. */
document.querySelectorAll('h3.sech,.day>h3.dayh').forEach(function(h){
 var sec=h.closest('section'),key=(sec?sec.id:'')+'|'+(h.id||txt(h));
 if(h.classList.contains('dayh')&&sec&&sec.querySelectorAll('.day>h3.dayh').length<2)return;
 if(h.classList.contains('dayh')){var d=h.querySelector('.dsub');key=(sec?sec.id:'')+'|day|'+(d?d.textContent:txt(h));}
 h.classList.add('fold');h.setAttribute('role','button');h.setAttribute('tabindex','0');h.dataset.fold=key;
 function set(c){h.classList.toggle('shut',c);h.setAttribute('aria-expanded',c?'false':'true');
  var cls=h.tagName==='H2'?'fz2':(h.classList.contains('sech')?'fz3':'fzd');
  body(h).forEach(function(n){n.classList.toggle(cls,c);});}
 h._set=set;set(!!shut[key]);heads.push(h);
 function flip(){var c=!h.classList.contains('shut');set(c);if(c)shut[key]=1;else delete shut[key];save();}
 h.addEventListener('click',function(e){if(e.target.closest('a,button'))return;flip();});
 h.addEventListener('keydown',function(e){if(e.key==='Enter'||e.key===' '){e.preventDefault();flip();}});
});
/* Open whatever a link or tab points at. */
function reveal(id){var t=id&&document.getElementById(id);if(!t)return;
 for(var el=t;el;el=el.parentElement){if(el.tagName==='SECTION'){var h=el.querySelector(':scope>h2');
  if(h&&h.classList.contains('shut')){h._set(false);delete shut[h.dataset.fold];}}}
 if(t.classList.contains('fold')&&t.classList.contains('shut')){t._set(false);delete shut[t.dataset.fold];}
 var p=t.previousElementSibling;while(p&&!p.matches('h2,h3.sech'))p=p.previousElementSibling;
 if(p&&p.classList.contains('sech')&&p.classList.contains('shut')){p._set(false);delete shut[p.dataset.fold];}save();}
document.addEventListener('click',function(e){var a=e.target.closest('a[href^="#"]');if(a)reveal(a.getAttribute('href').slice(1));});
if(location.hash)reveal(location.hash.slice(1));
/* Fold or open every day at once. */
document.querySelectorAll('.foldbar').forEach(function(b){var sec=b.closest('section');
 b.querySelectorAll('button').forEach(function(btn){btn.addEventListener('click',function(){var c=btn.dataset.act==='shut';
  sec.querySelectorAll('.day>h3.dayh').forEach(function(h){if(!h._set)return;h._set(c);if(c)shut[h.dataset.fold]=1;else delete shut[h.dataset.fold];});save();});});});
})();</script>"""


LIVE_JS = r"""<script>(function(){
var RATE=__RATE__,EVERY=60000,MIN=60000,loaded=Date.now(),lastOk=0,busy=false,HOLD=__HOLD__,NEED=__NEED__,LKP=NEED[0],LKE=NEED[1],EVB=NEED[2];
var live=document.getElementById('live');
function fee(p,n){n=Math.max(1,Math.round(n||1));var raw=RATE*n*p*(1-p);return Math.ceil(Number((raw*100).toFixed(6)))/100/n;}
function c(x){return Math.round(x*100)+'¢';}
function pct(x){return x>=0.995?'99%+':x<0.005?'under 1%':Math.round(x*100)+'%';}
function money(v){return (v>=0?'+':'−')+'$'+Math.abs(v).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g,',');}
function q(el,s){return el.querySelector(s);}
function set(el,s,t){el.querySelectorAll(s).forEach(function(e){e.textContent=t;});}
function note(el,t,bad){var n=q(el,'.livenote');if(!n)return;n.hidden=!t;n.textContent=t||'';n.className='livenote'+(bad?' bad':'');}
function early(){var now=Date.now();document.querySelectorAll('.flag-early').forEach(function(f){var u=+f.dataset.until;if(u&&now>=u&&!f.hidden){f.hidden=true;var fs=f.parentElement;if(fs&&fs.classList.contains('flags')&&!fs.querySelector('.flag:not([hidden])'))fs.hidden=true;}});}
early();setInterval(early,30000);
/* Dec 21 (her "Do it"): an order still waiting to fill expires when its game starts, so at the start the
   card leaves You have and its row shows under Missed › Orders that didn't fill. */
function unfilled(){var now=Date.now(),moved=false;
 document.querySelectorAll('[data-waitonly="1"]').forEach(function(el){var s=+el.dataset.start||0;
  if(!s||now<s||el.hidden)return;var r=document.querySelector('[data-unfill="'+el.dataset.key+'"]');
  el.hidden=true;moved=true;if(r){r.hidden=false;var gp=r.closest('.ugroup');if(gp)gp.hidden=false;}});
 if(moved&&window.kwSeg)window.kwSeg();}
unfilled();setInterval(unfilled,30000);
function ago(){
  if(!live)return;
  if(!lastOk){live.textContent='Prices from '+live.dataset.stamp;live.className='live';return;}
  var s=Math.round((Date.now()-lastOk)/1000);
  live.textContent='Live prices · '+(s<45?'just now':Math.round(s/60)+' min ago');
  live.className='live on'+(s>300?' old':'');
  /* Dec 28 (her yes): on prices over 5 minutes old, each Bet now card with a Max price says when its price was last checked. */
  var at='';try{at=new Date(lastOk).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'});}catch(e){}
  document.querySelectorAll('[data-maxp] .pchk').forEach(function(x){x.hidden=!(s>300);x.textContent=s>300?'Price not checked since '+at:'';});
}
// A pick whose market Kalshi has closed (usually because the game started) leaves the list.
// So does a Bet now pick once its game starts or its sportsbook odds pass 3 hours old, even
// between updates: its chance was worked out before the game, and Kalshi's price after tip-off
// already knows part of the result (Dec 12: Landry Shamet showed +$35 in the fourth quarter).
var OFFN={closed:0,started:0,odds:0,toskip:0};
function gnote(){
  var g=document.getElementById('gonenote');if(!g)return;
  var n=OFFN.closed+OFFN.started+OFFN.odds,p=[],s=[];
  /* Dec 19 (her yes): a pick whose sportsbook odds pass 3 hours old moves to Missed with the reason. */
  if(OFFN.toskip)s.push(OFFN.toskip+(OFFN.toskip===1?' pick moved to Missed because its sportsbook odds are':' picks moved to Missed because their sportsbook odds are')+' over 3 hours old.');
  if(OFFN.started)p.push(OFFN.started+(OFFN.started===1?' because its game is under way':' because their games are under way')+' (over '+HOLD[0]+' minutes in, or the price moved more than '+HOLD[1]+'¢)');
  if(OFFN.odds)p.push(OFFN.odds+' because '+(OFFN.odds===1?'its':'their')+' sportsbook odds are over 3 hours old');
  if(OFFN.closed)p.push(OFFN.closed+' because Kalshi closed '+(OFFN.closed===1?'its market':'their markets'));
  if(n)s.push(n+(n===1?' pick':' picks')+' left the list: '+p.join('; ')+'.');
  g.hidden=!s.length;g.textContent=s.join(' ');
}
function gone(el,why){
  if(el.hidden)return;
  el.hidden=true;el.classList.add('gone');el.dataset.gw=why||'closed';OFFN[why||'closed']++;
  var d=el.closest('.day');
  if(d&&!d.querySelector('[data-live="pick"]:not([hidden]),[data-live="lw"]:not([hidden])'))d.hidden=true;
  gnote();
  if(window.kwSeg)window.kwSeg();
  moved=true;
}
function oldOdds(el){
  if(el.dataset.oldodds==='1')return;
  if(el.dataset.parked!=='1')park(el,true);
  if(el.dataset.parked!=='1'){gone(el,'odds');return;}
  el.dataset.oldodds='1';el.classList.add('was');el.classList.remove('stale');
  var bb=q(el,'.buyb');if(bb)bb.hidden=true;
  var nl=q(el,'.nowlbl');if(nl)nl.hidden=false;
  var ad=q(el,'.flag-add');if(ad)ad.style.display='none';
  var fd=q(el,'.fdrop');if(fd)fd.hidden=true;
  set(el,'.le','Missed: sportsbook odds over 3 hours old');
  note(el,'',false);
  var first=Number(el.dataset.first||el.dataset.price),dw=q(el,'.dropwhy');
  if(dw){dw.hidden=false;dw.textContent='Left Bet now. Its sportsbook odds were read'+(el.dataset.oddsread?' at '+el.dataset.oddsread:'')+
    ' and are now over 3 hours old, so the app’s chance may be out of date. The next odds read is '+(el.dataset.oddsnext||'at the next update')+
    ', and it comes back to Bet now then if it still beats the price. First shown at '+c(first)+'; it counts in the app’s record at that price.';}
  OFFN.toskip++;gnote();moved=true;
}
function timed(){var now=Date.now();
  document.querySelectorAll('[data-live="pick"]').forEach(function(el){
    var box=el.parentElement;if(el.hidden||!box||!(box.classList.contains('notbet')||el.dataset.parked==='1'))return;
    var s=+el.dataset.start||0,o=+el.dataset.oddsby||0;
    if(s&&now>=s+HOLD[0]*60000)gone(el,'started');else if(o&&now>=o)oldOdds(el);});
  apply(lastPrices);}
/* Dec 15 (on her yes), Dec 18 (her yes: 30 minutes): a pick stays on Bet now for the first
   HOLD[0] minutes after its game starts, tagged Started, while Kalshi's price stays within HOLD[1]
   cents of the last price before the game (data-tip from the update, else the live price seen
   before the start). After that the app's number from before the game is out of date, so the pick
   comes off Bet now; a pick you hold, or one in Missed, shows Kalshi's price now and no pre-game gain. */
function startState(el,ask){var s=+el.dataset.start||0,now=Date.now();
  if(!s||now<s){if(ask!=null)el.dataset.tip=ask;return null;}
  var tip=el.dataset.tip?Number(el.dataset.tip):Number(el.dataset.price);
  return {m:Math.floor((now-s)/60000),hold:now<s+HOLD[0]*60000&&Math.abs(ask-tip)*100<=HOLD[1]+1e-6};}
/* Missed picks: the reason follows the price now, not the price at the last update. */
function wasLine(el,ask,ev,prob){var w=q(el,'.wasnow'),ln=q(el,'.wasline');if(!w||!ln)return;
  if(ev!=null&&Math.abs(ask-Number(el.dataset.price))<0.01){w.textContent=w.dataset.orig||w.textContent;return;}
  if(!w.dataset.orig)w.dataset.orig=w.textContent;
  var mine=ln.dataset.held==='1',t;
  if(ev==null)t='The game is under way, so the app’s number from before the game is out of date.';
  else if(ev<=0){var f1=Math.round(fee(ask,1)*100);t='At Kalshi’s '+c(ask)+' now, the app gives it '+pct(prob)+'. With Kalshi’s '+f1+'¢ fee that costs '+(Math.round(ask*100)+f1)+'¢, so it no longer beats the price.';}
  else{var ec=ev*100;t='At Kalshi’s '+c(ask)+' now it’s about '+(ec>=1?Math.round(ec):ec.toFixed(1))+'¢ ahead after the fee, but it was off the list at the last update. The next update decides if it comes back.';}
  w.textContent=(mine?'You have this. ':'Left Bet now. ')+t+(mine?' Keeping or selling is up to you.':'');}
// A pick Kalshi's price has moved past (no longer worth it) moves from Bet now to Missed,
// since you can't act on it, and back if the price comes back before the next update.
var moved=false,pmMoved=false;
function park(el,off){
  var day=el.closest('.day'),box=el.parentElement;if(!day||!box)return;
  if(off&&box.classList.contains('notbet')){var s=q(day,'.sortable.skip');if(s){el.dataset.parked='1';s.appendChild(el);moved=true;}}
  else if(!off&&el.dataset.parked==='1'&&box.classList.contains('skip')){var n=q(day,'.sortable.notbet');
    if(n){delete el.dataset.parked;n.appendChild(el);moved=true;}}
}
function settle(){
  if(!moved&&!pmMoved)return;moved=false;pmMoved=false;
  document.querySelectorAll('#picks .day').forEach(function(d){var w=q(d,'.nowc'),b=q(d,'.sortable.notbet');
    if(w&&b){var nw=b.querySelectorAll('[data-live]:not([hidden]):not(.pastmax)').length;w.textContent=nw;w.parentNode.hidden=!nw;}
    var pm=q(d,'.pmc');if(pm&&b){var np=b.querySelectorAll('[data-live].pastmax:not([hidden])').length;pm.textContent=np;pm.parentNode.hidden=!np;}});
  if(window.kwSort)window.kwSort();if(window.kwSeg)window.kwSeg();
}
/* Dec 14 (on her yes): the Sell / Hold call follows the live price with the same rule the update
   uses, and once the game starts the pre-game call comes off (Live). Take profit and Lost stay as the
   update set them. */
var CW={sell:'Sell',hold:'Hold',even:'Either way',live:'In play'},
  PC={sell:'pwon loud',hold:'phold',even:'pquiet',live:'plive'};
function recall(el,bid,n){
  var was=el.dataset.call,why0=el.dataset.why;
  if(el.dataset.rule===undefined||(!el.dataset.call&&el.dataset.prob===''))return;
  if(el.dataset.decided||was==='take'||was==='dead')return;
  var r=(el.dataset.rule||'').split(',').map(Number),ns=r[0]||0.85,gap=r[1]||0.2,mg=r[2]||0.03,
    pr=el.dataset.prob===''?null:Number(el.dataset.prob),st=Number(el.dataset.start)||0,call,why;
  if(bid>=ns){call='hold';why='Kalshi already prices it near-sure, so holding to the end pays up to '+c(1-bid+fee(bid,n))+' more a share than selling.';}
  else if(st&&Date.now()>=st){call='live';why='The game has started. The app’s number'+(pr!=null?' ('+pct(pr)+')':'')+
    ' is from before the game and doesn’t know the score, so it makes no call. Game day shows the chance now from the score, as practice until it’s graded (about Jan 8).';}
  else if(pr==null)return;
  else if(Math.abs(pr-bid)>gap+1e-9){call='even';why='The app’s number is from before the game and is far from Kalshi’s, so it goes by Kalshi. Selling only costs the fee, so either is fine.';}
  else{var sell=bid-fee(bid,n);call=sell>pr+mg?'sell':pr>sell+mg?'hold':'even';
    why=call==='sell'?'Kalshi pays more right now than the app thinks it’s worth (about '+pct(pr)+' to win).':
      call==='hold'?'The app thinks holding is worth more (about '+pct(pr)+' to win).':'Selling and holding come out about the same.';}
  var pl=q(el,'.cpill'),cw=q(el,'.callwhy');
  if(pl){pl.className='pill cpill '+PC[call];pl.textContent=call==='live'?'Live':CW[call];pl.hidden=!(call==='sell'||call==='live');}
  if(cw){cw.innerHTML='';var b=document.createElement('b');b.textContent=CW[call]+':';cw.appendChild(b);cw.appendChild(document.createTextNode(' '+why));}
  el.classList.toggle('act',call==='sell');
}
var lastPrices={};window.KW_PRICES=lastPrices;  // Dec 19: Game day's word reads Kalshi's price to buy your side
/* Dec 15 (on her yes): My bets' Needs a decision lists Add N more, and follows the pick's card on Picks. */
function addRows(){var rs=document.querySelectorAll('.addrow');if(!rs.length)return;
  rs.forEach(function(r){var el=null;document.querySelectorAll('.pick[data-live="pick"]').forEach(function(x){if(x.dataset.key===r.dataset.key)el=x;});
    var ad=el&&q(el,'.flag-add'),on=!!(ad&&ad.style.display!=='none'&&!el.hidden&&!el.classList.contains('inplay')&&!el.classList.contains('stale'));
    r.hidden=!on;if(on){var t=q(r,'.addw'),le=q(el,'.le');if(t&&le)t.textContent=le.textContent;}});
  document.querySelectorAll('.ndc').forEach(function(n){var box=n.closest('.lbl').nextElementSibling;
    var k=box?box.querySelectorAll(':scope>*:not([hidden])').length:0;n.textContent=k;n.closest('.lbl').hidden=!k;if(box)box.hidden=!k;});}
window.kwPrices=function(){apply(lastPrices);};
function apply(prices){
  for(var pk in prices)lastPrices[pk]=prices[pk];
  document.querySelectorAll('[data-live]').forEach(function(el){
    var m=prices[el.dataset.tk];if(!m)return;
    var yes=el.dataset.side==='yes',open=!m.status||m.status==='active'||m.status==='open';
    if(el.dataset.live==='wl')return;   /* Dec 28: Game day's Watchlist reads Kalshi's price from lastPrices */
    if(el.dataset.live==='lw'){
      if(!open){el.hidden=true;return;}
      var a=yes?m.ya:m.na;if(a!=null&&a>0&&a<1)set(el,'.lc',c(a));
      return;
    }
    if(el.dataset.live==='pick'){
      var ask=yes?m.ya:m.na,was=Number(el.dataset.price),prob=Number(el.dataset.prob);
      if(!open){gone(el);return;}
      if(ask==null||ask<=0||ask>=1){
        /* Dec 28: with no seller a card isn't dimmed past its Max price; it says so instead. */
        if(el.classList.contains('pastmax')){el.classList.remove('pastmax');var fpn=q(el,'.fpmax');if(fpn)fpn.hidden=true;
          var bbn=q(el,'.buyb');if(bbn)bbn.hidden=false;set(el,'.le','No seller right now');pmMoved=true;settle();}
        note(el,'No one is selling this right now.',true);return;}
      var ss=startState(el,ask),box=el.parentElement,isWas=el.classList.contains('was');
      if(ss&&!ss.hold&&box&&box.classList.contains('notbet')){gone(el,'started');return;}
      /* Dec 19: a pick moved to Missed for old odds keeps its reason; only Kalshi's price now updates. */
      if(el.dataset.oldodds==='1'||el.dataset.keepwhy==='1'){set(el,'.lc',c(ask));set(el,'.lp',pct(ask));return;}
      set(el,'.lc',c(ask));set(el,'.lp',pct(ask));
      var stf=q(el,'.fstart');
      if(stf){stf.hidden=!ss;if(ss)set(stf,'.flag-started',ss.hold?'Started · '+(ss.m<1?'just now':ss.m+' min in'):'Game on');}
      var bb=q(el,'.buyb');
      if(ss&&!ss.hold){
        el.classList.add('inplay');el.classList.remove('stale');if(bb)bb.hidden=true;
        set(el,'.le','Game on · Kalshi now '+pct(ask));
        var la0=q(el,'.leavg');if(la0)la0.hidden=true;
        el.querySelectorAll('.lg,.lw').forEach(function(g){g.textContent='—';g.className=g.classList.contains('lw')?'lw':'lg';});
        var ad0=q(el,'.flag-add');if(ad0)ad0.style.display='none';
        var fd0=q(el,'.fdrop');if(fd0)fd0.hidden=true;
        var dw0=q(el,'.dropwhy');if(dw0){dw0.hidden=false;dw0.textContent='The game is under way. The app’s '+pct(prob)+
          ' is from before the game, so it makes no call now. Game day shows the chance from the score, as practice until it’s graded (about Jan 8).';}
        note(el,'',false);if(isWas)wasLine(el,ask,null,prob);
        return;}
      el.classList.remove('inplay');if(bb)bb.hidden=false;
      /* Dec 28: on prices over 5 minutes old a dimmed card stays as it was. */
      if(el.dataset.maxp&&!isWas&&el.classList.contains('pastmax')&&lastOk&&Date.now()-lastOk>300000){if(bb)bb.hidden=true;return;}
      var first=el.dataset.first?Number(el.dataset.first):null,od0=q(el,'.prord'),
        need=od0?Number(od0.dataset.drop||3):3,fell=first!=null?Math.round((first-ask)*100):0,low=!!od0&&fell>=need;
      var fd=q(el,'.fdrop');if(fd){fd.hidden=!low;set(fd,'.flag-drop',low?'Price fell '+fell+'¢':'');}
      var ev=prob-ask-fee(ask,10);
      var ec=ev*100,ecw=(Math.abs(ec)>=1?Math.round(ec):ec.toFixed(1))+'¢';
      /* Dec 15 (her audit): one unit everywhere, cents a share after the fee. */
      set(el,'.lg',(ec>=0?'+':'')+ecw);
      el.querySelectorAll('.lg').forEach(function(g){g.className='lg '+(ec>=0?'won':'lost');});
      var av=el.dataset.avail?Number(el.dataset.avail):null,nd=Number(el.dataset.need||0);
      var pcc=Math.round(ask*100),fc=Math.max(1,Math.floor(fee(ask,10)*100+0.5)),wcw=(100-pcc-fc)+'¢';
      set(el,'.lw','+'+wcw);
      set(el,'.lexp','Pays $1 a share if it wins. You pay '+pcc+'¢ and about '+fc+'¢ fee, so a win makes '+wcw+'. A loss costs '+(pcc+fc)+'¢. At a '+pct(prob)+(ev>0?' chance that’s about '+ecw+' a share on average.':' chance there’s no edge at this price.'));
      set(el,'.le',isWas?(ev>0?(av!=null&&nd&&av<nd?'Missed: only '+av+(av===1?' share':' shares')+' for sale at this price; the app wants '+nd:'Missed: about '+ecw+' a share now; it needs '+(prob>=LKP?LKE:EVB)+'¢'):'Missed: no gain at this price now'):ev>0?'Wins '+wcw+' a share · '+pct(prob)+' chance':'no edge now');
      var la=q(el,'.leavg');if(la){la.hidden=isWas||ev<=0||el.dataset.act==='1';la.textContent=ev>0?'About '+ecw+' a share on average':'';}
      if(isWas){wasLine(el,ask,ev,prob);return;}
      var od=q(el,'.prord'),limc=null,shn=null;
      if(od){var lc=Math.round(ask*100)-(ec<Number(od.dataset.thin)?Number(od.dataset.under):0);
        var sh=low?1:Number(od.dataset.n);od.textContent=sh+(sh===1?' share':' shares');set(el,'.plim',el.dataset.maxp?'Max price '+el.dataset.maxp+'¢':'pay up to '+Math.max(1,lc)+'¢');
        limc=el.dataset.maxp?Number(el.dataset.maxp):Math.max(1,lc);shn=sh;
        var ad=q(el,'.flag-add');if(ad){var mo=sh-Number(ad.dataset.held||0);ad.style.display=mo>0?'':'none';ad.textContent=mo>0?'Add '+mo+' more':'';}}
      /* Dec 15 (on her yes): a pick you hold leads with what to do. */
      var adh=q(el,'.flag-add');
      if(box&&box.classList.contains('bet')&&adh&&shn){var hn=Number(adh.dataset.held||0),mo2=shn-hn;
        var la1=q(el,'.leavg');if(la1)la1.hidden=true;
        set(el,'.le',ev<=0?'Don’t buy more · you have '+hn:mo2>0?'Add '+mo2+' more at '+limc+'¢ or less · you have '+hn+' of '+shn:'Hold · you have '+hn+' of '+shn);}
      /* Dec 28 (her yes): Max price to pay. Past it, a Bet now card dims in place (it doesn't jump to
         Missed) and undims when Kalshi's price comes back to the Max price or under; a card you hold
         says don't add more. On prices over 5 minutes old nothing dims or undims. */
      var mx=el.dataset.maxp?Number(el.dataset.maxp):null;
      if(mx!=null){
        var pcx=Math.round(ask*100),past=pcx>mx,heldb=!!(box&&box.classList.contains('bet'));
        if(lastOk&&Date.now()-lastOk>300000)return;
        set(el,'.plim','Max price '+mx+'¢');limc=mx;
        if(heldb){if(past){var hnx=Number((adh&&adh.dataset.held)||0);if(adh)adh.style.display='none';
            var lah=q(el,'.leavg');if(lah)lah.hidden=true;el.classList.remove('stale');note(el,'',false);
            set(el,'.le','Past max price: don’t add more · you have '+hnx+(shn?' of '+shn:''));return;}}
        else{var fpm=q(el,'.fpmax');
          if(past){if(!el.classList.contains('pastmax'))pmMoved=true;el.classList.add('pastmax');el.classList.remove('stale');
            if(fpm)fpm.hidden=false;if(bb)bb.hidden=true;var fdm=q(el,'.fdrop');if(fdm)fdm.hidden=true;
            var lam=q(el,'.leavg');if(lam)lam.hidden=true;var dwm=q(el,'.dropwhy');if(dwm)dwm.hidden=true;
            var adm=q(el,'.flag-add');if(adm)adm.style.display='none';
            set(el,'.le','Kalshi now '+pcx+'¢ · over the '+mx+'¢ max');
            note(el,'Don’t buy at this price; it undims if the price comes back to '+mx+'¢ or under.',false);
            park(el,false);return;}
          if(el.classList.contains('pastmax')){el.classList.remove('pastmax');if(fpm)fpm.hidden=true;if(bb)bb.hidden=false;note(el,'',false);pmMoved=true;}}
      }
      if(ev<=0){el.classList.add('stale');note(el,'At '+c(ask)+' it’s no longer worth it (it was a pick at '+c(was)+').',true);park(el,true);}
      else{el.classList.remove('stale');park(el,false);
        var fp=el.dataset.firstprob?Number(el.dataset.firstprob):null,
          moved=fp!=null&&Math.round((fp-prob)*100)>=Math.max(2,fell/2);
        var why=low?'Price fell to '+c(ask)+' from '+c(first)+' since first shown. '+(moved?
          'The app’s chance fell too ('+pct(fp)+' to '+pct(prob)+'), so the sportsbooks moved the same way and nothing looks hidden.':
          'The app’s chance didn’t move, so this may be news it hasn’t caught yet.'):
          Math.abs(ask-was)>=0.01?'Price now '+c(ask)+', was '+c(was)+'.':'';
        /* Dec 8: the why goes inside the pick's fold so the row stays 3 lines; the Price fell flag stays on the row. */
        var dw=q(el,'.dropwhy');if(dw){dw.hidden=!why;dw.textContent=why;note(el,'',false);}else note(el,why,low);}
    }else{
      var bid=yes?m.yb:m.nb,n=Number(el.dataset.n)||0,paid=el.dataset.paid===''?null:Number(el.dataset.paid);
      var cp=el.dataset.compact==='1';  // Game day: what it's worth now and the gain, top right
      if(m.result==='yes'||m.result==='no'){set(el,'.ls',(cp?'':'Settled: ')+(m.result===el.dataset.side?(cp?'Won':'won'):(cp?'Lost':'lost')));set(el,'.lgain','');return;}
      if(!bid){set(el,'.ls','No buyers now');set(el,'.lgain','');return;}
      set(el,'.ls',cp&&n?'$'+(bid*n).toFixed(2):'Sells for '+c(bid));
      if(paid!=null&&n){var v=(bid-fee(bid,n)-paid-(Number(el.dataset.bfee)||0))*n;
        el.querySelectorAll('.lgain').forEach(function(e){
          e.innerHTML='<span class="'+(v>=0?'won':'lost')+'">'+money(v)+(cp?'':' if sold')+'</span>';});}
      if(!cp)recall(el,bid,n);
    }
  });
  addRows();
  document.querySelectorAll('.cbuild').forEach(function(el){
    (el.dataset.legs||'').split(',').forEach(function(t){
      var m=prices[t];if(m&&m.status&&m.status!=='active'&&m.status!=='open')el.hidden=true;});
  });
  settle();
}
function refresh(){
  if(busy||document.hidden)return;
  var seen={},t=[];
  document.querySelectorAll('[data-live]').forEach(function(el){var k=el.dataset.tk;if(k&&!seen[k]&&t.length<200){seen[k]=1;t.push(k);}});
  if(!t.length||!window.fetch)return;
  busy=true;
  fetch('/api/prices?t='+encodeURIComponent(t.join(',')),{credentials:'same-origin',cache:'no-store'})
    .then(function(r){if(!r.ok)throw r.status;return r.json();})
    .then(function(d){lastOk=Date.now();apply(d.prices||{});ago();})
    .catch(function(){ago();})
    .then(function(){busy=false;});
}
// Your bets placed since the last run read your account, straight from Kalshi through
// /api/mybets (signed-in visits only). Shown at the top of Open bets; a pick you just
// bet gets its "You bet this" mark. Titles come from Kalshi, so they go in as text only.
var nb=document.getElementById('newbets'),nbBusy=false,nbOff=false;
function mk(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function hhmm(ms){try{return new Date(ms).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'});}catch(e){return '';}}
function cnt(n){return Math.abs(n-Math.round(n))<0.01?String(Math.round(n)):n.toFixed(2);}
// Kalshi lists some props twice (KXNBAPTSPROT-... next to KXNBAPTS-...): a bet on the twin is the pick.
function twin(tk){return String(tk||'').replace(/^(KX[A-Z0-9]+?)PROT-/,'$1-');}
function markPick(tk,side,waiting){
  tk=twin(tk);
  document.querySelectorAll('.pick[data-live="pick"]').forEach(function(el){
    if(el.dataset.tk!==tk||el.dataset.side!==side||q(el,'.prmine.held'))return;
    var m=q(el,'.prm'),old=q(el,'.prmine'),row=mk('span','prmine held');
    row.appendChild(mk('span','mine',waiting?'⏳ Your order is waiting to fill (just now)':'✓ You bet this (just now)'));
    if(old)old.remove();if(m)m.insertBefore(row,q(m,'.livenote'));
    var box=el.parentElement,day=el.closest('.day');
    if(box&&day&&(box.classList.contains('notbet')||box.classList.contains('skip'))){var bet=q(day,'.sortable.bet');
      if(bet){delete el.dataset.parked;bet.appendChild(el);if(window.kwSort)window.kwSort();if(window.kwSeg)window.kwSeg();}}
  });
}
// A bet you just placed on the same player, stat and side at another line (No on 5+ threes
// when the pick is No on 3+) covers the pick too, so it moves to You have as well.
function baseOf(tk){var i=tk.lastIndexOf('-');return i>0&&/^\d+(\.\d+)?$/.test(tk.slice(i+1))?tk.slice(0,i):null;}
function markNear(tk,side){
  tk=twin(tk);var b=baseOf(tk);if(!b)return;
  document.querySelectorAll('.pick[data-live="pick"]').forEach(function(el){
    if(el.dataset.tk===tk||el.dataset.side!==side||baseOf(el.dataset.tk)!==b||el.dataset.near)return;
    var box=el.parentElement,day=el.closest('.day');
    if(!box||!day||!(box.classList.contains('notbet')||box.classList.contains('skip')))return;
    var m=q(el,'.prm'),old=q(el,'.prmine'),row=mk('span','prmine');
    row.appendChild(mk('span','mine other','You bet '+side.toUpperCase()+' on this player at another line (just now)'));
    if(old)old.remove();if(m)m.insertBefore(row,q(m,'.livenote'));
    var bet=q(day,'.sortable.bet');
    if(bet){el.dataset.near='1';delete el.dataset.parked;bet.appendChild(el);if(window.kwSort)window.kwSort();if(window.kwSeg)window.kwSeg();}
  });
}
// Dec 14: "Add N more" as soon as a buy shows up, not only at the next update. held0 is what the
// update saw; the buys and waiting orders since then are added to it, and the live price code
// (apply) works out how many more the pick suggests.
function addMore(tk,side,n){
  tk=twin(tk);
  document.querySelectorAll('.pick[data-live="pick"]').forEach(function(el){
    if(el.dataset.tk!==tk||el.dataset.side!==side)return;
    var ad=q(el,'.flag-add');
    if(!ad){var l3=q(el,'.prl3');if(!l3)return;var fl=q(l3,'.flags');
      if(!fl){fl=mk('span','flags');var le=q(l3,'.le');if(le&&le.nextSibling)l3.insertBefore(fl,le.nextSibling);else l3.appendChild(fl);}
      ad=mk('span','flag flag-add','');ad.dataset.held0='0';ad.style.display='none';fl.appendChild(ad);}
    ad.dataset.held=String(Number(ad.dataset.held0||0)+n);
  });
}
function isPick(tk,side){
  tk=twin(tk);var hit=false;document.querySelectorAll('.pick[data-live="pick"]').forEach(function(el){
    if(el.dataset.tk===tk&&el.dataset.side===side)hit=true;});return hit;
}
function showNew(d){
  var buys={},sells=[],order=[],tot={};
  (d.fills||[]).forEach(function(f){
    if(f.action==='sell'){sells.push(f);return;}
    var k=f.tk+'|'+f.side,b=buys[k];
    if(!b){b=buys[k]={tk:f.tk,side:f.side,title:f.title,n:0,cost:0,at:f.at};order.push(k);}
    b.n+=f.n;b.cost+=f.n*f.price;if(f.at>b.at)b.at=f.at;
    var tkey=twin(f.tk)+'|'+f.side;tot[tkey]=(tot[tkey]||0)+Number(f.n||0);
  });
  nb.textContent='';
  nb.appendChild(mk('div','kind','Placed since the last update · live'));
  var any=false;
  order.sort(function(a,b){return buys[b].at-buys[a].at;}).forEach(function(k){
    var b=buys[k],paid=b.n?b.cost/b.n:null;any=true;
    var row=mk('div','betrow');row.dataset.live='bet';row.dataset.tk=b.tk;row.dataset.side=b.side;
    row.dataset.n=String(b.n);row.dataset.paid=paid==null?'':String(paid);
    var l=mk('div','bl');
    l.appendChild(isPick(b.tk,b.side)?mk('span','tag','From app pick'):mk('span','tag tag-own','Your own'));
    l.appendChild(mk('div','bh',b.title||b.tk));
    l.appendChild(mk('div','muted','Bet '+b.side.toUpperCase()+' · '+cnt(b.n)+' at '+(paid==null?'?':c(paid))+' · '+hhmm(b.at)));
    var r=mk('div','br');r.appendChild(mk('div','muted ls',''));r.appendChild(mk('div','lgain',''));
    row.appendChild(l);row.appendChild(r);nb.appendChild(row);markPick(b.tk,b.side);markNear(b.tk,b.side);
  });
  sells.forEach(function(f){any=true;
    var row=mk('div','betrow'),l=mk('div','bl');l.appendChild(mk('div','bh',f.title||f.tk));
    l.appendChild(mk('div','muted','Sold '+cnt(f.n)+' '+f.side.toUpperCase()+' at '+c(f.price)+' · '+hhmm(f.at)));
    row.appendChild(l);nb.appendChild(row);});
  (d.orders||[]).forEach(function(o){any=true;
    var row=mk('div','betrow'),l=mk('div','bl');l.appendChild(mk('div','bh',o.title||o.tk));
    l.appendChild(mk('div','muted','⏳ Waiting to fill: '+(o.action==='sell'?'sell ':'')+cnt(o.n)+' '+o.side.toUpperCase()+(o.price!=null?' at '+c(o.price):'')));
    row.appendChild(l);nb.appendChild(row);if(o.action!=='sell'){markPick(o.tk,o.side,true);markNear(o.tk,o.side);
      var okey=twin(o.tk)+'|'+o.side;tot[okey]=(tot[okey]||0)+Number(o.n||0);}});
  Object.keys(tot).forEach(function(k){var i=k.lastIndexOf('|');addMore(k.slice(0,i),k.slice(i+1),tot[k]);});
  nb.appendChild(mk('p','muted',any?'Checked '+hhmm(Date.parse(d.at))+'. The sell-or-hold call and results come with the next update.'
    :'No new bets since the last update. Checked '+hhmm(Date.parse(d.at))+'; this checks your account every minute while the page is open.'));
  nb.hidden=false;
  apply(lastPrices);
}
/* Dec 15 (on her yes): new bets go to Game day too, summed per bet, with Kalshi's fee on the buy. */
function gdAdd(d){if(!window.kwGdAdd)return;var by={},out=[];
  (d.fills||[]).concat((d.orders||[]).map(function(o){return {tk:o.tk,side:o.side,action:o.action,n:0,wait:o.n,price:o.price,title:o.title};}))
  .forEach(function(f){if(f.action==='sell')return;var tk=twin(f.tk),k=tk+'|'+f.side,b=by[k];
    if(!b){b=by[k]={tk:tk,side:f.side,n:0,cost:0,fee:0,wait:0,title:f.title};out.push(b);}
    var n=Number(f.n||0);b.n+=n;b.wait+=Number(f.wait||0);if(n&&f.price!=null){b.cost+=n*f.price;b.fee+=fee(f.price,n)*n;}});
  window.kwGdAdd(out.map(function(b){return {tk:b.tk,side:b.side,n:b.n,wait:b.wait,title:b.title,
    price:b.n?b.cost/b.n:0,bfee:b.n?b.fee/b.n:0,pick:!!document.querySelector('.pick[data-key="'+b.tk+'|'+b.side+'"]')};}));}
function mybets(){
  if(!nb||nbOff||nbBusy||document.hidden||!window.fetch)return;
  nbBusy=true;
  fetch('/api/mybets?since='+encodeURIComponent(nb.dataset.asof||''),{credentials:'same-origin',cache:'no-store'})
    .then(function(r){if(r.status===503||r.status===404||r.status===403){nbOff=true;throw r.status;}if(!r.ok)throw r.status;return r.json();})
    .then(function(d){showNew(d);gdAdd(d);var need=(d.fills||[]).some(function(f){return !lastPrices[f.tk];});if(need)setTimeout(refresh,500);})
    .catch(function(){})
    .then(function(){nbBusy=false;});
}
// New: picks you haven't seen on this phone before. Falls back to "new this hour".
var KEY='kw-seen-v1',seen=null;
try{seen=JSON.parse(localStorage.getItem(KEY)||'null');}catch(e){seen=null;}
var cards=document.querySelectorAll('.pick[data-key]');
if(seen){cards.forEach(function(el){var b=q(el,'.newb'),isNew=!seen[el.dataset.key];el.dataset.new=isNew?'1':'0';if(b)b.hidden=!isNew;});}
document.querySelectorAll('.day').forEach(function(d){var nc=q(d,'.newc');if(nc){var nn=d.querySelectorAll('.notbet .pick[data-new="1"]').length;nc.textContent=nn;nc.parentNode.hidden=!nn;}});
setTimeout(function(){
  if(document.hidden)return;
  try{var s=seen||{},now=Date.now();
    cards.forEach(function(el){s[el.dataset.key]=now;});
    for(var k in s){if(now-s[k]>14*864e5)delete s[k];}
    localStorage.setItem(KEY,JSON.stringify(s));}catch(e){}
},6000);
// Prices every minute while the page is on screen; the whole page (new picks) every 20.
timed();refresh();mybets();
setInterval(refresh,EVERY);setInterval(mybets,EVERY);setInterval(ago,15000);setInterval(timed,30000);
setInterval(function(){if(!document.hidden&&navigator.onLine!==false)location.reload();},20*MIN);
document.addEventListener('visibilitychange',function(){
  if(document.hidden)return;
  if(Date.now()-loaded>10*MIN&&navigator.onLine!==false){location.reload();return;}
  if(Date.now()-lastOk>30000){refresh();mybets();}
});
})();</script>"""


BANDS = {0: "Under 30%", 1: "30% to 49%", 2: "50% to 79%", 3: "80% or more"}


def _stations(cfg):
    return {c["name"]: c.get("station_name") for c in cfg.get("cities") or [] if c.get("station_name")}


def _live_attrs(p, kind):
    """data- attributes the page's live-price script reads."""
    a = f" data-live='{kind}' data-tk='{E(p['ticker'] or '')}' data-side='{E(p['side'] or '')}'"
    if kind == "pick":
        a += (f" data-prob='{p['prob']:.4f}' data-price='{p['price']:.4f}'"
              f" data-key='{E((p['ticker'] or '') + '|' + (p['side'] or ''))}'")
        keys = p.keys() if hasattr(p, "keys") else []
        if "logged_price" in keys and p["logged_price"] is not None:
            a += f" data-first='{p['logged_price']:.4f}'"
        if "logged_prob" in keys and p["logged_prob"] is not None:
            a += f" data-firstprob='{p['logged_prob']:.4f}'"
        if "tip_price" in keys and p["tip_price"] is not None:
            # Dec 18: a pick kept after its start holds while the price stays near this pre-game price.
            a += f" data-tip='{p['tip_price']:.4f}'"
    return a


def _is_new(p):
    keys = p.keys() if hasattr(p, "keys") else []
    return "logged_run" in keys and p["logged_run"] == p["run_id"]




def pick_kind(p):
    """weather, sports, combo, or props-yes / props-no: props split by side, because the two
    sides have done very differently."""
    return f"props-{p['side']}" if p["category"] == "props" else p["category"]


def hidden_kinds(cfg):
    """Kinds of pick kept off the list of picks. They're still logged as practice picks and
    graded, so their record keeps building."""
    return set((cfg.get("picks") or {}).get("hidden_kinds") or [])


def is_smaller(p):
    """A smaller bet: shown on a thin day though it's ahead by less than a pick needs."""
    keys = p.keys() if hasattr(p, "keys") else []
    return "tier" in keys and p["tier"] == "smaller"


def risk_line(p):
    """What one contract costs and what it pays, in plain cents."""
    cost = round((p["price"] + (p["fee"] or 0)) * 100)
    return f"Risk {cost}¢ to win {100 - cost}¢ a share (fee included)"


def order_plan(p, cfg, kind, warn=False, thin=False):
    """What to type into Kalshi for a pick: (shares, limit price in cents, expiration or None).
    No player props have the app's best record, so full picks get 3 shares and smaller ones 2
    (any No prop in a series listed under series_shares gets at most that many, e.g. 2 for NFL
    receiving yards and 1 for NBA rebounds);
    everything else, and any pick with a warning, gets 1. A thin edge (under thin_edge_cents)
    is worth asking a cent less for; a bigger one pays Kalshi's price so it fills. Games and
    props expire at the event start, so an order that never fills cancels itself."""
    oc = (cfg.get("picks") or {}).get("order") or {}
    series = ((p["ticker"] if "ticker" in p.keys() else "") or "").split("-")[0]
    yes_extra = (oc.get("yes_series_shares") or {}) if p["category"] == "props" and p["side"] == "yes" else {}
    if thin and series not in yes_extra:
        # A thin market (thin_market) counts as a warning, except on the Yes props listed under
        # yes_series_shares (Dec 13, on her yes: Kalshi's prop markets are nearly always thin,
        # and the points Yes practice record behind the 2 shares was made on them).
        warn = True
    from .learning import merge_key, members, siblings
    hk = merge_key(f"props|{series}|{p['side']}" if p["category"] == "props" else f"{p['category']}|{series}")
    ok = oc.get("_kind_ok")
    if p["category"] == "props" and p["side"] == "no" and not warn and kind in ("pick", "small"):
        n = int(oc.get("no_props_smaller_shares", 2)) if kind == "small" else int(oc.get("no_props_shares", 3))
        if kind == "small" and ok is not None and hk in ok:
            # Dec 17 (her yes): a thin-day pick steps up when its kind is Ahead on Record, the same
            # label that gives a regular pick more than 1 share.
            n = max(n, int(((cfg.get("picks") or {}).get("step_up") or {}).get("shares", 2)))
        caps = [int(oc["series_shares"][x]) for x in siblings(series) if x in (oc.get("series_shares") or {})]
        if caps:
            n = min([n] + caps)   # Dec 17: one cap for a merged kind (NFL yards No: receiving yards' 2)
        own = (oc.get("member_shares") or {}).get(series)
        if own is not None:
            n = min(n, int(own))   # Dec 21: a pooled member that stays at its own cap (receptions No: 1)
        no_series = (((cfg.get("picks") or {}).get("practice_only") or {}).get("no_series")) or ()
        if series in no_series or all(x in no_series for x in members(series)):
            n = 1   # practice-only No series (rebounds, assists) never get more than 1
    else:
        n = int(oc.get("shares", 1))
        if not warn and series in yes_extra:
            # Dec 13: NBA points Yes, the steadiest kind (+4.6c a share over 253 practice picks).
            n = max(n, int(yes_extra[series]))
    if n > 1 and ok is not None and kind in ("pick", "likely"):
        # Dec 15, her rule: more than 1 share only for a kind with 100+ finished Bet now picks in
        # its span that's ahead after fees (learning.kind_health label "Ahead"). Jan 1 (her yes to
        # the drawing): small-gain Bet now cards follow it too; before, NBA points Yes small-gain
        # cards kept 2 shares while the kind was Behind.
        if hk not in ok:
            n = 1
    price = round((p["price"] or 0) * 100)
    under = int(oc.get("under_cents", 1)) if (p["ev_cents"] or 0) < float(oc.get("thin_edge_cents", 5)) else 0
    limit = max(1, price - under)
    expires = "At the event start" if p["category"] in ("sports", "props", "tennis") else None
    return n, limit, expires


SERIES_SHARE_NAMES = {"KXNFLRECYDS": "NFL receiving yards", "KXNFLREC": "NFL receptions", "KXNBAREB": "NBA rebounds", "KXNBAPTS": "NBA points", "KXNBAAST": "NBA assists",
                      "KXNBA3PT": "NBA threes", "KXNCAAMBGAME": "College basketball winners",
                      "KXNBAGAME": "NBA game winners"}


def _series_shares_note(oc):
    """' (2 on NFL receiving yards, 1 on NBA rebounds, which have lost money or won less often
    than expected)' for the markets listed under picks.order.series_shares, or ''."""
    ss = oc.get("series_shares") or {}
    bits = [f"{int(n)} on {SERIES_SHARE_NAMES.get(k, k)} No" for k, n in ss.items()]
    if not bits:
        return ""
    return f" ({', '.join(bits)}, which has done worse than the app expected)" if len(bits) == 1 else \
        f" ({', '.join(bits)}, which have done worse than the app expected)"


def _ahead_amount_words(cfg):
    """Dec 18 (her yes): how many shares an Ahead kind gets, from the order settings: 'Once Ahead,
    NBA points Yes gets 2, a No player prop gets 3 (NFL yards No at most 2), and other kinds stay at 1.'"""
    from .learning import kind_name, merge_key
    oc = (cfg.get("picks") or {}).get("order") or {}
    bits = [f"{kind_name(merge_key(f'props|{k}|yes'))} gets {int(n)}" for k, n in (oc.get("yes_series_shares") or {}).items()]
    caps = [f"{kind_name(merge_key(f'props|{k}|no'))} at most {int(n)}" for k, n in (oc.get("series_shares") or {}).items()]
    bits.append(f"a No player prop gets {int(oc.get('no_props_shares', 3))}"
                + (f" ({', '.join(caps)})" if caps else ""))
    return f"Once Ahead, {', '.join(bits)}, and other kinds stay at {int(oc.get('shares', 1))}."


def _ahead_shares_words(g, cfg):
    """'Today only NBA points Yes is Ahead, so it gets 2.' from Record's own labels (Dec 16, #12)."""
    ahead = [(st["name"], _kind_share_words(k, st, cfg)) for k, st in _live_kinds(g, cfg).items()
             if st.get("label") == "Ahead"]
    if not ahead:
        return "Today no kind is Ahead, so every pick gets 1."
    if len(ahead) == 1:
        return f"Today only {ahead[0][0]} is Ahead, so it gets {ahead[0][1] or 'more'}."
    return "Today the Ahead kinds are " + "; ".join(f"{n} ({w})" for n, w in ahead) + "."


def price_fall_cents(p, cfg):
    """How many cents Kalshi's price for this side has fallen since the app first showed the
    pick, when that's at least picks.order.price_drop_cents (3); else 0. A drop like that often
    means news the app hasn't caught yet: such picks won 7 of 14 to Nov 28, about 11 expected."""
    keys = p.keys() if hasattr(p, "keys") else []
    first = p["logged_price"] if "logged_price" in keys else None
    if first is None or p["price"] is None:
        return 0
    need = int(((cfg.get("picks") or {}).get("order") or {}).get("price_drop_cents", 3))
    fell = round((first - p["price"]) * 100)
    return fell if fell >= need else 0


def app_moved_too(p, fell):
    """For a pick whose price fell: (moved, first chance, chance now). moved is True when the
    app's own chance fell along with the price (at least 2 points and half the price's fall),
    which means the sportsbooks or the injury news moved the same way, so nothing looks hidden.
    When it didn't, the drop has no reason the app can see, the kind that often means news."""
    keys = p.keys() if hasattr(p, "keys") else []
    first = p["logged_prob"] if "logged_prob" in keys else None
    if not fell or first is None or p["prob"] is None:
        return False, first, p["prob"]
    dropped = round((first - p["prob"]) * 100)
    return dropped >= max(2, fell / 2), first, p["prob"]


def order_words(n, limit, expires=None):
    """'3 shares · limit 84¢'. Dec 7 (UX): the expiry is the same on every game pick, so it lives
    in How picks work, not on each row; pass it only where a row needs it."""
    return (f"{n} share{'' if n == 1 else 's'} · limit {limit}¢"
            + (f" · expires {expires[:1].lower() + expires[1:]}" if expires else ""))


def shown_anyway(p, cfg):
    """A pick of a hidden kind whose market is listed under picks.shown_series for that kind,
    so it goes on Bet now anyway (Dec 6: NBA points Yes props won 88 of 98 practice picks
    since Nov 30 when their prices implied about 81, while the other Yes props lost)."""
    keep = ((cfg.get("picks") or {}).get("shown_series") or {}).get(pick_kind(p)) or ()
    keys = p.keys() if hasattr(p, "keys") else []
    series = str(p["ticker"] if "ticker" in keys else "").split("-")[0]
    if not series or series not in keep:
        return False
    # A series can carry a lowest price (Dec 7: NBA threes Yes at 75c and up won 101 of 113
    # practice picks when prices implied about 96; under 60c they lost).
    floor = keep.get(series) if isinstance(keep, dict) else None
    try:
        return floor is None or float(p["price"] if "price" in keys else 0) >= float(floor) - 1e-9
    except (TypeError, ValueError):
        return False


def is_hidden(p, cfg):
    if is_smaller(p):
        return False
    kinds = hidden_kinds(cfg)
    if p["category"] in kinds:
        return True
    return pick_kind(p) in kinds and not shown_anyway(p, cfg)


def weak_kinds(g):
    """Kinds of pick that are Behind (learning.kind_health): series and side, last 3 weeks.
    Dec 14: this used to be whole categories ("all player props"), so NBA points Yes, which is
    ahead, carried the props' loss, showed "Not beating Kalshi" beside its edge and fell to 1 share."""
    return {k for k, st in (g.get("kind_health") or {}).items() if st.get("behind")}


def is_weak(p, weak):
    """True when this pick's kind is in weak (from weak_kinds)."""
    if not weak:
        return False
    from .learning import pick_group
    try:
        return pick_group(p) in weak
    except (KeyError, IndexError, TypeError):
        return False


def kind_record(g, p):
    """This pick's kind's record over its span (learning.kind_health stats), or None. Dec 17:
    thin-day picks go by their own kind's record too."""
    from .learning import kind_name, pick_group
    health = g.get("kind_health") or {}
    try:
        k = pick_group(p)
    except (KeyError, IndexError, TypeError):
        return None
    if k in health:
        return health[k]
    if not health:
        return None
    # Dec 15: a kind with no finished picks in 3 weeks still gets its tag.
    return {"name": kind_name(k), "n": 0, "won": 0, "pnl": 0.0, "avg_cents": 0.0, "label": STILL,
            "behind": False}


RULE_WORDS = {"Ahead": "Ahead after fees with 100+ picks.",
              "Behind": "Behind after fees with 100+ picks.",
              MOVE: "Behind after 100+ picks, so your rule says practice. It stays on Bet now until you decide."}


def kind_record_words(st):
    """'Its kind so far (NBA points Yes, last 3 weeks): won 231 of 260, +6.6¢ a share. Ahead after
    fees with 100+ picks.' (1 share, after the fee). Dec 15: labels follow her rule (100 picks in 3
    weeks, ahead after fees), one pick set per kind (learning.kind_health)."""
    if not st or not st.get("n"):
        return ""
    lab = st.get("label")
    if lab == STILL or (lab is None and st["n"] < 100):
        tail = f"Still collecting: {max(0, 100 - st['n'])} more picks to reach 100."
    elif lab == BACK:
        tail = "Ahead after 100+ picks, so your rule says it can come back. It waits for your word."
    else:
        tail = RULE_WORDS.get(lab, "")
    # Dec 16: football kinds count their last 6 game weeks; a share that rounds to zero reads "even so far".
    span = _span_words(st)
    return (f"Its kind so far ({st['name']}, {span}): won {st['won']:,} of {st['n']:,}, "
            f"{_sc_even(st['avg_cents'], 'a share')}. {tail}").strip()


KIND_TAG = {"Ahead": "ahead", "Behind": "behind", BACK: "call", MOVE: "call", STILL: "new"}


def _kind_tag(st):
    """The kind's standing as one small tag on a pick row (Dec 15: one label set)."""
    lab = (st or {}).get("label") or (STILL if st else None)
    if not lab:
        return ""
    return f"<span class='ktag kt-{KIND_TAG.get(lab, 'new')}'>{E(lab)}</span>"


def big_gap(p, cfg):
    """True when the card shows a big-disagreement warning."""
    keys = p.keys() if hasattr(p, "keys") else []
    alone = p["app_yes"] if "app_yes" in keys else None
    if alone is not None:
        theirs = p["market_yes"] if "market_yes" in keys else None
        if theirs is None:
            return False
        big = float(cfg.get("blend", {}).get("big_gap", cfg["picks"].get("caution_gap", 0.25)))
        return abs(alone - theirs) >= big
    return abs(p["prob"] - p["price"]) >= float(cfg["picks"].get("caution_gap", 0.25))


def thin_market(p, cfg):
    """A warning for a pick whose market is thin: a wide gap between what buyers
    pay and what sellers get (so selling early costs a lot), or few contracts
    traded so far. Empty when the market looks fine or there's no data."""
    keys = p.keys() if hasattr(p, "keys") else []
    if "k_yes_ask" not in keys:
        return ""
    tc = (cfg.get("picks") or {}).get("thin") or {}
    max_spread = float(tc.get("max_spread_cents", 5)) / 100
    min_vol = float(tc.get("min_volume", 100))
    side = p["side"]
    ask = p[f"k_{side}_ask"] if p[f"k_{side}_ask"] is not None else p["price"]
    bid = p[f"k_{side}_bid"]
    vol = p["k_volume"]
    bits = []
    if ask is not None and not bid:
        bits.append(f"nobody is buying {side.upper()} right now, so you couldn't sell it early")
    elif ask is not None and bid is not None and ask - bid >= max_spread - 1e-9:
        bits.append(f"you'd pay {_c(ask)} but could only sell for {_c(bid)} right away")
    if vol is not None and vol < min_vol:
        # Dec 27 (her yes to design fix 2): "only 0 shares" read oddly; say it plainly.
        if vol < 0.5:
            bits.append("no shares have traded yet")
        elif round(vol) == 1:
            bits.append("only 1 share has traded")
        else:
            bits.append(f"only {vol:,.0f} shares have traded")
    if not bits:
        return ""
    return ("<div class='caution thin'>⚠️ Thin market: " + E("; ".join(bits)) +
            ". Use a limit order at your own price, or skip it.</div>")


def early_until(p, cfg, start_ms):
    """For a player prop pick: the time (ms) from which it's close enough to the game's start to
    place, when picks.place_within_hours is set. None when it doesn't apply. Dec 6 replay of the
    app's No prop picks against Kalshi's trade prints: first shown within 3 hours of the start
    gained about 4.6c a share, 8+ hours early lost about 3.5c."""
    hours = (cfg.get("picks") or {}).get("place_within_hours")
    if not hours or not start_ms or p["category"] != "props":
        return None
    return int(start_ms - float(hours) * 3600 * 1000)


# Polymarket's price for NBA prop picks, by (ticker, side), filled in by gather(). Practice only.
_POLY = {}


def _poly_line(p):
    """One line in an NBA prop pick's detail: Polymarket's price for the same line, if noted."""
    try:
        got = _POLY.get((p["ticker"], p["side"]))
    except Exception:
        return ""
    if not got:
        return ""
    price, verdict = got[0], got[1]
    late = len(got) > 2 and got[2]
    when = "close to tip-off" if late else "when the app first showed it"
    if price is None:
        return (f"<p class='sub'>Polymarket lists this line but it barely traded {when}, so its price "
                "doesn't count. Practice test only; it doesn't change this pick.</p>")
    return (f"<p class='sub'>Polymarket: {price * 100:.0f}¢ for the same line, "
            f"{'higher' if verdict == 'higher' else 'not higher'} than Kalshi's price for this pick, {when}. "
            "Practice test only; it doesn't change this pick.</p>")


def _clock_words(hh, mm):
    if hh == 12 and mm == 0:
        return "noon"
    return f"{hh % 12 or 12}" + (f":{mm:02d}" if mm else "") + (" PM" if hh >= 12 else " AM")


def odds_read_words(p, cfg):
    """("12:16 PM", "at 3 PM") for an NBA prop pick: when its sportsbook odds were read and when the
    next set read is (Dec 19, her yes: a pick whose odds pass 3 hours old moves to Missed and says
    both). ("", "") when the pick has no odds time."""
    keys = p.keys() if hasattr(p, "keys") else []
    if "odds_at" not in keys or not p["odds_at"]:
        return "", ""
    try:
        t = datetime.fromisoformat(str(p["odds_at"]).replace("Z", "+00:00"))
    except ValueError:
        return "", ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    from .sports import EASTERN
    et = t.astimezone(EASTERN)
    times = []
    for lg in ((cfg.get("props") or {}).get("leagues") or []):
        if lg.get("name") == "NBA":
            times = sorted(tuple(int(x) for x in str(s).split(":"))
                           for s in (lg.get("odds_today_et") or lg.get("odds_at_et") or []))
    later = [x for x in times if x > (et.hour, et.minute)]
    nxt = (f"at {_clock_words(*later[0])}" if later
           else (f"tomorrow at {_clock_words(*times[0])}" if times else "at the next update"))
    return _clock_words(et.hour, et.minute), nxt


def odds_deadline_ms(p, cfg):
    """When this pick's sportsbook odds pass picks.practice_only.max_odds_age_hours (3), in ms,
    for the props that rule covers (NBA); None otherwise. The page's live prices take the pick
    off Bet now at that time even between updates (Dec 12: a Landry Shamet pick on 6:33 PM odds
    stayed on Bet now into the fourth quarter at the in-game price)."""
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    most, prefixes = po.get("max_odds_age_hours"), tuple(po.get("odds_series") or ())
    keys = p.keys() if hasattr(p, "keys") else []
    if most is None or not prefixes or "odds_at" not in keys or not p["odds_at"]:
        return None
    if not str(p["ticker"] or "").startswith(prefixes):
        return None
    try:
        t = datetime.fromisoformat(str(p["odds_at"]).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int((t.timestamp() + float(most) * 3600) * 1000)


def started_hold(cfg):
    """[minutes, cents]: how long a pick stays on Bet now after its game starts, and how far
    Kalshi's price may move from the last price before the game in that time (Dec 15, her yes;
    Dec 18, her yes: 30 minutes and 3 cents, from the study in started_keep.py)."""
    pc = cfg.get("picks") or {}
    return [int(pc.get("started_keep_minutes", 30)), int(pc.get("started_keep_cents", 3))]


def _twin_words(p, side, limit):
    """Dec 27 (audit fix 2, her yes): Kalshi sells each player bet in two versions, standard and
    injury-protected. Yes picks show both prices; the protected one is flagged when it costs more
    than the pay-up-to limit. No picks stay as they are (the protected No pays less on an early exit)."""
    keys = p.keys() if hasattr(p, "keys") else []
    tw = p["k_twin_ask"] if "k_twin_ask" in keys else None
    if side != "yes" or tw is None or not (0 < tw < 1) or limit is None:
        return ""
    tc = round(tw * 100)
    prot = (f"<b class='twover'>Injury-protected {tc}¢, over your limit</b>" if tc > limit
            else f"Injury-protected {tc}¢")
    return (f"<span class='twin' data-twin='{tc}'>Standard <span class='lc'>{_c(p['price'])}</span>"
            f" · {prot}</span>")


def _maxp(p, cfg):
    """Dec 28 (her yes): the Max price to pay in whole cents, or None when strict Bet now's Max price is off."""
    from . import betnow
    if not betnow.settings(cfg).get("max_price"):
        return None
    try:
        return betnow.max_price_cents(p["prob"], cfg)
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _pick_card(p, cfg, today=None, mine=None, long_shot=False, weak=False, dropped=False, start_ms=None,
               kind=None, game=None, kind_rec=None, audit=None):
    """One pick as a one-line row (kind, what, the app's chance against Kalshi's, side, price
    and edge) that opens to the detail: when it wins, the risk, the bar and why."""
    today = today or datetime.now(EASTERN).date()
    kind = kind or ("was" if dropped else "small" if is_smaller(p) else "pick")
    dropped = kind == "was"
    d = describe(p, _stations(cfg))
    side = p["side"]
    keys = p.keys() if hasattr(p, "keys") else []
    # Dec 8: "ET" dropped from the row (every time on the page is Eastern) so the line fits.
    when = E(d["time"].split(" ", 1)[-1].replace(" ET", "")) if d["time"] else ""
    new = 0 if dropped else (1 if _is_new(p) else 0)
    held = _bet_on(mine, p)
    flags = []
    if dropped:
        flags.append(("stop", earlier_status(p, cfg, held)[0]))
    elif held and kind in ("pick", "small"):
        flags.append(("have", "Still a pick"))
    elif kind in ("pick", "small", "likely") and _held_other_line(mine, p):
        flags.append(("have", "You have this at another line"))
    if long_shot:
        flags.append(("ls", "Long shot"))
    close = (kind in ("pick", "small", "likely")
             and (p["ticker"], side) in ((((cfg.get("picks") or {}).get("order") or {}).get("_close")) or ()))
    if close:
        flags.append(("close", "Close to average"))
    flag_html = "".join(f"<span class='flag flag-{c}'>{E(t)}</span>" for c, t in flags)
    until = early_until(p, cfg, start_ms) if kind in ("pick", "small") and not held else None
    if until and datetime.now(timezone.utc).timestamp() * 1000 < until:
        # Dec 14 redesign, on her yes: say when, not just "later".
        at = datetime.fromtimestamp(until / 1000, timezone.utc).astimezone(EASTERN)
        flag_html += (f"<span class='flag flag-early' data-until='{until}'>Wait: place after "
                      f"{at.strftime('%I:%M %p').lstrip('0')}</span>")
    note = _mine_note(p["ticker"], side, mine)
    order = ""
    action = ""
    maxp = None
    fell = price_fall_cents(p, cfg) if kind in ("pick", "small", "likely") else 0
    drop_html = ""
    if kind in ("pick", "small", "likely"):
        warn = bool(long_shot or weak or big_gap(p, cfg) or close)
        thin = bool(thin_market(p, cfg))
        # data-n is the shares before any price-drop warning, so the live prices can put the
        # 1-share rule on or take it off as Kalshi's price moves between updates.
        n_base = order_plan(p, cfg, kind, warn, thin)[0]
        n, limit, expires = order_plan(p, cfg, kind, warn or bool(fell), thin)
        maxp = _maxp(p, cfg)
        if maxp is not None:
            limit = maxp   # Dec 28 (her yes): Max price to pay replaces "pay up to"
        if kind in ("small", "likely") and n_base <= 1:
            # Dec 15 (her audit): the Small gain flag only where the pick asks for 1 share.
            flag_html += "<span class='flag flag-small'>Small gain</span>"
        if audit is not None:
            audit.update(n=n_base, weak=bool(weak), other_warn=bool(long_shot or big_gap(p, cfg) or close), thin=thin)
        have_n = _held_count(mine, p)
        if audit is not None:
            audit.update(maxp=maxp is not None)
            audit.update(tk=p["ticker"], n_now=n, limit=limit, held=have_n, start=start_ms or 0,
                         title=d["title"], until=until or 0)
        if have_n and not dropped:
            # Dec 15 (on her yes): a pick you hold leads with what to do, not the gain.
            more_n = n - have_n
            action = (f"Add {more_n:g} more at {limit}¢ or less · you have {have_n:g} of {n}" if more_n > 0
                      else f"Hold · you have {have_n:g} of {n}")
            # Dec 13, on her yes: you hold fewer than the pick now suggests (live prices keep it current).
            more = n - have_n
            flag_html += (f"<span class='flag flag-add' data-held='{have_n:g}' data-held0='{have_n:g}'"
                          f"{'' if more > 0 else ' style=\'display:none\''}>{f'Add {more:g} more' if more > 0 else ''}</span>")
        oc = (cfg.get("picks") or {}).get("order") or {}
        drop_html = (f"<span class='flags fdrop'{'' if fell else ' hidden'}>"
                     f"<span class='flag flag-drop'>{f'Price fell {fell}¢' if fell else ''}</span></span>")
        order = (f"<span class='prord' data-n='{n_base}' data-drop='{int(oc.get('price_drop_cents', 3))}'"
                 f" data-under='{int(oc.get('under_cents', 1))}'"
                 f" data-thin='{float(oc.get('thin_edge_cents', 5)):g}'>"
                 f"{n} share{'' if n == 1 else 's'}</span>"
                 + (f"<b class='plim pmax'>Max price {limit}¢</b>" if maxp is not None
                    else f"<span class='plim'>pay up to {limit}¢</span>"))
    prac = kind in ("pick", "small", "likely") and _practice_now(p, cfg)
    twin_html = _twin_words(p, side, limit if order else None) if not (dropped or prac) else ""
    if prac:
        # Dec 15 (her audit): a practice-only pick (one you hold, or one in Record's practice list)
        # never shows a Buy box or Add more: nothing to buy here.
        order = ""
        hn = _held_count(mine, p)
        action = (f"Practice only now · don't buy more · you have {hn:g}" if hn
                  else "Practice only · nothing to buy")
        import re as _re
        flag_html = _re.sub(r"<span class='flag flag-add'[^>]*>.*?</span>", "", flag_html)
    # Dec 14, on her yes: a color bar on the left says how this kind of pick has done lately, and
    # the right side says what to do in words (Buy Yes, 2 shares, pay up to 82¢).
    why = p["_why"] if dropped and "_why" in keys else None
    h = [f"<details class='pick prow{' was' if dropped else ''}'{_live_attrs(p, 'pick')} data-new='{new}'"
         f" data-kb='{kind_bar(kind_rec, weak)}'"
         + (" data-keepwhy='1'" if why else "")
         + (" data-act='1'" if action else "")
         # Dec 31 (her "Yes to both"): which part of Bet now's line the card counts under, so the
         # line can recount live when a card leaves (game started, past Max price).
         + ((" data-ck='kept'" if _kept_after_start(p) else " data-ck='likely'") if kind == "likely"
            else " data-ck='big'" if kind in ("pick", "small") else "")
         + (f" data-avail='{_avail_need(p, cfg)[0]:.0f}' data-need='{_avail_need(p, cfg)[1]}'"
            if dropped and _avail_need(p, cfg)[0] is not None else "")
         + f" data-start='{start_ms or ''}' data-oddsby='{odds_deadline_ms(p, cfg) or ''}'"
         + (f" data-maxp='{maxp}'" if maxp is not None and order else "")
         + (" data-waitonly='1'" if _wait_only(mine, p) else "")
         + (lambda r: f" data-oddsread='{E(r[0])}' data-oddsnext='{E(r[1])}'" if r[0] else "")(odds_read_words(p, cfg))
         + (f" data-game='{E(game[0])}' data-gname='{E(game[1])}'" if game and game[0] else "")
         + "><summary class='prs'><span class='prm'>"
         f"<span class='prt'>{E(d['title'])}<span class='newb'{'' if new else ' hidden'}>New</span></span>"
         # Dec 14 redesign, on her yes: the row is the pick, the gain and one note. The sport and
         # time sit in the game's header, the app vs Kalshi chances and the kind's record in the open card.
         f"<span class='prk'>{_kind_short(p, when)}{_kind_tag(kind_rec) if not dropped else ''}</span>"
         f"<span class='prl3'><span class='edge le'>{E(action) if action else ((why[1].replace('Missed: ', 'Off Bet now: ', 1) if held else why[1]) if why else _dropped_words(p['ev_cents'], *_avail_need(p, cfg), bar=_need_cents(p, cfg)) if dropped else _edge_words(p['ev_cents'], p))}</span>"
         + (f"<span class='leavg'>{_avg_words(p['ev_cents'])}</span>" if not (action or dropped) and (p['ev_cents'] or 0) > 0
            else "<span class='leavg' hidden></span>")
         + twin_html
         + (f"<span class='flags'>{flag_html}</span>" if flag_html else "")
         + drop_html + "<span class='flags fstart' hidden><span class='flag flag-started'></span></span>"
         + ("<span class='flags fpmax' hidden><span class='flag flag-pmax'>Moved past max price</span></span>"
            "<span class='pchk' hidden></span>" if maxp is not None and order else "")
         + "<span class='nmore' hidden></span></span>"
         + (f"<span class='prmine{' held' if held else ''}'>{note}</span>" if note else "")
         + "<span class='livenote' hidden></span></span>"
         "<span class='prr'>"
         + (f"<span class='buyb {side}'><b class='buy {side}'>Buy {side.capitalize()}</b>{order}</span>" if order else "")
         + f"<span class='side {side} sidealt'>{side.upper()} <span class='lc'>{_c(p['price'])}</span>"
         # Dec 19 (her yes): a Missed card's top price is Kalshi's price now, not the one it counts at.
         + f"<span class='nowlbl'{'' if dropped else ' hidden'}> now</span></span>"
         "</span></summary><div class='pbody'><p class='allnotes' hidden></p><p class='sub dropwhy' hidden></p>"]
    if dropped:
        h.append(f"<p class='sub wasline' data-held='{1 if held else 0}'><span class='wasnow'>"
                 f"{E(('You have this. It left Bet now. ' + why[2] + ' Keeping or selling is up to you.') if held else ('Left Bet now. ' + why[2])) if why else E(earlier_status(p, cfg, held)[1])}</span> "
                 f"First shown at {_c(p['logged_price'] if 'logged_price' in keys else p['price'])}; "
                 "it counts in the app's record at that price.</p>")
    if kind == "likely":
        lkc = cfg["picks"].get("likely") or {}
        h.append(f"<p class='sub'>Likely, small gain: at least {float(lkc.get('min_prob', 0.8)):.0%} to win and "
                 "ahead after the fee, but by less than a pick. One loss can wipe out several wins.</p>")
    elif kind == "small":
        h.append("<p class='sub'>Thin-day pick: the app expects it to make under 8¢ a share after the fee, "
                 "less than a regular pick needs.</p>")
    h.append(d["matchup"])
    h.append(f"<div class='betline'><span class='side {side}'>BET {side.upper()}</span>"
             f"<span class='win'>{E(d['win'])}</span></div>")
    h.append(f"<div class='risk'>{risk_line(p)}</div>")
    evc = float(p["ev_cents"] or 0)
    # Dec 14 (UX, on her yes): an open card shows what you need to place it (who, what wins, risk,
    # the two chances and any warning). The rest sits under More detail (Hick's Law).
    h.append("<div class='stats two'>"
             f"<div><b>{_pct(p['prob'])}</b><span>App's chance</span></div>"
             f"<div><b class='lp'>{_pct(p['price'])}</b><span>Kalshi's chance (<span class='lc'>{_c(p['price'])}</span>)</span></div></div>")
    if not dropped and (p["ev_cents"] or 0) > 0:
        ev = float(p["ev_cents"])
        h.append(f"<p class='prkr'>This pick: the app expects about {ev:.0f}¢ a share after the fee.</p>"
                 if ev >= 1 else f"<p class='prkr'>This pick: the app expects about {ev:.1f}¢ a share after the fee.</p>")
    if kind_record_words(kind_rec) and not dropped:
        h.append(f"<p class='prkr{' behind' if weak else ''}'>{E(kind_record_words(kind_rec))}</p>")
    winc = _win_cents(p["price"])
    more = [f"<div class='stats two'><div class='gain'><b class='lw won'>+{winc}¢</b>"
            "<span>If it wins, a share after the fee</span></div>"
            f"<div class='gain'><b class='lg {'won' if evc >= 0 else 'lost'}'>{_sc(evc) if round(evc, 1) else '0¢'}</b>"
            "<span>On average a share, after the fee</span></div></div>"
            f"<p class='lexp'>{E(_money_explain(p))}</p>",
            f"<div class='vs'><span class='app' style='width:{p['prob'] * 100:.0f}%'></span>"
            f"<span class='k' style='left:{min(p['price'], 0.99) * 100:.0f}%'></span></div>"
            "<div class='vslegend'><span>Bar: the app</span><span>Line: Kalshi</span></div>"]
    alone = p["app_yes"] if "app_yes" in keys else None
    big = float(cfg.get("blend", {}).get("big_gap", cfg["picks"].get("caution_gap", 0.25)))
    if alone is not None:
        app = alone if side == "yes" else 1 - alone
        theirs = p["market_yes"] if "market_yes" in keys else None
        theirs = None if theirs is None else (theirs if side == "yes" else 1 - theirs)
        if theirs is not None:
            more.append(f"<div class='vslegend'><span>Forecasts alone: {_pct(app)}</span>"
                        f"<span>Kalshi's price: {_pct(theirs)}</span></div>")
            if abs(app - theirs) >= big:
                h.append(f"<div class='caution'>⚠️ Big disagreement: the forecasts alone say {_pct(app)}, "
                         f"Kalshi's price says {_pct(theirs)}. Kalshi has been closer so far, so the app "
                         "already leans its way.</div>")
    else:
        gap = abs(p["prob"] - p["price"])
        if gap >= float(cfg["picks"].get("caution_gap", 0.25)):
            h.append(f"<div class='caution'>⚠️ The app and Kalshi disagree by {gap * 100:.0f} points. A gap this "
                     "big often means the app is missing something.</div>")
    thin = thin_market(p, cfg)
    if thin:
        h.append(thin)
    more.append(_poly_line(p))
    if fell:
        moved, was_p, now_p = app_moved_too(p, fell)
        if moved:
            h.append(f"<div class='caution'>⚠️ Kalshi's price fell {fell}¢ since the app first showed it at "
                     f"{_c(p['logged_price'])}, and the app's own chance fell too, from {_pct(was_p)} to "
                     f"{_pct(now_p)}. That means the sportsbooks or the injury news moved the same way, so "
                     "nothing looks hidden.</div>")
        else:
            h.append(f"<div class='caution'>⚠️ Kalshi's price fell {fell}¢ since the app first showed it at "
                     f"{_c(p['logged_price'])}, but the app's own chance didn't move"
                     + (f" ({_pct(now_p)})" if now_p is not None else "") +
                     ". The sportsbooks and the injury list show nothing new, so the drop may be news the app "
                     "hasn't caught yet, like a lineup change. Picks like this have won less often than the app "
                     "expected.</div>")
    reason = p["reason"] if "reason" in keys else ""
    # Dec 16 (her ask: no fold inside a fold): the detail shows as soon as the card is open.
    h.append("<div class='why'>" + "".join(more))
    if reason:
        h.append(f"<p>{E(_reason_words(reason))}</p>")
    if "logged_run" in keys and "run_id" in keys and p["logged_run"] != p["run_id"] and p["logged_at"]:
        lt = datetime.fromisoformat(p["logged_at"]).astimezone(EASTERN)
        h.append(f"<p>Practice bet logged {lt.strftime('%a')} "
                 f"{lt.strftime('%I:%M %p').lstrip('0')} at {_c(p['logged_price'])}.</p>")
    elif "logged_run" in keys:
        h.append("<p>Graded as practice on Record, 1 share, after the fee.</p>")
    h.append("</div>")
    h.append("</div></details>")
    return _no_advice("".join(h)) if prac else "".join(h)


# Dec 16 (her ask: what is a "full pick"?): reasons saved before the rename read in today's words.
_OLD_REASON = (("Smaller bet. ", "Thin-day pick. "), ("Paused smaller bet ", "Paused thin-day pick "),
               ("That's less than a full pick needs, so it's only here because the day is thin. Keep it small.",
                "That's under what a regular pick needs, so it's only here because the day is thin."),
               # Dec 20 (her "Build it"): one term for the average everywhere.
               ("¢ expected gain a share.", "¢ a share on average."))


def _reason_words(reason):
    for a, b in _OLD_REASON:
        reason = reason.replace(a, b)
    return reason


# Dec 16 (text audit #6): a practice-only card says what it saw, never how much to buy.
_ADVICE = ((" 1 share for now, while we see how drops like this do.", ""), (" 1 share only, or skip it.", ""),
           (", so keep it small.", "."), (", so bet a little.", "."), (" Keep it small.", ""))


def _no_advice(html):
    import re as _re
    for a, b in _ADVICE:
        html = html.replace(a, b)
    return _re.sub(r"<span class='flag flag-small'>[^<]*</span>", "", html)


def _today(g):
    return datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN).date()


def _settle_word(p, today):
    """When a waiting pick should be decided, in words: 'today', 'tomorrow', 'Tue Nov 24'."""
    t = None
    if p["settles_at"]:
        try:
            t = datetime.fromisoformat(p["settles_at"].replace("Z", "+00:00")).astimezone(EASTERN)
        except ValueError:
            t = None
    if t is None and p["market_date"]:
        d = date.fromisoformat(p["market_date"])
        # Weather is decided from the next morning's official report.
        d = d + timedelta(days=1) if p["category"] == "weather" else d
    elif t is not None:
        d = t.date()
    else:
        return None, "date unknown"
    if p["category"] == "weather" and t is not None:
        # Kalshi's listed end for a daily high is late; the report lands the next morning.
        d = min(d, date.fromisoformat(p["market_date"]) + timedelta(days=1)) if p["market_date"] else d
    n = (d - today).days
    if n <= 0:
        return d, "any time now" if n < 0 else "today"
    if n == 1:
        return d, "tomorrow"
    if n < 7:
        return d, d.strftime("%A")
    return d, f"{d.strftime('%b')} {d.day}"


def _waiting_now(p, cfg):
    """(change in value since the pick was logged, Kalshi's price now) for a waiting pick.
    Price now is the middle of what buyers and sellers are asking on the pick's side, so a
    pick doesn't look behind just because selling costs a little. (None, None) if unpriced;
    (None, 1.0 or 0.0) if Kalshi has already decided it."""
    if p["m_result"] in ("yes", "no"):
        return None, (1.0 if p["m_result"] == p["side"] else 0.0)
    bid = p["m_yes_bid"] if p["side"] == "yes" else p["m_no_bid"]
    ask = p["m_yes_ask"] if p["side"] == "yes" else p["m_no_ask"]
    if bid is None and ask is None:
        return None, None
    if _book_empty(bid, ask):
        # Dec 15 (her audit): a market nobody is quoting has no price. Its middle (50c) is not a
        # price, and 63 such picks made Still waiting look $161.90 behind.
        return None, None
    now = (bid + ask) / 2 if bid is not None and ask is not None else (bid if bid is not None else ask)
    return round(now - p["price"], 4), now


def _book_empty(bid, ask):
    """True when nobody is buying or selling: no bid (or 0) and no ask (or 100c)."""
    return (bid is None or bid <= 0.005) and (ask is None or ask >= 0.995)


def _waiting_over(p, today):
    """True for a waiting pick whose game or day is over but Kalshi hasn't settled it yet: its
    book is empty and its settle day is today or past (Dec 15, her audit)."""
    if p["m_result"] in ("yes", "no"):
        return False
    bid = p["m_yes_bid"] if p["side"] == "yes" else p["m_no_bid"]
    ask = p["m_yes_ask"] if p["side"] == "yes" else p["m_no_ask"]
    if not _book_empty(bid, ask):
        return False
    d, _ = _settle_word(p, today)
    return d is None or d <= today


def _own_by_price(b):
    """Dec 11: your own bets split by the price you paid, under 70c and 70c and up. Kalshi's fee
    takes a bigger bite of cheaper bets, and her own bets under 70c lost most of her money."""
    split = b.get("own_by_price") or {}
    rows = [("Under 70¢", split.get("under70") or {}), ("70¢ and up", split.get("over70") or {})]
    rows = [(name, t) for name, t in rows if t.get("n")]
    if not rows:
        return ""
    h = ["<h3>Your own bets by price paid</h3><div class='split'>"]
    for name, t in rows:
        h.append(f"<div><span>{name} ({t['ahead']:,} of {t['n']:,} came out ahead)</span>"
                 f"<b class='{'won' if t['pnl'] >= 0 else 'lost'}'>{_money(t['pnl'])}</b></div>")
    h.append("</div><p class='muted'>Kalshi's fee takes a bigger share of cheaper bets: about 4¢ of "
             "every dollar at 50¢, and about 1¢ at 90¢.</p>")
    return "".join(h)


def _verdict_card(b, g=None):
    """Dec 14 redesign (on her yes): Record opens with your real money in one lined-up table:
    app picks you bet, your own bets and the total, for the last 7 days and all the app can read.
    Same size numbers, right-aligned, cents under cents."""
    fin = [r for r in (b.get("rows") or []) if r["status"] in ("won", "lost", "sold")]
    if not fin:
        return ""
    today = datetime.now(EASTERN).date()
    days = sorted(r["day"] for r in fin if r["day"])

    def tot(rs):
        return len(rs), round(sum(r["pnl"] or 0 for r in rs), 2)

    # Dec 17 (her yes): the last 7 days count by game day, the same 7 days as How it went lately
    # (Dec 10 to 16 on Dec 17), not by the day Kalshi settled them.
    ps = (g or {}).get("practice_sum") or {}
    if ps.get("last_day") and ps.get("week_from"):
        w0, w1 = ps["week_from"], ps["last_day"]
    else:
        w0, w1 = (today - timedelta(days=7)).isoformat(), (today - timedelta(days=1)).isoformat()
    d0, d1 = date.fromisoformat(w0), date.fromisoformat(w1)
    span = (f"{d0.strftime('%b')} {d0.day} to {d1.day}" if d0.month == d1.month
            else f"{d0.strftime('%b')} {d0.day} to {d1.strftime('%b')} {d1.day}")

    def wk(rs):
        return [r for r in rs if (_game_day(r) or "") >= w0 and (_game_day(r) or "") <= w1]

    app = [r for r in fin if r["followed_pick"]]
    own = [r for r in fin if not r["followed_pick"]]
    since = nice_day(days[0]) if days else ""

    def cell(rs):
        n, v = tot(rs)
        if not n:
            return "<td class='muted'>–</td>"
        return f"<td><b class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</b><small>{n:,} bet{'' if n == 1 else 's'}</small></td>"
    rows = [("App picks you bet", app), ("Your own bets", own)]
    a = b["all"]
    rate = f"{a['ahead'] / a['n']:.0%}" if a["n"] else "–"
    # Dec 15 (on her yes): one real-money number on top, the split under it.
    n_all, v_all = tot(fin)
    h = [f"<div class='card verdict'><div class='vtop'><span>Your real money since {E(since)}, after fees</span>"
         f"<b class='{'won' if v_all >= 0 else 'lost'}'>{_money(v_all)}</b>"
         f"<small>{n_all:,} finished bet{'' if n_all == 1 else 's'} · {a['ahead']:,} came out ahead ({rate})</small></div>"
         f"<table class='vtab'><thead><tr><th></th><th>Last 7 days<br>{E(span)}</th>"
         f"<th>Since {E(since)}</th></tr></thead><tbody>"]
    for name, rs in rows:
        h.append(f"<tr><th>{name}</th>{cell(wk(rs))}{cell(rs)}</tr>")
        if rs is app and app:
            # Dec 27 (audit fix 6, her yes): the app-picks total stays; two lines under it split
            # bets bought within 3 cents of the app's price, dearer or cheaper, from the rest.
            near, far = app_price_split(app)
            for nm, sub, rs2 in (("At the app's price", "within 3¢", near),
                                 ("At another price", "more than 3¢ off", far)):
                h.append(f"<tr class='vsub'><th>{nm}<small>{sub}</small></th>{cell(wk(rs2))}{cell(rs2)}</tr>")
    h.append(f"<tr class='vsum'><th>All your bets</th>{cell(wk(fin))}{cell(fin)}</tr></tbody></table>"
             "<p class='muted'>Real money from your Kalshi account, after Kalshi's fees. Last 7 days counts "
             "bets by the day of their game. Practice numbers further down are 1 share each at Kalshi's real price, "
             "after fees, and say so.</p></div>")
    return "".join(h)


def app_price_split(app):
    """App-pick bets bought within 3 cents of the pick's own price either way, and the rest.
    A bet with no saved pick price counts as near (it can't be shown to be off)."""
    near, far = [], []
    for r in app:
        ap = dict(r).get("app_price")
        off = (ap is not None and r["price"] is not None
               and round(abs(r["price"] - ap) * 100, 6) > 3)
        (far if off else near).append(r)
    return near, far


def _record_mine(g, cfg):
    """How the app's picks you actually bet did, next to your own calls."""
    mine = g.get("mine") or {}
    fin = g.get("finished_picks") or []
    took = [p for p in fin if (p["ticker"], p["side"]) in mine]
    b = g.get("bets") or {}
    f, o = b.get("followed") or {}, b.get("own") or {}
    if not fin:
        return ""
    out = ["<div class='card'>"
           f"<p class='plain'>You bet <b>{len(took):,}</b> of the app's <b>{len(fin):,}</b> finished picks."
           + (f" Some you bet more than once, so that's <b>{f['n']:,}</b> bets." if f.get("n", 0) > len(took)
              else "") + "</p>"]
    if f.get("n") or o.get("n"):
        out.append("<div class='split'>")
        if f.get("n"):
            out.append(f"<div><span>App picks you bet ({f['ahead']:,} of {f['n']:,} came out ahead)</span>"
                       f"<b class='{'won' if f['pnl'] >= 0 else 'lost'}'>{_money(f['pnl'])}</b></div>")
        if o.get("n"):
            out.append(f"<div><span>Your own bets ({o['ahead']:,} of {o['n']:,} came out ahead)</span>"
                       f"<b class='{'won' if o['pnl'] >= 0 else 'lost'}'>{_money(o['pnl'])}</b></div>")
        out.append("</div>")
        out.append(_own_by_price(b))
        out.append("<p class='muted'>Your real results, after fees, from your Kalshi account. Each "
                   "bet is in <a href='#mine'>Your finished bets</a>.</p>")
    out.append("</div>")
    return "".join(out)


def waiting_split(g, cfg, today):
    """Dec 16 (text audit, her yes): the picks still waiting, split three ways that add up to all of
    them: practice-only picks still to play, Bet now kinds still to play, and games or days that
    are over and waiting for Kalshi to settle. Each still-to-play row gets its kind's name."""
    from .learning import practice_reason
    out = {"practice": [], "live": [], "over": []}
    for p in g.get("waiting") or []:
        if _waiting_over(p, today):
            out["over"].append(p)
            continue
        try:
            why = practice_reason(p, cfg)
        except Exception:
            why = None
        if why:
            out["practice"].append((why, p))
        else:
            out["live"].append((None, p))
    return out


def _kinds_words(rows, most=3):
    """'weather 12, NBA game winners 9, NBA points No 6 and 4 more kinds' from (kind, pick) rows."""
    from collections import Counter
    c = Counter(k for k, _ in rows)
    top = c.most_common()
    words = [f"{k[0].lower() + k[1:] if k[:2] != k[:2].upper() else k} {n}" for k, n in top[:most]]
    rest = len(top) - most
    if rest > 0:
        return ", ".join(words) + f" and {_pl(rest, 'more kind')}"
    return ", ".join(words[:-1]) + (" and " if len(words) > 1 else "") + words[-1]


def render_open_practice(g, cfg, today):
    """Record › Practice: the practice-only picks still to play, grouped by kind (Dec 16)."""
    op = waiting_split(g, cfg, today)["practice"]
    if not op:
        return ""
    by = defaultdict(list)
    for k, p in op:
        by[k].append(p)
    parts = []
    for k in sorted(by, key=lambda k: (-len(by[k]), k)):
        rows = []
        for p in by[k]:
            gain, now = _waiting_now(p, cfg)
            _, word = _settle_word(p, today)
            d_ = describe(p, _stations(cfg))
            st = ("" if gain is None else f"<b class='{'won' if gain >= 0 else 'lost'}'>{'Up' if gain >= 0 else 'Down'} "
                  f"{_money(gain)[1:]}</b>")
            rows.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(d_['title'])} · {p['side'].upper()}</span>"
                        f"<span class='prsub'>Decided {E(word)}</span></span><span class='prr'>{st}</span></div>")
        # Dec 16 (her ask: no fold inside a fold): each kind is a heading inside the one section.
        parts.append(f"<div class='lbl2'>{E(k)} · {len(by[k])}</div><div class='card list'>"
                     + "".join(rows) + "</div>")
    return (f"<details class='more openp' id='openprac'><summary>Open practice picks · {len(op):,}</summary>"
            "<p class='muted'>Practice-only picks still to play, by kind. Logged and graded at 1 share; nothing to "
            "buy. Up or down is how far Kalshi's price has moved since the pick was logged.</p>"
            + "".join(parts) + "</details>")


def render_waiting(g, cfg, today):
    """The practice picks that haven't finished: ahead or behind right now, and when each is decided."""
    rows = g.get("waiting") or []
    if not rows:
        return ""
    mine = g.get("mine") or {}
    ahead = behind = unpriced = over = 0
    total = 0.0
    by_day = defaultdict(int)
    lines = []
    for p in rows:
        gain, now = _waiting_now(p, cfg)
        d, word = _settle_word(p, today)
        if _waiting_over(p, today):
            over += 1
            state = "<span class='pill psold'>Over, waiting for Kalshi</span>"
            d_ = describe(p, _stations(cfg))
            lines.append(f"<div class='betrow'><div class='bl'><div class='bh'>{E(d_['title'])}</div>"
                         f"<div class='mini'>Bet {p['side'].upper()} · {E(nice_day(p['market_date']))} · over, "
                         "Kalshi settles it next</div></div>"
                         f"<div class='br'>{state}</div></div>")
            continue
        by_day[word if d is not None and (d - today).days <= 1 else "later"] += 1
        if gain is None and now is None:
            unpriced += 1
            state = "<span class='pill psold'>No price</span>"
        elif gain is None:
            state = ("<span class='pill pwon'>Won, counting soon</span>" if now >= 0.5
                     else "<span class='pill plost'>Lost, counting soon</span>")
        else:
            total += gain
            if gain >= 0:
                ahead += 1
            else:
                behind += 1
            state = (f"<b class='{'won' if gain >= 0 else 'lost'}'>{'Up' if gain >= 0 else 'Down'} "
                     f"{_money(gain)[1:]}</b><br>"
                     f"<span class='mini'>{_c(p['price'])} → {_c(now)}</span>")
        d_ = describe(p, _stations(cfg))
        you = " <span class='mine'>✓ You bet this</span>" if (mine.get((p["ticker"], p["side"])) or {}).get("open") else ""
        lines.append(f"<div class='betrow'><div class='bl'><div class='bh'>{E(d_['title'])}</div>"
                     f"<div class='mini'>Bet {p['side'].upper()} · decided {E(word)}</div>{you}</div>"
                     f"<div class='br'>{state}</div></div>")
    held = sum(1 for p in rows if (mine.get((p["ticker"], p["side"])) or {}).get("open"))
    soon = [f"{by_day[w]} {'decide ' if w in ('today', 'tomorrow') else ''}{w}"
            for w in ("any time now", "today", "tomorrow") if by_day.get(w)]
    still = len(rows) - over
    out = [f"<h3>The {len(rows)} still waiting</h3>"]
    if still:
        out.append(f"<p class='plain'>Of the {still} still to play, right now <b>{ahead}</b> look ahead and "
                   f"<b>{behind}</b> look behind"
                   + (f" ({unpriced} have no price yet)" if unpriced else "")
                   + f": since the app logged them, Kalshi's prices have moved <b class='{_gl(total)}'>"
                   f"{'up' if total >= 0 else 'down'} {_money(total)[1:]}</b> in total at 1 share each. That's only "
                   "a sign; each pick still pays all or nothing at the end.</p>")
    if over or soon:
        bits = ([f"{over} {'is' if over == 1 else 'are'} over and waiting for Kalshi to settle "
                 f"{'it' if over == 1 else 'them'}"] if over else []) + soon
        out.append(f"<p class='muted'>Results due: {', '.join(bits)}"
                   + (f", {by_day['later']} later" if by_day.get("later") else "") + ".</p>")
    if held:
        out.append(f"<p class='muted'>You have real money on {held} of them.</p>")
    # Dec 16 (her ask: no "See all" inside a fold): the whole list sits in the Still waiting section.
    out.append(f"<div class='wlist'>{''.join(lines)}</div>"
               "<p class='muted'>Up or down is how far Kalshi's price has moved since the pick was logged, "
               "for 1 share, before fees. It can swing a lot before the result. A market nobody is quoting "
               "has no price, so it isn't counted.</p>")
    return "".join(out)


def render_vs_kalshi(g):
    """Is each kind of pick beating Kalshi's own prices? Plain and honest."""
    vm = g.get("vs_market") or {}
    if not vm:
        return ""
    h = ["<h3 id='vs-kalshi'>Is it beating Kalshi? All-time, app picks</h3><div class='split'>"]
    order = ["props", "points_yes", "sports", "weather", "combo"]
    for cat in sorted(vm, key=lambda c: order.index(c) if c in order else 9):
        d = vm[cat]
        bits = []
        if d.get("n"):
            bits.append(f"won {d['win_rate']:.0%} of {d['n']:,} when Kalshi's price said {d['kalshi_said']:.0%}")
        if d.get("moves_n"):
            mv = d["move_cents"]
            bits.append("price hasn't moved after picks so far" if round(mv or 0, 1) == 0
                        else f"price moved {_sc(mv)} after picks")
        bad = d["verdict"].startswith("Not beating")
        good = d["verdict"].startswith("Beating")
        cls = "lost" if bad else "won" if good else "muted"
        h.append(f"<div><span>{E(d['name'])}: {E('; '.join(bits) or 'nothing finished yet')}</span>"
                 f"<b class='{cls}'>{E(d['verdict'])}</b></div>")
    h.append("</div><p class='muted'>Beating Kalshi means winning more often than Kalshi's price said, "
             "or Kalshi's price moving toward the pick after it was made. Under about 100 finished "
             "picks, luck can swamp either way. Player props and Games lump every kind together, and NBA "
             "points Yes also has its own row. The tag on each pick goes by its own kind over the last 3 "
             "weeks, shown under Record › Practice › Kinds on Bet now.</p>")
    return "".join(h)


def closing_verdict(d, enough=25):
    """Plain words for one kind of prop pick's closing price check."""
    if d["n"] < enough:
        return "Too few yet", "muted"
    if d["cents"] >= 1 and d["beat"] / d["n"] >= 0.5:
        return "Price moves its way", "won"
    if d["cents"] <= -1:
        return "Price moves against it", "lost"
    return "No clear edge", "muted"


def render_closing(g):
    """Player props by kind: did Kalshi's price move toward the pick before the game?"""
    cg = g.get("closing") or {}
    if not cg:
        return ""
    order = ["book", "alt", "stretched", "recent", "other"]
    h = ["<h3 id='closing'>Closing price check</h3><p class='sub'>Player props by how they were priced. "
         "For each pick, Kalshi's price on the pick's side the last time the app looked before the game "
         "started, next to the price when it was picked. Pros grade themselves this way because it shows "
         "up in a few dozen picks, long before wins and losses settle down.</p><div class='split'>"]
    for k in sorted(cg, key=lambda k: order.index(k) if k in order else 9):
        d = cg[k]
        verdict, cls = closing_verdict(d)
        h.append(f"<div><span><b>{E(d['name'])}</b><br><span class='muted'>beat the close {d['beat']:,} of "
                 f"{d['n']:,}, {_move_words(d['cents'])}</span></span><b class='{cls}'>{E(verdict)}</b></div>")
    h.append("</div><p class='muted'>The app checks at each update (hourly, every half hour 7 to 11 PM ET), so its last look can be up to an hour "
             "before the start. About 25 picks of a kind before this means much.</p>")
    return "".join(h)


def kind_verdict(kind, n, pnl, cfg, enough=100):
    """One plain line per kind of pick: is it working?"""
    if kind in hidden_kinds(cfg) or kind.split("-")[0] in hidden_kinds(cfg):
        return "Hidden, still tracked", "muted"
    if n < enough // 2:
        return "Too early to tell", "muted"
    if (pnl or 0) > 0:
        return ("Ahead so far" if n >= enough else "Ahead so far, not proven"), "won"
    return "Behind so far", "lost"


def _series_label(series, cfg):
    """'NBA points' for KXNBAPTS, from the props leagues in the settings."""
    for lg in ((cfg.get("props") or {}).get("leagues") or []):
        stat = (lg.get("kalshi_series") or {}).get(series)
        if stat:
            return f"{lg.get('name', '')} {stat}".strip()
    return series


def kind_shares(cfg, category, series, side, weak=False):
    """Shares a full pick of this kind gets on Bet now, read from order_plan so Record and the
    pick cards can't disagree: (n, exact). exact is False when a warning on the pick (a thin
    market, a big gap) can lower it to 1, so Record says "up to"."""
    r = {"category": category, "ticker": f"{series}-X", "side": side, "price": 0.8, "ev_cents": 10}
    n = order_plan(r, cfg, "pick", weak, False)[0]
    thin_n = order_plan(r, cfg, "pick", weak, True)[0]
    return n, n == thin_n


def shares_words(n, exact):
    return f"{'' if exact or n == 1 else 'up to '}{n} share{'' if n == 1 else 's'}"



def _record_row(name, w, n, pnl, verdict, pill_cls, rec=None):
    recent = (f" · last 3 weeks {_sc(rec['avg_cents'])} a share over {rec['n']:,}"
              if rec and rec.get("n") else "")
    return (f"<div class='vrow'><span class='prm'><span class='prt'>{E(name)}</span>"
            f"<span class='prsub'>won {w} of {n}, practice {_money(pnl or 0)}{E(recent)}</span></span>"
            f"<span class='vp {pill_cls}'>{E(verdict)}</span></div>")


RECORD_MIN_ROW = 15   # a market with fewer finished picks folds into "Other No props" / "Other games"


def _split_rows(g, cfg, k):
    """Dec 14 (her question: why one row for all No props?): Record rows for No player props
    and games, one per market (NBA threes No, NFL rushing yards No...), with the same status the
    pick cards use: Practice only, Behind or On Bet now with its shares. Markets with
    under RECORD_MIN_ROW finished picks fold into one Other row.
    Returns [(name, won, n, pnl, verdict, pill class, last-3-weeks record, kind key)]."""
    from .learning import kind_name
    cat, side = ("props", "no") if k == "props-no" else ("sports", None)
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    acc = {}
    for r in g.get("kind_rows") or []:
        if r["category"] != cat or (side and r["side"] != side):
            continue
        series = str(r["ticker"]).split("-")[0]
        a = acc.setdefault(series, [0, 0, 0.0])
        a[0] += r["result"] == "won"
        a[1] += 1
        a[2] += r["pnl_dollars"] or 0
    if not acc:
        return []
    health = g.get("kind_health") or {}
    hidden = k in hidden_kinds(cfg) or cat in hidden_kinds(cfg)
    out, other = [], [0, 0, 0.0]
    for series, (w, n, pnl) in sorted(acc.items(), key=lambda kv: -kv[1][1]):
        if n < RECORD_MIN_ROW:
            other = [other[0] + w, other[1] + n, other[2] + pnl]
            continue
        hk = f"props|{series}|no" if cat == "props" else f"sports|{series}"
        rec = health.get(hk)
        weak = bool(rec and rec.get("behind"))
        name = kind_name(hk)
        if hidden:
            verdict, cls = "Hidden, still tracked", "muted"
        elif cat == "props" and series in (po.get("no_series") or ()):
            verdict, cls = "Practice only", "muted"
        elif weak:
            verdict, cls = f"Behind, {shares_words(*kind_shares(cfg, cat, series, side or 'yes', True))}", "lost"
        else:
            sw = shares_words(*kind_shares(cfg, cat, series, side or "yes"))
            cap = (po.get("no_series_from_cents") or {}).get(series) if cat == "props" else None
            verdict = f"Under {int(cap)}¢ only, {sw}" if cap else f"On Bet now, {sw}"
            cls = "won"
        out.append((name, w, n, round(pnl, 2), verdict, cls, rec, hk))
    if other[1]:
        out.append(("Other No props" if cat == "props" else "Other games", other[0], other[1],
                    round(other[2], 2), "Too few to judge", "muted", None,
                    "props|OTHER|no" if cat == "props" else "sports|OTHER"))
    return out




def render_cut_practice(g, cfg):
    """Record: the picks the sportsbooks' own far-line prices cut, tracked as practice. Each
    kind shows its win rate next to the rate it needs to break even (price plus fee), because
    wins alone look good on bets that cost 85 to 90 cents."""
    pc = (cfg.get("picks") or {}).get("cut_practice") or {}
    if not pc.get("enabled"):
        return ""
    cut, back = g.get("cut") or {}, g.get("cut_back") or {}
    need, days = int(pc.get("min_picks", 30)), int(pc.get("min_days", 14))
    out = ["<div class='lbl'>Cut picks, practice only</div><div class='card'>",
           "<p class='plain'>Since Nov 30 the app uses the sportsbooks' own prices for far lines, which cut "
           "the No picks it used to make by stretching their main line. Those aren't on Bet now. The app "
           "still logs each one at the price you'd have paid, 1 share, and grades it after Kalshi's fee. "
           f"Your rule: a kind could come back once it has {need}+ finished picks over {days} days, wins more "
           "often than it needs to break even, and is ahead after fees. It goes back only when you say so.</p>"]
    rows = sorted(cut.items(), key=lambda kv: (-kv[1]["n"], kv[1]["name"]))
    if not any(d["n"] for _, d in rows):
        waiting = sum(d["open"] for _, d in rows)
        out.append(f"<p class='plain'>Nothing finished yet. {waiting} waiting.</p></div>"
                   if waiting else "<p class='plain'>Nothing logged yet.</p></div>")
        return "".join(out)
    out.append("<div class='list'>")
    for k, d in rows:
        if not d["n"]:
            continue
        span = _day_span(d)
        tag = _label_pill(_test_label(d["n"], span, d["pnl"], back=k in back))
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(d['name'])} {E(k[1].title())}</span>"
                   f"<span class='prsub'>Won {d['won']:,} of {d['n']:,} ({d['win_rate'] * 100:.0f}%) · needs "
                   f"{d['break_even'] * 100:.0f}% to break even · {span} day{'s' if span != 1 else ''}"
                   + (f" · {d['open']} waiting" if d["open"] else "") + "</span></span>"
                   f"<span class='prr'>{tag}<span class='prsub'><b class='{_gl(d['pnl'])}'>{_money(d['pnl'])}</b> total</span></span></div>")
    out.append("</div></div>")
    return "".join(out)


def _day_span(d):
    """Days from d["first"] to d["last"], counting both; 1 when either is missing. Dec 3: a
    safer line logged with no market date crashed every update from 3:31 AM to past noon ET."""
    try:
        return (date.fromisoformat(str(d["last"])[:10]) - date.fromisoformat(str(d["first"])[:10])).days + 1
    except (TypeError, ValueError, KeyError):
        return 1


def render_waiting_practice(g, cfg):
    """Record: the waiting-order test (waiting_practice.py). Each prop pick is also tried as an
    order a couple of cents under the price, left until the game starts."""
    wc = ((cfg.get("picks") or {}).get("waiting_practice")) or {}
    if not wc.get("enabled"):
        return ""
    under = int(wc.get("under_cents", 2))
    d = g.get("waitp") or {}
    out = ["<div class='lbl'>Waiting orders, practice only</div><div class='card'>",
           f"<p class='plain'>Since Dec 7, each player prop pick is also tried as an order {under}¢ under "
           "Kalshi's price, left until the game starts. Kalshi's trade history shows whether it would have "
           "filled. Nobody can see where an order sits in line, so there are two counts: <b>Any trade</b> "
           "counts it filled if anything traded at its price, and <b>Traded through</b> only if a trade went "
           "1¢ past it, which would have reached it for sure. Each is compared with buying those same picks "
           "at the price, 1 share each. Buying at the price pays Kalshi's fee; a waiting order pays none on "
           "player props, since Kalshi charges no fee on a posted order there. " + _verdict_words("waiting", g) + "</p>"]
    n = d.get("n") or 0
    if not n:
        waiting = d.get("open") or 0
        out.append(f"<p class='plain'>Nothing finished yet. {waiting} waiting.</p></div>"
                   if waiting else "<p class='plain'>Nothing logged yet.</p></div>")
        return "".join(out)
    out.append("<div class='list'>")
    out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Buy at the price</span>"
               f"<span class='prsub'>All {n:,}: won {d['now_won']:,}</span></span>"
               f"<span class='prr'><b class='{'won' if d['now_pnl'] >= 0 else 'lost'}'>{_money(d['now_pnl'])}</b>"
               "<span class='prsub'>total</span></span></div>")
    for key, name in (("any", "Any trade"), ("through", "Traded through")):
        x = d[key]
        f = x["filled"]
        sub = (f"Filled {f:,} of {n:,}, won {x['won']:,}. Same picks bought at the price: {_money(x['now_pnl'])}"
               if f else f"Filled 0 of {n:,}")
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Waiting order, {name.lower()}</span>"
                   f"<span class='prsub'>{E(sub)}</span></span>"
                   f"<span class='prr'><b class='{'won' if x['pnl'] >= 0 else 'lost'}'>{_money(x['pnl'])}</b>"
                   "<span class='prsub'>total</span></span></div>")
    span = _day_span(d)
    out.append(f"</div><p class='muted'>{n:,} finished pick{'s' if n != 1 else ''} over {span} "
               f"day{'s' if span != 1 else ''}" + (f" · {d['open']} waiting" if d.get("open") else "")
               + ".</p></div>")
    return "".join(out)


def render_exec_test(g, cfg):
    """Record: Dec 28 (her yes), the one execution test. Every Bet now pick saved under the frozen rule
    set is tried two ways at 1 share, once, when it first shows: buy now at Kalshi's price with the
    fee, or post 2¢ lower and wait until the game starts. Practice only; nothing is placed."""
    from .exec_test import settings as exec_settings
    ec = exec_settings(cfg)
    if not ec.get("enabled"):
        return ""
    under = int(ec.get("post_under_cents", 2))
    x = g.get("exect") or {}
    n = int(x.get("n") or 0)
    def line(t):
        return f"<p class='plain'>{E(t)}</p>"
    out = [f"<div class='lbl'>Buy now vs post {under}¢ lower, practice only</div><div class='card'>",
           f"<p class='plain'>Every Bet now pick, saved once when it first shows. Buy now: 1 share at Kalshi's "
           f"price, with the fee. Post {under}¢ lower: an order {under}¢ under that price, left until the game "
           "starts; it counts as filled only when Kalshi's trades went past it before the start. A posted "
           "order pays Kalshi's fee for posted orders, which is none on player props. Void picks are left "
           f"out. Verdict Jan 17, at the end of the 3-week rule freeze. Practice only; nothing is placed.</p>"]
    if not n:
        out.append(line("Buy now: 1 share at Kalshi's price, with the fee · none finished yet"))
        out.append(line(f"Post {under}¢ lower: filled only when trades went past it before the start · none finished yet"))
        out.append(line("Missed winners (posted, never filled, pick won) · none yet"))
        out.append(f"<p class='muted'>{int(x.get('enrolled') or 0):,} in the test"
                   + (f", {int(x.get('open') or 0):,} waiting for their games" if x.get("open") else "") + ".</p></div>")
        return "".join(out)
    out.append("<div class='list'>")
    out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Buy now</span>"
               f"<span class='prsub'>{n:,} finished, won {int(x['won']):,}</span></span>"
               f"<span class='prr'><b class='{_gl(x['way1'])}'>{_money(x['way1'])}</b><span class='prsub'>after fees</span></span></div>")
    out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Post {under}¢ lower</span>"
               f"<span class='prsub'>Filled {int(x['filled']):,} of {n:,} (trades touched {int(x['touched']):,})</span></span>"
               f"<span class='prr'><b class='{_gl(x['way2'])}'>{_money(x['way2'])}</b><span class='prsub'>after fees</span></span></div>")
    out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Missed winners</span>"
               f"<span class='prsub'>Posted, never filled, pick won</span></span>"
               f"<span class='prr'><b>{int(x['missed']):,}</b></span></div>")
    for k, v in sorted((x.get("kinds") or {}).items(), key=lambda kv: -kv[1]["n"]):
        if v["n"] >= 30:
            out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(k)}</span>"
                       f"<span class='prsub'>{v['n']:,} finished · buy now {_money(v['way1'])} · post {under}¢ lower "
                       f"{_money(v['way2'])}, filled {v['filled']:,}</span></span></div>")
    out.append("</div>" + (f"<p class='muted'>{int(x.get('open') or 0):,} more waiting for their games.</p>"
                           if x.get("open") else "") + "</div>")
    return "".join(out)


def _hourly_band_rows(bands, won_word):
    rows = []
    for (lo, hi), b in sorted((bands or {}).items()):
        name = f"Yes {round(lo * 100)} to {round(min(hi, 1) * 100)}¢"
        fav = "buy Yes" if lo >= 0.5 else ("buy No" if hi <= 0.5 else "buy the side over 50¢")
        sub = (f"won {b['won']:,} of {b['n']:,}" if won_word else f"{b['n']:,} finished") + \
              f" · {_sc_even(b['pnl'] / b['n'] * 100, 'a share')}"
        rows.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(name)}, {E(fav)}</span>"
                    f"<span class='prsub'>{E(sub)}</span></span>"
                    f"<span class='prr'><b class='{_gl(b['pnl'])}'>{_money(b['pnl'])}</b>"
                    "<span class='prsub'>total</span></span></div>")
    return "".join(rows)


def _hourly_gap_rows(live):
    """Dec 23 (her "Yes do 1234"): the real-price rows split by the gap between Kalshi's price to
    buy and price to sell when the hour was logged, each judged on its own at Jan 4. Through Dec 22,
    hours with a gap of 2¢ or less were about even after fees; 3¢ or more lost."""
    gaps = live.get("gaps") or {}
    rows = []
    for key, name in (("tight", "Buy-sell gap 2¢ or less"), ("wide", "Buy-sell gap 3¢ or more")):
        b = gaps.get(key) or {}
        n = int(b.get("n") or 0)
        sub = (f"won {b['won']:,} of {n:,} · {_sc_even(b['pnl'] / n * 100, 'a share')}" if n else "none finished yet")
        pill = _label_pill(_test_label(n, _day_span(b) if n else 0, b.get("pnl"), need=HOURLY_DAYS))
        money = (f"<span class='prr'><b class='{_gl(b['pnl'])}'>{_money(b['pnl'])}</b><span class='prsub'>total</span></span>"
                 if n else "")
        rows.append(f"<div class='vrow'><span class='prm'><span class='khead'><span class='prt'>{E(name)}</span>{pill}</span>"
                    f"<span class='prsub'>{E(sub)}</span></span>{money}</div>")
    return ("<h3>By the gap between Kalshi's buy and sell price</h3><div class='list'>" + "".join(rows) + "</div>"
            "<p class='muted'>The same hours, split by that gap when each was logged. Each side gets its own verdict on Jan 4.</p>")


HOURLY_DAYS = 15   # Dec 21 (her "4) yes"): the real-price hourly rows are judged at 2 weeks, Dec 21 to Jan 4


def render_hourly_practice(g, cfg):
    """Record: the hourly weather test (hourly_practice.py). Dec 21 (her "Build Record"): the
    real-price rows first (each hour logged once at Kalshi's ask in the hour before it closes),
    then the old trade-history rows, kept apart and unchanged. Practice only."""
    hc = ((cfg.get("picks") or {}).get("hourly_practice")) or {}
    if not hc.get("enabled"):
        return ""
    over = int(hc.get("over_cents", 1))
    d = g.get("hourlyp") or {}
    live = g.get("hourly_live") or {}
    n_live = int(live.get("n") or 0)
    out = ["<div class='lbl'>Hourly weather, practice only</div><div class='card'>",
           "<p class='muted'>Buys the favored side of each hourly band, 1 share, after the fee. "
           "Miami, NYC, Chicago, LA. Never bet.</p>",
           f"<div class='vrow'><span class='prm'><span class='prt'>At the price you'd pay, since {_short_day(HOURLY_LIVE_SINCE)}</span>"
           f"<span class='prsub'>Each hour logged once at Kalshi's price to buy, in the hour before it "
           f"closes. {E(_verdict_words('hourly', g))}</span></span>{_label_pill(_test_label(n_live, _day_span(live) if n_live else 0, live.get('pnl'), need=HOURLY_DAYS))}</div>"]
    if n_live:
        out.append("<div class='list'>" + _hourly_band_rows(live.get("bands"), True) + "</div>")
        out.append(f"<p class='muted'><b class='{_gl(live['pnl'])}'>{n_live:,} finished · {_money(live['pnl'])} total</b>"
                   + (f" · {live['open']:,} waiting" if live.get("open") else "") + "</p>")
        out.append(_hourly_gap_rows(live))
    else:
        out.append("<p class='muted'>" + (f"{live['open']:,} logged, none finished yet." if live.get("open")
                                         else "None logged yet. The first hours show after the next update.") + "</p>")
    n = d.get("n") or 0
    out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Old way: {over}¢ over the last trade"
               + (f" · {_short_day(d['first'])} to {_short_day(d['last'])}" if n and d.get("first") else "")
               + "</span><span class='prsub'>Priced after the hour, from past trades. Kept as it was.</span></span></div>")
    if n:
        out.append("<div class='list'>" + _hourly_band_rows(d.get("bands"), False) + "</div>")
        out.append(f"<p class='muted'><b class='{_gl(d['pnl'])}'>{n:,} finished · {_money(d['pnl'])} total · "
                   f"{E(_sc_even(d['pnl'] / n * 100, 'a share'))}</b>"
                   + (f" · {d['untraded']:,} had no trade before the cutoff" if d.get("untraded") else "") + "</p>")
    else:
        out.append("<p class='muted'>Nothing finished yet.</p>")
    out.append("</div>")
    return "".join(out)


def _short_day(day):
    try:
        t = date.fromisoformat(str(day)[:10])
    except ValueError:
        return str(day)
    return f"{t.strftime('%b')} {t.day}"


def render_wx_practice(g, cfg):
    """Record: new weather sources (wx_practice.py), practice only: the NWS forecast range,
    Polymarket's price, and Phoenix and Dallas, each next to Kalshi's ask at 8 AM and noon."""
    st = ((cfg.get("picks") or {}).get("weather_sources_practice")) or {}
    if not st.get("enabled"):
        return ""
    edge = int(st.get("min_edge_cents", 5))
    d = g.get("wxp") or {}
    out = ["<div class='lbl'>New weather sources, practice only</div><div class='card'>",
           "<p class='plain'>Started Dec 15. At 8 AM and noon ET the app saves each high-temperature bracket's "
           "price on Kalshi next to two other sources: the National Weather Service's forecast range and "
           "Polymarket's price for the same bracket. Phoenix and Dallas are tracked too, with the NWS range. "
           f"A practice pick is wherever a source beats Kalshi's price by {edge}¢ or more after the fee, "
           "1 share, the better side. \"Kalshi favorite\" rows show what buying the most likely bracket at "
           "that hour made, so you can see whether 8 AM or noon is the better time. Nothing is ever bet. "
           + _verdict_words("wx", g) + "</p>"]
    groups = d.get("groups") or {}
    if not groups:
        saved = d.get("saved") or 0
        out.append(f"<p class='plain'>{saved} brackets saved, none graded yet.</p></div>" if saved
                   else "<p class='plain'>Nothing saved yet. The first prices are saved after 8 AM.</p></div>")
        return "".join(out)
    out.append("<div class='list'>")
    for (label, hour), b in sorted(groups.items(), key=lambda kv: (kv[0][0].startswith("Kalshi"), kv[0])):
        when = "8 AM" if hour == 8 else ("noon" if hour == 12 else f"{hour}:00")
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)} · {when}</span>"
                   f"<span class='prsub'>Won {b['won']:,} of {b['n']:,} · {_sc_even(b['pnl'] / b['n'] * 100, 'a share')}</span></span>"
                   f"<span class='prr'><b class='{'won' if b['pnl'] >= 0 else 'lost'}'>{_money(b['pnl'])}</b>"
                   "<span class='prsub'>total</span></span></div>")
    out.append(f"</div><p class='muted'>Over {d.get('days') or 0} day{'s' if d.get('days') != 1 else ''}"
               + (f" · {d['waiting']} practice picks waiting on today's high" if d.get("waiting") else "")
               + ".</p></div>")
    return "".join(out)


def render_safer_practice(g, cfg):
    """Record: the safer-line test. Each No prop pick is also logged at the next safer line on
    the same player and stat, 1 share each after the fee, so the two can be compared."""
    if not ((cfg.get("picks") or {}).get("safer_practice") or {}).get("enabled"):
        return ""
    d = g.get("safer") or {}
    out = ["<div class='lbl'>Safer line test, practice only</div><div class='card'>",
           "<p class='plain'>Since Dec 2, each No player prop pick is also logged at the next safer line on "
           "the same player and stat (No on 5+ threes next to a No on 3+), at the price you'd have paid, "
           "1 share each, graded after Kalshi's fee. The safer line wins more often but pays less, so the "
           "money line is what tells you which is better. " + _verdict_words("safer", g) + "</p>"]
    n = d.get("n") or 0
    if not n:
        waiting = d.get("open") or 0
        out.append(f"<p class='plain'>Nothing finished yet. {waiting} waiting.</p></div>"
                   if waiting else "<p class='plain'>Nothing logged yet.</p></div>")
        return "".join(out)
    span = _day_span(d)
    out.append("<div class='list'>")
    for name, won, pnl in (("App's line", d["pick_won"], d["pick_pnl"]),
                           ("Next safer line", d["safer_won"], d["safer_pnl"])):
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{name}</span>"
                   f"<span class='prsub'>Won {won:,} of {n:,} ({won / n * 100:.0f}%)</span></span>"
                   f"<span class='prr'><b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b>"
                   "<span class='prsub'>total</span></span></div>")
    out.append(f"</div><p class='muted'>{n:,} finished pair{'s' if n != 1 else ''} over {span} "
               f"day{'s' if span != 1 else ''}" + (f" · {d['open']} waiting" if d.get("open") else "")
               + ".</p></div>")
    return "".join(out)


def _per_dollar(pnl, cost):
    """Gain or loss per $1 bet, in cents, as text: "+3¢ per $1"."""
    if not cost:
        return ""
    c = pnl / cost * 100
    return f"{'+' if c >= 0 else '−'}{abs(c):.0f}¢ per $1"


def render_sure5_practice(g, cfg):
    """Record: the "five sure things" practice combo (sure5.py), one a day, next to the same
    five legs bought as single bets, plus today's combo when there is one."""
    if not (((cfg.get("combos") or {}).get("sure5")) or {}).get("enabled"):
        return ""
    d = g.get("sure5") or {}
    out = ["<div class='lbl'>Five sure things combo, practice only</div><div class='card'>",
           "<p class='plain'>Since Dec 5, once a day after 4 PM ET the app logs one 5-leg combo: the five "
           "bets it rates at least 90% likely (Kalshi 85 to 97¢), each from a different game. All five have "
           "to win. Its price is the legs' prices multiplied together, which is the best case, since a real "
           "Kalshi combo usually costs more. The same five legs are also graded as five single bets. "
           "1 share, after Kalshi's fee. Not on Bet now. " + _verdict_words("sure5", g) + "</p>"]
    t = d.get("today")
    if t and t.get("legs"):
        price = t.get("price") or 0
        out.append("<div class='list'>")
        for l in t["legs"]:
            try:
                title = describe(l, _stations(cfg))["title"] or l.get("label") or l.get("ticker")
            except Exception:
                title = l.get("label") or l.get("ticker") or ""
            side = "" if l.get("category") == "sports" else f" · {str(l.get('side') or '').upper()}"
            out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(str(title))}{side}</span>"
                       f"<span class='prsub'>App {float(l.get('prob') or 0) * 100:.0f}%</span></span>"
                       f"<span class='prr'><b>{float(l.get('price') or 0) * 100:.0f}¢</b></span></div>")
        res = t.get("result")
        status = ("All five won" if res == "won" else "A leg lost" if res == "lost" else "Waiting")
        out.append(f"</div><p class='muted'>Today's combo: {price * 100:.0f}¢ for all five together, "
                   f"pays $1 if all five win. {status}. Only worth buying if Kalshi's combo price is "
                   f"{price * 100:.0f}¢ or less.</p>")
    n = d.get("n") or 0
    if not n:
        waiting = d.get("open") or 0
        if not t:
            out.append(f"<p class='plain'>Nothing finished yet. {waiting} waiting.</p>"
                       if waiting else "<p class='plain'>Nothing logged yet.</p>")
        out.append("</div>")
        return "".join(out)
    won, pnl = d.get("won") or 0, d.get("pnl") or 0
    sn, spnl = d.get("singles_n") or 0, d.get("singles_pnl") or 0
    out.append("<div class='list'>")
    out.append(f"<div class='vrow'><span class='prm'><span class='prt'>As one combo</span>"
               f"<span class='prsub'>All five won on {won:,} of {n:,} day{'s' if n != 1 else ''}</span></span>"
               f"<span class='prr'><b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b>"
               f"<span class='prsub'>{_per_dollar(pnl, d.get('cost') or 0)}</span></span></div>")
    if sn:
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>Same legs as 5 single bets</span>"
                   f"<span class='prsub'>{sn} day{'s' if sn != 1 else ''} finished</span></span>"
                   f"<span class='prr'><b class='{'won' if spnl >= 0 else 'lost'}'>{_money(spnl)}</b>"
                   f"<span class='prsub'>{_per_dollar(spnl, d.get('singles_cost') or 0)}</span></span></div>")
    out.append("</div>" + (f"<p class='muted'>{d['open']} waiting.</p>" if d.get("open") else "") + "</div>")
    return "".join(out)


def render_pinnacle_practice(g, cfg):
    """Record: game winners where Pinnacle's price beat Kalshi's, tracked as practice, by league,
    with the win rate next to the rate needed to break even (price plus fee)."""
    from .pinnacle import days_tracked
    pc = (cfg.get("sports") or {}).get("pinnacle") or {}
    if not pc.get("enabled"):
        return ""
    pin = g.get("pinnacle") or {}
    bar = float(pc.get("min_ev_cents", 2))
    out = ["<div class='lbl'>Pinnacle check, practice only</div><div class='card'>",
           "<p class='plain'>Since Nov 30 the app also reads Pinnacle's game odds, the sportsbook bettors "
           f"treat as the sharpest. When Pinnacle's chance beats Kalshi's price by {bar:g}¢ or more after "
           "the fee, the app logs that game once at the price you'd have paid, 1 share, and grades it. "
           "These aren't on Bet now. " + _verdict_words("pinnacle", g) + "</p>"]
    rows = sorted(pin.items(), key=lambda kv: (-kv[1]["n"], kv[0]))
    if not any(d["n"] for _, d in rows):
        waiting = sum(d["open"] for _, d in rows)
        out.append(f"<p class='plain'>Nothing finished yet. {waiting} waiting.</p></div>"
                   if waiting else "<p class='plain'>Nothing logged yet.</p></div>")
        return "".join(out)
    out.append("<div class='list'>")
    for lg, d in rows:
        if not d["n"]:
            continue
        span = days_tracked(d)
        tag = _label_pill(_test_label(d["n"], span, d["pnl"]))
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(lg)}</span>"
                   f"<span class='prsub'>Won {d['won']:,} of {d['n']:,} ({d['win_rate'] * 100:.0f}%) · needs "
                   f"{d['break_even'] * 100:.0f}% to break even · {span} day{'s' if span != 1 else ''}"
                   + (f" · {d['open']} waiting" if d["open"] else "") + "</span></span>"
                   f"<span class='prr'>{tag}<span class='prsub'><b class='{_gl(d['pnl'])}'>{_money(d['pnl'])}</b> total</span></span></div>")
    out.append("</div></div>")
    return "".join(out)


def render_ingame_practice(g, cfg):
    """Record (Dec 14, on her yes): the Game day "Chance now" saved during live games next to
    Kalshi's price, graded once Kalshi settles. Practice only; changes nothing on Bet now."""
    d = g.get("ingame") or {}
    out = ["<div class='lbl'>In-game chances, practice only</div><div class='card'>",
           "<p class='plain'>While a game you bet or an app pick is live, each update saves the app's "
           "chance from the score, the clock and the player's pace (the Chance now on Game day), next to "
           "Kalshi's price at that moment. Once Kalshi settles it, the first moment the app's chance was at "
           "least 5 points above the cost of a share, fee included, is graded at 1 share. Game winners have "
           "been saved since Dec 14. Player stats on app picks were missed until a Dec 18 fix, and player stats "
           "had no Kalshi price saved with them before then, so grading waits until about Jan 8, 3 weeks of "
           "player stats. It doesn't change Bet now.</p>"]
    if not d.get("snaps"):
        out.append("<p class='muted'>Nothing saved yet: it starts with the next live game.</p></div>")
        return "".join(out)
    out.append(f"<p class='muted'>{_pl(d['markets'], 'market')} checked {_pl(d['snaps'], 'time')} so far"
               + (f"; {_pl(d['n'], 'had', 'had')} a moment worth grading" if d.get("n") else "")
               + f". {d['open']} not settled yet.</p>")
    if d.get("n"):
        out.append("<div class='nums'>")
        names = {"prop": "Player stats", "winner": "Game winners"}
        for k, x in sorted((d.get("by_kind") or {}).items()):
            if x["n"]:
                out.append(f"<div><span>{E(names.get(k, k))}<small>won {x['w']:,} of {x['n']:,} graded at 1 share</small></span>"
                           f"{_prac_money(x['pnl'])}</div>")
        out.append(f"<div><span><b>All</b><small>won {d['w']:,} of {d['n']:,} graded</small></span>"
                   f"{_prac_money(d['pnl'])}</div></div>")
    if d.get("waiting"):
        out.append(f"<p class='muted'>{d['waiting']} more would have been bought and are waiting to settle.</p>")
    if d.get("bands"):
        out.append("<h3>Did the chances come true?</h3><div class='split'>")
        for b in d["bands"]:
            out.append(f"<div><span>App said {b['lo']}-{b['hi']}% ({_pl(b['n'], 'check')}): came true</span>"
                       f"<b>{b['came']:.0%}</b></div>")
        out.append("</div><p class='muted'>Checks in the same game count more than once here, so read it as a "
                   "rough guide until about 100 markets have settled.</p>")
    out.append("</div>")
    return "".join(out)


_LEAGUES = {"KXNBAGAME": "NBA", "KXNCAAMBGAME": "Men's college", "KXNCAAWBGAME": "Women's college"}


def _league_nums(d):
    """NBA / men's / women's college rows and an All row, 1 share after the fee."""
    out = ["<div class='nums'>"]
    for k, x in sorted((d.get("by") or {}).items()):
        if x["n"]:
            out.append(f"<div><span>{E(_LEAGUES.get(k, k))}<small>won {x['won']:,} of {x['n']:,} at 1 share</small></span>"
                       f"{_prac_money(x['pnl'])}</div>")
    out.append(f"<div><span><b>All</b><small>won {d['won']:,} of {d['n']:,} at 1 share</small></span>"
               f"{_prac_money(d['pnl'])}</div></div>")
    return "".join(out)


def render_ingame_half_practice(g, cfg):
    """Record (Dec 19, her yes to the mockup): basketball second halves when ESPN's live chance is
    5+ points above Kalshi's price after the fee. Practice only, 1 share, every live game."""
    from .ingame_half import NAME, settings
    if settings(cfg).get("enabled") is False:
        return ""
    d = g.get("ingame_half") or {}
    how = ("<h3>How it's measured</h3><p class='plain'>During every live NBA, men's and women's college basketball "
           "game, once the second half starts (3rd quarter for the NBA and women's college, 2nd half for men's "
           "college, overtime too), each update reads ESPN's chance that a team wins, then Kalshi's price for that "
           "team right after. The first time ESPN's chance is at least 5 points above the cost of a share, fee "
           "included, the app logs a 1-share practice bet at that price. It's graded after Kalshi's fee once the "
           "game settles. A look back over Nov 25 to Dec 19 found second halves +$3.90 on 112 games, but that slice "
           "was found after the fact, so this tests it fresh. It doesn't change Bet now.</p>")
    out = [f"<div class='lbl'>{E(NAME)}, practice only</div><div class='card'>"]
    if d.get("logged"):
        out.append(f"<p class='muted'>{_pl(d['logged'], 'pick')} saved since Dec 19. {d['open']:,} not settled yet.</p>")
        if d.get("n"):
            out.append(_league_nums(d))
    out.append(how + "</div>")
    return "".join(out)


def render_college_form_practice(g, cfg):
    """Record (Dec 19, her yes to the mockup): college teams whose last-10 average margin is 5+
    points better than their opponent's, at Kalshi's first price of game day. Practice only."""
    from .college_form import FORM_NAME
    if (((cfg or {}).get("picks") or {}).get("college_form") or {}).get("enabled") is False:
        return ""
    d = g.get("college_form") or {}
    how = ("<h3>How it's measured</h3><p class='plain'>Before each men's and women's college basketball game, the "
           "app compares the two teams' last 10 games: how many points each won or lost by, on average. When a "
           "team's average is at least 5 points better than its opponent's, the app logs a 1-share practice bet on "
           "that team at Kalshi's first price of game day, graded after Kalshi's fee. A look back over this season "
           "through Dec 19 found these +$13.43 on 494 games, while buying every college team at the price lost $9.03 "
           "on 1,423. It doesn't change Bet now.</p>")
    out = [f"<div class='lbl'>{E(FORM_NAME)}, practice only</div><div class='card'>"]
    if d.get("logged"):
        out.append(f"<p class='muted'>{_pl(d['logged'], 'pick')} saved since Dec 20. {d['open']:,} not settled yet.</p>")
        if d.get("n"):
            out.append(_league_nums(d))
    out.append(how + "</div>")
    return "".join(out)


def render_ingame_fav_practice(g, cfg):
    """Record (Dec 17, on her yes): basketball favorites during the game at 86 to 93 cents, the
    kind that did best in her own bets. Practice only, 1 share, every live game."""
    from .ingame_fav import NAME, settings, LO, HI
    if not settings(cfg).get("enabled", True):
        return ""
    d = g.get("ingame_fav") or {}
    lo, hi = round(LO * 100), round(HI * 100)
    out = [f"<div class='lbl'>{E(NAME)}, practice only</div><div class='card'>",
           "<p class='plain'>During every live NBA, men's and women's college basketball game, the first time a "
           f"team's price to win is {lo} to {hi}¢ the app logs a 1-share practice bet on that team at that price. "
           "It's graded after Kalshi's fee once the game settles. This is the kind that did best in your own bets "
           "since Nov 20. It doesn't change Bet now.</p>"]
    if not d.get("logged"):
        out.append("<p class='muted'>Nothing saved yet: it starts with the next live game.</p></div>")
        return "".join(out)
    out.append(f"<p class='muted'>{_pl(d['logged'], 'pick')} saved since Dec 17. {d['open']} not settled yet.</p>")
    if d.get("n"):
        names = {"KXNBAGAME": "NBA", "KXNCAAMBGAME": "Men's college", "KXNCAAWBGAME": "Women's college"}
        out.append("<div class='nums'>")
        for k, x in sorted((d.get("by") or {}).items()):
            if x["n"]:
                out.append(f"<div><span>{E(names.get(k, k))}<small>won {x['won']:,} of {x['n']:,} at 1 share</small></span>"
                           f"{_prac_money(x['pnl'])}</div>")
        out.append(f"<div><span><b>All</b><small>won {d['won']:,} of {d['n']:,} at 1 share</small></span>"
                   f"{_prac_money(d['pnl'])}</div></div>")
    out.append("</div>")
    return "".join(out)


def _count_card(name, intro, d, empty):
    """A practice test that counts a slice of the picks the app already logs (Dec 18): what it
    is, how many are counted so far, and the result at 1 share after Kalshi's fee."""
    out = [f"<div class='lbl'>{E(name)}, practice only</div><div class='card'><p class='plain'>{intro}</p>"]
    if not d.get("logged"):
        out.append(f"<p class='muted'>{E(empty)}</p></div>")
        return "".join(out)
    out.append(f"<p class='muted'>{_pl(d['logged'], 'pick')} counted so far. {d['open']} not settled yet.</p>")
    if d.get("n"):
        out.append(f"<div class='nums'><div><span><b>All</b><small>won {d['won']:,} of {d['n']:,} at 1 share</small></span>"
                   f"{_prac_money(d['pnl'])}</div></div>")
    out.append("</div>")
    return "".join(out)


def render_reb_yes_practice(g, cfg):
    """Record (Dec 18, on her yes): NBA rebounds Yes picks priced 86 to 93 cents, counted fresh
    from the Dec 18 games. Practice only, 1 share, after Kalshi's fee."""
    from .reb_yes import NAME, settings, LO, HI
    if not settings(cfg).get("enabled", True):
        return ""
    lo, hi = round(LO * 100), round(HI * 100)
    return _count_card(NAME, f"NBA rebounds Yes picks priced {lo} to {hi}¢ when they first showed (before the fee), "
                       "counted fresh from the Dec 18 games. Each is graded at 1 share after Kalshi's fee. From Dec 1 to "
                       "Dec 17 this price band was ahead while other rebounds Yes prices were behind; this checks whether "
                       "it holds on new games. Rebounds stay practice only. It doesn't change Bet now.",
                       g.get("reb_yes") or {}, "Nothing counted yet: it starts with the next rebounds Yes pick in that price band.")


def render_threes_one_practice(g, cfg):
    """Record (Dec 18, on her yes): NBA threes Yes picks on the 1+ line only, counted fresh from
    the Dec 18 games. Practice only, 1 share, after Kalshi's fee."""
    from .threes_one import NAME, settings
    if not settings(cfg).get("enabled", True):
        return ""
    return _count_card(NAME, "NBA threes Yes picks on the 1+ line (the player makes at least one three), at any price, "
                       "counted fresh from the Dec 18 games. Each is graded at 1 share after Kalshi's fee. Up to Dec 17 "
                       "the 1+ line was ahead after fees while lines of 2 or more lost; this checks whether the 1+ line "
                       "holds on new games. Threes Yes stays practice only. It doesn't change Bet now.",
                       g.get("threes_one") or {}, "Nothing counted yet: it starts with the next threes Yes pick on the 1+ line.")


def render_polymarket_practice(g, cfg):
    """Record: NBA prop picks grouped by what Polymarket's price said about them, to see
    whether picks Polymarket priced higher than Kalshi win more often. Practice only."""
    from .polymarket import settings, enabled
    if not enabled(cfg):
        return ""
    st = settings(cfg)
    d = g.get("poly") or {}

    def day(s):
        try:
            return date.fromisoformat(str(s)).strftime("%b %-d")
        except ValueError:
            return str(s)
    out = ["<div class='lbl'>Polymarket second opinion, practice only</div><div class='card'>",
           f"<p class='plain'>From {day(st.get('since'))} to {day(st.get('until'))}, when the app shows an NBA "
           "player prop pick, it also looks up Polymarket's price for the same player, stat and line, free and "
           "with no account. Below, the app's own prop picks are split by what Polymarket said, with each "
           "pick's practice result after Kalshi's fee. If picks Polymarket priced higher win clearly more, "
           "it could become a filter. It doesn't change Bet now.</p>"
           # Dec 25 (her yes): extended to Jan 8 and judged on the check close to tip-off, the only
           # split ahead by Dec 25.
           "<p class='plain'>Its verdict on Jan 8 goes by the check close to tip-off: the picks Polymarket "
           "priced higher than Kalshi then, at 1 share after the fee.</p>"]
    late = d.get("_late") or {}
    names = (("higher", "Polymarket higher than Kalshi"), ("lower", "Polymarket the same or lower"),
             ("thin", "On Polymarket but barely trading"), ("none", "Not on Polymarket"))
    if not any(d.get(k, {}).get("n") for k, _ in names):
        waiting = sum(d.get(k, {}).get("open") or 0 for k, _ in names)
        out.append(f"<p class='plain'>Nothing finished yet. {waiting} waiting.</p></div>"
                   if waiting else "<p class='plain'>Nothing logged yet.</p></div>")
        return "".join(out)
    def rows(src, labels):
        out.append("<div class='list'>")
        for k, label in labels:
            x = src.get(k) or {}
            if not (x.get("n") or x.get("open")):
                continue
            pnl = x.get("pnl") or 0
            out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
                       f"<span class='prsub'>Won {(x.get('won') or 0):,} of {(x.get('n') or 0):,}"
                       + (f" · {x['open']} waiting" if x.get("open") else "") + "</span></span>"
                       f"<span class='prr'><b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b></span></div>")
        out.append("</div>")
    out.append("<p class='plain'><b>When the app first showed the pick</b></p>")
    rows(d, names)
    if any((late.get(k) or {}).get("n") or (late.get(k) or {}).get("open") for k, _ in names[:3]):
        out.append(f"<p class='plain'><b>Checked again close to tip-off</b> (the last check in the "
                   f"{int(float(st.get('late_minutes', 120)))} minutes before the game)</p>")
        rows(late, names[:3] + (("none", "Not checked close to tip-off"),))
    out.append("</div>")
    return "".join(out)


NEW_SOURCE_CARDS = (
    ("flow", "Kalshi trade flow", "In the hour before the pick showed, were more shares bought on the pick's side?",
     (("with", "Most buying on the pick's side"), ("against", "Most buying on the other side"),
      ("mixed", "Buying split"), ("quiet", "Hardly any trades"))),
    ("nflverse", "NFL usage trend", "The player's share of snaps or targets over their last 3 games against their season.",
     (("with", "Trend points the pick's way"), ("against", "Trend points the other way"),
      ("steady", "No clear trend"), ("none", "No usage data"))),
)


def render_new_sources_practice(g, cfg):
    """Record: the four outside sources (Dec 15; Novig removed Dec 27), each splitting the app's own picks by what
    it said, with each pick's practice result after Kalshi's fee. Practice only."""
    from .new_sources import settings, enabled
    if not enabled(cfg):
        return ""
    st, d = settings(cfg), g.get("newsrc") or {}

    def day(s):
        try:
            return date.fromisoformat(str(s)).strftime("%b %-d")
        except ValueError:
            return str(s)
    out = ["<div class='lbl'>New sources, practice only</div><div class='card'>",
           f"<p class='plain'>From {day(st.get('since'))} to about {day(st.get('until'))}, four free outside "
           "sources are noted beside the app's own picks. Each splits the picks by what it said, with each pick's "
           "practice result after Kalshi's fee. A source earns a place only if its picks win clearly more over "
           "about 100 finished picks. None of this changes Bet now.</p>"]

    def rows(src, labels):
        out.append("<div class='list'>")
        shown = 0
        for k, label in labels:
            x = src.get(k) or {}
            if not (x.get("n") or x.get("open")):
                continue
            shown += 1
            pnl = x.get("pnl") or 0
            out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
                       f"<span class='prsub'>Won {(x.get('won') or 0):,} of {(x.get('n') or 0):,}"
                       + (f" · {x['open']} waiting" if x.get("open") else "") + "</span></span>"
                       f"<span class='prr'><b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b></span></div>")
        if not shown:
            out.append("<div class='vrow'><span class='prm'><span class='prsub'>Nothing noted yet</span></span></div>")
        out.append("</div>")
    for key, title, what, labels in NEW_SOURCE_CARDS:
        out.append(f"<p class='plain'><b>{E(title)}</b> · {E(what)}</p>")
        rows(d.get(key) or {}, labels)
    refs = d.get("refs") or {}
    chiefs = sorted(((k, x) for k, x in refs.items() if (x.get("n") or 0) >= 5), key=lambda kx: -(kx[1].get("n") or 0))
    out.append("<p class='plain'><b>NBA referee crews</b> · The crew chief working the game "
               f"({d.get('refs_games') or 0} games read). Chiefs with 5+ finished picks:</p>")
    rows(dict(chiefs[:8]), tuple((k, k) for k, _ in chiefs[:8]))
    a = d.get("afd") or {}
    out.append("<p class='plain'><b>Forecaster notes</b> · Kalshi's favorite high at 8 AM and noon, by whether the "
               f"weather service's latest note sounded unsure ({a.get('notes') or 0} notes read).</p>")
    rows({"unsure": a.get("unsure") or {}, "sure": a.get("sure") or {}},
         (("unsure", "Note sounded unsure"), ("sure", "Note sounded sure or said nothing")))
    lean = a.get("lean") or {}
    if lean.get("n"):
        out.append(f"<p class='plain'>When the note leaned warmer or cooler than the computers and the favorite "
                   f"missed, the lean pointed the right way {lean.get('right') or 0} of {lean['n']:,} times.</p>")
    out.append("</div>")
    return "".join(out)


KIND_TEST_CARDS = (
    ("nflwx", "NFL weather", "For NFL passing yards, receiving yards and catches picks: the kickoff forecast at "
     "outdoor stadiums. Wind of 15 mph or more, rain or snow means fewer yards and catches, so it helps a No.",
     (("with", "Wind, rain or snow points the pick's way"), ("against", "Wind, rain or snow points the other way"),
      ("calm", "Calm outdoor game"), ("dome", "Indoor game"), ("none", "No forecast read"))),
    ("nflfav", "Team favored", "For NFL rushing yards Yes picks: the player's team's point spread. Teams that "
     "expect to lead tend to run more late in the game.",
     (("favored", "Team favored by 3 points or more"), ("close", "Within 3 points"),
      ("underdog", "Team the underdog by 3 points or more"))),
    ("otherside", "The other side", "For props whose last games point the other way: what the opposite side "
     "would have made, bought at its own price when the pick first showed.",
     (("pick", "The app's side"), ("other", "The other side"))),
    ("poly93", "Polymarket on 93¢+ picks", "For NBA props and NBA game winners costing 93¢ or more with the fee: "
     "does Polymarket give a better chance than the price plus the fee? Other sports aren't on Polymarket's "
     "free list the app reads.",
     (("beats", "Polymarket's chance beats price plus fee"), ("under", "Polymarket's chance at or under price plus fee"),
      ("thin", "Polymarket too thin to price"))),
)


def _split_row(label, x):
    """One row of a split test: the name and its wins on the left, dollars and cents a share on the right."""
    n = int(x.get("n") or 0)
    if not n:
        return (f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
                "<span class='prsub'>none finished yet</span></span></div>")
    pnl = float(x.get("pnl") or 0)
    return (f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
            f"<span class='prsub'>won {int(x.get('won') or 0):,} of {n:,}</span></span>"
            f"<span class='prr'><b class='lgain {_gl(pnl)}'>{E(_money(pnl))}</b>"
            f"<span class='prsub'>{E(_sc_even(pnl / n * 100, 'a share'))}</span></span></div>")


def _split_card(g, key, name, note):
    """Record (Dec 24, her yes to the drawing): a test that splits practice picks two ways, from
    Dec 24, with Nov 20 to Dec 23 under it as what it is checking. 1 share, after the fee."""
    from .split_tests import ROWS, START, HISTORY
    d = (g.get("splitt") or {}).get(key) or {}
    start, h0, h1 = (_short_day(x) for x in (START, HISTORY[0], HISTORY[1]))
    out = [f"<div class='lbl'>{E(name)}, practice only</div><div class='card'><p class='plain tnote'>{E(note)}</p>"]
    for when, head in (("new", f"From {start}"), ("old", f"Before the test, {h0} to {h1}")):
        out.append(f"<div class='lbl2'>{E(head)}</div><div class='list'>")
        out.extend(_split_row(label, (d.get(when) or {}).get(k) or {}) for k, label in ROWS[key])
        out.append("</div>")
    out.append("</div>")
    return "".join(out)


def render_depth_practice(g, cfg):
    from .split_tests import DEPTH_NAME
    return _split_card(g, "depth", DEPTH_NAME,
                       "Weather practice picks split by how many shares Kalshi had on offer at the price.")


def render_books_practice(g, cfg):
    from .split_tests import BOOKS_NAME
    return _split_card(g, "books", BOOKS_NAME,
                       "NBA Yes practice picks split by how many sportsbooks priced the line.")


def _split_headline(g, key, today=None):
    """'Starts Dec 24 · none finished yet', then '12 finished · 50+ shares +$0.40, under 50 −$1.10'."""
    from .split_tests import ROWS, START
    new = ((g.get("splitt") or {}).get(key) or {}).get("new") or {}
    (k1, l1), (k2, l2) = ROWS[key]
    a, b = new.get(k1) or {}, new.get(k2) or {}
    n = int(a.get("n") or 0) + int(b.get("n") or 0)
    if not n:
        today = today or datetime.now(EASTERN).date()
        return f"{'Starts' if str(today) <= START else 'From'} {_short_day(START)} · none finished yet"
    short = {"Under 50 shares": "under 50", "2 or 3 sportsbooks": "2 or 3"}
    return (f"{n:,} finished · {l1.replace(' on offer', '')} {_money(a.get('pnl') or 0)}, "
            f"{short.get(l2, l2)} {_money(b.get('pnl') or 0)}")


def render_combo_test(g, cfg):
    """Record (Dec 25, her "sure" to the drawing): every Kalshi combo the app priced, scored at
    Kalshi's Yes price when first checked, 1 share after the fee, in two rows by whether Kalshi's
    price was at or below the app's chance. Each game counts once a day."""
    from .combo_test import NAME, START, VERDICT
    d = g.get("combot") or {}
    if not d:
        return ""
    rows = [("Span", f"Every combo since {_short_day(d.get('first') or START)}"),
            ("Price", "Kalshi's Yes, first check, 1 share, after fees"),
            ("Counts", "One per game a day, no same-game combos")]
    out = [f"<div class='lbl'>{E(NAME)}, practice only</div><div class='card'>",
           "<div class='list'>" + "".join(f"<div class='vrow'><span class='prm'><span class='prsub'>{E(k)}</span>"
                                          f"<span class='prt'>{E(v)}</span></span></div>" for k, v in rows) + "</div>",
           "<div class='list'>"]
    for key, label in (("low", "Kalshi's price at or below the app's chance"),
                       ("high", "Kalshi's price above the app's chance")):
        x = d.get(key) or {}
        n = int(x.get("n") or 0)
        sub = f"{x.get('priced') or 0:,} priced · " + (
            f"won {x['won']:,} of {n:,} · the app's chance said {x['exp']:.1f}" if n else "none finished yet")
        right = ""
        if n:
            pnl = float(x.get("pnl") or 0)
            right = (f"<span class='prr'><b class='lgain {_gl(pnl)}'>{E(_money(pnl))}</b>"
                     f"<span class='prsub'>{E(_sc_even(pnl / n * 100, 'a share'))}</span></span>")
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
                   f"<span class='prsub'>{E(sub)}</span></span>{right}</div>")
    out.append("</div>")
    out.append(f"<p class='plain'>Verdict {E(VERDICT)}, both rows together: do combos win as often as the "
               "app's chance says?</p></div>")
    return "".join(out)


GL_NAMES = {"NBA": "NBA game spreads and totals at Kalshi's real price", "NFL": "NFL game spreads and totals"}


def _gl_rows(x, kind_name):
    """A kind's row and, inside it, the picks 5c or more ahead (the ones Bet now would use)."""
    out = []
    for label, y, sub in ((kind_name, x, ""), ("5¢ or more ahead", x.get("big") or {}, "the ones Bet now would use")):
        n = int(y.get("n") or 0)
        txt = (f"won {y['won']:,} of {n:,}" if n else "none finished yet") + (
            f" · {x['open']} waiting" if y is x and x.get("open") else "") + (f" · {sub}" if sub else "")
        right = (f"<span class='prr'>{_prac_money(y.get('pnl'))}</span>" if n else "")
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
                   f"<span class='prsub'>{E(txt)}</span></span>{right}</div>")
    return out


def _render_game_lines(g, league):
    d = g.get("glines") or {}
    x = d.get(league)
    if not x:
        return ""
    rows = [("Counts", "Every game: the side the sportsbooks favor, 1 share at Kalshi's price, after fees"),
            ("Odds", "Sportsbook game lines from SportsGameOdds, in the same read as player odds")]
    if league == "NFL":
        rows.append(("Verdict", "Under 100 before the season ends, so none this season"))
    else:
        rows.append(("Verdict", "Each kind at 100 finished picks and 3 weeks"))
    out = [f"<div class='lbl'>{E(GL_NAMES[league])}, practice only</div><div class='card'>",
           "<div class='list'>" + "".join(f"<div class='vrow'><span class='prm'><span class='prsub'>{E(k)}</span>"
                                          f"<span class='prt'>{E(v)}</span></span></div>" for k, v in rows) + "</div>",
           "<div class='list'>"]
    for kind, word in (("spread", "spreads"), ("total", "totals")):
        out += _gl_rows(x.get(kind) or {}, f"{league} {word}")
    out.append("</div></div>")
    return "".join(out)


def render_game_lines_nba(g, cfg):
    """Record (Dec 26, her yes): NBA spreads and totals on every game at Kalshi's real price."""
    return _render_game_lines(g, "NBA")


def render_game_lines_nfl(g, cfg):
    """Record (Dec 26, her yes): NFL saved the same way, shown on its own (no verdict this season)."""
    return _render_game_lines(g, "NFL")


def _game_lines_headline(g, league):
    d = g.get("glines") or {}
    x = d.get(league) or {}
    n = sum(int((x.get(k) or {}).get("n") or 0) for k in ("spread", "total"))
    if not n:
        st = d.get("_start")
        try:
            day = date.fromisoformat(str(st))
            if day > _today(g):
                return f"Starts {day.strftime('%b %-d')}"
        except (TypeError, ValueError, KeyError):
            pass
        return "Saving · none finished yet"
    pnl = sum(float((x.get(k) or {}).get("pnl") or 0) for k in ("spread", "total"))
    won = sum(int((x.get(k) or {}).get("won") or 0) for k in ("spread", "total"))
    return f"{n:,} finished · won {won:,} · {_money_word(pnl)} at 1 share"


TEST_PILLS = {"gamelinesnfl": "Saving results"}


def render_kind_tests_practice(g, cfg):
    """Record (Dec 16, on her yes): one test for each of four practice kinds, each splitting that
    kind's picks by what it saw, with each pick's practice result at 1 share after Kalshi's fee."""
    from .kind_tests import settings, enabled
    if not enabled(cfg):
        return ""
    st, d = settings(cfg), g.get("kindt") or {}

    def day(s):
        try:
            return date.fromisoformat(str(s)).strftime("%b %-d")
        except ValueError:
            return str(s)
    out = ["<div class='lbl'>Tests for practice-only kinds</div><div class='card'>",
           f"<p class='plain'>From {day(st.get('since'))} to {day(st.get('until'))}, four tests check whether a "
           "simple filter would have helped a practice-only kind. Each splits that kind's picks by what it saw, with "
           "each pick's practice result at 1 share after Kalshi's fee. A filter earns a place only if its picks "
           "come out clearly ahead over about 100 finished picks. None of this changes Bet now.</p>"]
    for key, title, what, labels in KIND_TEST_CARDS:
        out.append(f"<p class='plain'><b>{E(title)}</b> · {E(what)}</p><div class='list'>")
        src, shown = d.get(key) or {}, 0
        for k, label in labels:
            x = src.get(k) or {}
            if not (x.get("n") or x.get("open")):
                continue
            shown += 1
            out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(label)}</span>"
                       f"<span class='prsub'>Won {(x.get('won') or 0):,} of {(x.get('n') or 0):,}"
                       + (f" · {x['open']} waiting" if x.get("open") else "") + "</span></span>"
                       f"<span class='prr'>{_prac_money(x.get('pnl'))}</span></div>")
        if not shown:
            out.append("<div class='vrow'><span class='prm'><span class='prsub'>Nothing noted yet</span></span></div>")
        out.append("</div>")
    out.append("</div>")
    return "".join(out)


def _money_word(pnl):
    return f"{_money(pnl)} total after fees"


def _test_label(n, days, pnl, back=False, need=21):
    """Dec 16: one meaning for every label, the same as the key. Can come back when it meets its rule;
    Still collecting under 100 finished picks or under 3 weeks; then Ahead or Behind after fees."""
    if back:
        return BACK
    if (n or 0) < 100 or (days or 0) < need:
        return STILL
    return "Ahead" if (pnl or 0) > 0 else "Behind"


def _verdict_words(name, g=None):
    """Dec 16: each test says the day of its verdict in place of "Give it about ...". Dec 22 (her
    "Fix both"): once that day has passed, it says what the verdict was."""
    due = VERDICT_DAYS.get(name)
    if not due:
        return ""
    past = _past_verdict(name, g) if g else None
    if past:
        return f"Its verdict date was {due}; the verdict is at the top of this card."
    return f"Verdict due {due}. Under 100 finished picks by then, it keeps collecting."


def _due_date(due, today):
    """'Dec 21' as a date near today (Jan after Dec)."""
    try:
        mm, dd = due.split()
        d = date(today.year, MONTHS_3[mm.upper()], int(dd))
    except (AttributeError, ValueError, KeyError):
        return None
    if d < today - timedelta(days=60):
        d = date(today.year + 1, d.month, d.day)
    elif d > today + timedelta(days=300):
        d = date(today.year - 1, d.month, d.day)
    return d


def _past_verdict(name, g):
    """Dec 22 (her "Fix both"): a test whose verdict date has passed says its verdict, as
    (short pill words, the sentence), or None while the date is still ahead. Under 100 finished
    picks it keeps collecting, as each card's rule says; otherwise ahead or behind after fees."""
    due = VERDICT_DAYS.get(name)
    try:
        today = _today(g)
    except (KeyError, TypeError, ValueError):
        return None
    d = _due_date(due, today) if due else None
    if d is None or d >= today:
        return None
    if name == "cut":
        met = g.get("cut_back") or {}
        if met:
            return ("Waits for your word", f"{len(met)} of its kinds met your rule to come back")
        return ("Stays cut", "no kind met your rule to come back, so they stay cut")
    n, pnl, other = None, 0.0, None
    if name == "combos":
        a = (g.get("combot") or {}).get("all") or {}
        n = int(a.get("n") or 0)
        if n < 100:
            return ("Keeps collecting", f"it had {n:,} finished combos, under the 100 it needs, so it keeps collecting")
        if a.get("won", 0) >= a.get("exp", 0):
            return ("Waits for your word", "combos won at least as often as the app's chance said, so its cheap "
                    "combos could make money")
        return ("No change", "combos won less often than the app's chance said, so its cheap combos stay as they are")
    if name == "pinnacle":
        rows = [x for x in (g.get("pinnacle") or {}).values() if x.get("n")]
        n, pnl = sum(x["n"] for x in rows), sum(x["pnl"] or 0 for x in rows)
    elif name == "safer":
        x = g.get("safer") or {}
        n, pnl, other = x.get("n") or 0, x.get("safer_pnl") or 0, x.get("pick_pnl") or 0
    elif name == "waiting":
        x = g.get("waitp") or {}
        n, pnl, other = x.get("n") or 0, (x.get("through") or {}).get("pnl") or 0, x.get("now_pnl") or 0
    elif name == "hourly":
        x = g.get("hourly_live") or {}
        n, pnl = x.get("n") or 0, x.get("pnl") or 0
    elif name == "polymarket":
        x = ((g.get("poly") or {}).get("_late") or {}).get("higher") or {}
        n, pnl = x.get("n") or 0, x.get("pnl") or 0
    elif name in ("sure5", "ingame", "ingamefav", "rebyes", "threes1", "halves", "form"):
        x = g.get({"ingamefav": "ingame_fav", "rebyes": "reb_yes", "threes1": "threes_one",
                   "halves": "ingame_half", "form": "college_form"}.get(name, name)) or {}
        n, pnl = x.get("n") or 0, x.get("pnl") or 0
    if n is None:
        return ("Waits for your word", "its results are below")
    if n < 100:
        return ("Keeps collecting", f"it had {n:,} finished picks, under the 100 it needs, so it keeps collecting")
    if other is not None:
        # Dec 24 (her yes): a choice only when one side came out ahead after fees; when both
        # lost, nothing changes, and the sentence says both lost.
        a, b = (("the safer line", "the app's line") if name == "safer"
                else ("the waiting order", "buying at the price"))
        if max(pnl, other) <= 0:
            both = "both lines" if name == "safer" else "both ways"
            less = a if pnl > other else b
            return ("No change", f"{both} lost after fees and {less} lost less, so nothing changes")
        best = a if pnl > other else b
        return ("Waits for your word", f"{best} came out ahead after fees")
    if pnl > 0:
        return ("Waits for your word", "it came out ahead after fees")
    return ("Stays practice", "it didn't come out ahead after fees, so it stays practice")


def _practice_headline(name, g):
    """One plain line for a practice test's folded row: how it's doing in money after fees."""
    if name == "exec":
        x = g.get("exect") or {}
        if not x.get("n"):
            return "none finished yet"
        return (f"{x['n']:,} finished · buy now {_money(x['way1'])} · post 2¢ lower {_money(x['way2'])}, "
                f"filled {x['filled']:,} of {x['n']:,}")
    if name in ("depth", "books"):
        return _split_headline(g, name)
    if name in ("gamelines", "gamelinesnfl"):
        return _game_lines_headline(g, "NFL" if name == "gamelinesnfl" else "NBA")
    if name == "combos":
        a = (g.get("combot") or {}).get("all") or {}
        if not a.get("n"):
            return f"{a.get('priced') or 0:,} priced · none finished yet"
        return (f"{a['n']:,} finished · won {a['won']:,}, the app's chance said {a['exp']:.1f} · "
                f"{_money(a.get('pnl') or 0)}")
    if name == "cut":
        rows = [d for d in (g.get("cut") or {}).values() if d.get("n")]
        n, pnl = sum(d["n"] for d in rows), sum(d["pnl"] or 0 for d in rows)
    elif name == "pinnacle":
        rows = [d for d in (g.get("pinnacle") or {}).values() if d.get("n")]
        n, pnl = sum(d["n"] for d in rows), sum(d["pnl"] or 0 for d in rows)
    elif name == "safer":
        d = g.get("safer") or {}
        n = d.get("n") or 0
        if n:
            return (f"{n:,} finished pairs · safer line {_money(d.get('safer_pnl'))}, "
                    f"app's line {_money(d.get('pick_pnl'))} total")
        pnl = 0
    elif name == "waiting":
        d = g.get("waitp") or {}
        n = d.get("n") or 0
        if n:
            x = d.get("through") or {}
            return (f"{n:,} finished · waiting order (traded-through count) {_money(x.get('pnl'))}, "
                    f"buying at the price {_money(d.get('now_pnl'))} total")
        pnl = 0
    elif name == "hourly":
        # Dec 21: the verdict is on the real-price rows.
        d = g.get("hourly_live") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
    elif name == "wx":
        d = g.get("wxp") or {}
        rows = [x for (lab, _), x in (d.get("groups") or {}).items() if not lab.startswith("Kalshi")]
        n, pnl = sum(x["n"] for x in rows), sum(x["pnl"] for x in rows)
        if not n:
            return (f"Saving prices · {d.get('saved') or 0} brackets saved, none graded yet" if d.get("saved")
                    else "Starts saving at 8 AM")
    elif name == "sure5":
        d = g.get("sure5") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
    elif name == "ingame":
        d = g.get("ingame") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
        if not n and d.get("snaps"):
            return f"Watching · {_pl(d['markets'], 'market')} checked {_pl(d['snaps'], 'time')}, none graded yet"
        if n:
            return (f"{n:,} graded · {_money_word(pnl)} at 1 share · {_pl(d.get('markets') or 0, 'market')} checked "
                    f"{_pl(d.get('snaps') or 0, 'time')}")
    elif name == "ingamefav":
        d = g.get("ingame_fav") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
        if not n:
            return (f"Saving · {_pl(d['logged'], 'pick')} saved, none settled yet" if d.get("logged")
                    else "Starts with the next live game")
        return f"{n:,} finished · won {d['won']:,} · {_money_word(pnl)} at 1 share"
    elif name in ("halves", "form"):
        d = g.get("ingame_half" if name == "halves" else "college_form") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
        if not n:
            return (f"Saving · {_pl(d['logged'], 'pick')} saved, none settled yet" if d.get("logged")
                    else ("Starts with the next live game" if name == "halves" else "Starts tomorrow morning"))
        return f"{n:,} finished · won {d['won']:,} · {_money_word(pnl)} at 1 share"
    elif name == "rebyes":
        d = g.get("reb_yes") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
        if not n:
            return (f"Counting · {_pl(d['logged'], 'pick')} counted, none settled yet" if d.get("logged")
                    else "Starts with the next pick in that price band")
        return f"{n:,} finished · won {d['won']:,} · {_money_word(pnl)} at 1 share"
    elif name == "threes1":
        d = g.get("threes_one") or {}
        n, pnl = d.get("n") or 0, d.get("pnl") or 0
        if not n:
            return (f"Counting · {_pl(d['logged'], 'pick')} counted, none settled yet" if d.get("logged")
                    else "Starts with the next threes Yes pick on the 1+ line")
        return f"{n:,} finished · won {d['won']:,} · {_money_word(pnl)} at 1 share"
    elif name == "polymarket":
        # Dec 25 (her yes): judged on the check close to tip-off.
        d = (g.get("poly") or {}).get("_late") or {}
        hi, rest = d.get("higher") or {}, [d.get(k) or {} for k in ("lower", "thin")]
        n = (hi.get("n") or 0) + sum(x.get("n") or 0 for x in rest)
        if n:
            return (f"{n:,} checked close to tip-off · Polymarket higher {_money(hi.get('pnl'))}, "
                    f"the rest {_money(sum(x.get('pnl') or 0 for x in rest))}")
        pnl = 0
    elif name == "newsrc":
        d = g.get("newsrc") or {}
        n = sum(x.get("n") or 0 for k in ("flow", "refs", "nflverse") for x in (d.get(k) or {}).values())
        n_open = sum(x.get("open") or 0 for k in ("flow", "refs", "nflverse") for x in (d.get(k) or {}).values())
        if n:
            return f"{_pl(n, 'check')} on finished picks · results due about Jan 5"
        return f"Checking · {n_open} picks noted, none finished yet" if n_open else "Starts with the next picks"
    elif name == "kindt":
        d = g.get("kindt") or {}
        groups = [x for k, v in d.items() for kk, x in v.items() if not (k == "otherside" and kk == "other")]
        n, n_open = sum(x.get("n") or 0 for x in groups), sum(x.get("open") or 0 for x in groups)
        if n:
            return f"{_pl(n, 'finished pick')} checked so far"
        return f"Checking · {n_open} picks noted, none finished yet" if n_open else "Starts with the next picks"
    else:
        return ""
    if not n:
        return "Nothing finished yet"
    return f"{n:,} finished · {_money_word(pnl)}"


def _fold_practice(html, line, due=None, past=None, tag=None):
    """A practice card folded to one row: its name, its verdict date and a one-line headline; tap to open.
    Dec 22: once the date has passed, the pill says the verdict ("Verdict: stays cut")."""
    import re as _re
    m = _re.match(r"<div class='lbl'>(.*?)</div>", html)
    name, body = (m.group(1), html[m.end():]) if m else ("Practice test", html)
    name = _re.sub(r",? practice only$", "", name)
    if past:
        pill = f" <i class='vdue'>Verdict: {E(past[0].lower())}</i>"
    else:
        pill = f" <i class='vdue'>Verdict {E(due)}</i>" if due else (f" <i class='vdue'>{E(tag)}</i>" if tag else "")
    # Dec 17 (her yes to "How it's measured"): results first; the method text moves under its own
    # heading at the end of the card. Not a fold of its own, since a fold inside this fold is the
    # kind of nesting she dislikes.
    mm = _re.match(r"(<div class='card'>)(<p class='plain'>.*?</p>)(.*)(</div>)$", body, _re.S)
    if mm and mm.group(3).strip():
        body = (mm.group(1) + mm.group(3) + "<h3>How it's measured</h3>" + mm.group(2) + mm.group(4))
    if past and due:
        # Dec 22: the verdict leads the card, above the results.
        body = _re.sub(r"^(<div class='card'>)", lambda x: x.group(1) + f"<p class='plain'>Verdict, {E(due)}: "
                       f"{E(past[1])}.</p>", body, count=1)
    return (f"<details class='fold2 ptest'><summary><b>{name}{pill}</b>"
            + (f"<span>{E(line)}</span>" if line else "") + f"</summary>{body}</details>")


def _seen_card(g):
    """Record: the picks she saw on Bet now (her phone notes them, SEEN_JS) and the app picks she
    bet, graded at her share size after fees: real results for the ones she bet, what the rest
    would have made. The page fills the numbers in; this is the shell and the data it needs."""
    from .kinds import same_market
    res = {f"{r['ticker']}|{r['side']}": 1 if r["result"] == "won" else 0 for r in (g.get("seen_results") or [])}
    bets = []
    for r in ((g.get("bets") or {}).get("rows") or []):
        if not r["followed_pick"] or (r["kind"] or "") == "weather" or not r["ticker"]:
            continue
        done = r["status"] in ("won", "lost", "sold")
        bets.append({"k": f"{same_market(r['ticker'])}|{r['side']}", "at": r["at"] or r["day"] or "",
                     "done": 1 if done else 0, "pnl": r["pnl"] if done else None,
                     "paid": round((r["price"] or 0) * (r["contracts"] or 0), 2)})
    data = json.dumps({"res": res, "bets": bets}, separators=(",", ":")).replace("</", "<\\/")
    return ("<div class='card bigtot seencard' id='seencard' hidden><span class='mini'>Picks you saw, at your share size</span>"
            "<b class='seentot'>Starts today</b>"
            "<span class='seensub'>Bet now picks that stay on your screen for 2 seconds count here once their "
            "games finish, along with any app pick you bet.</span>"
            "<div class='split seensplit' hidden>"
            "<div><span>You bet <span class='sbn'></span> <small>real</small></span><b class='sbv'></b></div>"
            "<div><span>You didn't bet <span class='ssn'></span> <small>would have</small></span><b class='ssv'></b></div>"
            "</div></div>"
            f"<script type='application/json' id='seendata'>{data}</script>")


def render_learning(g):
    """Dec 14: 'What the app learned · watching'. What the learning step would change, from the
    app's own practice picks. Watch-only: Bet now doesn't change; this only shows the suggestions
    and, once they've had time, how those kinds did after the app first said so."""
    v = g.get("learning")
    if not v:
        return ""
    from .learning import would_hide
    rows = []
    for m in v.get("moves") or []:
        if m["action"] == "off":
            badge, what = "Would move", "to practice only"
        else:
            badge, what = "Would add", "back to Bet now"
        rows.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(m['name'])} {what}</span>"
                    f"<span class='prsub'>Won {m['won']:,} of {m['n']:,} in {v['window']:,} days, "
                    f"{_cents_word(m['avg_cents'])} a share after fees</span></span>"
                    f"<span class='prr'><span class='{'lost' if m['action'] == 'off' else 'won'}'>{badge}</span>"
                    "</span></div>")
    if v.get("more"):
        rows.append(f"<p class='muted'>{v['more']} more held back: at most 3 changes a week, the clearest first.</p>")
    for b in (v.get("bars") or [])[:4]:
        rows.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(b['name'])}: wants "
                    f"{b['bar_cents']:.0f}¢ more edge</span><span class='prsub'>Its picks said "
                    f"{_cents_word(b['ev_cents'])} a share, made {_cents_word(b['avg_cents'])} "
                    f"({b['n']:,} picks)</span></span><span class='prr'><span class='muted'>Would raise bar · watching</span></span></div>")
    hide = would_hide(v, g.get("picks"))
    if hide:
        rows.append(f"<p class='plain'>Right now the higher bar would hide {hide} of the picks on Bet now. "
                    "They stay on Bet now while it's watching.</p>")
    if not rows:
        rows.append("<p class='plain'>Nothing it would change today.</p>")
    graded_rows = [x for x in (g.get("learning_graded") or []) if x.get("n")]
    if graded_rows:
        rows.append("<h3>Since it first said so</h3>")
        for x in graded_rows:
            verb = "move" if x["action"] == "off" else "bring back"
            rows.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(x['name'])} "
                        f"(said {verb} {E(nice_day(x['first']))})</span><span class='prsub'>Won {x['won']:,} of "
                        f"{x['n']:,} since</span></span><span class='prr'><span class='{'won' if x['pnl'] >= 0 else 'lost'}'>"
                        f"{_cents_word(x['avg_cents'])} a share</span></span></div>")
    return ("<details class='fold2'><summary><b>What the app learned · watching</b><span>What it would change "
            "from its own practice picks. Bet now stays as it is for now.</span></summary><div class='card list'>"
            + "".join(rows) + "</div></details>")


def _cents_word(c):
    c = round(float(c or 0), 1)
    return f"+{c:g}¢" if c > 0 else (f"−{abs(c):g}¢" if c < 0 else "0¢")


LABEL_KEY = [("Ahead", "ahead", "100+ finished picks in its span (most kinds: 3 weeks) and up after fees"),
             ("Behind", "behind", "100+ finished picks in its span (most kinds: 3 weeks) and down after fees"),
             (STILL, "new", "under 100 finished picks, or tracked under 3 weeks (3 game weeks for football)"),
             (BACK, "call", "practice only, but meets all three parts of your rule; waits for your word to go on Bet now"),
             (MOVE, "call", "on Bet now with 100+ picks and 3 weeks, but not ahead after fees; waits for your word")]

# Dec 15 (her plan v3): each idea being tested ends on a date with a verdict.
VERDICT_DAYS = {"cut": "Dec 21", "safer": "Dec 23", "waiting": "Dec 28", "hourly": "Jan 4", "wx": "Jan 5",
                "sure5": "Dec 19", "pinnacle": "Dec 21", "polymarket": "Jan 8", "ingame": "Jan 8", "ingamefav": "Jan 8", "rebyes": "Jan 8", "threes1": "Jan 8", "halves": "Jan 9", "form": "Jan 9",
                "newsrc": "Jan 5", "kindt": "Jan 7", "depth": "Jan 14", "books": "Jan 14", "combos": "Jan 8",
                "exec": "Jan 17"}


def _gl(v):
    """Dec 16 (her ask): one color rule for every gain or loss, real or practice: green up, red
    down, gray when it rounds to $0.00."""
    v = round(float(v or 0), 2)
    return "won" if v > 0 else ("lost" if v < 0 else "muted")


def _prac_money(v):
    return f"<b class='{_gl(v)}'>{_money(v or 0)}</b>"


def _stat_words(st):
    """'won 231 of 260 · +6.6¢ a share' at 1 share after the fee."""
    if not st or not st.get("n"):
        return "no finished picks"
    return f"won {st['won']:,} of {st['n']:,} · {_sc_even(st['avg_cents'], 'a share')}"


def _label_pill(lab):
    return f"<span class='ktag kt-{KIND_TAG.get(lab, 'new')}'>{E(lab)}</span>"


def _krow(name, sub, lab, extra="", bar=""):
    return (f"<div class='vrow{' kbar' if bar else ''}'><span class='prm'><span class='prt'>{E(name)}</span>"
            f"<span class='prsub'>{E(sub)}</span>{bar}{extra}</span>{_label_pill(lab)}</div>")


def _check(state):
    """One mark beside a part of her rule: met (✓), ahead (green ✓), not ahead (red ✗), not yet (○)."""
    mark, cls, word = {"met": ("✓", "ckm", "met"), "ahead": ("✓", "won", "ahead after fees"),
                       "behind": ("✗", "lost", "not ahead after fees"),
                       "no": ("○", "muted", "not yet")}[state]
    return f"<span class='ck {cls}' aria-label='{word}'>{mark}</span>"


def _two_bars(st):
    """Dec 16 (her ask): two bars for the two counted parts of her rule, finished picks in the last
    3 weeks (of 100) and days tracked (of 21), each with a check, then the third part, after fees,
    as a line with its own mark. A full bar means that part is met, not that the kind is good."""
    from .learning import RULE_DAYS, RULE_PICKS
    n, days = int(st.get("n") or 0), int(st.get("days") or 0)
    need = int(st.get("need_days") or RULE_DAYS)

    def bar(label, have, need, txt):
        pct = round(min(1.0, have / need) * 100)
        return (f"<span class='brow'><span class='bl'>{label}</span><span class='pbar' role='progressbar' "
                f"aria-label='{label}' aria-valuemin='0' aria-valuemax='100' aria-valuenow='{pct}'>"
                f"<i style='width:{pct}%'></i></span><span class='bv'>{E(txt)}</span>"
                f"{_check('met' if have >= need else 'no')}</span>")
    h = bar("Picks", n, RULE_PICKS, f"{n:,} of {RULE_PICKS}" if n < RULE_PICKS else f"{n:,}, needs {RULE_PICKS}")
    # Dec 16 (her pick for football): a football kind's tracking is counted in game weeks.
    h += bar("Weeks" if st.get("weekly") else "Days", days, need, f"{min(days, need)} of {need}")
    judged = n >= RULE_PICKS and days >= need
    if not n:
        fee, mark, cls = "no finished picks yet", "no", "muted"
    else:
        # Dec 21 (her ask: dollars mean more to her than cents a share): the total at 1 share leads;
        # cents a share sits under the bars (_cents_line).
        c = float(st.get("avg_cents") or 0)
        pnl = float(st.get("pnl") or 0)
        fee = _money(pnl) if round(pnl, 2) != 0 else "even"
        if not judged:
            fee += " so far"
        up = pnl > 0
        mark, cls = ("ahead", "won") if up else ("behind", "lost" if round(c, 1) < 0 else "muted")
    h += (f"<span class='brow'><span class='bl'>After fees</span><span class='bf {cls}'>{E(fee)}</span>"
          f"{_check(mark)}</span>")
    return h


def _cents_line(st):
    """Dec 21: under the bars, the same result a share, what a win and a loss mean at high prices,
    and the last 7 days in dollars where the Lately table has them."""
    if not int(st.get("n") or 0):
        return ""
    bits = [_sc_even(st.get("avg_cents"), "a share") + "."]
    pc = float(st.get("price_cents") or 0)
    if pc >= 90:
        from .fees import fee_per_contract
        fee = fee_per_contract(pc / 100, 10) * 100
        bits.append(f"A win makes about {max(0, round(100 - pc - fee))}¢; a loss costs about {round(pc + fee)}¢.")
    return f"<span class='prsub'>{E(' '.join(bits))}</span>"


def _week_money(st):
    """Dec 21: ', +$6.99' after the last 7 days' count, from the Lately table, when it has the kind."""
    wk = st.get("week")
    return f", {_money(wk['pnl'])}" if (wk and wk.get("n") and not st.get("weekly")) else ""


def _few(n):
    return "none" if not n else f"{n:,}"


def _pace_line(st, level=False):
    """'Last 7 days: 51 came in. Leaving: 1 by tomorrow, 25 in the next 7 days. In a week: about 125.'
    Counts of finished picks; "In a week" assumes the next 7 days bring as many as the last 7."""
    a7, d1, d7, nx = (int(st.get(k) or 0) for k in ("add7", "drop1", "drop7", "next"))
    if not int(st.get("n") or 0) and not a7:
        return ""
    if st.get("span") == "all":
        # Dec 17: a kind that counts every pick loses none, so there's nothing leaving.
        last = "Last game week" if st.get("weekly") else "Last 7 days"
        return f"<span class='prsub pace'>{E(f'{last}: {_few(a7)} came in{_week_money(st)}. None leave: it counts every pick.')}</span>"
    if st.get("weekly"):
        # Football (Dec 16): picks come and go a game week at a time.
        txt = (f"Last game week: {_few(a7)} came in. Leaving when the next game week starts: {_few(d7)}. "
               f"After the next game week: about {nx:,}.")
    else:
        txt = (f"Last 7 days: {_few(a7)} came in{_week_money(st)}. Leaving: {_few(d1)} by tomorrow, {_few(d7)} in the next 7 "
               f"days. In a week: about {nx:,}.")
    if level:
        txt += f" Levels off near {int(st.get('level') or 0):,}."
    return f"<span class='prsub pace'>{E(txt)}</span>"


def _by_words(c):
    """'0.4¢ a share, close to even' / '6.6¢ a share'; None when it rounds to zero."""
    c = abs(round(float(c or 0), 1))
    if c == 0:
        return None
    return f"{c:.1f}¢ a share" + (", close to even" if c < 1 else "")


def _kind_group(st):
    """Which heading a kind sits under in Record › Practice (Dec 16, her ask: say why it's there):
    call, ahead, behind (judged under her rule), close (enough picks coming in to reach 100 at
    last week's pace, or already there and waiting on days) or short (not enough coming in)."""
    from .learning import RULE_PICKS
    if st.get("stopped"):
        return "stopped"
    lab = st.get("label") or STILL
    if lab in (BACK, MOVE):
        return "call"
    if lab == "Ahead":
        return "ahead"
    if lab == "Behind":
        return "behind"
    n = int(st.get("n") or 0)
    if n >= RULE_PICKS or max(int(st.get("next") or 0), int(st.get("level") or 0)) >= RULE_PICKS:
        return "close"
    # Dec 21 (her "Build Record"): a kind that counts every pick loses none, so at last week's pace
    # it does reach 100; it's on pace when that's within REACH_WEEKS (93¢+ was grouped as short).
    a7 = int(st.get("add7") or 0)
    if st.get("span") == "all" and a7 and -(-(RULE_PICKS - n) // a7) <= REACH_WEEKS:
        return "close"
    return "short"


REACH_WEEKS = 8


def _verdict2(st, grp, live, today, sw=""):
    """The line under a kind's bars: what her rule says now, in the words of its group."""
    from .learning import RULE_DAYS, RULE_PICKS
    by = _by_words(st.get("avg_cents"))
    n, days = int(st.get("n") or 0), int(st.get("days") or 0)
    need, weekly = int(st.get("need_days") or RULE_DAYS), bool(st.get("weekly"))
    lead = f"Stays at {sw}. " if (live and sw and grp in ("close", "short")) else ""
    if grp == "call" and not live:
        txt, cls = f"Ahead by {by or 'a little'}. It stays practice until you say.", "prsub callw"
    elif grp == "call":
        txt, cls = ((f"Behind by {by}. " if by else "Even after fees. ")
                    + "Your rule says practice; it stays on Bet now until you decide."), "prsub callw"
    elif grp == "ahead":
        txt = f"Ahead by {by or 'a little'}, so it stays on Bet now."
        if int(st.get("next") or 0) < RULE_PICKS:
            txt += (" If the next game week is like the last, it drops under 100 and reads Still collecting again."
                    if weekly else
                    " If next week is like last week, it drops under 100 and reads Still collecting again.")
        txt, cls = txt, "prsub won"
    elif grp == "behind":
        txt, cls = (f"Behind by {by}, so it stays practice." if by
                    else "Even after fees, not ahead, so it stays practice."), "prsub lost"
    elif grp == "close":
        p, d = max(0, RULE_PICKS - n), max(0, need - days)
        bits = []
        if p:
            d1 = int(st.get("drop1") or 0)
            bits.append(f"Needs {_pl(p, 'more finished pick')}"
                        + (f", and {d1:,} {'leaves' if d1 == 1 else 'leave'} by tomorrow" if d1 else "") + ".")
        if p and st.get("span") == "all":
            bits.append(_reach_words(st, today).replace(" it reaches 100 around ", ": about "))
        if d and weekly:
            bits.append(f"{_pl(d, 'more game week')} of tracking.")
        elif d:
            try:
                t = date.fromisoformat(str(today)[:10]) + timedelta(days=d)
                bits.append(f"3 weeks of tracking on {t.strftime('%b')} {t.day}.")
            except ValueError:
                bits.append(f"{_pl(d, 'more day')} of tracking.")
        txt, cls = lead + " ".join(bits), "prsub"
    else:
        nx = int(st.get("next") or 0)
        if st.get("span") == "all":
            trend = "Waiting for its first finished pick." if not n else _reach_words(st, today)
        else:
            trend = "Waiting for its first finished pick." if not n else (
                "Shrinking: more leave than come in." if nx < n else
                f"Growing, but too slowly to reach 100 in {_span_len_words(st)}." if nx > n
                else "Holding steady, under 100.")
        txt, cls = lead + trend, "prsub"
    return f"<span class='{cls}'>{E(txt.strip())}</span>"


def _reach_words(st, today):
    """Dec 17: when a kind that counts every pick reaches 100 at last week's pace."""
    from .learning import RULE_PICKS
    n, a7 = int(st.get("n") or 0), int(st.get("add7") or 0)
    if not a7:
        return f"None came in last {'game week' if st.get('weekly') else 'week'}, so no date for 100 yet."
    weeks = -(-(RULE_PICKS - n) // a7)
    try:
        t = date.fromisoformat(str(today)[:10]) + timedelta(days=7 * weeks)
    except ValueError:
        return f"At last week's pace it reaches 100 in about {_pl(weeks, 'week')}."
    unit = "game week" if st.get("weekly") else "week"
    if weeks > REACH_MONTHS_WEEKS:
        # Dec 25 (her yes): a date more than 6 months out read like a past date with no year.
        return f"At last {unit}'s pace it needs more than 6 months to reach 100."
    return f"At last {unit}'s pace it reaches 100 around {t.strftime('%b')} {t.day}."


REACH_MONTHS_WEEKS = 26


def _krow2(st, grp, live, today, sw="", extra=""):
    name = st["name"] + (f" · {sw}" if sw else "")
    span = _span_words(st, today)
    span = span[0].upper() + span[1:]
    sub = (f"{span}: won {int(st.get('won') or 0):,} of {int(st.get('n') or 0):,}" if st.get("n")
           else f"{span}: no finished picks yet")
    lab = st.get("label") or STILL
    if grp == "stopped":
        # Dec 24 (her yes to the drawing): a stopped kind logs no new picks, so no pace or verdict
        # line; the pill says the day it stopped.
        lab = f"Stopped {_short_day(st['stopped'])}"
        body = _two_bars(st) + _cents_line(st) + extra
    else:
        body = (_two_bars(st) + _cents_line(st) + _pace_line(st, level=(grp == "short"))
                + _verdict2(st, grp, live, today, sw) + extra)
    # The label sits on the name line so the bars get the row's whole width on a phone.
    return (f"<div class='vrow kbar'><span class='prm'><span class='khead'><span class='prt'>{E(name)}</span>"
            f"{_label_pill(lab)}</span>"
            f"<span class='prsub'>{E(sub)}</span>{body}</span></div>")


# Dec 16 (her ask: why are some folded?): every kind shows, under a heading that says why it's there.
# Dec 21 (her "Build Record"): one short line each, no paragraphs.
_GROUP_HEADS = {
    "call": (BACK, "Meets your rule. Waits for your word."),
    "call_live": (MOVE, "Not ahead after 100+ picks. Waits for your word."),
    "ahead": ("Judged: ahead, stays on Bet now", "100+ picks, 3 weeks, ahead after fees."),
    "close": ("On pace for a verdict", "Reaches 100 picks at last week's pace. Nearest first."),
    # Dec 25 (her yes to the drawing): "too few come in to reach 100" clashed with rows that show a
    # date for 100 more than REACH_WEEKS away (women's college: Jun 4).
    "short": ("Not on pace for a verdict", f"At last week's pace, 100 picks is more than {REACH_WEEKS} weeks away."),
    "behind": ("Judged: behind, stays practice", "100+ picks, 3 weeks, not ahead. Closest to even first."),
    "stopped": ("Stopped: no new picks", "No new picks from the day shown. Old picks still count."),
}


HOURLY_LIVE_SINCE = "2026-12-21"   # Dec 21 (her "start it now"): hourly weather logged at Kalshi's real ask


def _span_head(txt):
    """Dec 25 (her yes): a test card's first line says what span it counts."""
    return f"<div class='lbl2 tspan'>{E(txt)}</div>"


def _short_day(s):
    """'2026-12-24' -> 'Dec 24'."""
    try:
        d = date.fromisoformat(str(s)[:10])
    except ValueError:
        return str(s)
    return f"{d.strftime('%b')} {d.day}"


def _group_sort(grp):
    from .learning import bar_fill
    if grp in ("call", "behind"):
        return lambda st: -float(st.get("avg_cents") or 0)
    if grp == "close":
        return lambda st: (-bar_fill(st.get("n"), st.get("days"), st.get("need_days")), -int(st.get("n") or 0))
    return lambda st: -int(st.get("n") or 0)


def _grouped(kinds, order, live, today, sw_of=None, extra_of=None):
    """kinds: [(key, stats)]. Returns the groups' HTML in order, one card per group, every row
    the same width, nothing folded."""
    by = defaultdict(list)
    for k, st in kinds:
        by[_kind_group(st)].append((k, st))
    h = []
    for grp in order:
        rows = by.get(grp)
        if not rows:
            continue
        key = _group_sort(grp)
        rows.sort(key=lambda kv: key(kv[1]))
        title, sub = _GROUP_HEADS["call_live" if (grp == "call" and live) else grp]
        cards = "".join(_krow2(st, grp, live, today, sw_of(k, st) if sw_of else "",
                               extra_of(k, st) if extra_of else "") for k, st in rows)
        h.append(f"<div class='kgroup' data-n='{len(rows)}'><div class='ghead'>{E(title)} · {len(rows)}</div>"
                 f"<p class='sub'>{E(sub)}</p><div class='card list'>{cards}</div></div>")
    return "".join(h)


_RULE_SUB = ("Your rule has three parts: 100 or more finished picks, 3 weeks of tracking, and ahead after fees. "
             "Most kinds count only their last 3 weeks of picks, so every day old picks leave as new ones come "
             "in. “In a week” assumes the next 7 days bring as many picks as the last 7, so it's rough: busy and "
             "quiet game nights swing it. Football kinds count their last 6 game weeks instead, and need 3 game "
             "weeks of tracking, because most games are one day a week. Weeks with no games don't count. A few "
             "kinds that get only a few picks a night count their last 6 weeks, and the rarest count every pick "
             "since they started; each row names its span.")
_LEGEND = ("<p class='klegend'>" + _check("met") + " met " + _check("no") + " not yet " + _check("behind")
           + " not ahead after fees</p>")


def _live_kinds(g, cfg):
    """Every kind that can show on Bet now: its 3-week record on the picks that would have shown
    there (learning.kind_health), plus any kind on today's cards with no finished picks yet."""
    from .learning import kind_live, kind_name, pick_group
    health = g.get("kind_health") or {}
    out = {k: st for k, st in health.items() if st.get("live") and k != "weather"}
    for p in (g.get("picks") or []) + (g.get("likely") or []):
        try:
            k = pick_group(p)
        except (KeyError, IndexError, TypeError):
            continue
        if p["category"] not in ("props", "sports", "combo") or k in out or not kind_live(k, cfg):
            continue
        if closing.practice_only(p, cfg) or is_hidden(p, cfg):
            continue
        out[k] = {"name": kind_name(k), "n": 0, "won": 0, "pnl": 0.0, "avg_cents": 0.0, "live": True,
                  "label": STILL, "behind": False, "kept_off": None}
    # Dec 25 (her yes to the drawing): a kind shown only from a lowest price names its price range.
    pk = cfg.get("picks") or {}
    top = int(float((pk.get("practice_only") or {}).get("max_entry_cents", 93))) - 1
    for k, st in list(out.items()):
        cat, series, side = (k.split("|") + ["", "", ""])[:3]
        shown = (pk.get("shown_series") or {}).get(f"{cat}-{side}") or {}
        floor = shown.get(series) if isinstance(shown, dict) else None
        if cat == "props" and floor:
            out[k] = dict(st, name=f"{st['name']}, {round(float(floor) * 100)} to {top}¢")
    return out


def _kind_share_words(k, st, cfg):
    cat, series, side = (k.split("|") + ["", "", ""])[:3]
    return shares_words(*kind_shares(cfg, cat, series, side or "yes", bool(st.get("behind"))))


def render_kinds_on_bet_now(g, cfg, today=None):
    """Practice section 3 (Dec 15): every kind that shows on Bet now, one label from her rule, its
    shares and its 3-week record on the picks that would have shown there. Dec 16: two bars, a
    pace line and the same headings as the practice kinds. Fills the page check's Record
    verdicts (_audit["record"])."""
    kinds = _live_kinds(g, cfg)
    audit = g.setdefault("_audit", {}).setdefault("record", {})
    if not kinds:
        return ""
    if today is None:
        try:
            today = _today(g)
        except (KeyError, TypeError, ValueError):
            today = datetime.now(EASTERN).date()
    sws = {}
    for k, st in kinds.items():
        lab = st.get("label") or STILL
        sws[k] = _kind_share_words(k, st, cfg)
        audit[k] = f"{lab}, {sws[k]}" if sws[k] else lab

    def extra(k, st):
        ko = st.get("kept_off")
        if ko and ko.get("n"):
            return (f"<span class='prsub'>Not counted here: {ko['n']:,} of its picks kept off Bet now by a "
                    f"practice rule ({_stat_words(ko)}).</span>")
        return ""
    body = _grouped(list(kinds.items()), ("call", "ahead", "close", "short"), True, today,
                    lambda k, st: sws[k], extra)
    return ("<div class='lbl'>Kinds on Bet now</div>"
            f"<p class='sub'>{len(kinds)} kinds show on Bet now. How the picks you see are doing, 1 share "
            "each, after the fee, grouped the same way.</p>" + body)


def render_started_keep(g, cfg):
    """Record (Dec 18, her yes): Bet now picks kept after their game starts (started_keep.py),
    graded on their own at 1 share after the fee until 100 have finished."""
    from .learning import RULE_PICKS
    from .started_keep import NAME
    d = g.get("startk") or {}
    mins, cents = started_hold(cfg)
    n = int(d.get("n") or 0)
    lab = _test_label(n, 21, d.get("pnl"))
    from .started_keep import SINCE as _KS
    out = [f"<div class='lbl'>{E(NAME)}</div><div class='card'>{_span_head(f'Every pick since {_short_day(_KS)}')}"
           f"<div class='vrow'><span class='prm'><span class='prt'>Kept up to {mins} minutes in</span>"]
    if n:
        out.append(_test_lines(d, each=True))   # Dec 21 (her "5) okay"): dollars first, like the other test cards
    elif d.get("logged"):
        out.append(f"<span class='prsub'>{_pl(d['logged'], 'pick')} shown after the start, none finished yet</span>")
    else:
        out.append("<span class='prsub'>None yet: it starts with the next Bet now pick still showing after its game starts</span>")
    if d.get("open") and n:
        out.append(f"<span class='prsub'>{d['open']} not finished yet</span>")
    out.append(f"</span>{_label_pill(lab)}</div>"
               f"<p class='muted'>Bet now picks still showing up to {mins} minutes into the game, while the price "
               f"is within {cents}¢ of tip-off.</p></div>")
    return "".join(out)


def _close_ratio(cfg):
    from .close_line import settings
    return settings(cfg)["ratio"]


def _test_lines(x, each=False):
    """Dec 21 (her "Build Record"): a test row's lines. '67 of 100 finished' or '156 finished, past the
    100 it needs'; 'won 117 where the app expected 118'; then the dollars at 1 share after the fee,
    with cents a share after them."""
    from .learning import RULE_PICKS
    n = int(x.get("n") or 0)
    if not n:
        return "<span class='prsub'>None finished yet</span>"
    first = f"{n:,} of {RULE_PICKS} finished" if n < RULE_PICKS else f"{n:,} finished, past the {RULE_PICKS} it needs"
    won = f"won {x['won']:,}" + (f" where the app expected {x['exp']:.0f}" if x.get("exp") is not None else "")
    pnl = float(x.get("pnl") or 0)
    money = f"{_money(pnl)} total" + (", 1 share each" if each else "") + f" · {_sc_even(pnl / n * 100, 'a share')}"
    return (f"<span class='prsub'>{E(first)}</span><span class='prsub'>{E(won)}</span>"
            f"<span class='prsub'><b class='{_gl(pnl)}'>{E(money)}</b></span>")


def render_close_line(g, cfg):
    """Record (Dec 19, her yes): NBA points Yes picks whose line is close to the player's recent
    average (close_line.py), every logged one since Nov 20, 1 share after the fee, judged at 100."""
    from .learning import RULE_PICKS
    from .close_line import NAME, settings
    if not settings(cfg)["enabled"]:
        return ""
    d = g.get("closek") or {}
    n = int(d.get("n") or 0)
    lab = _test_label(n, 21, d.get("pnl"))
    moved = settings(cfg).get("practice_from")
    if moved and n:
        lab = "Behind"   # Dec 21 (her "3) yes"): judged early, far behind, so practice only
    from .close_line import SINCE as _CS
    out = [f"<div class='lbl'>{E(NAME)}</div><div class='card'>{_span_head(f'Every pick since {_short_day(_CS)}')}"
           f"<div class='vrow'><span class='prm'><span class='prt'>Average under {_close_ratio(cfg):g} times the line</span>"]
    out.append(_test_lines(d, each=True))
    if d.get("open"):
        out.append(f"<span class='prsub'>{d['open']} not finished yet</span>")
    out.append(f"</span>{_label_pill(lab)}</div>"
               f"<p class='muted'>Points Yes where the last-10 average is under {_close_ratio(cfg):g}x the line."
               + (" Practice only since Dec 21: far behind." if moved else "") + "</p></div>")
    return "".join(out)


def render_home_away(g, cfg):
    """Record (Dec 19, her yes): NBA points No split by whether the player's team is at home
    (home_away.py), every logged pick since Nov 20, 1 share after the fee, judged at 100 each."""
    from .learning import RULE_PICKS
    from .home_away import NAME, SINCE as _HS
    d = g.get("homeaway") or {}
    out = [f"<div class='lbl'>{E(NAME)}</div><div class='card'>{_span_head(f'Every pick since {_short_day(_HS)}')}"]
    for k, title in (("home", "Player's team at home"), ("away", "Player's team away")):
        x = d.get(k) or {}
        n = int(x.get("n") or 0)
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{title}</span>")
        out.append(_test_lines(x))
        if x.get("open"):
            out.append(f"<span class='prsub'>{x['open']} not finished yet</span>")
        out.append(f"</span>{_label_pill(_test_label(n, 21, x.get('pnl')))}</div>")
    out.append("</div>")
    return "".join(out)


def render_early_late(g, cfg):
    """Record (Dec 21, her "Build Record"): Bet now player picks split by how long before the game
    they first showed (early_late.py), 1 share each at that first price, after the fee."""
    from .early_late import NAME, HOURS
    d = g.get("early_late") or {}
    if not d:
        return ""
    out = [f"<div class='lbl'>{E(NAME)}</div><div class='card'>"]
    days = _day_span(d) if d.get("first") else 0
    for k, title in (("early", f"Shown {HOURS}+ hours before the game"), ("late", f"Shown in the last {HOURS} hours")):
        x = d.get(k) or {}
        out.append(f"<div class='vrow'><span class='prm'><span class='prt'>{E(title)}</span>{_test_lines(x)}")
        if x.get("open"):
            out.append(f"<span class='prsub'>{x['open']} not finished yet</span>")
        out.append(f"</span>{_label_pill(_test_label(int(x.get('n') or 0), days, x.get('pnl')))}</div>")
    out.append("<p class='muted'>Bet now player picks since Nov 30, 1 share each at the first price shown, after the fee.</p></div>")
    return "".join(out)


def render_come_back(g, cfg, today):
    """Practice section 1 (Dec 15): every group of picks kept off Bet now, with today's
    practice-only picks. Dec 16 (her ask): every kind shows, under a heading that says why it's
    there, each with two bars (picks, days), a mark for after fees, and its pace."""
    ps = g.get("practice_sum") or {}
    groups = list((ps.get("groups") or {}).values())
    h = ["<div class='lbl'>Could a practice-only kind come back?</div>"
         f"<p class='sub'>{E(_RULE_SUB)} Nothing goes back to Bet now until you say so.</p>"]
    if groups:
        lat = ps.get("lately") or {}
        stops = closing.stopped_kinds(cfg, today)
        groups = [dict(st, week=(lat.get(st["name"]) or {}).get("week"), stopped=stops.get(st["name"]))
                  for st in groups]
        h.append(_LEGEND)
        h.append(_grouped([(st["name"], st) for st in groups], ("call", "close", "short", "behind", "stopped"),
                          False, today))
    h.append(render_open_practice(g, cfg, today))
    return "".join(h)


def render_lately(g, cfg, today):
    """Practice section 2 (Dec 15): the last game day and last 7 days by group, then Latest
    results and Still waiting, all at 1 share after the fee."""
    ps = g.get("practice_sum") or {}
    lat = ps.get("lately") or {}
    stake = int(cfg["picks"]["paper_stake"])
    h = ["<div class='lbl'>How it went lately</div>"]
    if lat and ps.get("last_day"):
        last = nice_day(ps["last_day"])
        d0, d1 = date.fromisoformat(ps["week_from"]), date.fromisoformat(ps["last_day"])
        wk = (f"{d0.strftime('%b')} {d0.day} to {d1.day}" if d0.month == d1.month
              else f"{d0.strftime('%b')} {d0.day} to {d1.strftime('%b')} {d1.day}")
        names = sorted((k for k in lat if k != "__live__"), key=lambda k: -lat[k]["week"]["n"])

        def cell(st):
            # Dec 16 (her screenshot): "won 4 of 5", and the amount in green or red like the rest of Record.
            if not st or not st.get("n"):
                return "<td class='muted'>–</td>"
            return (f"<td><small>won {st['won']:,} of {st['n']:,}</small>{_prac_money(st['pnl'])}"
                    f"<small>{E(_sc_even(st['pnl'] / st['n'] * 100, 'a share'))}</small></td>")

        def tr(name, d, cls=""):
            return f"<tr{cls}><th>{E(name)}</th>{cell(d['last'])}{cell(d['week'])}</tr>"
        # Dec 16 (her ask: no "N more kinds"): every kind shows in the table.
        body = "".join(tr(k, lat[k]) for k in names)

        def total(keys):
            out = {}
            for w in ("last", "week"):
                n = sum(lat[k][w]["n"] for k in keys)
                out[w] = {"n": n, "won": sum(lat[k][w]["won"] for k in keys), "pnl": sum(lat[k][w]["pnl"] for k in keys)}
            return out
        foot = tr("All practice-only picks", total(names), " class='vsum'")
        if "__live__" in lat:
            foot += tr("Picks that showed on Bet now", lat["__live__"], " class='vsum'")
        # Dec 16: the kind that won most often yet lost money in the 7 days, explained in plain words.
        why = ""
        losers = [k for k in names if lat[k]["week"]["n"] >= 20 and lat[k]["week"]["pnl"] < 0
                  and lat[k]["week"]["won"] >= 0.6 * lat[k]["week"]["n"] and lat[k]["week"].get("price_cents")]
        if losers:
            k = max(losers, key=lambda k: lat[k]["week"]["won"] / lat[k]["week"]["n"])
            w = lat[k]["week"]
            pc = round(w["price_cents"])
            lost = w["n"] - w["won"]
            why = (f"<p class='plain'><b>Why winning most can still lose</b><br><span class='muted'>{E(k)} won "
                   f"{w['won']:,} of {w['n']:,} in the last 7 days but lost {E(_money(w['pnl'])[1:])}. Those picks cost "
                   f"about {pc}¢ a share, so each win made about {100 - pc}¢ and each loss cost about {pc}¢, "
                   f"before the fee. The {_pl(lost, 'loss', 'losses')} outweighed the {_pl(w['won'], 'win')}."
                   "</span></p>")
        h.append("<div class='card'><p class='muted'>Practice, 1 share each, after the fee. Not your money.</p>"
                 "<table class='vtab lately'><thead><tr><th>Kind</th>"
                 f"<th>Last full day<br>{E(last)}</th><th>Last 7 days<br>{E(wk)}</th></tr></thead>"
                 f"<tbody>{body}</tbody>"
                 + f"<tbody>{foot}</tbody></table>"
                 "<p class='muted'>Won means picks that won, out of picks that finished. Last full day is the latest "
                 "day with finished picks; today's picks show here tomorrow, once they've finished.</p>"
                 + why + "</div>")
    t = g["totals"]
    if t["n"]:
        def res_row(r):
            res = r["result"]
            val = (f" · high was {E(_deg(r['settled_value']))}"
                   if r["settled_value"] and r["category"] == "weather" else "")
            d = describe(r, _stations(cfg))
            one = (r["pnl_dollars"] or 0) / stake if stake else 0
            return (f"<div class='vrow'><span class='prm'><span class='prt'>{E(d['title'])} · "
                    f"{r['side'].upper()}</span><span class='prsub'>{E(nice_day(r['market_date']))}{val}</span></span>"
                    f"<span class='prr'><span class='{_gl(one)}'>{E(res.capitalize())} {_money(one)}</span></span></div>")
        res = g["results"]
        # Dec 16 (her ask: no "See all" inside a fold): one list, and the heading says how many.
        shown = res[:30]
        h.append(f"<details class='fold2'><summary><b>Latest results · newest {len(shown)}</b><span>Practice, 1 "
                 "share each. Not your money.</span></summary><div class='card list'>"
                 + "".join(res_row(r) for r in shown) + "</div>" + _void_note(g) + "</details>")
    wait = render_waiting(g, cfg, today)
    if wait:
        import re as _re
        n_wait = len(g.get("waiting") or [])
        wait = _re.sub(r"^<h3>.*?</h3>", "", wait)
        ws = waiting_split(g, cfg, today)
        bits = [f"{len(ws['practice'])} practice-only still to play", f"{len(ws['live'])} on Bet now still to play",
                f"{len(ws['over'])} over, waiting for Kalshi to settle"]
        h.append(f"<details class='fold2'><summary><b>Still waiting · {n_wait}</b><span class='wsplit'>"
                 f"{E(' · '.join(bits))}</span></summary><div class='card'>{wait}</div></details>")
    return "".join(h)


def _void_note(g):
    """Dec 17: one plain line for picks Kalshi settled at a set price, so they don't just vanish."""
    n = g.get("void_n") or 0
    if not n:
        return ""
    return (f"<p class='muted'>{_pl(n, 'practice pick')} {'is' if n == 1 else 'are'} left out of every record: "
            "Kalshi settled them at a set price, not a win or a loss, because the player didn't play or the "
            "game was cancelled.</p>")


def _sc(c):
    """'+6.6¢' / '−1.6¢' with a true minus sign, like the money amounts."""
    return f"{'+' if c >= 0 else '−'}{abs(c):.1f}¢"


def _move_words(c):
    """A price move in cents: '+1.2¢ on average', or 'no move on average so far' when it rounds to zero."""
    return "no move on average so far" if round(float(c or 0), 1) == 0 else f"{_sc(float(c))} on average"


def _sc_even(c, after=""):
    """Dec 16: '+6.6¢ a share' or, when it rounds to zero, 'even so far' (never '+0.0¢')."""
    c = float(c or 0)
    if round(c, 1) == 0:
        return "even so far"
    return _sc(c) + (f" {after}" if after else "")


def _pl(n, one, many=None):
    """'1 check' / '2 checks': a count with its word, singular or plural."""
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _deg(v):
    """'54°' from a settled value like '54.00'."""
    try:
        f = float(v)
        return f"{f:g}°"
    except (TypeError, ValueError):
        return f"{v}°"


def render_practice_summary(g, cfg):
    """The Practice section's top card (Dec 15): last 3 weeks split by whether the picks would
    show on Bet now today, then all-time, all at 1 share after the fee."""
    ps = g.get("practice_sum") or {}
    if not ps or not (ps.get("ever") or {}).get("n"):
        return ""
    span = f"picks made {nice_day(ps['from'])} to {nice_day(ps['to'])}" if ps.get("from") else "last 3 weeks"
    rows = [("Would show on Bet now under today's rules", ps["live"]),
            ("Practice only under today's rules", ps["practice"]),
            ("All picks", ps["all"])]
    h = [f"<div class='card'><div class='lbl2'>Last 3 weeks · {E(span)}</div><div class='split'>"]
    for name, st in rows:
        h.append(f"<div><span>{E(name)} · won {st['won']:,} of {st['n']:,}</span>{_prac_money(st['pnl'])}</div>")
    ev = ps["ever"]
    h.append("</div><p class='muted'>All-time"
             + (f" since {E(nice_day(ps['ever_from']))}" if ps.get("ever_from") else "")
             + f": won {ev['won']:,} of {ev['n']:,}, {_money(ev['pnl'])} at 1 share. "
             + f"{g.get('open', 0)} still waiting.</p></div>")
    key = "".join(f"<div class='kkey'>{_label_pill(lab)}<span>{E(why)}</span></div>" for lab, _, why in LABEL_KEY)
    h.append(f"<div class='lbl2'>What the labels mean</div><div class='kkeys'>{key}</div>")
    return "".join(h)


def _game_day(r):
    """Dec 17 (her yes): the day of the game a bet was on (from its ticker), else the day it
    settled. Season-long and year-end markets fall back to the day they settled."""
    gd = ticker_date(r.get("ticker") if hasattr(r, "get") else r["ticker"])
    day = r["day"]
    try:
        status = r["status"]
    except (KeyError, IndexError):
        status = None
    if gd and status == "open":
        # Dec 23 (her "Yes do 1234"): a bet not settled yet goes by its game's date. Its day is
        # the day it was bet, so a bet on tonight's game read as last night's.
        return gd
    if not gd or (day and gd > day):
        return day
    return gd


def _cents_move(a, b):
    """'Average after fees up 1.1¢ a share from last night's games: now +1.8¢ a share.' (b is before, a
    is after), at 1 share after the fee. Dec 20 (her yes): the old '+1.1¢ a share last night' read like
    what last night's picks earned."""
    now = _sc_even(a.get("avg_cents"), "a share") if a.get("n") else "no finished picks"
    if not b or not b.get("n"):
        return f"First finished picks from last night's games: now {now}."
    d = round(float(a.get("avg_cents") or 0) - float(b.get("avg_cents") or 0), 1)
    if d == 0:
        return f"No change in the average after fees from last night's games: still {now}."
    return f"Average after fees {'up' if d > 0 else 'down'} {abs(d):.1f}¢ a share from last night's games: now {now}."


def _picks_move(a, b):
    """'17 more picks from last night's games: 241 now, past the 100 it needs.' Dec 20 (her yes): a
    plain count, not a '+' like money."""
    from .learning import RULE_PICKS
    n, d = int(a.get("n") or 0), int(a.get("n") or 0) - int((b or {}).get("n") or 0)
    tail = f"needs {RULE_PICKS}" if n < RULE_PICKS else f"past the {RULE_PICKS} it needs"
    if d <= 0:
        return f"No new finished picks from last night's games: {n:,} now, {tail}."
    return f"{d:,} more pick{'' if d == 1 else 's'} from last night's games: {n:,} now, {tail}."


def _reflect_kinds(g, cfg):
    """[(key, name, tag, after, before)] for every kind Record shows: Bet now kinds (kind_health,
    as on Record's Kinds on Bet now) and practice kinds (practice groups, as on Could a practice
    kind come back?). Before is the same kind without last night's games."""
    rb = g.get("reflect_before") or {}
    out = []
    bk = rb.get("kinds") or {}
    for k, st in _live_kinds(g, cfg).items():
        out.append((k, st["name"], ON_BET_NOW, st, bk.get(k)))
    bg = rb.get("groups") or {}
    for name, st in ((g.get("practice_sum") or {}).get("groups") or {}).items():
        out.append((name, name, PRACTICE_ONLY, st, bg.get(name)))
    return out


def _reflect_flag(head, why, name, tag, st, before):
    return (f"<div class='vrow kbar rflag'><span class='prm'><span class='rwhy'>{E(head)}</span>"
            f"<span class='khead'><span class='prt'>{E(name)} · {E(tag)}</span>"
            f"{_label_pill(st.get('label') or STILL)}</span>"
            f"<span class='prsub'>{E(why)}</span>{_two_bars(st)}"
            f"<span class='prsub'>{E(_picks_move(st, before))}</span>"
            f"<span class='prsub'>{E(_cents_move(st, before))}</span></span></div>")


def _test_cards():
    """Record's Ideas being tested, as (key, card renderer); Reflect names them the same way."""
    return (("cut", render_cut_practice), ("safer", render_safer_practice),
            ("waiting", render_waiting_practice), ("exec", render_exec_test), ("hourly", render_hourly_practice), ("wx", render_wx_practice),
            ("sure5", render_sure5_practice), ("pinnacle", render_pinnacle_practice),
            ("polymarket", render_polymarket_practice), ("ingame", render_ingame_practice),
            ("ingamefav", render_ingame_fav_practice), ("rebyes", render_reb_yes_practice), ("threes1", render_threes_one_practice),
            ("halves", render_ingame_half_practice), ("form", render_college_form_practice), ("newsrc", render_new_sources_practice),
            ("kindt", render_kind_tests_practice), ("depth", render_depth_practice), ("books", render_books_practice),
            ("combos", render_combo_test), ("gamelines", render_game_lines_nba),
            ("gamelinesnfl", render_game_lines_nfl))


def render_reflect(g, cfg, today):
    """Reflect (Dec 17, her yes): only what last night's games changed. Every kind's full row,
    every test and the practice totals stay on Record; Reflect points there. Real money first,
    then the kinds that changed (bars only on flags), every other kind that moved, tests ending
    this week, and this week's changes from the release notes."""
    from .changes import this_week
    rb = g.get("reflect_before") or {}
    day = rb.get("day") or (g.get("practice_sum") or {}).get("last_day")
    out = ["<section id='reflect'><h2>Reflect</h2>"
           "<p class='sub'>What last night's games changed. Every kind's full row, the tests and your "
           "totals stay on Record.</p>"]
    # 1. Your real money, by game day: last night and the night before.
    b = g.get("bets") or {}
    rows = b.get("rows") or []
    if day and rows:
        d1 = date.fromisoformat(day)
        d0 = (d1 - timedelta(days=1)).isoformat()
        fin = [r for r in rows if r["status"] in ("won", "lost", "sold")]

        def cell(rs):
            n = len(rs)
            if not n:
                return "<td class='muted'>–</td>"
            v = round(sum(r["pnl"] or 0 for r in rs), 2)
            return f"<td><b class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</b><small>{_pl(n, 'bet')}</small></td>"

        def on(rs, d):
            return [r for r in rs if _game_day(r) == d]
        app = [r for r in fin if r["followed_pick"]]
        own = [r for r in fin if not r["followed_pick"]]
        body = "".join(f"<tr><th>{nm}</th>{cell(on(rs, day))}{cell(on(rs, d0))}</tr>"
                       for nm, rs in (("App picks you bet", app), ("Your own bets", own)))
        body += f"<tr class='vsum'><th>All your bets</th>{cell(on(fin, day))}{cell(on(fin, d0))}</tr>"
        still = sum(1 for r in rows if r["status"] == "open" and _game_day(r) == day)
        out.append(f"<div class='lbl'>Your real money, last two game days</div><div class='card verdict'>"
                   f"<table class='vtab'><thead><tr><th></th><th>{E(nice_day(day))}</th><th>{E(nice_day(d0))}</th>"
                   f"</tr></thead><tbody>{body}</tbody></table><p class='muted'>Finished bets by the day of their "
                   "game, after Kalshi's fees."
                   + (f" {_pl(still, 'bet')} on {E(nice_day(day))} games {'isn' if still == 1 else 'aren'}'t settled yet."
                      if still else "")
                   + " Your totals are on <a href='#record'>Record</a>.</p></div>")
    # 2. What changed for each kind.
    out.append("<div class='lbl'>What last night's games changed for your kinds</div>"
               "<p class='sub'>Kinds on Bet now and practice-only kinds. Every kind's full row is on "
               "<a href='#record'>Record</a>. Practice, 1 share each, after the fee"
               + (f"; last night means games on {E(nice_day(day))}" if day else "") + ".</p>")
    kinds = _reflect_kinds(g, cfg) if day else []
    flags, moved, waiting = [], [], []
    for k, name, tag, st, bf in kinds:
        bf = bf or {}
        lab, was = st.get("label") or STILL, bf.get("label") or STILL
        came = int(st.get("n") or 0) - int(bf.get("n") or 0)
        if came <= 0:
            if lab in (BACK, MOVE):
                waiting.append((name, lab))
            continue
        grp, wasg = _kind_group(st), (_kind_group(bf) if bf else "short")
        up, wasup = float(st.get("pnl") or 0) > 0, float(bf.get("pnl") or 0) > 0
        if lab != was:
            flags.append((0, "Label changed", f"Was {was}, now {lab}.", name, tag, st, bf))
        elif grp == "close" and wasg == "short":
            flags.append((1, "Now on pace for a verdict", "Before last night it wasn't on pace to reach the "
                          "100 picks it needs. At last week's pace it now is.",
                          name, tag, st, bf))
        elif bf.get("n") and up != wasup:
            flags.append((2, "Ahead after fees now" if up else "No longer ahead after fees",
                          f"Was {_sc_even(bf.get('avg_cents'), 'a share')}.", name, tag, st, bf))
        else:
            moved.append((name, tag, st, bf))
            if lab in (BACK, MOVE):
                waiting.append((name, lab))
    if not kinds:
        out.append("<div class='card'><p class='muted'>Nothing to compare yet: no game day has finished picks.</p></div>")
    else:
        flags.sort(key=lambda f: (f[0], -int(f[5].get("n") or 0)))
        if flags:
            out.append(f"<div class='ghead'>Changed overnight · {len(flags)}</div>"
                       "<p class='sub'>The bars are Record's: picks, days tracked and after fees, now.</p>"
                       "<div class='card list'>" + "".join(_reflect_flag(*f[1:]) for f in flags) + "</div>")
        else:
            out.append("<p class='plain'>No kind changed its label, its group or its side of even last night.</p>")
        if moved:
            moved.sort(key=lambda m: -abs(float(m[2].get("avg_cents") or 0) - float((m[3] or {}).get("avg_cents") or 0)))
            items = "".join(f"<div class='vrow'><span class='prm'><span class='prt'>{E(n)} · {E(t)}</span>"
                            f"<span class='prsub'>{E(_picks_move(st, bf))}</span>"
                            f"<span class='prsub {_gl(float(st.get('avg_cents') or 0) - float((bf or {}).get('avg_cents') or 0))}'>"
                            f"{E(_cents_move(st, bf))}</span></span></div>" for n, t, st, bf in moved)
            out.append(f"<div class='ghead'>Every other kind with picks last night · {len(moved)}</div>"
                       "<p class='sub'>Biggest change a share first. Same label as before.</p>"
                       f"<div class='card list'>{items}</div>")
        if waiting:
            out.append("<p class='plain'>Still waiting for your word: "
                       + ", ".join(f"{E(n)} ({E(t)})" for n, t in waiting)
                       + ". Each one's row is on <a href='#record'>Record</a> under the same name.</p>")
    # 3. Tests whose verdict is this week: one line each, by the name Record gives it.
    soon = []
    for k, fn in _test_cards():
        due = VERDICT_DAYS.get(k)
        try:
            mm, dd = due.split()
            d = date(today.year, MONTHS_3[mm.upper()], int(dd))
            if d < today - timedelta(days=60):
                d = date(today.year + 1, d.month, d.day)
        except (AttributeError, ValueError, KeyError):
            continue
        if not today <= d <= today + timedelta(days=6):
            continue
        try:
            html_ = fn(g, cfg)
        except Exception:
            html_ = ""
        m = re.match(r"<div class='lbl'>(.*?)</div>", html_ or "")
        if m:
            soon.append((d, re.sub(r",? practice only$", "", html.unescape(m.group(1)))))
    if soon:
        soon.sort()
        out.append("<div class='lbl'>Tests ending this week</div><div class='card'>"
                   + "".join(f"<p class='plain'><b>{E(n)}</b> · verdict {E(nice_day(d.isoformat()))}</p>" for d, n in soon)
                   + "<p class='muted'>Their results are under Ideas being tested on <a href='#record'>Record</a>.</p></div>")
    # 4. What went live this week, newest first. Dec 27 (her yes to design fix 1): two sections that
    # each stand alone, the last two days open and the five days before under their own fold, each
    # with its own heading and dates, so the list no longer runs to 45 rows under one heading.
    wk = this_week(today)
    if wk:
        recent_from = today - timedelta(days=1)
        new, old = [x for x in wk if x[0] >= recent_from], [x for x in wk if x[0] < recent_from]

        def rows(items):
            return "".join(f"<div class='vrow'><span class='prm'><span class='khead'><span class='prt'>"
                           f"{E(nice_day(d.isoformat()))}</span><span class='ktag kt-new'>{E(t)}</span></span>"
                           f"<span class='prsub'>{E(x)}</span></span></div>" for d, t, x in items)

        def count(items):
            return f"{len(items)} change{'' if len(items) == 1 else 's'}, newest first."
        out.append(f"<div class='lbl'>What went live {E(_days_words(recent_from, today))}</div>"
                   + (f"<p class='sub'>{E(count(new))}</p><div class='card list'>{rows(new)}</div>" if new
                      else "<p class='sub'>Nothing went live these two days.</p>"))
        if old:
            o0 = today - timedelta(days=6)
            out.append(f"<details class='fold2'><summary><b>What went live {E(_days_words(o0, today - timedelta(days=2)))}"
                       f"</b><span>{E(count(old))} Tap to open the whole list.</span></summary>"
                       f"<div class='card list'>{rows(old)}</div></details>")
    out.append("</section>")
    return "".join(out)


def _days_words(d0, d1):
    """'Dec 26 and 27', 'Dec 21 to 25', 'Dec 31 and Jan 1' or 'Dec 27' for a span of days."""
    if d0 == d1:
        return f"{d0.strftime('%b')} {d0.day}"
    joint = " and " if (d1 - d0).days == 1 else " to "
    end = f"{d1.day}" if d0.month == d1.month else f"{d1.strftime('%b')} {d1.day}"
    return f"{d0.strftime('%b')} {d0.day}{joint}{end}"


def render_practice(g, cfg):
    """Record (Dec 15, her plan v3): Your money first (real bets only), then Practice: a summary,
    the label key, 1 could a practice kind come back, 2 how it went lately, 3 kinds on Bet now,
    4 ideas being tested, 5 how the app checks itself. Practice numbers are 1 share after the fee."""
    stake = int(cfg["picks"]["paper_stake"])
    today = _today(g)
    out = ["<section id='record'><h2>Record</h2>"
           "<p class='sub'>Your real money first. Then practice: a 1-share bet on every pick at Kalshi's real price, graded "
           "when the game or day ends. That record is how you know which picks to trust.</p>"]
    out.append("<div class='lbl'>Your money</div>")
    b = g.get("bets") or {}
    if b.get("rows") is not None and b.get("all") is not None:
        out.append(_verdict_card(b, g) or render_bets(b, cfg, part="summary"))
    t = g["totals"]
    if t["n"]:
        out.append(_seen_card(g))
    mine_vs = _record_mine(g, cfg)
    if mine_vs:
        out.append("<details class='fold2'><summary><b>You vs the app</b><span>The app's picks you bet next to "
                   "your own, and your own bets by price paid</span></summary>"
                   + mine_vs + "</details>")
    if b.get("rows") is not None and b.get("all") is not None and b["all"].get("n"):
        _a = b["all"]
        nfin = sum(1 for r in b["rows"] if r["status"] in ("won", "lost", "sold"))
        head = (f"Every finished bet · {nfin}" if nfin <= LIST_MAX
                else f"Your newest {LIST_MAX} finished bets")
        out.append(f"<details class='fold2'><summary><b>{head}</b><span>Newest first. "
                   + ("All of them count in the totals above" if nfin > LIST_MAX else "Each with what it made after fees")
                   + "</span></summary>" + render_bets(b, cfg, part="list") + "</details>")
        out.append("<details class='fold2'><summary><b>Results by type, all time</b><span>Weather, sports, "
                   "crypto and the rest, after fees</span></summary>" + render_bets(b, cfg, part="bytype")
                   + "</details>")
    out.append("<div class='lbl'>Practice</div><p class='sub'>A practice bet on every pick, 1 share each at Kalshi's real price, after "
               "Kalshi's fee. No real money. Each pick counts once, under the rule that keeps it off Bet now "
               "today. What changed after last night is on <a href='#reflect'>Reflect</a>.</p>")
    if not t["n"]:
        out.append(f"<div class='card'><p class='plain'>No results yet. {g['open']} practice bet(s) are waiting "
                   "to finish (weather the morning after, games once they end).</p></div>")
    try:
        out.append(render_practice_summary(g, cfg))
    except Exception as e:
        print(f"  note: practice summary skipped: {e}")
    try:
        out.append(render_come_back(g, cfg, today))
    except Exception as e:
        print(f"  note: come-back list skipped: {e}")
    out.append(render_lately(g, cfg, today))
    out.append(render_kinds_on_bet_now(g, cfg, today))
    try:
        out.append(render_started_keep(g, cfg))
    except Exception as e:
        print(f"  note: kept-after-start row skipped: {type(e).__name__}")
    try:
        out.append(render_close_line(g, cfg))
    except Exception as e:
        print(f"  note: close-line row skipped: {type(e).__name__}")
    try:
        out.append(render_home_away(g, cfg))
    except Exception as e:
        print(f"  note: home and away row skipped: {type(e).__name__}")
    try:
        out.append(render_early_late(g, cfg))
    except Exception as e:
        print(f"  note: early vs late row skipped: {type(e).__name__}")
    # 4. Ideas being tested, soonest verdict first; the experiments fold keeps its cards.
    tests = []
    for name, fn in _test_cards():
        try:
            html = fn(g, cfg)
        except Exception:
            html = ""   # a practice card never stops the page from publishing
        if html:
            try:
                line = _practice_headline(name, g)
            except Exception:
                line = ""
            due = VERDICT_DAYS.get(name)
            try:
                past = _past_verdict(name, g)
            except Exception:
                past = None
            tests.append((_month_day_key(due), _fold_practice(html, line, due, past, TEST_PILLS.get(name))))
    tests.sort(key=lambda x: x[0])
    exp = [render_longshot(g), render_tennis(g), render_tennis_gaps(g)]
    out.append(f"<div class='lbl'>Ideas being tested</div><p class='sub'>Each tries an idea at 1 share, Kalshi's real "
               "price after fees, before it goes on Bet now, and ends on a date with a verdict. Soonest first.</p>"
               f"<div class='ptests'>{''.join(x[1] for x in tests)}"
               "<details class='fold2'><summary><b>Experiments</b><span>Long-shot No and tennis</span></summary>"
               f"{''.join(exp)}</details></div>")
    # Dec 20 (her yes, look check): the city folds sat inside the Experiments fold, a fold inside a
    # fold. Temperature odds has its own heading on Record now, right under Experiments.
    out.append(render_ranges(g, cfg, today))
    # 5. How the app checks itself.
    checks = []
    try:
        learned = render_learning(g)
    except Exception:
        learned = ""   # the learning card never stops the page from publishing
    if learned:
        checks.append(learned)
    math = [render_closing(g)]
    if t["n"]:
        pnl = (t["pnl"] or 0) / stake if stake else 0
        math.append(f"<p class='plain'>Of <b>{t['n']:,}</b> finished picks, <b>{t['w']:,}</b> won. At 1 share "
                    f"each, the app would be <b class='{_gl(pnl)}'>{'up' if pnl >= 0 else 'down'} ${abs(pnl):,.2f}</b> "
                    "after fees, all-time.</p>")
        if len(g["by_cat"]) > 1:
            math.append("<h3>By type, all-time, 1 share</h3><div class='split'>")
            for c in g["by_cat"]:
                v = (c["pnl"] or 0) / stake if stake else 0
                math.append(f"<div><span>{E(CATEGORY_NAMES.get(c['category'], c['category'] or ''))}: "
                            f"won {c['w']:,} of {c['n']:,}</span>{_prac_money(v)}</div>")
            math.append("</div><p class='muted'>Likely, small gain picks have their own row, so a sport's row "
                        "here leaves them out.</p>")
        if g.get("by_band"):
            math.append("<h3>Did the likely ones win? All-time, 1 share</h3><div class='split'>")
            for bb in g["by_band"]:
                v = (bb["pnl"] or 0) / stake if stake else 0
                rate = bb["w"] / bb["n"] if bb["n"] else 0
                math.append(f"<div><span>App said {BANDS[bb['band']].lower()}: won {bb['w']:,} of {bb['n']:,} "
                            f"({rate:.0%})</span>{_prac_money(v)}</div>")
            math.append("</div><p class='muted'>If the app is honest, picks it gives 80% or more should win "
                        "about 8 or 9 times in 10.</p>")
        math.append(render_vs_kalshi(g))
    math.append(render_closing_games(g))
    math.append(render_calibration(g.get("calibration")))
    math.append(render_weather_checks(g))
    checks.append("<details class='fold2'><summary><b>Is the math honest?</b><span>Did the likely picks win as "
                  "often as the app said, did Kalshi's price move toward them, and the weather math</span>"
                  f"</summary>{''.join(math)}</details>")
    safe = render_safe_legs(g, cfg) if (cfg.get("combos") or {}).get("enabled") else ""
    if safe:
        checks.append(safe)
    out.append("<div class='lbl'>How the app checks itself</div>" + "".join(checks))
    out.append("</section>")
    return "".join(out)


def _month_day_key(d):
    """Sort key for 'Dec 18' / 'Jan 5' (Jan after Dec); undated last."""
    if not d:
        return (9, 0)
    mon, day = d.split()
    return ({"Nov": 0, "Dec": 1, "Jan": 2, "Feb": 3}.get(mon, 8), int(day))


def render_closing_games(g):
    """Single games: did Kalshi's price move toward the app's pick before the game started?"""
    d = (g.get("closing_games") or {}).get("game")
    if not d:
        return ""
    if d["n"] < 25:
        verdict = "Too few yet"
    elif d["cents"] >= 1 and d["beat"] / d["n"] >= 0.5:
        verdict = "Price moves its way"
    elif d["cents"] <= -1:
        verdict = "Price moves against it"
    else:
        verdict = "No clear edge"
    return (f"<h3>Game picks: closing price check</h3><p class='plain'>Kalshi's price moved toward the "
            f"app's game picks before the start in <b>{d['beat']:,} of {d['n']:,}</b>, "
            f"{_move_words(d['cents'])}: <b>{E(verdict)}</b>.</p><p class='muted'>About 25 game picks before this means much. "
            "It shows up long before wins and losses settle down.</p>")


def render_weather_checks(g):
    """What Kalshi's rules say each city settles on, and each city's learned warm or cold lean."""
    w = ((g["notes"].get("counts") or {}).get("_weather")) or {}
    rules, bias, warns = w.get("rules") or [], w.get("bias") or {}, w.get("warnings") or []
    if not (rules or bias or warns):
        return ""
    h = ["<h3 class='sech'>Weather checks</h3><div class='card'>"]
    if warns:
        h.append("<ul>" + "".join(f"<li>⚠️ {E(x)}</li>" for x in warns[:8]) + "</ul>")
    if rules:
        srcs = sorted({r["source"] for r in rules})
        if srcs == ["NWS climate report"] and all(r["station_named"] for r in rules):
            h.append("<p class='plain'>Kalshi's rules for every city still say they settle on the NWS climate "
                     "report at the station the app reads.</p>")
        elif not warns:
            h.append("<p class='plain'>Settles on: " + E(", ".join(f"{r['city']} {r['source']}" for r in rules))
                     + ".</p>")
    if bias:
        rows = []
        for city, b in sorted(bias.items()):
            if b["used"]:
                lean = "warmer" if b["used"] > 0 else "cooler"
                rows.append(f"{E(city)}: forecasts nudged {abs(b['used']):.1f}° {lean} "
                            f"(from {b['days']} days)")
            else:
                need = max(0, 3 - b["days"])
                rows.append(f"{E(city)}: no nudge yet" + (f" ({need} more settled days needed)" if need else
                                                         " (misses even out)"))
        h.append("<p class='muted'>Each city's own lean, learned from the last 30 days of misses: "
                 + "; ".join(rows) + ".</p>")
    spread = w.get("spread") or {}
    used = {c: v["used"] for c, v in spread.items() if v.get("used")}
    if used:
        h.append("<p class='muted'>How far off each city's day-before forecast usually is, learned from its own "
                 "misses: " + "; ".join(f"{E(c)} about {v:.1f}°" for c, v in sorted(used.items()))
                 + ". Cheap long shots look worse when this is narrower, and weather bets under 20¢ are skipped.</p>")
    offs = w.get("offsets") or {}
    if offs:
        five = sorted(c for c, v in offs.items() if v.get("kind") == "5-minute")
        hourly = sorted(c for c, v in offs.items() if v.get("kind") != "5-minute")
        parts = []
        if five:
            parts.append(E(", ".join(five)) + " report about every 5 minutes, so the official high is usually the "
                         "best reading itself, sometimes 1° either side")
        if hourly:
            parts.append(E(", ".join(hourly)) + " reports once an hour, so the official high usually lands "
                         "about 1° above the best hourly reading")
        h.append("<p class='muted'>On the day itself: " + "; ".join(parts)
                 + ". Each station keeps learning this from its own days, and the official high is never below "
                 "the station's 6-hour maximum.</p></div>")
    else:
        h.append("<p class='muted'>On the day itself, the app also counts that the official high usually lands "
                 "about 1° above the best hourly reading, and never below the station's 6-hour maximum.</p></div>")
    return "".join(h)


def render_longshot(g):
    """The long-shot No test: pretend bets only, kept out of the picks and the record above."""
    s = g.get("longshot")
    out = ["<h3>Long-shot No test</h3><p class='muted'>Practice only, never a pick, and never bet for you. "
           "From 4 to 8 PM the day before, when a temperature range for the next day costs 1 to 4¢ Yes, the "
           "app logs a 1-share practice No bet at Kalshi's price. Traders report these win about 99 times in 100 for "
           "about 1¢ each, but one loss can wipe out weeks of gains. This shows which is true here.</p>"]
    if not s or not s["logged"]:
        out.append("<p class='plain'>None logged yet.</p>")
        return "".join(out)
    if s["done"]:
        pnl = s["pnl"]
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Won <b>{s['won']:,} of {s['done']:,}</b>, {word} "
                   f"<b class='{'won' if pnl >= 0 else 'lost'}'>${abs(pnl):,.2f}</b> after fees"
                   + (f". Worst single loss {_money(s['worst'])}" if s["worst"] < 0 else "")
                   + f". {s['logged'] - s['done']} still waiting.</p>")
    else:
        out.append(f"<p class='plain'>{s['logged']} logged, none finished yet.</p>")
    return "".join(out)


def render_tennis(g):
    """The tennis comeback test: pretend bets only, kept out of the picks and the record above."""
    rows = g.get("tennis") or []
    out = ["<h3>Tennis comeback test</h3><p class='muted'>Practice only, never a pick. When a player "
           "who was 60% or more before the match loses the first set, the app logs a 1-share practice bet on "
           "them at that moment. It checks at each update, so it only catches some of these.</p>"]
    done = [r for r in rows if r["result"]]
    if not rows:
        out.append("<p class='plain'>None caught yet. Most of the tennis tour is off until late December.</p>")
        return "".join(out)
    if done:
        w = sum(1 for r in done if r["result"] == "won")
        pnl = sum(r["pnl_dollars"] or 0 for r in done)
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Won <b>{w:,} of {len(done):,}</b>, {word} "
                   f"<b class='{'won' if pnl >= 0 else 'lost'}'>${abs(pnl):,.2f}</b> after fees. "
                   "It takes dozens of these before the record means much.</p>")
    out.append("<table>")
    for r in rows[:6]:
        res = r["result"] or "waiting"
        money = f"<br><span class='{_gl(r['pnl_dollars'])}'>{_money(r['pnl_dollars'])}</span>" if r["result"] else ""
        out.append(f"<tr><td>{E(r['player'])} vs {E(r['opponent'] or '')}<br><span class='muted'>"
                   f"Was {_c(r['pre_price'])} before, lost set 1 {E(r['first_set'] or '')}, "
                   f"logged at {_c(r['price'])}</span></td>"
                   f"<td class='r'><span class='{res}'>{res}</span>{money}</td></tr>")
    out.append("</table>")
    return "".join(out)


def render_tennis_gaps(g):
    """The tennis ratings check: pretend bets only, never picks."""
    rows = g.get("tennis_gaps") or []
    out = ["<h3>Tennis ratings check</h3><p class='muted'>Practice only, never a pick. Before a match, when "
           "Tennis Abstract's player ratings give someone at least 15 points more than Kalshi's price, the "
           "app logs a 1-share practice bet on them. The ratings don't know about injuries or news, so a gap often "
           "means the market knows something. This shows whether the gaps pay.</p>"]
    if not rows:
        out.append("<p class='plain'>None logged yet. Most of the tennis tour is off until late December.</p>")
        return "".join(out)
    done = [r for r in rows if r["result"]]
    if done:
        w = sum(1 for r in done if r["result"] == "won")
        pnl = sum(r["pnl_dollars"] or 0 for r in done)
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Won <b>{w:,} of {len(done):,}</b>, {word} "
                   f"<b class='{'won' if pnl >= 0 else 'lost'}'>${abs(pnl):,.2f}</b> after fees.</p>")
    out.append("<table>")
    for r in rows[:6]:
        res = r["result"] or "waiting"
        money = f"<br><span class='{_gl(r['pnl_dollars'])}'>{_money(r['pnl_dollars'])}</span>" if r["result"] else ""
        out.append(f"<tr><td>{E(r['player'])} vs {E(r['opponent'] or '')}<br><span class='muted'>"
                   f"Ratings {_pct(r['elo_prob'])} on {E(r['surface'] or 'hard')}, Kalshi {_c(r['price'])}"
                   f"</span></td><td class='r'><span class='{res}'>{res}</span>{money}</td></tr>")
    out.append("</table>")
    return "".join(out)


def render_calibration(cal):
    """Weather only: when the app said a range had X% chance, how often did it happen?"""
    if not cal:
        return ""
    h = ["<h3 id='honest' class='sech'>Is the app's weather math honest?</h3>"
         "<p class='sub'>Every day the app gives each high-temperature range a chance. This checks those "
         "chances against what actually happened.</p><div class='card'>"]
    for c in cal:
        lo, hi = [int(x) / 100 for x in c["band"].rstrip("%").split("-")]
        got = c["happened"]
        if c["n"] < 20:
            v = "<span class='verdict muted'>too few to tell yet</span>"
        elif got < lo - 0.03:
            v = "<span class='verdict off'>app too sure</span>"
        elif got > hi + 0.03:
            v = "<span class='verdict off'>app not sure enough</span>"
        else:
            v = "<span class='verdict ok'>about right ✓</span>"
        h.append(f"<div class='plain'>When the app said <b>{c['band'].replace('-', '% to ')}</b>, it happened "
                 f"<b>{_pct(got)}</b> of the time <span class='muted'>({_pl(c['n'], 'range')})</span> · {v}</div>")
    h.append("<p class='muted'>\"About right\" means the app's chances can be taken at face value for "
             "that band. Give it a few weeks before trusting it.</p></div>")
    return "".join(h)


def _row_title(n, cfg, mine=None):
    """One line naming a bet in a table: what, the day, and the side."""
    d = describe(n, _stations(cfg))
    icon = {"weather": "🌡️", "combo": "🔗"}.get(n["category"]) or LEAGUE_ICONS.get(n["city"], "🎟️")
    note = _mine_note(n["ticker"], n["side"], mine, short=True)
    return (f"{icon} {E(d['title'])}<br><span class='muted'>Bet {n['side'].upper()} · "
            f"{E(nice_day(n['market_date']))}</span>" + (f"<br>{note}" if note else ""))


def _day_of(dstr, today):
    try:
        d = date.fromisoformat(dstr) if dstr else None
    except (TypeError, ValueError):
        d = None
    if d is not None and d < today:
        d = today  # still open, so it's something you can act on today
    return d


def _day_label(d, today):
    if d is None:
        return "Date not listed", ""
    n = (d - today).days
    nice = f"{d.strftime('%a %b')} {d.day}"
    if n == 0:
        return "Today", nice
    if n == 1:
        return "Tomorrow", nice
    return nice, ""


def _by_day(items, day_fn, today):
    """[(date or None, [items])], today first, unknown dates last."""
    groups = defaultdict(list)
    for it in items:
        groups[_day_of(day_fn(it), today)].append(it)
    return sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0] or today))


def _day_head(d, today, count_words, day_id=""):
    big, small = _day_label(d, today)
    small = f" <span class='dsub'>{E(small)}</span>" if small else ""
    return (f"<h3 class='dayh'{day_id}><span>{E(big)}{small}</span>"
            f"<span class='dcount'>{count_words}</span></h3>")


def _bets_short(b):
    """One line above your open bets: 'As of 2:00 PM. Prices refresh every minute; a new bet shows within
    about a minute.'"""
    t = None
    try:
        if (b or {}).get("updated_at"):
            t = datetime.fromisoformat(b["updated_at"]).astimezone(EASTERN)
    except ValueError:
        t = None
    head = f"As of {t.strftime('%I:%M %p').lstrip('0')}. " if t else ""
    return head + "Prices refresh every minute; a new bet shows within about a minute."


def _bets_asof(b):
    """' Your bets as of Thu 11:27 AM ET. ...' (with a leading space), or ''.
    The app reads your Kalshi account once a run, so a bet placed after that
    read has no "You bet this" mark until the next run."""
    if not (b or {}).get("updated_at"):
        return ""
    try:
        t = datetime.fromisoformat(b["updated_at"]).astimezone(EASTERN)
    except ValueError:
        return ""
    return (f" Your bets as of {t.strftime('%a')} {t.strftime('%I:%M %p').lstrip('0')} ET. "
            "A bet you place after that shows on My bets and Game day within about a minute while the page "
            "is open.")


def _bet_on(mine, p):
    """True when your Kalshi account shows this pick: held, sold, settled or an order waiting."""
    m = (mine or {}).get((p["ticker"], p["side"]))
    return bool(m and (m.get("open") or m.get("done") or m.get("waiting")))


def _held_other_line(mine, p):
    """Your still-open bet (or waiting order) on the same player, stat and side at
    another line, like No on 5+ threes when the pick is No on 3+. You don't need
    both, so the pick moves to You have. Player props only: another weather range
    or another team is a different bet, not the same one at a safer line.
    Returns that bet's ticker, or None."""
    base, _, suf = (p["ticker"] or "").rpartition("-")
    if not base or not re.fullmatch(r"\d+(\.\d+)?", suf):
        return None
    for (t, s), m in sorted((mine or {}).items()):
        b2, _, s2 = t.rpartition("-")
        if (s == p["side"] and t != p["ticker"] and b2 == base and re.fullmatch(r"\d+(\.\d+)?", s2)
                and (m.get("open") or m.get("waiting"))):
            return t
    return None


def _held_count(mine, p):
    """Shares of this pick in your account now: held plus orders waiting to fill (0 if none)."""
    m = (mine or {}).get((p["ticker"], p["side"])) or {}
    return float(m.get("open") or 0) + float(m.get("waiting") or 0)


def cap_likely(rows, cfg, mine, show):
    """Dec 25 (her yes to the drawing): Bet now shows the `show` likeliest small-gain picks she can
    bet, counted after practice-only, hidden and held picks are dropped. Before, the cap came first,
    so practice kinds filled it (Dec 25 9 AM: 61 passed, 2 showed). Held ones all stay, for You have.
    Returns (rows kept, how many more passed than shown). Rows come likeliest first."""
    held, bet = set(), []
    for i, n in enumerate(rows):
        if is_hidden(n, cfg):
            continue
        if _have(mine or {}, n):
            held.add(i)
        elif not closing.practice_only(n, cfg):
            bet.append(i)
    keep = held | set(bet[:max(0, show)])
    return [n for i, n in enumerate(rows) if i in keep], max(0, len(bet) - max(0, show))


def _kept_after_start(p):
    try:
        return p["tip_price"] is not None
    except (KeyError, IndexError, TypeError):
        return False


def more_counts(plan):
    """Bet now's cards across every day, split the way the "more passed" line names them:
    (likeliest small-gain picks under the cap, picks with a bigger gain, small-gain picks kept
    after their game started). Bigger-gain picks and kept ones show on top of the cap."""
    likeliest = bigger = kept = 0
    for _, groups in plan:
        for p, k in groups["now"]:
            if k == "likely":
                if _kept_after_start(p):
                    kept += 1
                else:
                    likeliest += 1
            else:
                bigger += 1
    return likeliest, bigger, kept


def more_note(plan, more, show):
    """Dec 31 (her "Build both", on the drawing): "Showing the 8 likeliest and 1 with a bigger gain.
    24 more passed but aren't shown." Every card on Bet now is named, so the numbers add up to the
    count. None when nothing was left out, or fewer than `show` likeliest made it to the page."""
    likeliest, bigger, kept = more_counts(plan)
    if more <= 0 or likeliest < show:
        return None
    parts = [f"the {likeliest} likeliest"]
    if bigger:
        parts.append(f"{bigger} with a bigger gain")
    if kept:
        parts.append(f"{kept} kept after {'its game' if kept == 1 else 'their games'} started")
    shown = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return (f"Showing {shown}. {more} more passed but {'isn' if more == 1 else 'aren'}'t shown.")


def _have(mine, p):
    """Goes under You have: you bet this pick, or the same player, stat and side at another line."""
    return _bet_on(mine, p) or bool(_held_other_line(mine, p))


def _start_ms(starts, p):
    """When the pick's game starts, as milliseconds since 1970 (what the page script uses), or None."""
    s = (starts or {}).get(p["ticker"])
    if not s:
        return None
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int(t.timestamp() * 1000)


def _game_of(g, ticker):
    """(game key, 'Brooklyn at Charlotte') for a sports or player bet, or (None, None)."""
    k = game_key(ticker)
    if not k:
        return None, None
    name = (g.get("game_names") or {}).get(k)
    if not name:
        a, h = game_codes(ticker)
        name = f"{a} at {h}"
    return k, name


def _game_start_ms(g, ticker):
    """When the bet's game starts: its own start time; else its twin listing's (KXNBAPTSPROT-...
    for KXNBAPTS-...); else the start most of the same game's markets have. Dec 28 (her yes,
    "Started" fix): the last step took the earliest, so one market saved with Friday's start made
    a Sunday game's heading read Started while its bet lines read Sunday."""
    starts = g.get("starts") or {}
    ms = _start_ms(starts, {"ticker": ticker})
    if ms is not None:
        return ms
    tw = closing.twin_ticker(ticker)
    if tw:
        ms = _start_ms(starts, {"ticker": tw})
        if ms is not None:
            return ms
    if "_game_starts" not in g:
        by = {}
        for t, st in starts.items():
            k = game_key(t)
            if k and st:
                by.setdefault(k, []).append(st)
        g["_game_starts"] = {k: _start_ms({"x": closing.majority_start(v)}, {"ticker": "x"}) for k, v in by.items()}
    return g["_game_starts"].get(game_key(ticker))


def pick_order(p, start_ms, now_ms):
    """In start order, earliest first, so games already under way come before the ones
    still to start; then the app's highest chance. Picks with no start time (weather) go last."""
    return (start_ms if start_ms is not None else float("inf"), -p["prob"], p["ticker"])


SORT_BAR = ("<div class='sortbar'>Sort by <button type='button' data-sort='time'>Game time</button>"
            "<button type='button' data-sort='chance'>Chance</button></div>")


TAB_JS = r"""<script>(function(){
/* Dec 7 (UX): each tab is its own screen. Tapping a tab shows only its section and keeps your
   place on the others; tapping the tab you're on goes back to the top. A link to something on
   another tab opens that tab. Without scripts (the emailed copy) every section still shows. */
var secs=[].slice.call(document.querySelectorAll('main>section[id]'));if(secs.length<2)return;
var tabs=[].slice.call(document.querySelectorAll('.tabs a[data-tab]')),pos={},cur=null;
function find(id){var t=id&&document.getElementById(id);if(!t)return null;
 var s=secs.indexOf(t)>=0?t:t.closest('main>section[id]');return s?{s:s,t:t}:null;}
function show(id,first){var f=find(id)||find(cur)||{s:secs[0],t:secs[0]},s=f.s,changed=cur!==s.id;
 if(cur&&changed)pos[cur]=window.scrollY;cur=s.id;
 secs.forEach(function(x){x.hidden=x!==s;});
 tabs.forEach(function(a){var on=a.dataset.tab===s.id;a.classList.toggle('cur',on);
  if(on)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
 try{sessionStorage.setItem('kw-tab',s.id);}catch(e){}
 if(f.t!==s)f.t.scrollIntoView();else if(changed&&!first)window.scrollTo(0,pos[s.id]||0);
 if(window.kwSeg)window.kwSeg();}
function go(id){try{history.replaceState(null,'','#'+id);}catch(e){}show(id);}
tabs.forEach(function(a){a.addEventListener('click',function(e){e.preventDefault();
 if(a.dataset.tab===cur){window.scrollTo({top:0,behavior:'smooth'});return;}go(a.dataset.tab);});});
document.addEventListener('click',function(e){var a=e.target.closest('main a[href^="#"]');if(!a)return;
 var id=a.getAttribute('href').slice(1),f=find(id);if(f&&f.s.id!==cur){e.preventDefault();go(id);}});
window.addEventListener('hashchange',function(){show(location.hash.slice(1));});
var start=location.hash.slice(1);if(!find(start)){try{start=sessionStorage.getItem('kw-tab')||'';}catch(e){start='';}}
show(start,true);
})();</script>"""


def tools_menu(fold=False):
    """The Sort menu at the top of Picks: game time or chance, and fold or open every day."""
    return ("<div class='tools'><details class='menu'><summary>Sort: <span class='msort'>Game time</span>"
            "</summary><div class='menupop'>" + SORT_BAR + (FOLD_BAR if fold else "") + "</div></details></div>")


MENU_JS = r"""<script>(function(){
/* The small Sort menu closes after a choice, or when you tap anywhere else. */
document.addEventListener('click',function(e){
 document.querySelectorAll('details.menu[open]').forEach(function(m){
  if(!m.contains(e.target)||e.target.closest('.menupop button'))m.open=false;});});
})();</script>"""


SORT_JS = r"""<script>(function(){
/* Sort picks by game time (earliest first, so started games lead) or by the app's chance
   (started games last there). Remembers your choice.
   Sorted by time, the picks get a small header for each start time. */
var KEY='kw-sort-v1',mode='time';try{mode=localStorage.getItem(KEY)||'time';}catch(e){}
function key(el,now){var s=+el.dataset.start||0,p=+el.dataset.prob||0,st=(s&&s<=now)?1:0,t=s||9e15;
 return mode==='chance'?[st,-p,t,'']:[t,el.dataset.game||'',-p,''];}
function label(s,now){if(!s)return 'No set start time';if(s<=now)return 'Started';
 var t='';try{t=new Date(s).toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',timeZone:'America/New_York'})+' ET';}catch(e){}
 var m=Math.round((s-now)/60000);return m<60?'Starts in '+m+' min · '+t:m<180?'Starts in '+Math.round(m/60)+' hr · '+t:t;}
/* By time, bets on the same game sit together under one header naming the game, so you can
   place all of one game's bets at once. */
/* Dec 14 redesign, on her yes: each game is its own card. The header names the game with its
   sport, then the start time, how soon, and how many bets it has, so the rows can be just the bets. */
function when(s,now){if(!s)return '';if(s<=now)return 'Started';
 var t='';try{t=new Date(s).toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',timeZone:'America/New_York'});}catch(e){}
 var m=Math.round((s-now)/60000);return t+(m<60?' · in '+m+' min':m<720?' · in '+Math.round(m/60)+' hr':'');}
function heads(box,now){var on=mode==='time'&&!!box.closest('#picks');box.classList.toggle('bytime',on);if(!on)return;
 var groups=[],cur=null;
 [].slice.call(box.children).forEach(function(el){el.classList.remove('glast');if(el.hidden)return;
  var k=(el.dataset.gname||'')+'|'+label(+el.dataset.start||0,now);
  if(!cur||cur.k!==k){cur={k:k,rows:[]};groups.push(cur);}cur.rows.push(el);});
 groups.forEach(function(g){var el=g.rows[0],s=+el.dataset.start||0,t=document.createElement('div');
  t.className='tgrp'+(el.dataset.gname?' tgame':'');
  var em=((el.querySelector('.prk')||{}).textContent||'').split(' ')[0],n=g.rows.length;
  var nm=document.createElement('b');nm.textContent=el.dataset.gname?(em?em+' ':'')+el.dataset.gname:(s?label(s,now):'Other picks');
  var sub=document.createElement('span');var w=el.dataset.gname?when(s,now):'';
  sub.textContent=(w?w+' · ':'')+n+(n===1?' pick':' picks');
  t.appendChild(nm);t.appendChild(sub);box.insertBefore(t,el);g.rows[n-1].classList.add('glast');});}
function apply(){var now=Date.now();
 document.querySelectorAll('.sortable').forEach(function(box){
  box.querySelectorAll('.tgrp').forEach(function(t){t.remove();});
  var els=[].slice.call(box.children);
  els.sort(function(a,b){var x=key(a,now),y=key(b,now);for(var i=0;i<4;i++){if(x[i]!==y[i])return x[i]<y[i]?-1:1;}return 0;});
  els.forEach(function(e){box.appendChild(e);});heads(box,now);});
 document.querySelectorAll('.sortbar button').forEach(function(b){b.classList.toggle('on',b.dataset.sort===mode);});
 document.querySelectorAll('.menu .msort').forEach(function(e){e.textContent=mode==='chance'?'Chance':'Game time';});}
window.kwSort=apply;
document.querySelectorAll('.sortbar button').forEach(function(b){b.addEventListener('click',function(){
 mode=b.dataset.sort;try{localStorage.setItem(KEY,mode);}catch(e){}apply();});});
apply();
})();</script>"""


NOTES_JS = r"""<script>(function(){
/* Dec 14 redesign, on her yes: a pick row shows one note, the one that matters most for what to do
   now (wait, then a price drop, then a warning, then what you already have). The rest are listed
   when you open the pick, and the row says "+1 more". Wait dims the order box: it isn't time yet. */
var PRI=['flag-started','flag-early','flag-drop','flag-stop','flag-ls','flag-close','flag-weak','flag-add','flag-have','flag-small'];
function rank(f){for(var i=0;i<PRI.length;i++)if(f.classList.contains(PRI[i]))return i;return 99;}
function vis(f){if(f.hidden||f.style.display==='none')return false;
 if((f.classList.contains('flag-add')||f.classList.contains('flag-have'))&&f.closest('.sortable.bet'))return false;
 for(var p=f.parentElement;p&&!p.classList.contains('prs');p=p.parentElement)if(p.hidden)return false;return true;}
function one(el){var fl=[].slice.call(el.querySelectorAll('.prs .flag'));
 fl.forEach(function(f){f.classList.remove('top');});
 var on=fl.filter(vis).sort(function(a,b){return rank(a)-rank(b);}),top=on[0];
 if(top)top.classList.add('top');
 var nm=el.querySelector('.nmore');if(nm){nm.hidden=on.length<2;nm.textContent='+'+(on.length-1)+' more';}
 var al=el.querySelector('.allnotes');
 if(al){al.hidden=on.length<2;al.textContent=on.length>1?'Notes: '+on.map(function(f){return f.textContent;}).join(' · '):'';}
 el.classList.toggle('wait',!!(top&&top.classList.contains('flag-early')));}
window.kwNotes=function(){document.body.classList.add('kwn');document.querySelectorAll('details.prow').forEach(one);};
window.kwNotes();setInterval(window.kwNotes,4000);
})();</script>"""


def _when_picks_come(cfg):
    """When new picks usually show up, for an empty Bet now list (Dec 7: mornings are often empty)."""
    times = []
    for lg in ((cfg.get("props") or {}).get("leagues") or []):
        if lg.get("name") == "NBA" and lg.get("enabled", True):
            times = list(lg.get("odds_today_et") or lg.get("odds_at_et") or [])
    def clock(t):
        hh, mm = (int(x) for x in str(t).split(":"))
        if hh == 12 and mm == 0:
            return "noon"
        return f"{hh % 12 or 12}" + (f":{mm:02d}" if mm else "") + (" PM" if hh >= 12 else " AM")
    words = [clock(t) for t in times]
    if len(words) > 1:
        words = ", ".join(words[:-1]) + " and " + words[-1]
    else:
        words = "".join(words)
    nba = (f"NBA picks usually show after the odds checks at {words}" if words
           else "NBA picks usually show in the afternoon")
    gd = (((cfg.get("picks") or {}).get("practice_only") or {}).get("game_day_series") or ())
    nfl = " and ".join(x[2:] if x.startswith("KX") else x for x in gd)
    nfl = f"{nfl} picks on game day" if nfl else ""
    return nba + (f", and {nfl}" if nfl else "") + ". New picks can come with any update."


def render_picks(g, cfg, today):
    """Picks as three lists you switch between: Bet now, You have, Missed. Each is grouped
    by day, then by start time, one line a pick."""
    picks = g["picks"]
    cut = float(cfg["picks"].get("long_shot_below", 0.5))
    likely = g.get("likely") or []
    # Dec 14 (UX, on her yes): a data-source problem is a line at the bottom, not the first thing you see.
    h = ["<section id='picks'><h2>Picks</h2>"]
    weak = weak_kinds(g)
    hide_weak = bool(cfg["picks"].get("hide_weak_types", True))
    counted = g.get("betnow_counted") or set()
    held = []
    from .betnow import off_bet_now
    for p in g.get("earlier") or []:
        if p["held"] or not (is_hidden(p, cfg) or closing.practice_only(p, cfg) or (hide_weak and is_weak(p, weak))):
            # Dec 28 (her yes): Missed holds only picks that were on Bet now. A small pick strict Bet
            # now keeps off is followed on Game day's Watchlist / Practice instead.
            if not p["held"] and off_bet_now(p, cfg):
                continue
            sd = saved_drop(p, cfg)
            held.append(dict(p, _why=sd) if sd else p)
        elif (p["ticker"], p["side"]) in counted and not off_bet_now(p, cfg):
            # Dec 20 (her yes): it was on Bet now, so it stays in Missed with why.
            held.append(dict(p, _why=practice_drop(p, cfg)))
    g["hidden_today"] = []
    if not picks and not likely and not held:
        h.append("<div class='card'>No picks right now. " + _when_picks_come(cfg) + "</div>")
        h.append(render_combos(g, cfg))
        h.append(_picks_explainer(g, cfg, cut, weak, hide_weak) + _problems_banner(g) + "</section>")
        return "".join(h)
    all_items = ([("pick", p) for p in picks] + [("likely", n) for n in likely]
                 + [("held", n) for n in held])
    days = _by_day(all_items, lambda it: it[1]["market_date"], today)
    mine = g.get("mine") or {}
    starts = g.get("starts") or {}
    run = g.get("run")
    now_ms = _start_ms({"run": run["started_at"] if run else None}, {"ticker": "run"})
    if now_ms is None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    plan, tot = [], {"now": 0, "have": 0, "skip": 0}
    g.setdefault("_audit", {})["strict"] = betnow.strict(cfg)
    for d, items in days:
        ps = [p for k, p in items if k == "pick"]
        lk = [n for k, n in items if k == "likely"]
        was = [n for k, n in items if k == "held"]
        # Practice-only No props (closing.practice_only: 40 to 60¢, morning, paused series) stay
        # off Bet now, unless you already hold them.
        hide = [p for p in ps if (closing.practice_only(p, cfg) and not _have(mine, p))
                or (not is_smaller(p) and (is_hidden(p, cfg) or (hide_weak and is_weak(p, weak))))]
        # Dec 20 (her yes): a pick that was on Bet now (it counts as a Bet now pick) and is kept off it
        # now by a practice-only rule goes to Missed with the reason, instead of disappearing.
        gone = [p for p in hide if (p["ticker"], p["side"]) in counted and not off_bet_now(p, cfg)]
        hide = [p for p in hide if p not in gone]
        was = was + [dict(p, _why=practice_drop(p, cfg)) for p in gone]
        g["hidden_today"] += hide
        off = hide + gone
        small = [p for p in ps if is_smaller(p) and p not in off]
        ps = [p for p in ps if p not in off and p not in small]
        if betnow.strict(cfg):
            # Dec 28 (her yes): Bet now is real-money picks only. A small pick you don't hold is
            # followed on Game day's Watchlist / Practice instead; one you hold stays under You have.
            small = [p for p in small if _have(mine, p)]
        lk = [n for n in lk if not is_hidden(n, cfg) and not (closing.practice_only(n, cfg) and not _have(mine, n))]
        cards = ([(p, "pick") for p in ps] + [(p, "small") for p in small] + [(n, "likely") for n in lk]
                 + [(p, "was") for p in was])
        groups = {"now": [c for c in cards if c[1] != "was" and not _have(mine, c[0])],
                  "have": [c for c in cards if _have(mine, c[0])],
                  "skip": [c for c in cards if c[1] == "was" and not _have(mine, c[0])]}
        for k in tot:
            tot[k] += len(groups[k])
        if any(groups.values()):
            plan.append((d, groups))
    # Dec 21 (her "Do it"): orders that didn't fill show on Missed through the end of their game day.
    unf = _unfilled_by_day(g, today)
    have_days = {d for d, _ in plan}
    for d in unf:
        if d not in have_days:
            plan.append((d, {"now": [], "have": [], "skip": []}))
    plan.sort(key=lambda kv: (kv[0] is None, kv[0] or today))
    tot["skip"] += sum(len(v) for v in unf.values())
    h.append(_seg("picks", PICK_VIEWS, tot, live=True))
    dnote = drop_note([c[0] for _, gr in plan for c in gr["skip"]
                       if hasattr(c[0], "keys") and "_why" in c[0].keys()])
    if dnote:
        h.append(f"<p class='sub dropnote'>{E(dnote)}</p>")
    h.append("<p class='sub' id='gonenote' hidden></p>")
    oc = (cfg.get("picks") or {}).get("order") or {}
    # Dec 7: the rules used to sit above every pick and filled the phone screen. Picks come first now;
    # the rules, and the details behind Paused, fold into "How picks work" under them.
    rules = []
    rules.append("<p class='muted'>Each pick shows what to enter on Kalshi. "
             "<b>Shares</b>: 1 on every kind of pick until it's Ahead: 100+ finished picks on Bet now in its span "
             f"(most kinds: the last 3 weeks), up after fees. {_ahead_amount_words(cfg)} {_ahead_shares_words(g, cfg)} "
             + ("" if betnow.strict(cfg) else
                f"Thin-day picks get 1, or {int(((cfg.get('picks') or {}).get('step_up') or {}).get('shares', 2))} "
                "when their kind is Ahead. ")
             + f"Any pick with a warning gets {int(oc.get('shares', 1))}, including a price that "
             f"fell {int(oc.get('price_drop_cents', 3))}¢ or more since the app first showed it, and an NBA "
             "points Yes line close to the player's average (Close to average). "
             + ("<b>Max price</b>: the most to pay and still expect to gain at least "
                f"{betnow.bar_cents(cfg):g}¢ a share after Kalshi's fee, with the app's chance counted at "
                f"{betnow.top_prob(cfg):.0%} at most, and never more than {betnow.entry_cap_cents(cfg)}¢ (93¢ or "
                "more with the fee is practice only). It changes only when the app's chance changes. "
                if betnow.settings(cfg).get("max_price") else
                "<b>Limit</b>: Kalshi's price, so the order fills right away. " if int(oc.get('under_cents', 1)) <= 0 else
                f"<b>Limit</b>: Kalshi's price, or {int(oc.get('under_cents', 1))}¢ under it when the edge is under "
                f"{float(oc.get('thin_edge_cents', 5)):g}¢ (that order may fill later or not at all). ") +
             "<b>Expires</b>: choose \"At the event start\" for games and props, so an order that hasn't "
             "filled cancels when the game starts. "
             + (f"<b>Wait: place after</b> a time: on a player prop more than "
                f"{float((cfg.get('picks') or {}).get('place_within_hours')):g} hours before its game. Past prop picks "
                "placed that early lost money and ones placed in the last few hours made money, so wait; the label "
                "goes away on its own when it's time. " if (cfg.get('picks') or {}).get('place_within_hours') else "")
             + ("<b>Moved past max price</b>: if Kalshi's price goes above a card's Max price, the card dims "
                "where it is and leaves the count, and undims if the price comes back to the Max price or under. "
                "The next update moves one still over it to Missed. "
                if betnow.settings(cfg).get("max_price") else
                "<b>No longer worth it</b>: if Kalshi's price moves so a pick no longer beats it, the pick moves "
                "to Missed right away, and back here if the price comes back. ")
             + ("<b>How many</b>: every pick with a bigger gain shows. Small-gain picks show the "
                f"{int(((cfg.get('picks') or {}).get('likely') or {}).get('show', 8))} likeliest at a time. "
                "When you bet one or its game starts, the next update puts the next likeliest in its place. "
                "Each day has its own count. "
                if betnow.strict(cfg) else
                f"<b>How many</b>: regular picks always show. When a day has fewer than "
                f"{int(((cfg.get('picks') or {}).get('smaller') or {}).get('aim', 12))}, thin-day picks the app "
                "expects to make under 8¢ fill it up to that many, and ones you already bet count. Each day has its "
                "own count. ")
             + ("Thin-day picks don't show on Bet now: Game day follows them under Watchlist / Practice, "
                "practice only, apart from your bets and totals. " if betnow.strict(cfg) else "")
             + "<b>Phone alert</b>: each new Bet now pick you don't have yet sends one alert to the ntfy "
             "app, once the private topic is set up; a tap opens this page.</p>")
    if g.get("paused"):
        ps = sorted(g["paused"].values(), key=lambda d: d["name"])
        names = " and ".join(f"{d['name']} No" for d in ps)
        stats = "; ".join(f"{d['name']}: {d['n']:,} bets, {'no price move on average so far' if round(d['cents'] or 0, 1) == 0 else 'price moved ' + _move_words(d['cents'])}, "
                          f"{_money(d['pnl'])} at 1 share" for d in ps)
        # Dec 8: this used to be a big warning above the picks, but it needs nothing from her.
        rules.append(f"<p class='muted'><b>Paused for now</b>: thin-day picks on {E(names)} are practice only. "
                     "Before games start, Kalshi's price "
                     f"hasn't moved toward the app on these, and they're down after fees ({E(stats)}). The app keeps "
                     "tracking them as practice and brings them back once that changes.</p>")
    for v, msg in (("now", "Nothing to bet right now. " + _when_picks_come(cfg)),
                   ("have", "You haven't bet any of today's picks yet."),
                   ("skip", "Nothing missed: no Bet now pick changed before you bet it.")):
        h.append(f"<div class='card muted segnone' data-segnone='picks' data-v='{v}'"
                 f"{'' if v == 'now' and not tot['now'] else ' hidden'}>{msg}</div>")
    # Dec 7 (UX): sort and fold-all sit in one small menu instead of two rows of buttons.
    h.append(tools_menu(len(plan) > 1))
    cls_of = {"now": "notbet", "have": "bet", "skip": "skip"}
    more, more_said = int(g.get("likely_more") or 0), False
    for d, groups in plan:
        nn, nh = len(groups["now"]), len(groups["have"])
        new = sum(1 for p, k in groups["now"] if _is_new(p))
        # Dec 14 (UX, on her yes): only the counts that aren't zero; the live code hides one that drops to 0.
        words = (f"<span class='dc'{'' if nn else ' hidden'}><span class='nowc'>{nn}</span> to bet</span>"
                 + f"<span class='dc'{'' if nh else ' hidden'}><span class='havec'>{nh}</span> you have</span>"
                 + f"<span class='dc'{'' if new else ' hidden'}><span class='newc'>{new}</span> new</span>"
                 + ("<span class='dc' hidden><span class='pmc'>0</span> moved past max</span>"
                    if betnow.settings(cfg).get("max_price") else ""))
        h.append(f"<div class='day{'' if nn else ' segoff'}' data-segday='picks'>{_day_head(d, today, words)}")
        if more and nn and not more_said:
            # Dec 25 (her yes to the drawing): say how many more passed than the cap shows.
            # Dec 31 (her "Build both"): the cap of 8 covers small-gain picks only, so the line also
            # names the cards that show on top of it, and matches the count of every card.
            more_said = True
            line = more_note(plan, more, int(((cfg.get('picks') or {}).get('likely') or {}).get('show', 8)))
            if line:
                h.append(f"<p class='sub morenote' data-pane='picks:now' data-more='{more}'>{E(line)}</p>")
        for v in ("now", "have", "skip"):
            h.append(f"<div class='sortable {cls_of[v]}' data-pane='picks:{v}'{'' if v == 'now' else ' hidden'}>")
            for p, k in sorted(groups[v], key=lambda c: pick_order(c[0], _game_start_ms(g, c[0]["ticker"]), now_ms)
                               + (_game_of(g, c[0]["ticker"])[0] or "",)):
                krec = kind_record(g, p)
                entry = {"pane": v, "card": k, "category": p["category"], "side": p["side"],
                         "series": str(p["ticker"]).split("-")[0],
                         "tier": p["tier"] if "tier" in (p.keys() if hasattr(p, "keys") else ()) else None,
                         "label": (krec or {}).get("label"), "practice": _practice_now(p, cfg)}
                h.append(_pick_card(p, cfg, today, mine, long_shot=p["prob"] < cut,
                                    weak=k not in ("small", "likely") and is_weak(p, weak),
                                    start_ms=_game_start_ms(g, p["ticker"]), kind=k,
                                    game=_game_of(g, p["ticker"]), kind_rec=krec, audit=entry))
                g.setdefault("_audit", {}).setdefault("cards", []).append(entry)
            if v == "skip":
                soon = [(p, _game_start_ms(g, p["ticker"])) for p, k in groups["have"] if _wait_only(mine, p)]
                h.append(_unfilled_group(unf.get(d) or [], soon, g))
            h.append("</div>")
        h.append("</div>")
    # Dec 16 (text audit #1, her yes): every practice-only pick still to play, by kind, and where they are.
    op = waiting_split(g, cfg, today)["practice"]
    if op:
        h.append(f"<p class='muted openprac'>{_pl(len(op), 'practice-only pick')} still to play "
                 f"({E(_kinds_words(op))}): logged and graded, nothing to buy. "
                 f"{'It' if len(op) == 1 else 'They'}'re under <a href='#record'>Record</a> › Practice › "
                 "Open practice picks.</p>")
    h.append(render_combos(g, cfg))
    h.append(_picks_explainer(g, cfg, cut, weak, hide_weak, rules))
    h.append(_problems_banner(g))
    h.append("</section>")
    return "".join(h)


def _wait_only(mine, p):
    """True when all you have on this pick is a buy order still waiting to fill (nothing bought yet)."""
    m = (mine or {}).get((p["ticker"], p["side"]))
    return bool(m and m.get("waiting") and not m.get("open") and not m.get("done") and not _held_other_line(mine, p))


def _unfilled_by_day(g, today):
    """Dec 21: unfilled orders by game day (from the ticker), today and later only."""
    out = defaultdict(list)
    for r in g.get("unfilled") or []:
        try:
            d = date.fromisoformat(ticker_date(r["ticker"]) or "")
        except ValueError:
            continue
        if d >= today:
            out[d].append(r)
    return out


def _unfilled_group(rows, soon, g):
    """Dec 21 (her "Do it"): Missed › Orders that didn't fill. `rows` are orders your account shows
    ended without filling; `soon` are orders still waiting at the last update whose game hasn't
    started, drawn hidden so the page can move them here when the game starts (they expire then)."""
    if not rows and not soon:
        return ""
    seen = {(r["ticker"], r["side"]) for r in rows}

    def row(title, side, price, n, words, extra=""):
        cnt = f"{n:.0f}" if abs(n - round(n)) < 0.01 else f"{n:.2f}"
        return (f"<div class='vrow urow' data-live='order'{extra}><span class='prm'><span class='prt'>{E(title)}</span>"
                f"<span class='prsub'>{E(side.capitalize())} · {cnt} at {_c(price) if price is not None else '?'}"
                f" · {E(words)}</span></span></div>")
    body = [row(r["title"] or r["ticker"], r["side"], r["price"], r["unfilled"] or 0, "cancelled or expired")
            for r in rows]
    for p, start in soon:
        if (p["ticker"], p["side"]) in seen or not start:
            continue
        m = (g.get("mine") or {}).get((p["ticker"], p["side"])) or {}
        d = describe(p, {})
        body.append(row(d["title"], p["side"], m.get("wprice"), m.get("waiting") or 0, "not filled when the game started",
                        f" hidden data-unfill='{E(p['ticker'] + '|' + p['side'])}' data-start='{start}'"))
    vis = " hidden" if not rows else ""
    return (f"<div class='ugroup'{vis}><div class='lbl'>Orders that didn't fill</div>"
            "<p class='sub'>Shown until the end of the game day.</p>"
            f"<div class='card list'>{''.join(body)}</div></div>")


def render_likely_winners(rows, cfg, mine=None):
    """Near-sure bets with no edge: shown so you can see them, with what one loss costs."""
    lw = cfg["picks"].get("likely_winners") or {}
    h = ["<div class='card'><div class='kind'>Likely winners, no edge</div>"
         "<p class='muted'>Very likely to win, and Kalshi's price is no higher than the app's chance, "
         "but they don't beat that price after the fee. You win a little each time; one loss wipes out "
         "many wins. Keep them small.</p>"]
    for n in rows:
        cost = round((n["price"] + (n["fee"] or 0)) * 100)
        wins = max(1, 100 - cost)
        h.append(f"<div class='betrow'{_live_attrs(n, 'lw')}>"
                 f"<div class='bl'>{_row_title(n, cfg, mine)}"
                 f"<div class='mini'>One loss costs about {round(cost / wins)} wins</div></div>"
                 f"<div class='br'><b>{_pct(n['prob'])}</b> <span class='mini'>app</span><br>"
                 f"<span class='mini'>Kalshi <span class='lc'>{_c(n['price'])}</span></span><br>"
                 f"<span class='mini'>Risk {cost}¢ to win {wins}¢</span></div></div>")
    h.append(f"<p class='muted'>At least {float(lw.get('min_prob', 0.85)):.0%} to win by the app's numbers. "
             "Not picks and not tracked as practice.</p></div>")
    return "".join(h)


def _combo_legs(g, cfg):
    """Legs the app likes this hour, each marked by kind: shown picks ("pick"),
    likely small-gain bets ("small") and likely winners ("sure")."""
    cut = float(cfg["picks"].get("long_shot_below", 0.5))
    legs = [dict(p, kind="pick") for p in g["picks"] if p["category"] in ("props", "sports")
            and p["prob"] >= cut and (is_smaller(p) or not is_hidden(p, cfg)) and not closing.practice_only(p, cfg)]
    legs += [dict(n, kind="small") for n in (g.get("likely") or [])
             if n["category"] in ("props", "sports") and not is_hidden(n, cfg) and not closing.practice_only(n, cfg)]
    # Dec 15 (her option 6): safer combos use legs only from kinds on Bet now, so no leg is a kind
    # her rules keep to practice (NBA rebounds No, game winners moved to practice, ...).
    legs += [dict(n, kind="sure") for n in (g.get("likely_winners") or []) if _bet_now_leg(n, cfg)]
    legs += [dict(n, kind="sure") for n in (g.get("sure_things") or []) if _bet_now_leg(n, cfg)]
    return legs


def _bet_now_leg(n, cfg):
    """True when a likely winner's kind can show on Bet now: not hidden, not practice only."""
    try:
        return not is_hidden(n, cfg) and not closing.practice_only(n, cfg)
    except (KeyError, IndexError, TypeError, ValueError):
        return False


LEG_TAG = {"pick": "pick", "small": "likely, small gain", "sure": "sure thing"}


def _edge_txt(cents):
    return f"{'+' if cents >= 0 else '−'}{abs(cents):.0f}¢"


def _build_row(c, cfg, mine, safer=False, day=""):
    """One combo as a bet slip. Dec 14 redesign, on her yes: the price to pay leads, top right like
    Kalshi's ticket; the legs are a checklist with Yes and No in color, to tick off as you add each
    leg on Kalshi (the ticks stay on your phone only for this visit); the math sits in one line under."""
    tks = ",".join(E(l["ticker"]) for l in c["legs"])
    legs = []
    for i, l in enumerate(c["legs"], 1):
        d = describe(l, _stations(cfg))
        icon = {"weather": "🌡️", "combo": "🔗"}.get(l["category"]) or LEAGUE_ICONS.get(l["city"], "🎟️")
        note = _mine_note(l["ticker"], l["side"], mine, short=True)
        legs.append(f"<li><label><input type='checkbox' class='lck' aria-label='Added leg {i} on Kalshi'>"
                    f"<span class='lt'>{icon} {E(d['title'])}"
                    f"<span class='mini'>{_pct(l['prob'])} · {LEG_TAG.get(l.get('kind'), 'pick')}</span>"
                    f"{(' ' + note) if note else ''}</span>"
                    f"<span class='lsd {l['side']}'>{l['side'].capitalize()}</span></label></li>")
    note = ("Same game: these legs tend to win or lose together, so this chance is rough."
            if c["same_game"] else "Different games, so the legs' chances multiply.")
    be = c.get("break_even")
    if be is None:
        be = _max_price(c["chance"], 0, float(cfg["picks"].get("fee_rate", 0.07)))
    if safer:
        pay, sub = c["break_even"], "break-even"
        tail = (f"Steadier, not an edge: at {_c(c['break_even'])} you'd come out about even over time. "
                f"Legs on Kalshi: {_c(c['kalshi'])}.")
    else:
        pay, sub = c["max_price"], f"about {_cents_words(c['edge'])} a share on average"
        tail = (f"Above {_c(be)} it loses money over time. Legs on Kalshi: {_c(c['kalshi'])}, "
                f"about {_cents_words(c['edge'])} a share on average there.")
    return (f"<div class='card slip cbuild' data-legs='{tks}'><div class='sliph'>"
            f"<span class='slipl'><b>{len(c['legs'])} legs{(' · ' + E(day)) if day else ''}</b>"
            f"<span class='mini'>App thinks all {len(c['legs'])} win {_pct(c['chance'])} of the time</span></span>"
            f"<span class='payb'><b>Pay ≤ {_c(pay)}</b><span>{sub}</span></span></div>"
            f"<ol class='legn'>{''.join(legs)}</ol>"
            f"<div class='mini sliptail'>{tail} {note}</div></div>")


def todays_builds(g, cfg, today):
    """(built, safer): the combos Build your own shows, worked out once per page so the ones
    logged as practice (combo_log) are exactly the ones shown."""
    if "_builds" not in g:
        legs = _combo_legs(g, cfg)
        day_of = lambda d: _day_of(d, today)  # noqa: E731
        built = build_combos(legs, cfg, day_of)
        g["_builds"] = (built, build_safer(legs, cfg, day_of, built))
    return g["_builds"]


def render_builds(g, cfg, today, why="", empty=True):
    """Combos the app builds itself from legs it likes, for you to build on Kalshi:
    ones with an edge, then safer ones that mix in sure things."""
    bc = (cfg.get("combos") or {}).get("build") or {}
    if not bc.get("enabled"):
        return ""
    built, safer = todays_builds(g, cfg, today)
    from .combo_log import legs_key
    g.setdefault("_audit", {})["combos"] = [(kind, legs_key(c)) for kind, by in (("edge", built), ("safer", safer))
                                            for day, cs in by.items() if day is not None for c in cs]
    sc = bc.get("safer") or {}
    st = sc.get("sure") or {}
    bar = float(bc.get("bar_cents", 8))
    bar3 = float((bc.get("bar_cents_by_legs") or {}).get(3, bar))
    mine = g.get("mine")
    h = ["<div class='lbl'>Build your own</div>"]
    # Dec 14 (UX, on her yes): the fine print is one fold with the limits as a short list.
    explain = (f"<details class='more'><summary>How these work</summary>{why}"
               "<p class='muted'>Build one on Kalshi with these legs. If Kalshi quotes it over the price shown, "
               "skip it; Kalshi usually quotes a combo higher than its legs bought one by one. A combo leaves when "
               "one of its markets closes.</p><ul class='muted lims'>"
               "<li><b>Legs on Kalshi</b>: each leg's price multiplied.</li>"
               "<li><b>On average there</b>: what each share makes on average at that price after the fee, counting the chance it loses.</li>"
               f"<li><b>Pay up to</b>: the most that still leaves {bar:.0f}¢ a share ({bar3:.0f}¢ for 3 legs). "
               "<b>Break-even</b>: the most to pay and still come out even.</li>"
               f"<li><b>With an edge</b>: up to {int(bc.get('show', 3))} a day, 2 or 3 legs, each leg at least "
               f"{float(bc.get('min_leg_prob', 0.75)):.0%}, from the {int(bc.get('pool', 8))} likeliest picks, "
               f"edge at least {bar:.0f}¢ ({bar3:.0f}¢ for 3 legs).</li>"
               f"<li><b>Safer</b>: up to {int(sc.get('show', 3))} a day, 2 or 3 legs from different games, each "
               f"at least {float(sc.get('min_leg_prob', 0.8)):.0%}, all together at least "
               f"{float(sc.get('min_chance', 0.6)):.0%}, with at least one sure thing "
               f"({float(st.get('min_prob', 0.85)):.0%} by the app and {float(st.get('min_price_cents', 80)):.0f}-"
               f"{float(st.get('max_price_cents', 97)):.0f}¢ on Kalshi). No edge needed.</li>"
               f"<li><b>Both</b>: one bet per player line, each leg in at most {int(bc.get('max_leg_uses', 1))} "
               "combo of each list.</li></ul></details>")
    if not built and not safer:
        if not empty:
            return ""
        h.append("<div class='card'><p class='muted'>No combo of the app's legs clears the bar right now. "
                 f"Combos are built from the day's picks, so they come with them. {E(_when_picks_come(cfg))}</p></div>")
        return "".join(h) + explain

    def word(day):
        big, _ = _day_label(day, today)
        return big if big in ("Today", "Tomorrow") else nice_day(day.isoformat())
    ne = sum(len(v) for v in built.values())
    ns = sum(len(v) for v in safer.values())
    h.append(_seg("combos", (("edge", "With an edge"), ("safer", "Safer")), {"edge": ne, "safer": ns}, cls="slim"))
    h.append("<div data-pane='combos:edge'>")
    if not ne:
        h.append("<div class='card muted'>No combo with an edge right now. Tap Safer for steadier ones.</div>")
    for day in sorted(d for d in built if d is not None):
        h += [_build_row(c, cfg, mine, day=word(day)) for c in built[day]]
    h.append("</div><div data-pane='combos:safer' hidden><p class='muted'><b>Safer, mixing in sure things</b>: "
             "steadier, not an edge.</p>")
    if not ns:
        h.append("<div class='card muted'>No safer combo right now.</div>")
    for day in sorted(d for d in safer if d is not None):
        h += [_build_row(c, cfg, mine, safer=True, day=word(day)) for c in safer[day]]
    h.append("</div>")
    return "".join(h) + explain


def render_combos(g, cfg):
    """Combos: the ones the app builds from legs it likes, as a part of Picks (Dec 15, on her yes:
    five tabs became four). Nothing shows when no combo clears the bar. Ones you hold show on My bets;
    the safe legs (likely winners) moved to Record, Behind the scenes."""
    cc = cfg.get("combos") or {}
    if not cc.get("enabled"):
        return ""
    if not g.get("run"):
        return ""
    co = (((g.get("notes") or {}).get("counts") or {}).get("_combos") or {})
    mk = co.get("markup")
    h = ["<h3 class='sech' id='combos'><span>Combos</span></h3>"]
    pick_n = sum(1 for p in g["picks"] if p["category"] == "combo")
    # One line up top; why Kalshi's own combos rarely pay, and how to read the rows, sit in the
    # "How to read these" fold at the bottom (Cognitive Load, Dec 7).
    # Dec 14 (UX, on her yes): Build your own comes first; combos you hold are on My bets, not twice.
    lead = "Combos built from legs the app likes, for you to build on Kalshi."
    if pick_n:
        lead += f" {pick_n} of Kalshi's own combo{'s are' if pick_n != 1 else ' is'} on Picks."
    why = ("<p class='muted'>Kalshi's own combos rarely beat their price, so these are built from legs the "
           "app likes.")
    if mk and mk > 1.02:
        why += (f" Kalshi usually charges about <b>{mk:.1f}×</b> what a combo's legs are worth on their own, "
                "so Yes on a combo starts well behind.")
    why += "</p>"
    h.append(f"<p class='sub'>{lead}</p>")
    held = len(g.get("my_combos") or [])
    run_time = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN)
    builds = render_builds(g, cfg, run_time.date(), why=why, empty=False)
    if not builds:
        return ""
    h.append(builds)
    if held:
        h.append(f"<p class='muted'>Your {held} open combo{'s are' if held != 1 else ' is'} on "
                 "<a href='#mine'>My bets</a>.</p>")
    return "".join(h)


def render_safe_legs(g, cfg):
    """Likely winners with no edge from kinds on Bet now, the legs safer combos use. Record,
    How the app checks itself."""
    lw = [n for n in (g.get("likely_winners") or []) if _bet_now_leg(n, cfg)]
    if not lw:
        return ""
    return (f"<details class='more'><summary>Safe legs: {len(lw)} likely winner{'s' if len(lw) != 1 else ''} "
            f"with no edge</summary>{render_likely_winners(lw, cfg, g.get('mine'))}</details>")


TABS = [("picks", "Picks", "M4 12l5 5L20 6"),
        ("gameday", "Game day", "M12 4a8 8 0 100 16 8 8 0 000-16zM12 8v4l3 2"),
        ("mine", "My bets", "M4 7h16M4 12h16M4 17h10"),
        ("reflect", "Reflect", "M20 12a8 8 0 11-2.34-5.66M20 4v4h-4"),
        ("record", "Record", "M5 19V11M12 19V5M19 19v-6")]


def _kind_short(p, when=""):
    """'🏀 NBA · 7:30 PM': the kind of bet in a few words, for a one-line row."""
    cat = p["category"]
    if cat == "weather":
        k = "🌡️ High temp"
    elif cat == "combo":
        k = "🔗 Combo"
    else:
        lg = p["city"]
        k = f"{LEAGUE_ICONS.get(lg, '🎟️')} {LEAGUE_SHORT.get(lg, lg or 'Sports')}"
    return E(k) + (f" · {when}" if when else "")


def _practice_now(p, cfg):
    """True when a pick's kind is kept off Bet now right now (hidden or practice only)."""
    try:
        return (not is_smaller(p) and is_hidden(p, cfg)) or bool(closing.practice_only(p, cfg))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def _dropped_words(ev, avail=None, need=None, bar=None):
    """Missed rows (Dec 15, her audit): why it left Bet now, in gray, not a green "You'd gain".
    Dec 16 (text audit #4): when too few shares are for sale, that's the reason, not the gain."""
    ev = ev or 0
    if ev <= 0:
        return "Missed: no gain at this price now"
    if avail is not None and need and avail < need:
        return f"Missed: only {avail:.0f} share{'' if round(avail) == 1 else 's'} for sale at this price; the app wants {need}"
    w = f"{ev:.0f}¢" if ev >= 1 else f"{ev:.1f}¢"
    return f"Missed: about {w} a share now; it needs {bar:g}¢" if bar else f"Missed: about {w} a share now"


def _avail_need(p, cfg):
    """(shares for sale at the price, shares the app wants) for a pick that dropped off."""
    keys = p.keys() if hasattr(p, "keys") else []
    a = p["contracts_available"] if "contracts_available" in keys else None
    return a, int(cfg["picks"].get("min_contracts_available", 20))


def _fee_whole(price, rate=0.07):
    """Kalshi's fee a share on a 10-share order, to the whole cent (half up, at least 1¢), so the
    win, the loss and the price add up on the card."""
    import math
    return max(1, math.floor(fee_per_contract(float(price or 0), 10, rate) * 100 + 0.5))


def _win_cents(price, rate=0.07):
    """Dec 20 (her "Build it"): what one share makes if the bet wins, in whole cents after Kalshi's
    fee (_fee_whole): $1 less the price and the fee."""
    return 100 - round(float(price or 0) * 100) - _fee_whole(price, rate)


def _cents_words(c):
    return f"{c:.0f}¢" if abs(c) >= 1 else f"{c:.1f}¢"


def _edge_words(ev, p=None):
    """Dec 20 (her "Build it"): the card's green line leads with what a win makes after the fee and
    the app's chance ("Wins 11¢ a share · 90% chance"); the average sits under it (_avg_words). She
    read "You'd gain about 1¢ a share" as the payout. Without the pick, the average alone."""
    ev = ev or 0
    if ev <= 0:
        return "no edge now"
    if p is None:
        return _avg_words(ev)
    return f"Wins {_win_cents(p['price'])}¢ a share · {_pct(p['prob'])} chance"


def _avg_words(ev):
    """The small line under the card's green line: the average a share, counting the chance it loses."""
    return f"About {_cents_words(ev or 0)} a share on average"


def _money_explain(p):
    """Dec 20 (her "Build it"): three plain sentences in the opened card tying the two numbers together."""
    pc, fee = round(float(p["price"] or 0) * 100), _fee_whole(p["price"])
    ev = float(p["ev_cents"] or 0)
    # Dec 21 (her "Fix all"): with no edge it said "about -0.0¢ a share on average".
    tail = (f"At a {_pct(p['prob'])} chance that's about {_cents_words(ev)} a share on average." if ev > 0
            else f"At a {_pct(p['prob'])} chance there's no edge at this price.")
    return (f"Pays $1 a share if it wins. You pay {pc}¢ and about {fee}¢ fee, so a win makes {100 - pc - fee}¢. "
            f"A loss costs {pc + fee}¢. " + tail)


def kind_bar(rec, weak=False):
    """The pick card's color bar, from the same label as its tag (Dec 15): Ahead green, Behind or
    Can come back or Losing: move to practice? amber, Still collecting light gray."""
    if weak:
        return "behind"
    lab = (rec or {}).get("label")
    if lab == "Ahead":
        return "ahead"
    if lab in ("Behind", BACK, MOVE):
        return "behind"
    if lab or not rec:
        return "few"
    if rec.get("n", 0) < 100:
        return "few"
    return "ahead" if rec.get("avg_cents", 0) > 0 else "even"


def _seg(group, opts, counts=None, live=False, cls=""):
    """A row of buttons that shows one pane at a time (the page script does the switching)."""
    bs = []
    for i, (v, name) in enumerate(opts):
        n = "" if counts is None or counts.get(v) is None else f"<b>{counts[v]}</b>"
        on = " class='on'" if i == 0 else ""
        bs.append(f"<button type='button' data-v='{v}'{on} "
                  f"aria-pressed='{'true' if i == 0 else 'false'}'>{n}<span>{E(name)}</span></button>")
    return (f"<div class='seg{(' ' + cls) if cls else ''}' data-seg='{group}'"
            f"{' data-live-count' if live else ''} role='group'>{''.join(bs)}</div>")


SEG_JS = r"""<script>(function(){
/* Segmented buttons: show one pane of a group at a time, and keep the picks' counts true. */
function cur(g){var b=document.querySelector('.seg[data-seg="'+g+'"] button.on');return b?b.dataset.v:null;}
function show(g,v){
 document.querySelectorAll('.seg[data-seg="'+g+'"] button').forEach(function(b){var on=b.dataset.v===v;
  b.classList.toggle('on',on);b.setAttribute('aria-pressed',on?'true':'false');});
 document.querySelectorAll('[data-pane^="'+g+':"]').forEach(function(p){p.hidden=p.dataset.pane!==g+':'+v;});
 var any=false;
 document.querySelectorAll('[data-segday="'+g+'"]').forEach(function(d){
  /* Dec 26 (her yes): look in every part of the day for this view. Since Dec 25 the "more passed" note
     came first, holds no cards, and hid the whole day while the button still said 10. */
  var has=!!d.querySelector('[data-pane="'+g+':'+v+'"] [data-live]:not([hidden])');
  d.classList.toggle('segoff',!has);if(has&&!d.hidden)any=true;});
 document.querySelectorAll('[data-segnone="'+g+'"]').forEach(function(n){n.hidden=n.dataset.v!==v||any;});
}
function recount(g){var s=document.querySelector('.seg[data-seg="'+g+'"][data-live-count]');if(!s)return;
 s.querySelectorAll('button').forEach(function(b){var e=b.querySelector('b');if(!e)return;
  e.textContent=document.querySelectorAll('[data-pane="'+g+':'+b.dataset.v+'"] [data-live]:not([hidden])'+(g==='picks'&&b.dataset.v==='now'?':not(.pastmax)':'')).length;});}
/* Dec 15: each day's "to bet" and "you have" counts come from the same cards as the buttons above,
   so a bet you just placed moves both at once (she saw 11 on the button and 12 in the days). */
function days(){document.querySelectorAll('#picks .day').forEach(function(d){
 [['.nowc','notbet'],['.havec','bet']].forEach(function(x){var w=d.querySelector(x[0]),b=d.querySelector('.sortable.'+x[1]);
  if(w&&b){var n=b.querySelectorAll('[data-live]:not([hidden])'+(x[1]==='notbet'?':not(.pastmax)':'')).length;w.textContent=n;w.parentNode.hidden=!n;}});});}
/* Dec 31 (her "Yes to both"): Bet now's "Showing the 8 likeliest" line recounts live. When a card
   leaves (its game started, it moved past its Max price, or it left for Missed), the line counts the
   cards still showing and says what left; the next update fills the open places. */
var MORE=null;
function moreLine(){var m=document.querySelector('.morenote');if(!m)return;
 if(!MORE){MORE={text:m.textContent,more:m.dataset.more,cards:[].slice.call(document.querySelectorAll('.sortable.notbet [data-ck],#picks [data-ck][data-parked="1"]'))};}
 var on={likely:0,big:0,kept:0},st=0,pm=0,oth=0,lk=0;
 MORE.cards.forEach(function(el){var box=el.parentElement,here=box&&box.classList.contains('notbet');
  if(here&&!el.hidden&&!el.classList.contains('pastmax')){on[el.dataset.ck]++;return;}
  if(el.dataset.ck==='likely')lk++;
  if(here&&!el.hidden)pm++;else if(el.dataset.gw==='started')st++;else oth++;});
 var left=st+pm+oth;if(!left){m.textContent=MORE.text;return;}
 var parts=['the '+on.likely+' likeliest'];
 if(on.big)parts.push(on.big+' with a bigger gain');
 if(on.kept)parts.push(on.kept+' kept after '+(on.kept===1?'its game':'their games')+' started');
 var show=parts.length===1?parts[0]:parts.slice(0,-1).join(', ')+' and '+parts[parts.length-1];
 var why=[];
 if(st)why.push(st+' left when '+(st===1?'its game':'their games')+' started');
 if(pm)why.push(pm+' moved past '+(pm===1?'its':'their')+' Max price');
 if(oth)why.push(oth+' left Bet now');
 var w=why.length===1?why[0]:why.slice(0,-1).join(', ')+' and '+why[why.length-1];
 var fill=lk?', and the next update fills '+(left===1?'its place':'their places'):'';
 var n=+MORE.more;
 m.textContent='Showing '+show+'. '+w+fill+'. '+n+' more passed but '+(n===1?"isn't":"aren't")+' shown.';}
window.kwSeg=function(){days();moreLine();document.querySelectorAll('.seg[data-seg]').forEach(function(s){
 var g=s.dataset.seg,v=cur(g);if(v){recount(g);show(g,v);}});};
document.querySelectorAll('.seg[data-seg] button').forEach(function(b){b.addEventListener('click',function(){
 show(b.closest('.seg').dataset.seg,b.dataset.v);if(window.kwSort)window.kwSort();});});
window.kwSeg();
})();</script>"""


PICK_VIEWS = (("now", "Bet now"), ("have", "You have"), ("skip", "Missed"))


def _plain_problem(p):
    """Dec 21 (her "Fix all"): a source's raw error ("429 ... Daily API request limit exceeded", web
    addresses, JSON) becomes plain words on the page; the run log keeps the details."""
    import re as _re
    p = str(p or "")
    m = _re.search(r"\((.*)\)\s*$", p)
    if not m:
        return p
    detail = m.group(1)
    if _re.search(r"\b429\b|request limit|rate limit|too many requests", detail, _re.I):
        return p[:m.start()].rstrip() + " (it hit its daily limit and resets tomorrow)"
    if _re.search(r"https?://|[{}]|\bAPI\b|Error\b|errno|Traceback", detail):
        return p[:m.start()].rstrip() + " (it didn't answer)"
    return p


def _problems_banner(g):
    """A small warning on Picks when some data sources couldn't be reached this update."""
    problems = (g.get("notes") or {}).get("problems") or []
    if not problems:
        return ""
    items = "".join(f"<li>{E(_plain_problem(p))}</li>" for p in problems[:12])
    n = len(problems)
    return (f"<details class='warnline'><summary>Couldn't reach {n} data source{'s' if n != 1 else ''} this "
            f"update, so some picks may be missing</summary><ul>{items}</ul></details>")


def _practice_rows(g, cfg):
    """Picks › How this works (Dec 27, her yes to design fix 6): every practice-only kind, one row
    each with Record › Practice's own name and label, in Record's order; then the rules that have no
    row of their own, with where their picks count."""
    from .learning import kind_name, merge_key
    today = _today(g) if g.get("run") else datetime.now(EASTERN).date()
    ps = g.get("practice_sum") or {}
    groups = list((ps.get("groups") or {}).values())
    stops = closing.stopped_kinds(cfg, today)
    groups = [dict(st, stopped=stops.get(st["name"])) for st in groups]
    by = defaultdict(list)
    for st in groups:
        by[_kind_group(st)].append(st)
    rows = []
    for grp in ("call", "ahead", "close", "short", "behind", "stopped"):
        for st in sorted(by.get(grp) or [], key=_group_sort(grp)):
            lab = f"Stopped {_short_day(st['stopped'])}" if grp == "stopped" else (st.get("label") or STILL)
            rows.append((st["name"], lab))
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    other = []
    for series, c in (po.get("no_series_from_cents") or {}).items():
        other.append((f"{SERIES_SHARE_NAMES.get(series, series)} No at {float(c):g}¢ or more",
                      f"in {kind_name(merge_key(f'props|{series}|no'))}"))
    if po.get("late_mate_series"):
        other.append(("No props read before a key teammate was ruled out",
                      "in that kind's own row, back after the next odds read"))
    gc = cfg.get("game_lines") or {}
    if gc.get("enabled"):
        start = str(gc.get("start", "2026-12-28"))
        other.append(("Game spreads and totals",
                      f"its own test, {'starts' if today.isoformat() < start else 'since'} {_short_day(start)}"))

    def card(items):
        return ("<div class='card list pkinds'>" + "".join(
            f"<div class='vrow'><span class='pkn'>{E(n)}</span><span class='pkl'>{E(l)}</span></div>"
            for n, l in items) + "</div>")
    run = g.get("run")
    stamp = ""
    if run and run["started_at"]:
        t = datetime.fromisoformat(run["started_at"]).astimezone(EASTERN)
        stamp = f" Labels as of {t.strftime('%I:%M %p').lstrip('0')}."
    h = []
    if rows:
        h.append("<div class='ghead'>Practice only: logged and graded at 1 share, nothing to buy</div>"
                 f"<p class='sub'>Each one has a row by the same name on <a href='#record'>Record</a> › Practice."
                 f"{E(stamp)}</p>" + card(rows))
    if other:
        h.append("<div class='ghead'>Counted somewhere else</div>" + card(other))
    return "".join(h)


def _span_words(st, today=None):
    """Dec 16: 'last 6 game weeks' for a football kind, else 'last 3 weeks'. Dec 17 (her yes):
    'last 6 weeks' or 'every pick since Dec 1' for the kinds that count a longer span. Dec 25
    (her yes): 'since Dec 21' while a kind's first finished pick is newer than the start of its
    span, so the label never names more time than its picks cover."""
    st = st or {}
    try:
        d = date.fromisoformat(str(st.get("first"))[:10])
    except ValueError:
        d = None
    if st.get("span") == "all":
        return f"every pick since {d.strftime('%b')} {d.day}" if d else "every pick so far"
    if d and not st.get("weekly"):
        if today is None:
            today = datetime.now(EASTERN).date()
        try:
            today = date.fromisoformat(str(today)[:10])
        except ValueError:
            today = None
        days = 42 if st.get("span") == "6w" else 21
        if today and d > today - timedelta(days=days):
            return f"since {d.strftime('%b')} {d.day}"
    return _span_len_words(st, last=True)


def _span_len_words(st, last=False):
    """'3 weeks', '6 weeks' or '6 game weeks': the length of a kind's span, whatever its picks cover."""
    st = st or {}
    w = "6 weeks" if st.get("span") == "6w" else ("6 game weeks" if st.get("weekly") else "3 weeks")
    return f"last {w}" if last else w


def _over_span(st):
    """'over the last 3 weeks' or 'since Dec 21', for a sentence."""
    w = _span_words(st)
    return w if w.startswith("since") else f"over the {w}"


def _your_call_lines(g, cfg):
    """(label, line) per kind waiting on her word on Record (Dec 16, text audit #8): a practice kind
    ahead after fees with 100+ picks (Can come back) waits for her to move it back; a Bet now kind
    behind (Losing: move to practice?) waits for her to move it off."""
    out = []
    ps = (g.get("practice_sum") or {}).get("groups") or {}
    for st in sorted(ps.values(), key=lambda st: -st["n"]):
        if st.get("label") == BACK:
            out.append((BACK, f"{st['name']} is ahead after fees {_over_span(st)} ({_stat_words(st)}). "
                        "It stays practice only until you say."))
    for k, st in sorted(_live_kinds(g, cfg).items(), key=lambda kv: -kv[1]["n"]):
        if st.get("label") == MOVE:
            out.append((MOVE, f"{st['name']} is behind after fees {_over_span(st)} ({_stat_words(st)}). "
                        "Your rule says practice; it stays on Bet now at 1 share until you decide."))
    return out


def _picks_explainer(g, cfg, cut, weak, hide_weak, rules=()):
    """Dec 14 (UX, on her yes): one help fold, 'How this works', with the legend, the share rules
    (they were a second fold, 'How picks work') and what You have and Missed mean."""
    bits = []
    run = g.get("run")
    if run:
        t = datetime.fromisoformat(run["started_at"]).astimezone(EASTERN)
        stamp = f"{t.strftime('%a %b')} {t.day}, {t.strftime('%I:%M %p').lstrip('0')} ET"
        bits.append(f"<p class='muted'>Picks update about every hour from 6 AM to 1 AM ET, and every half hour "
                    f"from 7 to 11 PM (last at {E(stamp)}). Nothing is bet for you.</p>")
    # Dec 15 (UX, on her yes to the new layout): the one long paragraph became a short glossary,
    # a term and one line each, so a word can be found at a glance (Law of Prägnanz, chunking).
    terms = [
        ("Bet now", "picks not in your Kalshi account yet, soonest game first. The right side says what "
                    "to buy, how many shares and the most to pay for one."),
        ("You have", "already in your Kalshi account. The right side says whether to add more, hold, or not "
                     "buy more; keeping or selling is up to you."),
        ("Missed", "it was on Bet now, but its price or odds changed before you bet it. Don't buy it now."),
        ("Started", f"its game is under way. A Bet now pick stays for the first {started_hold(cfg)[0]} minutes "
                    f"while Kalshi's price is within {started_hold(cfg)[1]}¢ of its last price before the game, "
                    "then leaves Bet now. One you have becomes Game on (watch only)."),
        ("Wins N¢ a share", "what each share makes if the bet wins, after Kalshi's fee, with the app's chance "
                            "that it wins."),
        ("About N¢ a share on average", "what each share makes on average over many bets like it, counting the "
                                        "chance it loses. The app uses this to choose picks."),
        ("Small gain", "ahead after the fee by less than a regular pick needs, so 1 share."),
        ("Close to average", "an NBA points Yes pick where the player's last 10 games average under "
                             f"{_close_ratio(cfg):g} times the line, so 1 share. Its own row on Record."),
        ("Long shot", f"under {cut:.0%} to win."),
        ("New", "you haven't seen it on this phone yet."),
    ]
    # Dec 16 (text audit #11): the same four definitions as Record's label key, word for word.
    colors = {"Ahead": "var(--good)", "Behind": "var(--warn)", BACK: "var(--warn)", MOVE: "var(--warn)", STILL: "var(--line)"}
    bar = ". ".join(f"<span class='kbkey' style='background:{colors[lab]}'></span>{lab}: {why}"
                    for lab, _, why in LABEL_KEY)
    bits.append("<dl class='gloss'>" + "".join(f"<dt>{E(t)}</dt><dd>{E(d)}</dd>" for t, d in terms)
                + f"<dt>Left bar and tag</dt><dd>how this kind of pick has done on Bet now over its span "
                f"(most kinds: the last 3 weeks), 1 share each, after the fee. {bar}. Only Ahead kinds get more than 1 share.</dd>"
                "</dl><p class='muted'>A pick never just disappears: it stays for its day and counts in the "
                "record at the price it was first shown. Kalshi's prices refresh every minute while the page "
                f"is open.{E(_bets_asof(g.get('bets')))}</p>")
    # Dec 27 (her yes to design fix 6): one list of the practice-only kinds, a row each by the same
    # name as Record › Practice, with each one's label, then the rules with no row of their own and
    # where their picks count. Before: a sentence naming some kinds, and a Not shown paragraph of 11
    # more. Then the kinds waiting on her word, named from Record's own numbers (Dec 16).
    bits.append(_practice_rows(g, cfg))
    for lab, line in _your_call_lines(g, cfg):
        bits.append(f"<p class='warnline'><b>{E(lab)}</b>: {E(line)}</p>")
    sp = ((g.get("notes") or {}).get("counts") or {}).get("_sports") or {}
    if (cfg.get("sports") or {}).get("enabled") and g.get("notes") is not None and not sp.get("key"):
        bits.append("<p class='muted'>Sports picks are off: they need a free sportsbook-odds key "
                    "(README, \"Sports and combos\"). Kalshi's game prices are being saved meanwhile.</p>")
    pr = ((g.get("notes") or {}).get("counts") or {}).get("_props") or {}
    if ((cfg.get("props") or {}).get("enabled") and (cfg.get("sports") or {}).get("enabled")
            and g.get("notes") is not None and not pr.get("key")):
        bits.append("<p class='muted'>Player props are off: they need a free SportsGameOdds key "
                    "(README, \"Player props\").</p>")
    return ("<details class='more'><summary>How this works</summary>" + "".join(bits) + "".join(rules)
            + "</details>")


def render_mine(g, cfg, today):
    """My bets: two totals, then Open, Waiting and Finished as three panes."""
    b = g["bets"]
    adv = b.get("advice") or {}
    open_rows = [r for r in b["rows"] if r["status"] in ("open", "waiting")]
    gains = [(adv.get(r["ticker"]) or {}).get("gain") for r in open_rows]
    gains = [x for x in gains if x is not None]
    now_v = round(sum(gains), 2)
    now_b = (f"<b class='{'won' if now_v >= 0 else 'lost'}'>{_money(now_v)}</b>" if gains else "<b>–</b>")
    # Dec 14 (UX, on her yes): My bets is about today; all-time results are on Record.
    day = datetime.now(EASTERN).date().isoformat()
    done = [r for r in b["rows"] if r["status"] in ("won", "lost", "sold") and r["day"] == day]
    v = round(sum(r["pnl"] or 0 for r in done), 2)
    all_b = (f"<b class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</b>" if done else "<b>–</b>")
    # Dec 14 redesign, on her yes: one total line in place of two tiles; the decisions come right after.
    h = [f"<div class='mtot'><div class='mtop'><span>{len(open_rows)} open · if sold now</span>{now_b}</div>"
         f"<div class='mday'><span>Finished today, after fees</span>{all_b}</div></div>"]
    orders = g.get("orders") or []
    n_orders = len({(r["ticker"], r["side"], r["action"], r["price"]) for r in orders})
    n_done = len(done)
    h.append(_seg("mine", (("open", "Open"), ("wait", "Waiting"), ("done", "Finished today")),
                  {"open": len(open_rows), "wait": n_orders, "done": n_done}, cls="slim"))
    h.append(f"<div data-pane='mine:open'>{render_open_bets(b, g.get('bet_dates'), today, g)}</div>")
    h.append("<div data-pane='mine:wait' hidden>"
             + (render_orders(orders) or "<div class='card muted'>No orders waiting to fill.</div>") + "</div>")
    h.append(f"<div data-pane='mine:done' hidden>{render_bets(b, cfg, part='today')}</div>")
    return "".join(h)


def render_ranges(g, cfg, today):
    """Every high-temperature range Kalshi offers, by city and day."""
    groups = defaultdict(list)
    for d in g["detail"]:
        groups[(d["city"], d["market_date"])].append(d)
    if not groups:
        return ""
    mine = g.get("mine") or {}
    h = ["<h3 id='ranges'>Temperature odds by city</h3><p class='muted'>Every high-temperature "
         "range Kalshi offers, by city and day. Tap a city to open it. Blue bar: the app's chance. "
         "Dark line: Kalshi's price.</p>"]
    for (city, md), rows in groups.items():
        st = _stations(cfg).get(city)
        top = max(rows, key=lambda r: r["prob"] or 0)
        held = any(mine.get((r["ticker"], sd), {}).get("open") for r in rows for sd in ("yes", "no"))
        badge = " <span class='mine'>✓ you bet</span>" if held else ""
        # Dec 22 (her "Fix both"): each card goes by its own market's date. A market still open
        # after midnight Eastern (Denver's day ends at 2 AM) used to be called Today too, so two
        # Denver cards both read Today.
        try:
            big, _ = _day_label(date.fromisoformat(str(md)[:10]), today)
        except ValueError:
            big, _ = _day_label(_day_of(md, today), today)
        h.append(f"<details><summary>🌡️ {E(city)} · {E(big if big in ('Today', 'Tomorrow') else nice_day(md))}{badge}"
                 f"<div class='mini'>Most likely {E(top['label'])} ({_pct(top['prob'])})</div></summary>"
                 + (f"<p class='muted'>Official reading at {E(st)}.</p>" if st else "") + "<table>")
        h.append("<tr><th>High</th><th>Chance</th><th class='r'>App</th><th class='r'>Kalshi</th></tr>")
        for r in rows:
            mk = r["yes_ask"] if r["yes_ask"] is not None else r["yes_bid"]
            line = f"<span class='mkt' style='left:{mk * 100:.0f}%'></span>" if mk is not None else ""
            you = ""
            for sd in ("yes", "no"):
                if (mine.get((r["ticker"], sd)) or {}).get("open"):
                    you = f"<br><span class='tag'>✓ you bet {sd.upper()}</span>"
            cls = " class='rangebest'" if r is top else ""
            h.append(f"<tr{cls}><td>{E(r['label'])}{you}</td><td style='width:32%'><div class='barwrap'>"
                     f"<span class='barfill' style='width:{(r['prob'] or 0) * 100:.0f}%'></span>{line}</div></td>"
                     f"<td class='r'>{_pct(r['prob'])}</td><td class='r'>{_c(mk)}</td></tr>")
        h.append("</table><p class='muted'>The app's chance already leans on Kalshi's price, so the two "
                 "are usually close. Where they're far apart, trust Kalshi more.</p></details>")
    return "".join(h)


def render_html(g, cfg, demo=False):
    run_time = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN)
    clock = run_time.strftime('%I:%M %p').lstrip('0')
    today = run_time.date()
    h = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
         f"<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
         f"{head_tags()}<title>{APP_NAME}</title><style>{CSS}{GD_CSS}{REDESIGN_CSS}</style></head><body>"]
    h.append(f"<header class='top'><div class='topin'><div class='brand'>{LOGO_SVG}"
             f"<div><b>{APP_NAME}</b><small>{APP_TAGLINE}</small></div></div>"
             f"<span id='live' class='live' data-stamp='{E(clock)}'>Prices from {E(clock)}</span></div></header>"
             "<main>")
    if demo:
        h.append("<div class='banner'>Sample data. These markets and forecasts are made up to show "
                 "how the page works. Run <b>python run.py</b> for real ones.</div>")
    h.append(render_picks(g, cfg, today))
    h.append(render_gameday(g))
    h.append("<section id='mine'><h2>My bets</h2>" + render_mine(g, cfg, today) + "</section>")
    try:
        h.append(render_reflect(g, cfg, today))
    except Exception as e:   # Reflect never stops the page from publishing
        print(f"  note: Reflect skipped: {e}")
        h.append("<section id='reflect'><h2>Reflect</h2><p class='sub'>Couldn't build this tab on this "
                 "update. Everything is still on Record.</p></section>")
    h.append(render_practice(g, cfg))
    h.append("<p class='foot'>Read-only: this app can't place, change or cancel a bet. "
             "Odds are estimates, not advice.</p></main>")
    h.append("<nav class='tabs'>" + "".join(
        f"<a href='#{i}' data-tab='{i}'><svg viewBox='0 0 24 24' aria-hidden='true'><path d='{d}'/></svg>"
        f"<span>{n}</span></a>" for i, n, d in TABS) + "</nav>")
    h.append(GD_JS + LIVE_JS.replace("__RATE__", str(float(cfg["picks"].get("fee_rate", 0.07))))
             .replace("__HOLD__", json.dumps(started_hold(cfg)))
             .replace("__NEED__", json.dumps(_need_bars(cfg)))
             + SEEN_JS.replace("__RATE__", str(float(cfg["picks"].get("fee_rate", 0.07))))
             + FOLD_JS + SORT_JS + NOTES_JS + SEG_JS + MENU_JS + TAB_JS + "</body></html>")
    return "".join(h)


def render_text(g, cfg):
    lines = []
    if g["picks"]:
        lines.append(f"{len(g['picks'])} pick(s) today (practice mode):")
        for p in g["picks"]:
            lines.append(f"- {p['city']} {_nice(p['market_date'])}: {p['side'].upper()} {p['label']} "
                         f"at {_c(p['price'])}, our odds {_pct(p['prob'])}, +{p['ev_cents']:.1f}¢ a share")
    else:
        lines.append("No picks right now.")
    t = g["totals"]
    if t["n"]:
        lines.append(f"Practice tracker: {t['w']:,} of {t['n']:,} won, ${t['pnl'] or 0:+.2f} after fees.")
    b = g.get("bets")
    if b and b["all"]["n"]:
        lines.append(f"Your bets: {b['all']['ahead']} of {b['all']['n']} came out ahead, "
                     f"${b['all']['pnl']:+.2f} after fees. {b['open']} open.")
    return "\n".join(lines)


def _page_timer():
    """Prints how long each part of writing the page took, as it finishes (log lines only)."""
    import time
    last = [time.monotonic()]

    def tick(label):
        now = time.monotonic()
        print(f"[time] page: {label}: {now - last[0]:.0f}s", flush=True)
        last[0] = now
    return tick


def write_digest(db, cfg, out_path, demo=False):
    import faulthandler
    import sys
    tick = _page_timer()
    # Every 3 minutes, print which function the page is in right now (code names only,
    # no data), so a slow or stuck page shows where it is even if the run is cut off.
    faulthandler.dump_traceback_later(180, repeat=True, file=sys.stderr)
    try:
        return _write_digest(db, cfg, out_path, demo, tick)
    finally:
        faulthandler.cancel_dump_traceback_later()


def _write_digest(db, cfg, out_path, demo, tick):
    g = gather(db, cfg)
    tick("picks and bets")
    if g is not None:
        g.update(gather_tests(db))
        tick("practice tests")
        g["gameday"] = gameday_load(db)
        try:  # Dec 20 (her yes): open picks that count as Bet now picks, so one that drops off stays in Missed.
            from .learning import practice_reason
            day0 = (datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN).date() - timedelta(days=1))
            g["betnow_counted"] = {(r["ticker"], r["side"]) for r in db.q(
                "SELECT * FROM picks WHERE result IS NULL AND market_date >= ?", (day0.isoformat(),))
                if practice_reason(r, cfg) is None}
        except Exception as e:
            print(f"  note: Bet now picks for Missed skipped: {type(e).__name__}")
            g["betnow_counted"] = set()
        since = (datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN).date() - timedelta(days=1))
        g["game_names"] = game_names(db, since.isoformat())
        tick("game day and game names")
        try:  # Dec 14: learning step, watch-only. Read-only; a failure never stops the page.
            from .learning import review as learning_review, graded as learning_graded
            g["learning"] = learning_review(db, cfg)
            g["learning_graded"] = learning_graded(db, cfg)
        except Exception as e:
            print(f"  note: learning step skipped: {e}")
            g["learning"] = None
        tick("learning step")
        try:  # Dec 14: Behind tag and Record rows, per kind (series + side), last 3 weeks.
            from .learning import kind_health
            g["kind_health"] = kind_health(db, cfg)
        except Exception as e:
            print(f"  note: kind records skipped: {e}")
            g["kind_health"] = {}
        try:  # Dec 15, her plan v3: the Practice area's summary, come-back list and lately table.
            from .learning import practice_summary
            g["practice_sum"] = practice_summary(db, cfg)
        except Exception as e:
            print(f"  note: practice summary skipped: {e}")
            g["practice_sum"] = {}
        try:  # Dec 17 (her yes): Reflect compares each kind with how it stood before last night's games.
            day = (g.get("practice_sum") or {}).get("last_day")
            if day:
                from .learning import kind_health as _kh, practice_summary as _ps
                g["reflect_before"] = {"day": day, "kinds": _kh(db, cfg, skip_day=day),
                                       "groups": _ps(db, cfg, skip_day=day).get("groups") or {}}
        except Exception as e:
            print(f"  note: Reflect's before-last-night skipped: {e}")
        tick("practice records")
    if not g:
        return None, None
    folder = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(folder, exist_ok=True)
    write_icons(folder)
    if g.get("kind_health") is not None and "kind_health" in g:
        # Dec 15, her rule: the kinds that have earned more than 1 share (100+ Bet now picks in
        # 3 weeks, ahead after fees). order_plan reads this.
        pk = cfg.get("picks") or {}
        okk = {k for k, st in g["kind_health"].items() if st.get("live") and st.get("label") == "Ahead"}
        cfg = dict(cfg, picks=dict(pk, order=dict(pk.get("order") or {}, _kind_ok=okk)))
    if g.get("close"):
        # Dec 19 (her yes): points Yes lines close to the player's average (close_line.py) count as
        # a warning, so 1 share. _pick_card reads this.
        pk = cfg.get("picks") or {}
        cfg = dict(cfg, picks=dict(pk, order=dict(pk.get("order") or {}, _close=set(g["close"]))))
    try:  # Dec 14: every combo Build your own shows is logged once as practice and graded.
        from . import combo_log
        if ((cfg.get("combos") or {}).get("build") or {}).get("enabled") and g.get("run"):
            day = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN).date()
            built, safer = todays_builds(g, cfg, day)
            combo_log.record(db, built, safer, g["run"]["started_at"],
                             float(cfg["picks"].get("fee_rate", 0.07)), int(cfg["picks"].get("paper_stake", 10)))
            db.commit()
        g["built_combos"] = combo_log.stats(db)
    except Exception as e:
        print(f"  note: combo log skipped: {e}")
    html = render_html(g, cfg, demo)
    tick("building the page")
    with open(out_path, "w") as f:
        f.write(html)
    return out_path, g


def send_email(cfg, g, html_body, state_path=None, now_utc=None):
    """Sends the morning email only when email.enabled is true in config.yaml,
    once a day, on the first run at or after send_at_hour_et."""
    ec = cfg.get("email") or {}
    if not ec.get("enabled"):
        return "Email is off (turn it on in config.yaml when you're ready)."
    now_et = (now_utc or datetime.now(timezone.utc)).astimezone(EASTERN)
    today = now_et.date().isoformat()
    if now_et.hour < int(ec.get("send_at_hour_et", 7)):
        return "Email waits for the morning run."
    if state_path and os.path.exists(state_path) and open(state_path).read().strip() == today:
        return "Today's email already went out."
    password = os.environ.get(ec.get("password_env") or "")
    if not (ec.get("to") and ec.get("from") and password):
        return "Email is on but missing to, from, or the app password; nothing sent."
    msg = EmailMessage()
    n = len(g["picks"])
    msg["Subject"] = f"Kalshi picks: {n} today" if n else "Kalshi picks: none today"
    msg["From"], msg["To"] = ec["from"], ec["to"]
    msg.set_content(render_text(g, cfg))
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(ec.get("smtp_host", "smtp.gmail.com"), int(ec.get("smtp_port", 587)), timeout=30) as s:
        s.starttls()
        s.login(ec["from"], password)
        s.send_message(msg)
    if state_path:
        with open(state_path, "w") as f:
            f.write(today)
    return f"Email sent to {ec['to']}."
