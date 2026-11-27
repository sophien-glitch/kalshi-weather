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


from .fees import break_even_sell, fee_per_contract
from .flag import pct as _pct
from .icon import APP_NAME, head_tags, write_icons
from .bets import summary as bets_summary
from .builds import build_combos, build_safer, likely_winners, sure_things
from . import closing
from .market_check import scorecard as market_scorecard
from .kinds import KIND_NAMES, series_of
from .look import LEAGUE_ICONS, day_word, describe, league_chip, nice_day

CATEGORY_NAMES = {"weather": "Weather", "sports": "Sports", "props": "Player props", "combo": "Combos",
                  "likely": "Likely, small gain", "smaller": "Smaller bets", "eight": "Picks from 8¢"}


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
    notes = json.loads(run["notes"] or "{}")
    pick_sql = """SELECT e.*, p.price AS logged_price, p.created_at AS logged_at,
                    p.run_id AS logged_run, p.tier AS tier, w.app_yes, w.market_yes,
                    k.yes_bid AS k_yes_bid, k.yes_ask AS k_yes_ask, k.no_bid AS k_no_bid,
                    k.no_ask AS k_no_ask, k.volume AS k_volume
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
    lk = cfg["picks"].get("likely") or {}
    likely = db.q("""SELECT * FROM evaluations WHERE run_id=? AND flagged=2
                     ORDER BY prob DESC, ev_cents DESC LIMIT ?""", (rid, int(lk.get("show", 8))))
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
    results = db.q("""SELECT * FROM picks WHERE result IS NOT NULL
                      ORDER BY market_date DESC, city LIMIT 20""")
    totals = db.q("""SELECT COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl,
                     SUM(price*stake) staked FROM picks WHERE result IS NOT NULL""")[0]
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
                      FROM picks WHERE result IS NOT NULL GROUP BY 1 ORDER BY 1""")
    by_cat = db.q("""SELECT CASE WHEN tier IN ('likely','smaller','eight') THEN tier ELSE category END AS category,
                     COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                     FROM picks WHERE result IS NOT NULL GROUP BY 1 ORDER BY 1""")
    by_kind = db.q("""SELECT CASE WHEN tier IN ('smaller','eight') THEN tier
                             WHEN category='props' THEN 'props-' || side ELSE category END AS kind,
                      COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                      FROM picks WHERE result IS NOT NULL GROUP BY 1""")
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
        tennis = db.q("SELECT * FROM tennis_trials ORDER BY logged_at DESC")
    except Exception:
        tennis = []
    try:
        orders = db.q("SELECT * FROM waiting_orders")
    except Exception:
        orders = []
    try:
        lwin = likely_winners(db, rid, cfg, hidden_kinds(cfg))
    except Exception:
        lwin = []
    try:
        sure = sure_things(db, rid, cfg, hidden_kinds(cfg))
    except Exception:
        sure = []
    return {"closing": closing_grade, "likely_winners": lwin, "sure_things": sure, "orders": orders, "tennis": tennis, "vs_market": vs_market, "bet_dates": bet_dates, "run": run, "notes": notes, "picks": picks, "likely": likely, "near": near, "detail": detail,
            "results": results, "totals": totals, "open": open_n, "calibration": calibration(db),
            "bets": bets, "by_cat": by_cat, "by_kind": by_kind, "by_band": by_band, "my_combos": my_combos, "odds_meta": odds_meta,
            "closest": closest, "mine": mine, "waiting": waiting, "earlier": earlier, "starts": starts,
            "finished_picks": db.q("SELECT ticker, side, pnl_dollars FROM picks WHERE result IS NOT NULL")}


def earlier_status(p, cfg):
    """(chip, line) for a pick that was shown earlier and isn't on the list now: where it
    stands at Kalshi's latest price, and what that means for adding more."""
    keys = p.keys()
    prob, price = p["prob"], p["price"]
    ev = p["ev_cents"] if "ev_cents" in keys else None
    at = f"{prob * 100:.0f}% at Kalshi's {price * 100:.0f}¢"
    need = int(cfg["picks"].get("min_contracts_available", 20))
    size = p["contracts_available"] if "contracts_available" in keys else None
    if ev is None or ev <= 0:
        return ("Edge gone", f"The app now gives it {at}, so it no longer beats the price. "
                "Don't add more. If you hold it, keeping or selling is your call.")
    still = f"Still ahead: the app gives it {at}, about {ev:.1f}¢ a contract after the fee."
    if size is not None and size < need:
        return ("Hold, don't add", f"{still} Off the list only because {size:.0f} contracts are for "
                f"sale at that price and the app wants {need}.")
    return ("Hold, don't add", f"{still} That's less than the list needs right now.")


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
        if (r["ticker"], r["side"]) in shown:
            continue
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
        k = (r["ticker"], r["side"])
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
        m = out.setdefault((r["ticker"], r["side"]), {"open": 0.0, "paid": 0.0, "done": False})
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
        a = {"bid": r["bid_now"], "prob": None, "call": None, "gain": None, "fee": None, "why": None}
        n = r["contracts"] or 0
        bid = r["bid_now"]
        if bid is not None and bid > 0 and n:
            fee = fee_per_contract(bid, max(1, int(round(n))), rate)
            a["fee"] = fee
            if r["price"] is not None:
                a["gain"] = round((bid - fee - r["price"]) * n, 2)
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
font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:600px;margin:0 auto;padding:10px 16px calc(96px + env(safe-area-inset-bottom))}
body{font-variant-numeric:tabular-nums}[hidden]{display:none!important}
.top{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--bg) 88%,transparent);
-webkit-backdrop-filter:saturate(1.4) blur(12px);backdrop-filter:saturate(1.4) blur(12px);
border-bottom:1px solid var(--line);padding-top:env(safe-area-inset-top)}
.topin{max-width:600px;margin:0 auto;padding:10px 16px;display:flex;justify-content:space-between;align-items:center;gap:10px}
.topin b{font-size:17px;letter-spacing:-.01em}
.live{font-size:12px;font-weight:650;color:var(--mute);background:var(--card);border:1px solid var(--line);
border-radius:999px;padding:4px 10px;white-space:nowrap}
.live.on{color:var(--good)}.live.on::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;
background:var(--good);margin-right:6px;vertical-align:1px}.live.old{color:var(--warn)}.live.old::before{background:var(--warn)}
.fold{cursor:pointer;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
.fold::before{content:"";display:inline-block;width:8px;height:8px;margin:0 10px 2px 2px;border-right:2px solid var(--mute);
border-bottom:2px solid var(--mute);transform:rotate(45deg);transition:transform .15s;vertical-align:middle}
.dayh.fold::before{order:-1;align-self:center;margin-top:0}.dayh.fold>span:first-child{flex:1}
.fold.shut::before{transform:rotate(-45deg)}.fold:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}
.fz2,.fz3,.fzd{display:none!important}
.foldbar{display:flex;gap:14px;justify-content:flex-end;margin:6px 0 -6px;font-size:13px}
.foldbar button{background:none;border:0;color:var(--accent);font:inherit;font-weight:600;padding:8px 0;cursor:pointer}
section{scroll-margin-top:58px}.sech,.dayh{scroll-margin-top:58px}
.tabs{position:fixed;left:0;right:0;bottom:0;z-index:20;display:flex;justify-content:center;
background:color-mix(in srgb,var(--card) 92%,transparent);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);
border-top:1px solid var(--line);padding:4px 6px calc(4px + env(safe-area-inset-bottom))}
.tabs a{flex:1;max-width:120px;min-height:52px;display:flex;flex-direction:column;align-items:center;justify-content:center;
gap:2px;text-decoration:none;color:var(--mute);font-size:11px;font-weight:650;border-radius:12px}
.tabs svg{width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.tabs a.cur{color:var(--accent)}
.dayh{position:sticky;top:50px;z-index:5;display:flex;justify-content:space-between;align-items:baseline;gap:8px;
background:var(--bg);margin:18px -16px 0;padding:8px 16px 6px;font-size:18px}
.dsub{color:var(--mute);font-weight:500;font-size:14px}.dcount{color:var(--mute);font-weight:500;font-size:13px;white-space:nowrap}
.sech{font-size:17px;margin:28px 0 4px}
.newb{display:inline-block;background:var(--accent);color:var(--card);border-radius:999px;padding:2px 8px;
font-size:11px;font-weight:800;letter-spacing:.03em;text-transform:uppercase;margin-left:6px;vertical-align:1px}
.chip-ls{background:var(--warnbg);color:var(--warn)}
.chip-small{background:var(--accentbg);color:var(--accent)}.risk{font-size:14px;color:var(--mute);margin:2px 0 6px}
.livenote{font-size:13px;color:var(--mute);margin-top:8px}.livenote.bad{color:var(--warn);font-weight:600}
.pick.stale{border-color:var(--warn)}.pick.stale .stats,.pick.stale .vs{opacity:.55}
details>summary{min-height:44px;display:block;padding-top:2px}
h1{font-size:26px;margin:2px 0 2px;letter-spacing:-.01em}
h2{font-size:24px;margin:38px 0 4px;letter-spacing:-.02em}h3{font-size:15px;margin:16px 0 6px}
.sub{color:var(--mute);font-size:14px;margin:0 0 12px}
.banner{background:var(--goodbg);color:var(--good);border-radius:12px;padding:10px 12px;font-size:14px;margin:10px 0}
.nav{display:flex;gap:8px;overflow-x:auto;padding:4px 0 2px;margin:10px 0 4px;scrollbar-width:none}
.nav a{white-space:nowrap;text-decoration:none;color:var(--ink);background:var(--card);border:1px solid var(--line);
border-radius:999px;padding:6px 12px;font-size:14px;font-weight:550}
.summary{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:12px 0}
.summary a{display:block;text-decoration:none;color:var(--ink);background:var(--card);border:1px solid var(--line);
border-radius:14px;padding:10px;box-shadow:var(--shadow);min-height:64px}
.summary b{display:block;font-size:20px}.summary span{font-size:12px;color:var(--mute)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin:12px 0;box-shadow:var(--shadow)}
.head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.chip{display:inline-flex;align-items:center;gap:4px;background:var(--accentbg);color:var(--accent);
border-radius:999px;padding:3px 10px;font-size:13px;font-weight:650}
.chip-wx{background:#fdeee0;color:#a4510e}
@media (prefers-color-scheme:dark){.chip-wx{background:#3a2615;color:#ffb57a}}
.date{font-size:14px;color:var(--mute)}.date b{color:var(--ink)}
.matchup{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:12px 0 2px;font-weight:600;font-size:15px}
.matchup .at{color:var(--mute);font-weight:400;margin:0 2px}
.logo{width:28px;height:28px;object-fit:contain}
.logo-wrap .ini{display:none}.logo-wrap.nologo img{display:none}.logo-wrap.nologo .ini{display:inline-flex}
.ini{width:28px;height:28px;border-radius:50%;background:var(--line);color:var(--ink);font-size:11px;
font-weight:700;display:inline-flex;align-items:center;justify-content:center}
.title{font-size:20px;font-weight:700;margin:10px 0 6px;letter-spacing:-.01em}
.betline{display:flex;gap:10px;align-items:flex-start}
.side{flex:none;display:inline-block;border-radius:8px;padding:2px 9px;font-size:13px;font-weight:800;letter-spacing:.02em}
.yes{background:var(--goodbg);color:var(--good)}.no{background:var(--badbg);color:var(--bad)}
.win{font-size:15px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0 6px}
.stats div{background:var(--bg);border-radius:12px;padding:8px 10px}
.stats b{display:block;font-size:19px}.stats span{font-size:12px;color:var(--mute)}
.stats .gain b{color:var(--good)}
.vs{position:relative;height:10px;background:var(--line);border-radius:5px;margin:10px 0 4px}
.vs .app{position:absolute;left:0;top:0;bottom:0;background:var(--bar);border-radius:5px}
.vs .k{position:absolute;top:-4px;bottom:-4px;width:3px;border-radius:2px;background:var(--mkt)}
.vslegend{display:flex;justify-content:space-between;font-size:12px;color:var(--mute)}
.caution{background:var(--warnbg);color:var(--warn);border-radius:10px;padding:8px 10px;font-size:14px;margin:10px 0 4px}
.why{font-size:14px;margin-top:10px;border:0;padding:0;background:none;box-shadow:none}
.why summary{color:var(--accent);font-weight:600;font-size:14px}
.why p{margin:6px 0 0;color:var(--mute)}
.nums{display:flex;gap:14px;font-size:14px;color:var(--mute);flex-wrap:wrap}.nums b{color:var(--ink)}
.gain{color:var(--good);font-weight:700}
.muted{color:var(--mute);font-size:14px}
.plain{font-size:15px;margin:6px 0}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:8px 4px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
tr:last-child td{border-bottom:0}
th{color:var(--mute);font-weight:500;font-size:13px}td.r,th.r{text-align:right}
.barwrap{position:relative;height:8px;background:var(--line);border-radius:4px;min-width:70px}
.barfill{position:absolute;left:0;top:0;bottom:0;background:var(--bar);border-radius:4px}
.mkt{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--mkt)}
details{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px 16px;margin:12px 0}
summary{cursor:pointer;font-weight:600}
.won{color:var(--good);font-weight:650}.lost{color:var(--bad);font-weight:650}
.verdict{font-size:13px;font-weight:650}.ok{color:var(--good)}.off{color:var(--warn)}
.foot{color:var(--mute);font-size:13px;margin-top:32px}
.btn{display:inline-block;background:var(--accent);color:#fff;border-radius:10px;padding:8px 14px;
font-weight:600;text-decoration:none;font-size:15px;margin:4px 0}
@media (prefers-color-scheme:dark){.btn{color:#121214}}
.split{font-size:14px;margin:6px 0 2px}.split div{display:flex;justify-content:space-between;padding:3px 0}
.tag{font-size:12px;color:var(--accent);font-weight:600}
.tag-own{color:var(--mute);font-weight:500}
.sortbar{font-size:14px;color:var(--mute);margin:0 0 12px;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.sortbar button{font:inherit;font-size:13px;font-weight:600;padding:5px 12px;border-radius:14px;cursor:pointer;
border:1px solid var(--line);background:var(--card);color:var(--ink)}
.sortbar button.on{background:var(--accent);border-color:var(--accent);color:#fff}
.grp{font-size:14px;font-weight:650;margin:14px 0 8px;display:flex;justify-content:space-between}
.minerow{margin:10px 0 0}
.mine{display:inline-block;background:var(--goodbg);color:var(--good);border-radius:999px;padding:2px 10px;
font-size:13px;font-weight:700}
.mine.done{background:var(--line);color:var(--mute)}.mine.other{background:var(--warnbg);color:var(--warn)}
.mine.wait{background:var(--accentbg);color:var(--accent)}
.kind{font-size:12px;color:var(--mute);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.pickline{display:flex;gap:6px;align-items:baseline}
.betrow{display:flex;justify-content:space-between;gap:12px;padding:11px 0;border-bottom:1px solid var(--line)}
.legs{margin:4px 0;padding-left:18px}.legs li{margin:3px 0}
.betrow:last-child{border-bottom:0}.betrow .bl{min-width:0;flex:1}
.betrow .bh{font-weight:650;font-size:15px;line-height:1.3;margin:2px 0;overflow-wrap:anywhere}
.betrow .bd{font-size:14px;overflow-wrap:anywhere}.betrow .br{flex:none;text-align:right;max-width:42%;font-size:14px}
.betrow .br .muted{font-size:13px}
.pill{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:700;margin-top:2px}
.pwon{background:var(--goodbg);color:var(--good)}.plost{background:var(--badbg);color:var(--bad)}
.psold{background:var(--line);color:var(--mute)}.phold{background:var(--accentbg);color:var(--accent)}.ptake{background:var(--warnbg);color:var(--warn)}.chip-weak{background:var(--warnbg);color:var(--warn)}.warnline{background:var(--warnbg);color:var(--warn);border-radius:12px;padding:10px 12px;font-size:14px}.warnline a{color:inherit;font-weight:650}
.stats .loss b{color:var(--bad)}
details.more{border:0;padding:0;margin:4px 0 0;background:none}
details.more summary{color:var(--accent);font-size:14px;padding:8px 0}
.rangebest td{font-weight:650}
.mini{font-size:13px;color:var(--mute)}
@media (max-width:380px){main{padding:14px 12px 48px}.card{padding:14px}.stats b{font-size:17px}
.summary b{font-size:18px}td,th{padding:7px 3px}table{font-size:13px}.title{font-size:18px}}
"""


def _money(v):
    v = v or 0
    return f"{'+' if v >= 0 else '−'}${abs(v):.2f}"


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
    return f"Paid ${n * r['price']:.2f} ({cnt} at {_c(r['price'])})"


def _bet_left(r, extra=""):
    head, bet = _bet_words(r)
    tags = f"<span class='kind'>{E(_kind_word(r))}</span>"
    tags += (" <span class='tag'>From app pick</span>" if r["followed_pick"]
             else " <span class='tag tag-own'>Your own</span>")
    return (f"<div class='bl'>{tags}<div class='bh'>{E(head)}</div>"
            f"<div class='bd'>You bet <b>{E(bet)}</b></div>"
            f"<div class='muted'>{E(_paid(r))}{' · ' if _paid(r) and extra else ''}{extra}</div></div>")


def _finished_row(r):
    st, pnl = r["status"], r["pnl"] or 0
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
        val = f"<div class='muted'>High was {E(str(r['settled_value']))}°</div>"
    return (f"<div class='betrow'>{_bet_left(r, E(_when(r)))}<div class='br'>"
            f"<b class='{'won' if pnl >= 0 else 'lost'}'>{_money(pnl)}</b><br>"
            f"<span class='pill {pill}'>{E(word)}</span>{val}</div></div>")


def render_bets(b, cfg):
    """Your finished bets: every bet in your account that has won, lost or been sold."""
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
    h = ["<h3 id='your-bets' class='sech'>Finished bets</h3>"
         f"<p class='sub'>Every bet in {src} that's over: won, lost or sold early. A sale for more than you paid counts as coming out ahead. App picks and your "
         f"own calls, newest first. The ones that matched an app pick say so.{E(checked)}</p>"
         "<div class='card'>"]
    finished = [r for r in rows if r["status"] in ("won", "lost", "sold")]
    if not finished:
        if acct:
            h.append("<p class='muted'>No finished bets in your Kalshi account for the last few months.</p>")
        else:
            h.append("<p class='muted'>No finished bets yet. Add a line to bets.csv after you place one, "
                     "and it shows up here once it's over.</p>")
    else:
        rate = f"{a['ahead'] / a['n']:.0%}" if a["n"] else "–"
        h.append("<div class='stats'>"
                 f"<div><b>{a['n']}</b><span>finished bets</span></div>"
                 f"<div><b>{a['ahead']}</b><span>came out ahead ({rate})</span></div>"
                 f"<div class='{'gain' if a['pnl'] >= 0 else 'loss'}'><b>{_money(a['pnl'])}</b>"
                 "<span>after fees</span></div></div>")
        today = datetime.now(EASTERN).date()

        def made(days):
            rs = [r for r in finished if r["day"] and (today - date.fromisoformat(r["day"])).days < days]
            return len(rs), round(sum(r["pnl"] or 0 for r in rs), 2)
        (n1, p1), (n7, p7) = made(1), made(7)
        h.append("<div class='split'>"
                 f"<div><span>Today ({n1} bet{'' if n1 == 1 else 's'})</span><b class='{'won' if p1 >= 0 else 'lost'}'>{_money(p1)}</b></div>"
                 f"<div><span>Last 7 days ({n7} bet{'' if n7 == 1 else 's'})</span><b class='{'won' if p7 >= 0 else 'lost'}'>{_money(p7)}</b></div>")
        f, o = b["followed"], b["own"]
        if f["n"] and o["n"]:
            h.append(f"<div><span>App picks you bet ({f['ahead']} of {f['n']} came out ahead)</span>"
                     f"<b class='{'won' if f['pnl'] >= 0 else 'lost'}'>{_money(f['pnl'])}</b></div>"
                     f"<div><span>Your own calls ({o['ahead']} of {o['n']} came out ahead)</span>"
                     f"<b class='{'won' if o['pnl'] >= 0 else 'lost'}'>{_money(o['pnl'])}</b></div>")
        h.append("</div>")
        h.append("<h3>Newest first</h3>")
        h.extend(_finished_row(r) for r in finished[:12])
        older = finished[12:72]
        if older:
            h.append(f"<details class='more'><summary>Show {len(older)} older</summary>"
                     + "".join(_finished_row(r) for r in older) + "</details>")
        h.append("<h3>By type</h3>")
        h.append(render_by_kind(b.get("by_kind") or []))
        h.append(f"<p class='muted'>All bets added together come to ${a['staked']:.2f}, counting the same "
                 "money again each time you reused it, so it's more than you deposited.</p>")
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
    return "".join(h)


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
                 f"spend <b>${could:.2f}</b> if {'they fill' if len(buys) != 1 else 'it fills'}.</p><table>")
        for g in sorted(buys, key=lambda g: -g["n"]):
            r, side = g["r"], g["r"]["side"].upper()
            lines = [f"Buy {side} at {_c(r['price'])} · {_n(g['left'])} contract{'s' if g['left'] != 1 else ''}"]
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


def render_open_bets(b, dates=None, today=None):
    """Your bets still running on Kalshi, by the day each is about: what each
    sells for now, and whether the app would sell or hold it."""
    rows = [r for r in b["rows"] if r["status"] in ("open", "waiting")]
    adv = b.get("advice") or {}
    dates = dates or {}
    today = today or datetime.now(EASTERN).date()
    asof = _bets_asof(b)
    h = ["<h3 id='open-bets' class='sech'>Open bets</h3>"
         "<p class='sub'>Every bet in your Kalshi account that isn't over yet, by the day it's about. "
         f"What each sells for refreshes every minute.{E(asof)}</p>"]
    h.append(_newbets_box(b))
    if not rows:
        h.append("<div class='card'><p class='muted'>Nothing open right now.</p></div>")
        return "".join(h)
    order = {"sell": 0, "take": 1, "hold": 2, "even": 3, None: 4}
    rows.sort(key=lambda r: (order.get((adv.get(r["ticker"]) or {}).get("call"), 3), -(r["contracts"] or 0)))
    shown = rows[:40]
    days = _by_day(shown, lambda r: dates.get(r["ticker"]), today)
    if len(days) > 1:
        h.append(FOLD_BAR)
    for d, rs in days:
        h.append(f"<div class='day'>{_day_head(d, today, f'{len(rs)} open')}<div class='card'>")
        for r in rs:
            h.append(_open_row(r, adv))
        h.append("</div></div>")
    if len(rows) > len(shown):
        h.append(f"<p class='muted'>{len(rows) - len(shown)} more open bet(s) not shown.</p>")
    h.append("<details class='more'><summary>What the calls mean</summary><p class='muted'>"
             "<b>Hold</b>: holding is worth more than selling. Anything Kalshi already prices at 85¢ or "
             "more says Hold, because holding to the end pays the rest of the dollar. "
             "<b>Sell</b>: Kalshi pays clearly more right now than the app thinks the bet is worth. "
             "<b>Either way</b>: no real difference, or the app's number is far from Kalshi's, which "
             "usually means it's missing live news like the score, so it goes by Kalshi. "
             "<b>Take profit</b>: you're up at least 40%, the bet could still swing either way, and the "
             "app sees no real reason to hold, so selling locks in most of the gain for a small cost. "
             "\"If sold\" is your profit or loss after the fee if you sold all of it now. "
             "<b>Break-even</b> is the lowest price you can sell at and still come out ahead once "
             "Kalshi's fees on the buy and the sell are paid. Selling for a penny more than you paid "
             "usually loses money. You sell on "
             "Kalshi yourself; this app can't.</p></details>")
    return "".join(h)


def _open_row(r, adv):
    a = adv.get(r["ticker"]) or {}
    call = a.get("call")
    if call == "sell":
        pill = "<span class='pill pwon'>Sell</span>"
    elif call == "hold":
        pill = "<span class='pill phold'>Hold</span>"
    elif call == "even":
        pill = "<span class='pill psold'>Either way</span>"
    elif call == "take":
        pill = "<span class='pill ptake'>Take profit</span>"
    elif call == "dead":
        pill = "<span class='pill plost'>Lost</span>"
    else:
        pill = "<span class='pill psold'>Can't judge</span>"
    worth = f"<div class='muted'>Worth about {_pct(a['prob'])}</div>" if a.get("prob") is not None else ""
    why = a.get("why")
    if why == "near_sure" and a.get("bid"):
        worth = (f"<div class='muted'>Near-sure: holding pays up to {_c(1 - a['bid'] + (a.get('fee') or 0))} "
                 "more a contract</div>")
    elif why == "stale":
        worth = "<div class='muted'>App's number is far from Kalshi's, likely out of date</div>"
    elif why == "take_profit":
        worth = "<div class='muted'>Well up and could still swing</div>"
    if a.get("decided") == "lost":
        worth = (f"<div class='lost' style='font-size:13px'>Ruled out: today's high has already hit "
                 f"{a['seen']:.0f}°</div>")
    elif a.get("decided") == "won":
        worth = (f"<div class='won' style='font-size:13px'>Already won: today's high has hit "
                 f"{a['seen']:.0f}°. It pays $1 a contract when Kalshi settles.</div>")
    now = "No buyers now" if not a.get("bid") else f"Sells for {_c(a['bid'])}"
    keys = r.keys() if hasattr(r, "keys") else []
    be = break_even_sell(r["price"], r["contracts"] or 0, r["fees"] if "fees" in keys else None)
    be_html = ""
    if be is not None and a.get("decided") != "won":
        be_html = f"<div class='muted be'>Break-even: sell at {_c(be)} or more</div>"
    gain = "" if a.get("gain") is None else (
        f"<span class='{'won' if a['gain'] >= 0 else 'lost'}'>{_money(a['gain'])} if sold</span>")
    attrs = (f" data-live='bet' data-tk='{E(r['ticker'] or '')}' data-side='{E(r['side'] or '')}' "
             f"data-n='{r['contracts'] or 0}' data-paid='{r['price'] if r['price'] is not None else ''}'")
    return (f"<div class='betrow'{attrs}>{_bet_left(r, 'Last traded ' + E(_when(r)) if _when(r) else '')}"
            f"<div class='br'>{pill}{worth}<div class='muted ls'>{now}</div>{be_html}<div class='lgain'>{gain}</div>"
            "</div></div>")


def render_by_kind(kinds):
    """Your finished bets split by type, with the one comparison that tells you
    whether a type pays: how often it won against the price you paid."""
    if not kinds:
        return ""
    h = ["<table><tr><th>Type</th><th class='r'>Bets</th><th class='r'>Won / price</th>"
         "<th class='r'>Result</th></tr>"]
    for k in kinds:
        name = KIND_NAMES.get(k["kind"], k["kind"])
        if k["kind"] == "combo" and k.get("avg_legs"):
            name += f"<br><span class='muted'>{k['avg_legs']:.1f} legs avg</span>"
        cls = "won" if k["pnl"] >= 0 else "lost"
        won = "–" if k["win_rate"] is None else f"{k['win_rate']:.0%}"
        paid = "–" if k["avg_price"] is None else _c(k["avg_price"])
        h.append(f"<tr><td>{name}</td><td class='r'>{k['n']}</td>"
                 f"<td class='r'>{won} / {paid}</td>"
                 f"<td class='r'><b class='{cls}'>{_money(k['pnl'])}</b></td></tr>")
    h.append("</table><p class='muted'>Won / price compares how often a type's contracts paid out with "
             "the average price you paid for them. A type makes money over time only when the first "
             "number beats the second by more than the fees. Bets sold early count in Bets and Result "
             "only.</p>")
    return "".join(h)


def _closest_table(rows, title, odds_head):
    """The best few compared this run, picks or not. Gap: expected gain per
    contract after the fee (negative means Kalshi's price is too high to buy)."""
    if not rows:
        return ""
    h = [f"<h3>{title}</h3><table><tr><th>Bet</th><th class='r'>{odds_head}</th><th class='r'>Kalshi</th>"
         "<th class='r'>Gain</th></tr>"]
    for r in rows:
        who = r["label"] if r["side"] == "yes" else f"No: {r['label']}"
        gap = r["ev_cents"]
        cls = "won" if r["flagged"] else "muted"
        h.append(f"<tr><td>{E(who)}<br><span class='muted'>{E(nice_day(r['market_date']))}</span></td>"
                 f"<td class='r'>{_pct(r['prob'])}</td>"
                 f"<td class='r'>{_pct(r['price'])}</td>"
                 f"<td class='r'><span class='{cls}'>{'+' if gap >= 0 else '−'}{abs(gap):.1f}¢</span></td></tr>")
    h.append("</table><p class='muted'>Gain: expected gain per $1 contract after Kalshi's fee. Below zero "
             "means Kalshi charges more than the sportsbooks say it's worth, so it's not worth buying.</p>")
    return "".join(h)


def render_sports_combos(g, cfg):
    """What the sports and combo checks found this run."""
    counts = (g["notes"].get("counts") or {})
    sp, co = counts.get("_sports") or {}, counts.get("_combos") or {}
    sc, cc = cfg.get("sports") or {}, cfg.get("combos") or {}
    if not sc.get("enabled"):
        return ""
    h = ["<h3 id='checked' class='sech'>What the app checked in sports</h3><p class='sub'>Not picks. This shows how "
         "many games and player bets the app compared with the sportsbooks this hour, and the "
         "closest ones that didn't make the cut. Anything good enough is already in the picks at the "
         "top.</p><details><summary>Show what it checked</summary>"]
    if sc.get("enabled"):
        if not sp.get("key"):
            h.append("<p class='muted'>Sports picks are off: they need a free sportsbook-odds key "
                     "(README, \"Sports and combos\"). Kalshi's game prices are being saved meanwhile.</p>")
        lines = []
        for name, c in (sp.get("leagues") or {}).items():
            meta = g["odds_meta"].get(name) or {}
            left = f", {E(str(meta['credits_left']))} odds credits left" if meta.get("credits_left") else ""
            icon = LEAGUE_ICONS.get(name, "")
            lines.append(f"<li>{icon} {E(name)}: compared {c['matched']} of {c['games']} games to "
                         f"see who wins; {c['picks']} good enough to pick{left}</li>")
        if lines:
            h.append("<ul class='muted'>" + "".join(lines) + "</ul>")
        h.append(_closest_table(g.get("closest", {}).get("sports"), "Closest games", "Sportsbooks"))
    pc = cfg.get("props") or {}
    if pc.get("enabled") and sc.get("enabled"):
        pr = counts.get("_props") or {}
        if not pr.get("key"):
            h.append("<p class='muted'>Player props are off: they need a free SportsGameOdds key "
                     "(README, \"Player props\").</p>")
        else:
            lines = [f"<li>{LEAGUE_ICONS.get(n, '')} {E(n)} player bets: compared {c['compared']} of "
                     f"{c['markets']}; {c['picks']} good enough to pick</li>"
                     for n, c in (pr.get("leagues") or {}).items()]
            if lines:
                h.append("<ul class='muted'>" + "".join(lines) + "</ul>")
            h.append(_closest_table(g.get("closest", {}).get("props"), "Closest player bets", "Sportsbooks"))
    h.append("</details>")
    return "".join(h)


# Keeps the page current on a phone: Kalshi's prices every minute through
# /api/prices (a Cloudflare Pages Function that reads public market data, no
# key), the whole page every 20 minutes, and "New" badges kept on this phone.
# Email apps ignore scripts, so the emailed copy is unaffected.
FOLD_BAR = ("<div class='foldbar'><button type='button' data-act='shut'>Fold all days</button>"
            "<button type='button' data-act='open'>Open all</button></div>")

FOLD_JS = r"""<script>(function(){
/* Tap a heading to fold its part away; the page remembers what you folded. */
var KEY='kw-shut-v1',shut={};try{shut=JSON.parse(localStorage.getItem(KEY)||'{}')||{};}catch(e){}
function save(){try{localStorage.setItem(KEY,JSON.stringify(shut));}catch(e){}}
function txt(el){var s=el.querySelector('span');return ((s||el).textContent||'').replace(/\s+/g,' ').trim();}
function body(h){var out=[],n=h.nextElementSibling,stop=h.classList.contains('sech');
 while(n){if(stop&&(n.matches('h2,h3.sech')))break;out.push(n);n=n.nextElementSibling;}return out;}
var heads=[];
document.querySelectorAll('section>h2,h3.sech,.day>h3.dayh').forEach(function(h){
 var sec=h.closest('section'),key=(sec?sec.id:'')+'|'+(h.id||txt(h));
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
  sec.querySelectorAll('.day>h3.dayh').forEach(function(h){h._set(c);if(c)shut[h.dataset.fold]=1;else delete shut[h.dataset.fold];});save();});});});
})();</script>"""


LIVE_JS = r"""<script>(function(){
var RATE=__RATE__,EVERY=60000,MIN=60000,loaded=Date.now(),lastOk=0,busy=false;
var live=document.getElementById('live');
function fee(p,n){n=Math.max(1,Math.round(n||1));var raw=RATE*n*p*(1-p);return Math.ceil(Number((raw*100).toFixed(6)))/100/n;}
function c(x){return Math.round(x*100)+'¢';}
function pct(x){return x>=0.995?'99%+':x<0.005?'under 1%':Math.round(x*100)+'%';}
function money(v){return (v>=0?'+':'−')+'$'+Math.abs(v).toFixed(2);}
function q(el,s){return el.querySelector(s);}
function set(el,s,t){var e=q(el,s);if(e)e.textContent=t;}
function note(el,t,bad){var n=q(el,'.livenote');if(!n)return;n.hidden=!t;n.textContent=t||'';n.className='livenote'+(bad?' bad':'');}
function ago(){
  if(!live)return;
  if(!lastOk){live.textContent='Prices from '+live.dataset.stamp;live.className='live';return;}
  var s=Math.round((Date.now()-lastOk)/1000);
  live.textContent='Live prices · '+(s<45?'just now':Math.round(s/60)+' min ago');
  live.className='live on'+(s>300?' old':'');
}
// A pick whose market Kalshi has closed (usually because the game started) leaves the list.
function gone(el){
  if(el.hidden)return;
  el.hidden=true;el.classList.add('gone');
  var d=el.closest('.day');
  if(d&&!d.querySelector('[data-live="pick"]:not([hidden]),[data-live="lw"]:not([hidden])'))d.hidden=true;
  var g=document.getElementById('gonenote');
  if(g){var n=document.querySelectorAll('[data-live="pick"].gone').length;
    g.hidden=false;g.textContent=n+(n===1?' pick':' picks')+' left the list because Kalshi closed '+(n===1?'its market':'their markets')+' (usually when the game starts).';}
}
var lastPrices={};
function apply(prices){
  for(var pk in prices)lastPrices[pk]=prices[pk];
  document.querySelectorAll('[data-live]').forEach(function(el){
    var m=prices[el.dataset.tk];if(!m)return;
    var yes=el.dataset.side==='yes',open=!m.status||m.status==='active'||m.status==='open';
    if(el.dataset.live==='lw'){
      if(!open){el.hidden=true;return;}
      var a=yes?m.ya:m.na;if(a!=null&&a>0&&a<1)set(el,'.lc',c(a));
      return;
    }
    if(el.dataset.live==='pick'){
      var ask=yes?m.ya:m.na,was=Number(el.dataset.price),prob=Number(el.dataset.prob);
      if(!open){gone(el);return;}
      if(ask==null||ask<=0||ask>=1){note(el,'No one is selling this right now.',true);return;}
      set(el,'.lc',c(ask));set(el,'.lp',pct(ask));
      var ev=prob-ask-fee(ask,10),ten=ev*10/ask;
      set(el,'.lg',money(ten));
      var g=q(el,'.lg');if(g)g.className='lg '+(ten>=0?'won':'lost');
      if(ev<=0){el.classList.add('stale');note(el,'At '+c(ask)+' it’s no longer worth it (it was a pick at '+c(was)+').',true);}
      else{el.classList.remove('stale');note(el,Math.abs(ask-was)>=0.01?'Price now '+c(ask)+', was '+c(was)+'.':'',false);}
    }else{
      var bid=yes?m.yb:m.nb,n=Number(el.dataset.n)||0,paid=el.dataset.paid===''?null:Number(el.dataset.paid);
      if(m.result==='yes'||m.result==='no'){set(el,'.ls',m.result===el.dataset.side?'Settled: won':'Settled: lost');set(el,'.lgain','');return;}
      if(!bid){set(el,'.ls','No buyers now');set(el,'.lgain','');return;}
      set(el,'.ls','Sells for '+c(bid));
      if(paid!=null&&n){var v=(bid-fee(bid,n)-paid)*n,e=q(el,'.lgain');
        if(e)e.innerHTML='<span class="'+(v>=0?'won':'lost')+'">'+money(v)+' if sold</span>';}
    }
  });
  document.querySelectorAll('.cbuild').forEach(function(el){
    (el.dataset.legs||'').split(',').forEach(function(t){
      var m=prices[t];if(m&&m.status&&m.status!=='active'&&m.status!=='open')el.hidden=true;});
  });
}
function refresh(){
  if(busy||document.hidden)return;
  var seen={},t=[];
  document.querySelectorAll('[data-live]').forEach(function(el){var k=el.dataset.tk;if(k&&!seen[k]&&t.length<200){seen[k]=1;t.push(k);}});
  if(!t.length||!window.fetch)return;
  busy=true;
  fetch('/api/prices?t='+encodeURIComponent(t.join(',')),{credentials:'same-origin',cache:'no-store'})
    .then(function(r){if(!r.ok)throw r.status;return r.json();})
    .then(function(d){apply(d.prices||{});lastOk=Date.now();ago();})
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
function markPick(tk,side){
  document.querySelectorAll('.pick[data-live="pick"]').forEach(function(el){
    if(el.dataset.tk!==tk||el.dataset.side!==side||q(el,'.minerow'))return;
    var row=mk('div','minerow');row.appendChild(mk('span','mine','✓ You bet this (just now)'));
    var h=q(el,'.head');if(h&&h.nextSibling)el.insertBefore(row,h.nextSibling);else el.appendChild(row);
    var box=el.parentElement,day=el.closest('.day');
    if(box&&day&&box.classList.contains('notbet')){var bet=q(day,'.sortable.bet');
      if(!bet){var hd=mk('h4','grp','You bet these');bet=mk('div','sortable bet');
        var last=day.querySelectorAll('.sortable');last=last[last.length-1];
        last.parentNode.insertBefore(hd,last.nextSibling);hd.parentNode.insertBefore(bet,hd.nextSibling);}
      bet.appendChild(el);if(!box.children.length&&box.previousElementSibling)box.previousElementSibling.hidden=true;
      if(window.kwSort)window.kwSort();}
  });
}
function isPick(tk,side){
  var hit=false;document.querySelectorAll('.pick[data-live="pick"]').forEach(function(el){
    if(el.dataset.tk===tk&&el.dataset.side===side)hit=true;});return hit;
}
function showNew(d){
  var buys={},sells=[],order=[];
  (d.fills||[]).forEach(function(f){
    if(f.action==='sell'){sells.push(f);return;}
    var k=f.tk+'|'+f.side,b=buys[k];
    if(!b){b=buys[k]={tk:f.tk,side:f.side,title:f.title,n:0,cost:0,at:f.at};order.push(k);}
    b.n+=f.n;b.cost+=f.n*f.price;if(f.at>b.at)b.at=f.at;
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
    row.appendChild(l);row.appendChild(r);nb.appendChild(row);markPick(b.tk,b.side);
  });
  sells.forEach(function(f){any=true;
    var row=mk('div','betrow'),l=mk('div','bl');l.appendChild(mk('div','bh',f.title||f.tk));
    l.appendChild(mk('div','muted','Sold '+cnt(f.n)+' '+f.side.toUpperCase()+' at '+c(f.price)+' · '+hhmm(f.at)));
    row.appendChild(l);nb.appendChild(row);});
  (d.orders||[]).forEach(function(o){any=true;
    var row=mk('div','betrow'),l=mk('div','bl');l.appendChild(mk('div','bh',o.title||o.tk));
    l.appendChild(mk('div','muted','⏳ Waiting to fill: '+(o.action==='sell'?'sell ':'')+cnt(o.n)+' '+o.side.toUpperCase()+(o.price!=null?' at '+c(o.price):'')));
    row.appendChild(l);nb.appendChild(row);});
  nb.appendChild(mk('p','muted',any?'Checked '+hhmm(Date.parse(d.at))+'. The sell-or-hold call and results come with the next update.'
    :'No new bets since the last update. Checked '+hhmm(Date.parse(d.at))+'; this checks your account every minute while the page is open.'));
  nb.hidden=false;
  apply(lastPrices);
}
function mybets(){
  if(!nb||nbOff||nbBusy||document.hidden||!window.fetch)return;
  nbBusy=true;
  fetch('/api/mybets?since='+encodeURIComponent(nb.dataset.asof||''),{credentials:'same-origin',cache:'no-store'})
    .then(function(r){if(r.status===503||r.status===404||r.status===403){nbOff=true;throw r.status;}if(!r.ok)throw r.status;return r.json();})
    .then(function(d){showNew(d);var need=(d.fills||[]).some(function(f){return !lastPrices[f.tk];});if(need)setTimeout(refresh,500);})
    .catch(function(){})
    .then(function(){nbBusy=false;});
}
// New: picks you haven't seen on this phone before. Falls back to "new this hour".
var KEY='kw-seen-v1',seen=null;
try{seen=JSON.parse(localStorage.getItem(KEY)||'null');}catch(e){seen=null;}
var cards=document.querySelectorAll('.pick[data-key]');
if(seen){cards.forEach(function(el){var b=q(el,'.newb'),isNew=!seen[el.dataset.key];el.dataset.new=isNew?'1':'0';if(b)b.hidden=!isNew;});}
document.querySelectorAll('.day').forEach(function(d){var nc=q(d,'.newc');if(nc)nc.textContent=d.querySelectorAll('.pick[data-new="1"]').length;});
setTimeout(function(){
  if(document.hidden)return;
  try{var s=seen||{},now=Date.now();
    cards.forEach(function(el){s[el.dataset.key]=now;});
    for(var k in s){if(now-s[k]>14*864e5)delete s[k];}
    localStorage.setItem(KEY,JSON.stringify(s));}catch(e){}
},6000);
// Highlight the tab for the section on screen.
var tabs=document.querySelectorAll('.tabs a');
function onScroll(){var cur=null;document.querySelectorAll('main section[id]').forEach(function(s){if(s.getBoundingClientRect().top<140)cur=s.id;});
  tabs.forEach(function(a){a.classList.toggle('cur',a.dataset.tab===(cur||'picks'));});}
window.addEventListener('scroll',onScroll,{passive:true});onScroll();
// Prices every minute while the page is on screen; the whole page (new picks) every 20.
refresh();mybets();
setInterval(refresh,EVERY);setInterval(mybets,EVERY);setInterval(ago,15000);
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
    return a


def _is_new(p):
    keys = p.keys() if hasattr(p, "keys") else []
    return "logged_run" in keys and p["logged_run"] == p["run_id"]


KIND_NAMES = {"props-no": "Player props, betting No", "props-yes": "Player props, betting Yes",
              "sports": "Games", "weather": "Weather", "combo": "Combos",
              "smaller": "Smaller bets (thin days)", "eight": "Picks from 8¢ (new bar)"}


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
    return f"Risk {cost}¢ to win {100 - cost}¢ a contract (fee included)"


def is_hidden(p, cfg):
    if is_smaller(p):
        return False
    kinds = hidden_kinds(cfg)
    return pick_kind(p) in kinds or p["category"] in kinds


def weak_categories(g):
    """Pick types whose record says they aren't beating Kalshi."""
    return {c for c, d in (g.get("vs_market") or {}).items() if d.get("verdict", "").startswith("Not beating")}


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
        bits.append(f"only {vol:.0f} contracts have traded")
    if not bits:
        return ""
    return ("<div class='caution thin'>⚠️ Thin market: " + E("; ".join(bits)) +
            ". Use a limit order at your own price, or skip it.</div>")


def _pick_card(p, cfg, today=None, mine=None, long_shot=False, weak=False, dropped=False, start_ms=None):
    today = today or datetime.now(EASTERN).date()
    d = describe(p, _stations(cfg))
    side = p["side"]
    when = ""
    if d["time"]:
        when = E(d['time'].split(' ', 1)[-1])
    new = 0 if dropped else (1 if _is_new(p) else 0)
    h = [f"<div class='card pick{' was' if dropped else ''}'{_live_attrs(p, 'pick')} data-new='{new}'"
         f" data-start='{start_ms or ''}'>"]
    chips = league_chip(p['category'], p['city'])
    if long_shot:
        chips += " <span class='chip chip-ls'>Long shot</span>"
    if weak:
        chips += " <span class='chip chip-weak'>Not beating Kalshi</span>"
    if is_smaller(p):
        chips += " <span class='chip chip-small'>Smaller bet</span>"
    if dropped:
        chips += f" <span class='chip chip-weak'>{E(earlier_status(p, cfg)[0])}</span>"
    h.append(f"<div class='head'><span>{chips}<span class='newb'{'' if new else ' hidden'}>New</span></span>"
             f"<span class='date'>{when}</span></div>")
    note = _mine_note(p["ticker"], side, mine)
    if note:
        h.append(f"<div class='minerow'>{note}</div>")
    if dropped:
        h.append(f"<div class='sub'>{E(earlier_status(p, cfg)[1])} First shown at {_c(p['logged_price'])}; "
                 "it counts in the app's record at that price.</div>")
    h.append(d["matchup"])
    h.append(f"<div class='title'>{E(d['title'])}</div>")
    h.append(f"<div class='betline'><span class='side {side}'>BET {side.upper()}</span>"
             f"<span class='win'>{E(d['win'])}</span></div>")
    h.append(f"<div class='risk'>{risk_line(p)}</div>")
    ten = (p["ev_cents"] / 100) * (10 / p["price"]) if p["price"] else 0
    h.append("<div class='stats'>"
             f"<div><b>{_pct(p['prob'])}</b><span>App's chance</span></div>"
             f"<div><b class='lp'>{_pct(p['price'])}</b><span>Kalshi's chance (<span class='lc'>{_c(p['price'])}</span>)</span></div>"
             f"<div class='gain'><b class='lg'>+${ten:.2f}</b><span>Expected gain on $10</span></div></div>"
             "<div class='livenote' hidden></div>")
    h.append(f"<div class='vs'><span class='app' style='width:{p['prob'] * 100:.0f}%'></span>"
             f"<span class='k' style='left:{min(p['price'], 0.99) * 100:.0f}%'></span></div>"
             "<div class='vslegend'><span>Bar: the app</span><span>Line: Kalshi</span></div>")
    keys = p.keys() if hasattr(p, "keys") else []
    alone = p["app_yes"] if "app_yes" in keys else None
    big = float(cfg.get("blend", {}).get("big_gap", cfg["picks"].get("caution_gap", 0.25)))
    if alone is not None:
        mine = alone if side == "yes" else 1 - alone
        theirs = p["market_yes"] if "market_yes" in keys else None
        theirs = None if theirs is None else (theirs if side == "yes" else 1 - theirs)
        if theirs is not None:
            h.append(f"<div class='vslegend'><span>Forecasts alone: {_pct(mine)}</span>"
                     f"<span>Kalshi's price: {_pct(theirs)}</span></div>")
            if abs(mine - theirs) >= big:
                h.append(f"<div class='caution'>⚠️ Big disagreement: the forecasts alone say {_pct(mine)}, "
                         f"Kalshi's price says {_pct(theirs)}. Kalshi has been closer so far, so the app "
                         "already leans its way. Go small or skip it.</div>")
    else:
        gap = abs(p["prob"] - p["price"])
        if gap >= float(cfg["picks"].get("caution_gap", 0.25)):
            h.append(f"<div class='caution'>⚠️ The app and Kalshi disagree by {gap * 100:.0f} points. A gap this "
                     "big often means the app is missing something, so go small or skip it.</div>")
    thin = thin_market(p, cfg)
    if thin:
        h.append(thin)
    h.append(f"<details class='why'><summary>Why the app likes it</summary><p>{E(p['reason'] or '')}</p>")
    if p["logged_run"] != p["run_id"]:
        lt = datetime.fromisoformat(p["logged_at"]).astimezone(EASTERN)
        h.append(f"<p>Practice bet logged {lt.strftime('%a')} "
                 f"{lt.strftime('%I:%M %p').lstrip('0')} at {_c(p['logged_price'])}.</p>")
    else:
        h.append(f"<p>Logged as a practice bet ({int(cfg['picks']['paper_stake'])} contracts).</p>")
    h.append("</details></div>")
    return "".join(h)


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
    now = (bid + ask) / 2 if bid is not None and ask is not None else (bid if bid is not None else ask)
    return round((p["stake"] or 0) * (now - p["price"]), 2), now


def _record_mine(g, cfg):
    """How the app's picks you actually bet did, next to your own calls."""
    mine = g.get("mine") or {}
    fin = g.get("finished_picks") or []
    took = [p for p in fin if (p["ticker"], p["side"]) in mine]
    b = g.get("bets") or {}
    f, o = b.get("followed") or {}, b.get("own") or {}
    if not fin:
        return ""
    out = [f"<h3>Which of them you bet</h3><p class='plain'>You bet <b>{len(took)}</b> of the "
           f"<b>{len(fin)}</b> finished picks.</p>"]
    if f.get("n") or o.get("n"):
        out.append("<div class='split'>")
        if f.get("n"):
            out.append(f"<div><span>Real money on app picks ({f['ahead']} of {f['n']} came out ahead)</span>"
                       f"<b class='{'won' if f['pnl'] >= 0 else 'lost'}'>{_money(f['pnl'])}</b></div>")
        if o.get("n"):
            out.append(f"<div><span>Real money on your own calls ({o['ahead']} of {o['n']} came out ahead)</span>"
                       f"<b class='{'won' if o['pnl'] >= 0 else 'lost'}'>{_money(o['pnl'])}</b></div>")
        out.append("</div><p class='muted'>Your real results, after fees, from your Kalshi account. Each "
                   "bet is in <a href='#your-bets'>Your finished bets</a>.</p>")
    return "".join(out)


def render_waiting(g, cfg, today):
    """The practice picks that haven't finished: ahead or behind right now, and when each is decided."""
    rows = g.get("waiting") or []
    if not rows:
        return ""
    mine = g.get("mine") or {}
    ahead = behind = unpriced = 0
    total = 0.0
    by_day = defaultdict(int)
    lines = []
    for p in rows:
        gain, now = _waiting_now(p, cfg)
        d, word = _settle_word(p, today)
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
    soon = [f"{by_day[w]} {w}" for w in ("any time now", "today", "tomorrow") if by_day.get(w)]
    out = [f"<h3>The {len(rows)} still waiting</h3>"
           f"<p class='plain'>Right now <b>{ahead}</b> look ahead and <b>{behind}</b> look behind"
           + (f" ({unpriced} have no price yet)" if unpriced else "")
           + f": since the app logged them, Kalshi's prices have moved <b class='{'won' if total >= 0 else 'lost'}'>"
           f"{'up' if total >= 0 else 'down'} {_money(total)[1:]}</b> in total. That's only a sign; each "
           "pick still pays all or nothing at the end.</p>"]
    if soon:
        out.append(f"<p class='muted'>Results due: {', '.join(soon)}"
                   + (f", {by_day['later']} later" if by_day.get("later") else "") + ".</p>")
    if held:
        out.append(f"<p class='muted'>You have real money on {held} of them.</p>")
    out.append(f"<details class='more'><summary>See all {len(rows)}</summary>{''.join(lines)}"
               "<p class='muted'>Up or down is how far Kalshi's price has moved since the pick was logged, "
               f"times its {int(cfg['picks']['paper_stake'])} contracts, before fees. It can swing a lot before the result.</p></details>")
    return "".join(out)


def render_vs_kalshi(g):
    """Is each kind of pick beating Kalshi's own prices? Plain and honest."""
    vm = g.get("vs_market") or {}
    if not vm:
        return ""
    h = ["<h3 id='vs-kalshi'>Is it beating Kalshi?</h3><div class='split'>"]
    order = ["props", "sports", "weather", "combo"]
    for cat in sorted(vm, key=lambda c: order.index(c) if c in order else 9):
        d = vm[cat]
        bits = []
        if d.get("n"):
            bits.append(f"won {d['win_rate']:.0%} of {d['n']} when Kalshi's price said {d['kalshi_said']:.0%}")
        if d.get("moves_n"):
            bits.append(f"price moved {d['move_cents']:+.1f}¢ after picks")
        bad = d["verdict"].startswith("Not beating")
        good = d["verdict"].startswith("Beating")
        cls = "lost" if bad else "won" if good else "muted"
        h.append(f"<div><span>{E(d['name'])}: {E('; '.join(bits) or 'nothing finished yet')}</span>"
                 f"<b class='{cls}'>{E(d['verdict'])}</b></div>")
    h.append("</div><p class='muted'>Beating Kalshi means winning more often than Kalshi's price said, "
             "or Kalshi's price moving toward the pick after it was made. Under about 100 finished "
             "picks, luck can swamp either way.</p>")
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
    order = ["book", "stretched", "recent", "other"]
    h = ["<h3 id='closing'>Closing price check</h3><p class='sub'>Player props by how they were priced. "
         "For each pick, Kalshi's price on the pick's side the last time the app looked before the game "
         "started, next to the price when it was picked. Pros grade themselves this way because it shows "
         "up in a few dozen picks, long before wins and losses settle down.</p><div class='split'>"]
    for k in sorted(cg, key=lambda k: order.index(k) if k in order else 9):
        d = cg[k]
        verdict, cls = closing_verdict(d)
        h.append(f"<div><span><b>{E(d['name'])}</b><br><span class='muted'>beat the close {d['beat']} of "
                 f"{d['n']}, {d['cents']:+.1f}¢ on average</span></span><b class='{cls}'>{E(verdict)}</b></div>")
    h.append("</div><p class='muted'>The app checks once an hour, so its last look can be up to an hour "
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


def render_report_card(g, cfg):
    """How each kind of pick is doing, in one line each."""
    rows = {r["kind"]: r for r in (g.get("by_kind") or [])}
    if not rows:
        return ""
    order = ["props-no", "eight", "smaller", "props-yes", "sports", "combo", "weather"]
    h = ["<div class='split'>"]
    for k in sorted(rows, key=lambda k: order.index(k) if k in order else 9):
        r = rows[k]
        verdict, cls = kind_verdict(k, r["n"], r["pnl"], cfg)
        h.append(f"<div><span><b>{E(KIND_NAMES.get(k, k))}</b><br><span class='muted'>won {r['w']} of {r['n']}, "
                 f"practice {_money(r['pnl'] or 0)}</span></span><b class='{cls}'>{E(verdict)}</b></div>")
    h.append("</div><p class='muted'>A kind needs about 100 finished picks before its record means much. "
             "Hidden kinds stay off the picks list but keep their practice record here.</p>")
    return "".join(h)


def render_practice(g, cfg):
    """The app's own record on its practice picks, in plain words."""
    stake = int(cfg["picks"]["paper_stake"])
    out = ["<section id='record'><h2>Is the app working?</h2>"
           f"<p class='sub'>The app makes a pretend {stake}-contract bet on every pick, no real money, "
           "and grades it when the game or day ends. That record is how you know which picks to trust.</p>"
           "<div class='card'>", render_report_card(g, cfg), render_closing(g)]
    t = g["totals"]
    if t["n"]:
        out.append("<details class='more'><summary>The math behind this</summary>")
        pnl = t["pnl"] or 0
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Of <b>{t['n']}</b> finished picks, <b>{t['w']}</b> won. Betting "
                   f"{stake} contracts on each, the app would be <b class='{'won' if pnl >= 0 else 'lost'}'>"
                   f"{word} ${abs(pnl):.2f}</b> after fees. {g['open']} more are still waiting "
                   "(more on those below).</p>")
        if len(g["by_cat"]) > 1:
            out.append("<h3>By type</h3><div class='split'>")
            for c in g["by_cat"]:
                v = c["pnl"] or 0
                out.append(f"<div><span>{E(CATEGORY_NAMES.get(c['category'], c['category'] or ''))}: "
                           f"won {c['w']} of {c['n']}</span><b class='{'won' if v >= 0 else 'lost'}'>"
                           f"{_money(v)}</b></div>")
            out.append("</div>")
        if g.get("by_band"):
            out.append("<h3>Did the likely ones win?</h3><div class='split'>")
            for b in g["by_band"]:
                v = b["pnl"] or 0
                rate = b["w"] / b["n"] if b["n"] else 0
                out.append(f"<div><span>App said {BANDS[b['band']].lower()}: won {b['w']} of {b['n']} "
                           f"({rate:.0%})</span><b class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</b></div>")
            out.append("</div><p class='muted'>If the app is honest, picks it gives 80% or more should win "
                       "about 8 or 9 times in 10.</p>")
        out.append(render_vs_kalshi(g))
        out.append("</details>")
        out.append(_record_mine(g, cfg))
        out.append(render_waiting(g, cfg, _today(g)))
        out.append("<h3>Latest results</h3><table>")
        for r in g["results"][:8]:
            res = r["result"]
            val = (f" (high was {E(str(r['settled_value']))}°)"
                   if r["settled_value"] and r["category"] == "weather" else "")
            d = describe(r, _stations(cfg))
            out.append(f"<tr><td>{E(d['title'])}<br><span class='muted'>Bet {r['side'].upper()} · "
                       f"{E(nice_day(r['market_date']))}</span></td>"
                       f"<td class='r'><span class='{res}'>{res}</span>{val}<br>"
                       f"<span class='muted'>{_money(r['pnl_dollars'])}</span></td></tr>")
        out.append("</table>")
    else:
        out.append(f"<p class='plain'>No results yet. {g['open']} practice bet(s) are waiting to finish "
                   "(weather the morning after, games once they end).</p>")
        out.append(render_waiting(g, cfg, _today(g)))
    out.append(render_longshot(g))
    out.append(render_tennis(g))
    out.append(render_tennis_gaps(g))
    out.append(render_closing_games(g))
    out.append("</div></section>")
    return "".join(out)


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
            f"app's game picks before the start in <b>{d['beat']} of {d['n']}</b>, {d['cents']:+.1f}¢ on "
            f"average: <b>{E(verdict)}</b>.</p><p class='muted'>About 25 game picks before this means much. "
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
                need = max(0, 7 - b["days"])
                rows.append(f"{E(city)}: no nudge yet" + (f" ({need} more settled days needed)" if need else
                                                         " (misses even out)"))
        h.append("<p class='muted'>Each city's own lean, learned from the last 30 days of misses: "
                 + "; ".join(rows) + ".</p>")
    h.append("<p class='muted'>On the day itself, the app also counts that the official high usually lands "
             "about 1° above the best hourly reading, and never below the station's 6-hour maximum.</p></div>")
    return "".join(h)


def render_longshot(g):
    """The long-shot No test: pretend bets only, kept out of the picks and the record above."""
    s = g.get("longshot")
    out = ["<h3>Long-shot No test</h3><p class='muted'>Practice only, never a pick, and never bet for you. "
           "From 4 to 8 PM the day before, when a temperature range for the next day costs 1 to 4¢ Yes, the "
           "app logs a pretend 10-contract No bet. Traders report these win about 99 times in 100 for "
           "about 1¢ each, but one loss can wipe out weeks of gains. This shows which is true here.</p>"]
    if not s or not s["logged"]:
        out.append("<p class='plain'>None logged yet.</p>")
        return "".join(out)
    if s["done"]:
        pnl = s["pnl"]
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Won <b>{s['won']} of {s['done']}</b>, {word} "
                   f"<b class='{'won' if pnl >= 0 else 'lost'}'>${abs(pnl):.2f}</b> after fees"
                   + (f". Worst single loss {_money(s['worst'])}" if s["worst"] < 0 else "")
                   + f". {s['logged'] - s['done']} still waiting.</p>")
    else:
        out.append(f"<p class='plain'>{s['logged']} logged, none finished yet.</p>")
    return "".join(out)


def render_tennis(g):
    """The tennis comeback test: pretend bets only, kept out of the picks and the record above."""
    rows = g.get("tennis") or []
    out = ["<h3>Tennis comeback test</h3><p class='muted'>Practice only, never a pick. When a player "
           "who was 60% or more before the match loses the first set, the app logs a pretend bet on "
           "them at that moment. It checks about once an hour, so it only catches some of these.</p>"]
    done = [r for r in rows if r["result"]]
    if not rows:
        out.append("<p class='plain'>None caught yet. Most of the tennis tour is off until late December.</p>")
        return "".join(out)
    if done:
        w = sum(1 for r in done if r["result"] == "won")
        pnl = sum(r["pnl_dollars"] or 0 for r in done)
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Won <b>{w} of {len(done)}</b>, {word} "
                   f"<b class='{'won' if pnl >= 0 else 'lost'}'>${abs(pnl):.2f}</b> after fees. "
                   "It takes dozens of these before the record means much.</p>")
    out.append("<table>")
    for r in rows[:6]:
        res = r["result"] or "waiting"
        money = f"<br><span class='muted'>{_money(r['pnl_dollars'])}</span>" if r["result"] else ""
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
           "app logs a pretend bet on them. The ratings don't know about injuries or news, so a gap often "
           "means the market knows something. This shows whether the gaps pay.</p>"]
    if not rows:
        out.append("<p class='plain'>None logged yet. Most of the tennis tour is off until late December.</p>")
        return "".join(out)
    done = [r for r in rows if r["result"]]
    if done:
        w = sum(1 for r in done if r["result"] == "won")
        pnl = sum(r["pnl_dollars"] or 0 for r in done)
        word = "up" if pnl >= 0 else "down"
        out.append(f"<p class='plain'>Won <b>{w} of {len(done)}</b>, {word} "
                   f"<b class='{'won' if pnl >= 0 else 'lost'}'>${abs(pnl):.2f}</b> after fees.</p>")
    out.append("<table>")
    for r in rows[:6]:
        res = r["result"] or "waiting"
        money = f"<br><span class='muted'>{_money(r['pnl_dollars'])}</span>" if r["result"] else ""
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
                 f"<b>{_pct(got)}</b> of the time <span class='muted'>({c['n']} ranges)</span> · {v}</div>")
    h.append("<p class='muted'>\"About right\" means the app's chances can be taken at face value for "
             "that band. Give it a few weeks before trusting it.</p></div>")
    return "".join(h)


def _why_not(reason):
    """A pick's skip reason in plain words."""
    r = (reason or "").strip()
    m = re.match(r"expected gain (-?[\d.]+)¢ is under ([\d.]+)¢", r)
    if m:
        return f"Gain too small: {m[1]}¢ a contract, needs {m[2]}¢"
    m = re.match(r"price (\S+) is outside (\S+) to (\S+)", r)
    if m:
        return f"Price {m[1]} is outside the {m[2]} to {m[3]} the app bets at"
    return (r[:1].upper() + r[1:]) if r else ""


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
            "A bet you place after that shows up at the next update, within about an hour "
            "(every half hour in the evening).")


def _bet_on(mine, p):
    """True when your Kalshi account shows this pick: held, sold, settled or an order waiting."""
    m = (mine or {}).get((p["ticker"], p["side"]))
    return bool(m and (m.get("open") or m.get("done") or m.get("waiting")))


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


def pick_order(p, start_ms, now_ms):
    """Soonest game first, then the app's highest chance. Games that have started go last;
    picks with no start time (weather) go after the timed ones."""
    started = start_ms is not None and start_ms <= now_ms
    return (started, start_ms if start_ms is not None else float("inf"), -p["prob"], p["ticker"])


SORT_BAR = ("<div class='sortbar'>Sort each day by <button type='button' data-sort='time'>Game time</button>"
            "<button type='button' data-sort='chance'>Chance</button></div>")

SORT_JS = r"""<script>(function(){
/* Sort picks by game time or by the app's chance. Started games go last. Remembers your choice. */
var KEY='kw-sort-v1',mode='time';try{mode=localStorage.getItem(KEY)||'time';}catch(e){}
function key(el,now){var s=+el.dataset.start||0,p=+el.dataset.prob||0,st=(s&&s<=now)?1:0,t=s||9e15;
 return mode==='chance'?[st,-p,t]:[st,t,-p];}
function apply(){var now=Date.now();
 document.querySelectorAll('.sortable').forEach(function(box){
  var els=[].slice.call(box.children);
  els.sort(function(a,b){var x=key(a,now),y=key(b,now);for(var i=0;i<3;i++){if(x[i]!==y[i])return x[i]-y[i];}return 0;});
  els.forEach(function(e){box.appendChild(e);});});
 document.querySelectorAll('.sortbar button').forEach(function(b){b.classList.toggle('on',b.dataset.sort===mode);});}
window.kwSort=apply;
document.querySelectorAll('.sortbar button').forEach(function(b){b.addEventListener('click',function(){
 mode=b.dataset.sort;try{localStorage.setItem(KEY,mode);}catch(e){}apply();});});
apply();
})();</script>"""


def render_picks(g, cfg, today):
    picks = g["picks"]
    cut = float(cfg["picks"].get("long_shot_below", 0.5))
    likely = g.get("likely") or []
    h = ["<section id='picks'><h2>Picks</h2>"]
    weak = weak_categories(g)
    hide_weak = bool(cfg["picks"].get("hide_weak_types", True))
    held = [p for p in g.get("earlier") or []
            if p["held"] or not (is_hidden(p, cfg) or (hide_weak and p["category"] in weak))]
    if not picks and not likely and not held:
        h.append("<div class='card'>No picks right now. Nothing clears the bar after fees "
                 f"({cfg['picks']['min_ev_cents']}¢ a contract for weather).</div></section>")
        return "".join(h)
    h.append("<p class='sub' id='gonenote' hidden></p>")
    h.append("<p class='sub'>Grouped by the day each bet is about, so you can see what's on today. "
             f"Most likely first; <b>Long shot</b> means under {cut:.0%} to win. <b>New</b> marks picks "
             "you haven't seen yet. Kalshi's prices refresh every minute while the page is open. "
             "<b>✓ You bet this</b> marks a pick already in your Kalshi account, and those sit under "
             "<b>You bet these</b> for each day. Games that have started go last. "
             "<b>Smaller bet</b>: still ahead after the fee, by less than a full pick, so bet a little. "
             "<b>Hold, don't add</b>: it was a pick and is still ahead, but the app wouldn't add more at "
             "Kalshi's latest price. <b>Edge gone</b>: the app no longer thinks it beats the price. "
             "A pick never just disappears: it stays for its day and counts in the app's record at the "
             "price it was first shown."
             f"{E(_bets_asof(g.get('bets')))}</p>")
    gone = hidden_kinds(cfg)
    if gone:
        short = {"props-yes": "Yes prop", "props-no": "No prop", "sports": "game"}
        names = " and ".join(short.get(k, k) for k in sorted(gone, key=lambda k: k != "weather"))
        h.append(f"<p class='sub'>{E(names[0].upper() + names[1:])} picks are hidden because they're behind "
                 "so far. The app still tracks them as practice. <a href='#record'>See how each kind "
                 "is doing</a>.</p>")
    weak_shown = {c for c in weak if c not in gone}
    if weak_shown:
        names = " and ".join(CATEGORY_NAMES.get(c, c).lower() for c in sorted(weak_shown))
        h.append(f"<p class='warnline'>The app's {E(names)} picks haven't beaten Kalshi's own prices so far, "
                 f"so {'they are tucked away under each day' if hide_weak else 'skip them or go tiny'}. "
                 "<a href='#record'>See how each kind is doing</a>.</p>")
    all_items = ([("pick", p) for p in picks] + [("likely", n) for n in likely]
                 + [("lw", n) for n in (g.get("likely_winners") or [])]
                 + [("held", n) for n in held])
    days = _by_day(all_items, lambda it: it[1]["market_date"], today)
    mine = g.get("mine") or {}
    starts = g.get("starts") or {}
    run = g.get("run")
    now_ms = _start_ms({"run": run["started_at"] if run else None}, {"ticker": "run"})
    if now_ms is None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    h.append(SORT_BAR)
    if len(days) > 1:
        h.append(FOLD_BAR)
    for d, items in days:
        ps = [p for k, p in items if k == "pick"]
        lk = [n for k, n in items if k == "likely"]
        lw = [n for k, n in items if k == "lw"]
        was = [n for k, n in items if k == "held"]
        hide = [p for p in ps if not is_smaller(p) and (is_hidden(p, cfg) or (hide_weak and p["category"] in weak))]
        small = sorted((p for p in ps if is_smaller(p)), key=lambda p: -p["ev_cents"])
        ps = [p for p in ps if p not in hide and p not in small]
        lk = [n for n in lk if not is_hidden(n, cfg)]
        new = sum(1 for p in ps + small if _is_new(p))
        parts = [f"{len(ps)} pick{'s' if len(ps) != 1 else ''}"] if ps else []
        if small:
            parts.append(f"{len(small)} smaller bet{'s' if len(small) != 1 else ''}")
        if was and not parts:
            parts.append(f"{len(was)} earlier pick{'s' if len(was) != 1 else ''}")
        words = " + ".join(parts) or ("small-gain bets" if lk else "likely winners")
        words += f" · <span class='newc'>{new}</span> new" if ps or small else ""
        h.append(f"<div class='day'>{_day_head(d, today, words)}")
        cards = [(p, "pick") for p in ps] + [(p, "small") for p in small] + [(p, "was") for p in was]
        for title, cls, group in (("Not bet yet", "notbet", [c for c in cards if not _bet_on(mine, c[0])]),
                                  ("You bet these", "bet", [c for c in cards if _bet_on(mine, c[0])])):
            if not group:
                continue
            h.append(f"<h4 class='grp'>{title} <span class='dcount'>{len(group)}</span></h4>"
                     f"<div class='sortable {cls}'>")
            for p, k in sorted(group, key=lambda c: pick_order(c[0], _start_ms(starts, c[0]), now_ms)):
                h.append(_pick_card(p, cfg, today, mine, long_shot=p["prob"] < cut,
                                    weak=k != "small" and p["category"] in weak, dropped=k == "was",
                                    start_ms=_start_ms(starts, p)))
            h.append("</div>")
        if hide:
            kinds = sorted({CATEGORY_NAMES.get(p["category"], p["category"]).lower() for p in hide})
            h.append(f"<details class='more'><summary>{len(hide)} {' and '.join(E(k) for k in kinds)} "
                     f"pick{'s' if len(hide) != 1 else ''} hidden: practice only, still tracked</summary>")
            h.extend(_pick_card(p, cfg, today, g.get('mine'), long_shot=p["prob"] < cut, weak=True)
                     for p in sorted(hide, key=lambda p: -p["ev_cents"]))
            h.append("</details>")
        if lk:
            h.append("<div class='card'><div class='kind'>Likely, small gain</div>")
            for n in lk:
                ten = n["ev_cents"] / 100 * (10 / n["price"]) if n["price"] else 0
                h.append(f"<div class='betrow pick'{_live_attrs(n, 'pick')} data-new='0'>"
                         f"<div class='bl'>{_row_title(n, cfg, g.get('mine'))}"
                         "<div class='livenote' hidden></div></div>"
                         f"<div class='br'><b>{_pct(n['prob'])}</b> <span class='mini'>app</span><br>"
                         f"<span class='mini'>Kalshi <span class='lc'>{_c(n['price'])}</span></span><br>"
                         f"<span class='won lg'>+${ten:.2f}</span> <span class='mini'>on $10</span><br>"
                         f"<span class='mini'>{risk_line(n)}</span></div></div>")
            lkc = cfg["picks"].get("likely") or {}
            h.append(f"<p class='muted'>At least {float(lkc.get('min_prob', 0.8)):.0%} to win and ahead after "
                     "the fee, but by less than a pick. One loss can wipe out several wins, so keep them "
                     "small.</p></div>")
        if lw:
            h.append(render_likely_winners(lw, cfg, g.get("mine")))
        h.append("</div>")
    h.append("</section>")
    return "".join(h)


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
            and p["prob"] >= cut and (is_smaller(p) or not is_hidden(p, cfg))]
    legs += [dict(n, kind="small") for n in (g.get("likely") or [])
             if n["category"] in ("props", "sports") and not is_hidden(n, cfg)]
    legs += [dict(n, kind="sure") for n in (g.get("likely_winners") or [])]
    legs += [dict(n, kind="sure") for n in (g.get("sure_things") or [])]
    return legs


LEG_TAG = {"pick": "pick", "small": "likely, small gain", "sure": "sure thing"}


def _edge_txt(cents):
    return f"{'+' if cents >= 0 else '−'}{abs(cents):.0f}¢"


def _build_row(c, cfg, mine, safer=False):
    tks = ",".join(E(l["ticker"]) for l in c["legs"])
    rows = "".join(f"<li>{_row_title(l, cfg, mine)}<span class='mini'> · {_pct(l['prob'])}"
                   f" · {LEG_TAG.get(l.get('kind'), 'pick')}</span></li>" for l in c["legs"])
    note = ("Same game: these legs tend to win or lose together, so this chance is rough."
            if c["same_game"] else "Different games, so the legs' chances multiply.")
    pay = (f"Break-even <b>{_c(c['break_even'])}</b>" if safer else f"Pay up to <b>{_c(c['max_price'])}</b>")
    return (f"<div class='betrow cbuild' data-legs='{tks}'><div class='bl'>"
            f"<div class='bh'>{len(c['legs'])}-leg combo</div><ul class='legs'>{rows}</ul>"
            f"<div class='mini'>{note}</div></div>"
            f"<div class='br'><b>{_pct(c['chance'])}</b> <span class='mini'>all win</span><br>"
            f"<span class='mini'>Legs on Kalshi {_c(c['kalshi'])}</span><br>"
            f"<span class='mini'>Edge there {_edge_txt(c['edge'])}</span><br>"
            f"<span class='mini'>{pay}</span></div></div>")


def render_builds(g, cfg, today):
    """Combos the app builds itself from legs it likes, for you to build on Kalshi:
    ones with an edge, then safer ones that mix in sure things."""
    bc = (cfg.get("combos") or {}).get("build") or {}
    if not bc.get("enabled"):
        return ""
    legs = _combo_legs(g, cfg)
    day_of = lambda d: _day_of(d, today)  # noqa: E731
    built = build_combos(legs, cfg, day_of)
    safer = build_safer(legs, cfg, day_of, built)
    sc = bc.get("safer") or {}
    st = sc.get("sure") or {}
    bar = float(bc.get("bar_cents", 8))
    bar3 = float((bc.get("bar_cents_by_legs") or {}).get(3, bar))
    mine = g.get("mine")
    h = ["<div class='card'><div class='kind'>Build your own</div>"
         "<p class='muted'>Combos made from the legs the app likes this hour. Build one on Kalshi "
         "with these legs. Kalshi usually quotes a combo higher than its legs bought one by one; "
         "if the quote is over the price shown, skip it.</p>"]
    if not built and not safer:
        h.append("<p class='muted'>No combo of the app's legs clears the bar right now.</p>")
    for day in sorted(d for d in set(built) | set(safer) if d is not None):
        big, _ = _day_label(day, today)
        h.append(f"<h3 class='sech'>{E(big if big in ('Today', 'Tomorrow') else nice_day(day.isoformat()))}</h3>")
        if built.get(day):
            h.append("<div class='mini'><b>With an edge</b></div>")
            h += [_build_row(c, cfg, mine) for c in built[day]]
        if safer.get(day):
            h.append("<div class='mini'><b>Safer, mixing in sure things</b> · steadier, not an edge</div>")
            h += [_build_row(c, cfg, mine, safer=True) for c in safer[day]]
    h.append(f"<p class='muted'>Legs on Kalshi: each leg's price multiplied, roughly what Kalshi's own prices "
             f"say the combo is worth. Edge there: what you'd expect to gain a contract at that price after the "
             f"fee, by the app's chances. Pay up to: the most that still leaves {bar:.0f}¢ a contract "
             f"({bar3:.0f}¢ for 3 legs). Break-even: the most to pay and still come out even. "
             "A combo leaves when one of its markets closes.</p>")
    h.append(f"<p class='muted'><b>Limits.</b> With an edge: up to {int(bc.get('show', 3))} a day, 2 or 3 legs, "
             f"each leg at least {float(bc.get('min_leg_prob', 0.75)):.0%}, only the "
             f"{int(bc.get('pool', 8))} likeliest picks of the day tried, and the edge at Kalshi's leg prices has to "
             f"be at least {bar:.0f}¢ ({bar3:.0f}¢ for 3 legs). "
             f"Safer: up to {int(sc.get('show', 3))} a day, 2 or 3 legs from different games, each leg at least "
             f"{float(sc.get('min_leg_prob', 0.8)):.0%} (a sure thing: {float(st.get('min_prob', 0.85)):.0%} by the app "
             f"and {float(st.get('min_price_cents', 80)):.0f}-{float(st.get('max_price_cents', 97)):.0f}¢ on Kalshi), all legs together at least "
             f"{float(sc.get('min_chance', 0.6)):.0%}, at least one sure thing (picks can join), no edge needed. "
             f"Both: one bet per player line, and a leg is used in at most "
             f"{int(bc.get('max_leg_uses', 1))} combo of each list so they don't repeat.</p></div>")
    return "".join(h)


def render_combos(g, cfg):
    """Combos get their own section: yours first, then the closest the app found."""
    cc = cfg.get("combos") or {}
    if not cc.get("enabled"):
        return ""
    co = ((g["notes"].get("counts") or {}).get("_combos") or {})
    mk = co.get("markup")
    h = ["<section id='combos'><h2>Combos</h2>"]
    pick_n = sum(1 for p in g["picks"] if p["category"] == "combo")
    if pick_n:
        lead = f"{pick_n} combo{'s are' if pick_n != 1 else ' is'} in the picks above."
    else:
        lead = "No combo is good enough to pick right now."
    if mk and mk > 1.02:
        lead += (f" Kalshi usually charges about <b>{mk:.1f}×</b> what a combo's legs are worth on their own, "
                 "so Yes on a combo starts well behind. That's why they almost never qualify.")
    h.append(f"<p class='sub'>{lead}</p>")
    run_time = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN)
    h.append(render_builds(g, cfg, run_time.date()))
    mine = g["my_combos"]
    h.append("<div class='card'><div class='kind'>Your open combos</div>")
    if mine:
        for r in mine[:15]:
            legs = (f"Legs say {_pct(r['legs_prob'])}" if r["legs_prob"] is not None
                    else f"{r['legs_priced']} of {r['legs']} legs priced")
            same = " · same game, rough" if r["same_game"] else ""
            side = (r["my_side"] or "yes")
            bid = r["yes_bid"] if side == "yes" else (1 - r["yes_ask"] if r["yes_ask"] else None)
            sell = f"Sells for {_c(bid)}" if bid else "No buyers now"
            n = r["my_contracts"] or 0
            gain = ""
            if bid and r["paid"] is not None and n:
                fee = fee_per_contract(bid, max(1, int(round(n))), float(cfg["picks"].get("fee_rate", 0.07)))
                v = round((bid - fee - r["paid"]) * n, 2)
                gain = f"<span class='{'won' if v >= 0 else 'lost'}'>{_money(v)} if sold</span>"
            attrs = (f" data-live='bet' data-tk='{E(r['ticker'])}' data-side='{E(side)}' "
                     f"data-n='{n}' data-paid='{r['paid'] if r['paid'] is not None else ''}'")
            h.append(f"<div class='betrow'{attrs}><div class='bl'><div class='bh'>{E(r['label'] or r['ticker'])}</div>"
                     f"<div class='mini'>{E(legs)}{same}</div>"
                     f"<div class='muted'>Paid {_c(r['paid'])}</div></div>"
                     f"<div class='br'><div class='muted ls'>{sell}</div><div class='lgain'>{gain}</div></div></div>")
        h.append("<p class='muted'>Legs say: the combo's chance from each leg's own price now. "
                 "Sells for: what a buyer pays this minute. Combos have wide gaps between buy and sell "
                 "prices, which is why one drops in value as soon as you buy it.</p>")
    else:
        h.append("<p class='muted'>No open combos in your account right now.</p>")
    h.append("</div>")
    closest = g.get("closest", {}).get("combo")
    if closest:
        h.append("<div class='card'>" + _closest_table(closest, "Closest combos on Kalshi", "Legs say") + "</div>")
    if co.get("scanned"):
        h.append(f"<p class='muted'>This hour the app looked at {co.get('scanned', 0)} open combos and could "
                 f"price every leg of {co.get('priced', 0)} ({co.get('same_game', 0)} from a single game, "
                 "skipped because their legs move together).</p>")
    h.append("</section>")
    return "".join(h)


TABS = [("picks", "Picks", "M4 12l5 5L20 6"),
        ("mine", "My bets", "M4 7h16M4 12h16M4 17h10"),
        ("combos", "Combos", "M9 7a4 4 0 100 10 4 4 0 000-10zM15 7a4 4 0 100 10 4 4 0 000-10z"),
        ("record", "Record", "M5 19V11M12 19V5M19 19v-6"),
        ("more", "More", "M6 12h.01M12 12h.01M18 12h.01")]


def render_html(g, cfg, demo=False):
    run_time = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN)
    clock = run_time.strftime('%I:%M %p').lstrip('0')
    stamp = f"{run_time.strftime('%a %b')} {run_time.day}, {clock} ET"
    today = run_time.date()
    h = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
         f"<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
         f"{head_tags()}<title>{APP_NAME}</title><style>{CSS}</style></head><body>"]
    h.append(f"<header class='top'><div class='topin'><b>{APP_NAME}</b>"
             f"<span id='live' class='live' data-stamp='{E(clock)}'>Prices from {E(clock)}</span></div></header>"
             "<main>")
    if demo:
        h.append("<div class='banner'>Sample data. These markets and forecasts are made up to show "
                 "how the page works. Run <b>python run.py</b> for real ones.</div>")

    picks = g["picks"]
    todays = [p for p in picks if _day_of(p["market_date"], today) == today]
    t, b = g["totals"], g["bets"]
    rec = (f"<b class='{'won' if (t['pnl'] or 0) >= 0 else 'lost'}'>{_money(t['pnl'])}</b>"
           if t["n"] else "<b>–</b>")
    mine = (f"<b class='{'won' if b['all']['pnl'] >= 0 else 'lost'}'>{_money(b['all']['pnl'])}</b>"
            if b and b["all"]["n"] else "<b>–</b>")
    h.append(f"<div class='summary'><a href='#picks'><b>{len(todays)}</b><span>picks for today</span></a>"
             f"<a href='#mine'>{mine}<span>your real bets</span></a>"
             f"<a href='#record'>{rec}<span>app's practice</span></a></div>")
    h.append(f"<p class='sub'>Picks update every hour, 6 AM to 9 PM ET (last at {E(stamp)}). "
             "Practice mode: nothing is bet for you.</p>")

    h.append(render_picks(g, cfg, today))

    h.append("<section id='mine'><h2>My bets</h2>")
    h.append(render_open_bets(g["bets"], g.get("bet_dates"), today))
    h.append(render_orders(g.get("orders") or []))
    h.append(render_bets(g["bets"], cfg))
    h.append("</section>")

    h.append(render_combos(g, cfg))
    h.append(render_practice(g, cfg))

    h.append("<section id='more'><h2>More</h2><p class='sub'>The detail behind the picks.</p>")
    if g["near"]:
        h.append("<h3 id='close' class='sech'>Almost picks</h3><p class='sub'>Weather bets that just missed "
                 "the bar. Not recommended; they're here so you can see what nearly made it and why.</p>"
                 "<div class='card'>")
        for n in g["near"]:
            h.append(f"<div class='betrow'><div class='bl'>{_row_title(n, cfg, g.get('mine'))}"
                     f"<div class='mini'>{E(_why_not(n['skip_reason']))}</div></div>"
                     f"<div class='br'><b>{_pct(n['prob'])}</b> <span class='mini'>app</span><br>"
                     f"<span class='mini'>Kalshi {_c(n['price'])}</span></div></div>")
        h.append("</div>")

    groups = defaultdict(list)
    for d in g["detail"]:
        groups[(d["city"], d["market_date"])].append(d)
    if groups:
        mine = g.get("mine") or {}
        h.append("<h3 id='ranges' class='sech'>Temperature odds</h3><p class='sub'>Every high-temperature "
                 "range Kalshi offers, by city and day. Tap a city to open it. Blue bar: the app's chance. "
                 "Dark line: Kalshi's price.</p>")
        for (city, md), rows in groups.items():
            st = _stations(cfg).get(city)
            top = max(rows, key=lambda r: r["prob"] or 0)
            held = any(mine.get((r["ticker"], sd), {}).get("open") for r in rows for sd in ("yes", "no"))
            badge = " <span class='mine'>✓ you bet</span>" if held else ""
            big, _ = _day_label(_day_of(md, today), today)
            h.append(f"<details><summary>🌡️ {E(city)} · {E(big if big in ('Today', 'Tomorrow') else nice_day(md))}{badge}"
                     f"<div class='mini'>Most likely {E(top['label'])} ({_pct(top['prob'])})</div></summary>"
                     + (f"<p class='muted'>Official reading at {E(st)}.</p>" if st else "") + "<table>")
            h.append("<tr><th>High</th><th></th><th class='r'>App</th><th class='r'>Kalshi</th></tr>")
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

    h.append(render_weather_checks(g))
    h.append(render_sports_combos(g, cfg))
    h.append(render_calibration(g["calibration"]))

    problems = g["notes"].get("problems") or []
    if problems:
        h.append("<h3 class='sech'>Couldn't reach</h3><div class='card'><ul class='muted'>")
        for p in problems[:12]:
            h.append(f"<li>{E(p)}</li>")
        h.append("</ul></div>")
    h.append("</section>")
    h.append("<p class='foot'>Read-only: this app can't place, change or cancel a bet. "
             "Odds are estimates, not advice.</p></main>")
    h.append("<nav class='tabs'>" + "".join(
        f"<a href='#{i}' data-tab='{i}'><svg viewBox='0 0 24 24' aria-hidden='true'><path d='{d}'/></svg>"
        f"<span>{n}</span></a>" for i, n, d in TABS
        if i != "combos" or (cfg.get("combos") or {}).get("enabled")) + "</nav>")
    h.append(LIVE_JS.replace("__RATE__", str(float(cfg["picks"].get("fee_rate", 0.07)))) + FOLD_JS + SORT_JS + "</body></html>")
    return "".join(h)


def render_text(g, cfg):
    lines = []
    if g["picks"]:
        lines.append(f"{len(g['picks'])} pick(s) today (practice mode):")
        for p in g["picks"]:
            lines.append(f"- {p['city']} {_nice(p['market_date'])}: {p['side'].upper()} {p['label']} "
                         f"at {_c(p['price'])}, our odds {_pct(p['prob'])}, +{p['ev_cents']:.1f}¢ per contract")
    else:
        lines.append("No picks right now.")
    t = g["totals"]
    if t["n"]:
        lines.append(f"Practice tracker: {t['w']} of {t['n']} won, ${t['pnl'] or 0:+.2f} after fees.")
    b = g.get("bets")
    if b and b["all"]["n"]:
        lines.append(f"Your bets: {b['all']['ahead']} of {b['all']['n']} came out ahead, "
                     f"${b['all']['pnl']:+.2f} after fees. {b['open']} open.")
    return "\n".join(lines)


def write_digest(db, cfg, out_path, demo=False):
    g = gather(db, cfg)
    if g is not None:
        g.update(gather_tests(db))
    if not g:
        return None, None
    folder = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(folder, exist_ok=True)
    write_icons(folder)
    with open(out_path, "w") as f:
        f.write(render_html(g, cfg, demo))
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
