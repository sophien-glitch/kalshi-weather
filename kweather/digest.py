"""The morning summary: a phone-sized page (output/today.html) and the same
picks as a short email. Email stays off until you turn it on in config.yaml."""
import html
import json
import os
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


from .fees import fee_per_contract
from .flag import pct as _pct
from .icon import APP_NAME, head_tags, write_icons
from .bets import summary as bets_summary
from .kinds import KIND_NAMES

CATEGORY_NAMES = {"weather": "Weather", "sports": "Sports", "props": "Player props", "combo": "Combos",
                  "likely": "Likely, small gain"}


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
    picks = db.q("""SELECT e.*, p.price AS logged_price, p.created_at AS logged_at,
                    p.run_id AS logged_run FROM evaluations e JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                    WHERE e.run_id=? AND e.flagged=1 ORDER BY e.ev_cents DESC""", (rid,))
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
    by_band = db.q("""SELECT CASE WHEN prob < 0.3 THEN 0 WHEN prob < 0.5 THEN 1
                                  WHEN prob < 0.8 THEN 2 ELSE 3 END AS band,
                      COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                      FROM picks WHERE result IS NOT NULL GROUP BY 1 ORDER BY 1""")
    by_cat = db.q("""SELECT CASE WHEN tier='likely' THEN 'likely' ELSE category END AS category,
                     COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl
                     FROM picks WHERE result IS NOT NULL GROUP BY 1 ORDER BY 1""")
    my_combos = db.q("""SELECT c.*, b.price AS paid, b.side AS my_side, b.contracts AS my_contracts
                        FROM combo_checks c JOIN bet_results b ON b.ticker=c.ticker
                        WHERE c.run_id=? AND c.mine=1 ORDER BY c.legs_prob DESC""", (rid,))
    odds_meta = {r["league"]: dict(r) for r in db.q("SELECT * FROM sports_meta")}
    bets = bets_summary(db)
    bets["advice"] = sell_advice(db, rid, bets["rows"], cfg)
    return {"run": run, "notes": notes, "picks": picks, "likely": likely, "near": near, "detail": detail,
            "results": results, "totals": totals, "open": open_n, "calibration": calibration(db),
            "bets": bets, "by_cat": by_cat, "by_band": by_band, "my_combos": my_combos, "odds_meta": odds_meta,
            "closest": closest}


def sell_advice(db, rid, rows, cfg):
    """For each open bet: what it sells for now and, where this run priced the
    same market (weather, games, player props), whether selling beats holding.
    Holding is worth the app's chance of winning; selling is worth the price
    you'd get minus Kalshi's fee. Returns {ticker: {...}}."""
    margin = float((cfg.get("bets") or {}).get("sell_margin_cents", 2)) / 100
    rate = float(cfg["picks"].get("fee_rate", 0.07))
    out = {}
    for r in rows:
        if r["status"] != "open" or not r["ticker"]:
            continue
        a = {"bid": r["bid_now"], "prob": None, "call": None, "gain": None, "fee": None}
        n = r["contracts"] or 0
        if r["bid_now"] is not None and r["bid_now"] > 0 and n:
            fee = fee_per_contract(r["bid_now"], max(1, int(round(n))), rate)
            a["fee"] = fee
            if r["price"] is not None:
                a["gain"] = round((r["bid_now"] - fee - r["price"]) * n, 2)
        ev = db.q("SELECT prob, side FROM evaluations WHERE run_id=? AND ticker=? ORDER BY side=? DESC LIMIT 1",
                  (rid, r["ticker"], r["side"]))
        if ev:
            a["prob"] = ev[0]["prob"] if ev[0]["side"] == r["side"] else 1 - ev[0]["prob"]
        if a["prob"] is not None and a["fee"] is not None:
            sell = a["bid"] - a["fee"]
            a["call"] = "sell" if sell > a["prob"] + margin else "hold" if a["prob"] > sell + margin else "even"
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
:root{--bg:#f6f5f2;--card:#fff;--ink:#1d1d1f;--mute:#6b6b70;--line:#e4e2dc;--good:#1f7a4d;
--goodbg:#e3f3ea;--bad:#a8322d;--badbg:#f8e5e3;--accent:#2f5bd3;--bar:#2f5bd3;--mkt:#9a9aa0}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--card:#1f1f22;--ink:#f1f1f3;--mute:#a0a0a8;
--line:#333338;--good:#5fd39a;--goodbg:#173326;--bad:#ff8a80;--badbg:#3a1d1b;--accent:#8aa8ff;--bar:#8aa8ff;--mkt:#6d6d74}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:560px;margin:0 auto;padding:16px 16px 48px}
h1{font-size:22px;margin:4px 0 2px}h2{font-size:17px;margin:26px 0 8px}h3{font-size:15px;margin:14px 0 6px}
.sub{color:var(--mute);font-size:14px;margin:0 0 12px}
.banner{background:var(--goodbg);color:var(--good);border-radius:10px;padding:10px 12px;font-size:14px;margin:10px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin:10px 0}
.top{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.city{font-weight:650}.when{color:var(--mute);font-size:14px}
.bet{font-size:19px;font-weight:650;margin:6px 0}
.side{display:inline-block;border-radius:6px;padding:1px 8px;font-size:14px;font-weight:700;margin-right:6px}
.yes{background:var(--goodbg);color:var(--good)}.no{background:var(--badbg);color:var(--bad)}
.nums{display:flex;gap:14px;font-size:14px;color:var(--mute);flex-wrap:wrap}.nums b{color:var(--ink)}
.gain{color:var(--good);font-weight:700}
.why{font-size:14px;margin-top:8px}
.muted{color:var(--mute);font-size:14px}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:6px 4px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--mute);font-weight:500}td.r,th.r{text-align:right}
.barwrap{position:relative;height:8px;background:var(--line);border-radius:4px;min-width:70px}
.barfill{position:absolute;left:0;top:0;bottom:0;background:var(--bar);border-radius:4px}
.mkt{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--ink)}
details{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 14px;margin:10px 0}
summary{cursor:pointer;font-weight:600}
.won{color:var(--good);font-weight:650}.lost{color:var(--bad);font-weight:650}
.foot{color:var(--mute);font-size:13px;margin-top:28px}
.btn{display:inline-block;background:var(--accent);color:#fff;border-radius:10px;padding:8px 14px;
font-weight:600;text-decoration:none;font-size:15px;margin:4px 0}
@media (prefers-color-scheme:dark){.btn{color:#141416}}
.split{font-size:14px;margin:6px 0 2px}.split div{display:flex;justify-content:space-between;padding:2px 0}
.tag{font-size:12px;color:var(--accent);font-weight:600}
.kind{font-size:12px;color:var(--mute);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
"""


def _money(v):
    v = v or 0
    return f"{'+' if v >= 0 else '−'}${abs(v):.2f}"


def render_bets(b, cfg):
    """The "Your bets" section: your real bets, graded from Kalshi's result."""
    h = ["<h2>Your bets</h2><div class='card'>"]
    url = ((cfg.get("bets") or {}).get("edit_url") or "").strip()
    a, rows = b["all"], b["rows"]
    acct = b.get("source") == "account"
    h.append("<p class='muted'>" + ("Read from your Kalshi account with your view-only key."
                                    if acct else "From bets.csv.") + "</p>")
    if a["n"]:
        cls = "won" if a["pnl"] >= 0 else "lost"
        h.append(f"<div class='nums'><span>Settled <b>{a['n']}</b></span><span>Won <b>{a['won']}</b></span>"
                 f"<span>Open <b>{b['open']}</b></span>"
                 f"<span>Result <b class='{cls}'>{_money(a['pnl'])}</b></span></div>")
        h.append(f"<p class='muted'>Real money, after fees. Your bets added up to ${a['staked']:.2f} "
                 "wagered, counting the same money each time you bet it again, so that's more than "
                 "you deposited.</p>")
        if b.get("partial"):
            h.append(f"<p class='muted'>{b['partial']} older bet(s) are left out: some of their trades "
                     "are further back than Kalshi lets the app read.</p>")
        f, o = b["followed"], b["own"]
        if f["n"] and o["n"]:
            h.append("<div class='split'>"
                     f"<div><span>Following the app's picks ({f['won']} of {f['n']} won)</span>"
                     f"<b class='{'won' if f['pnl'] >= 0 else 'lost'}'>{_money(f['pnl'])}</b></div>"
                     f"<div><span>Your own calls ({o['won']} of {o['n']} won)</span>"
                     f"<b class='{'won' if o['pnl'] >= 0 else 'lost'}'>{_money(o['pnl'])}</b></div></div>")
        h.append(render_by_kind(b.get("by_kind") or []))
    elif rows:
        h.append(f"<p class='muted'>{b['open']} bet(s) logged, waiting on Kalshi's result.</p>")
    elif acct:
        h.append("<p class='muted'>No bets found in your Kalshi account for the last few months.</p>")
    else:
        h.append("<p class='muted'>No bets logged yet. Add a line to bets.csv after you place one, "
                 "and it shows up here, graded the morning after.</p>")
    closed = [r for r in rows if r["status"] in ("won", "lost", "sold")]
    if closed:
        today = datetime.now(EASTERN).date()
        def made(days):
            rs = [r for r in closed if r["day"] and (today - date.fromisoformat(r["day"])).days < days]
            return len(rs), round(sum(r["pnl"] or 0 for r in rs), 2)
        (n1, p1), (n7, p7) = made(1), made(7)
        h.append("<h3>Closed: sold or settled</h3><div class='nums'>"
                 f"<span>Today <b class='{'won' if p1 >= 0 else 'lost'}'>{_money(p1)}</b> ({n1})</span>"
                 f"<span>Last 7 days <b class='{'won' if p7 >= 0 else 'lost'}'>{_money(p7)}</b> ({n7})</span></div>")
    shown = closed[:15] if closed else [r for r in rows if r["status"] != "problem"][:12]
    if shown:
        h.append("<table><tr><th>Bet</th><th class='r'>Paid</th><th class='r'>Result</th></tr>")
        for r in shown:
            day = E(_nice(r["day"])[4:]) if r["day"] else ""
            tag = " <span class='tag'>app pick</span>" if r["followed_pick"] else ""
            note = f"<br><span class='muted'>{E(r['note'])}</span>" if r["note"] else ""
            who = E(r["city"] or {"sports": "Sports", "combo": "Combo", "other": ""}.get(r["kind"] or "", ""))
            what = E(r["label"] or "")
            if r["kind"] == "combo" and r["legs"]:
                what = f"{r['legs']}-leg combo"
            h.append(f"<tr><td>{who} {day}{tag}<br><span class='muted'>{(r['side'] or '').upper()} "
                     f"{what}</span>{note}</td>"
                     f"<td class='r'>{r['contracts']} × {_c(r['price'])}</td>")
            st = r["status"]
            if st in ("won", "lost"):
                val = f" (high {E(str(r['settled_value']))}°)" if r["settled_value"] else ""
                h.append(f"<td class='r'><span class='{st}'>{st}</span>{val}<br>"
                         f"<span class='muted'>{_money(r['pnl'])}</span></td></tr>")
            elif st == "sold":
                h.append(f"<td class='r'><span class='{'won' if (r['pnl'] or 0) >= 0 else 'lost'}'>sold</span>"
                         f" at {_c(r['sold_price'])}<br>"
                         f"<span class='muted'>{_money(r['pnl'])}</span></td></tr>")
            elif st == "partial":
                h.append("<td class='r'><span class='muted'>not counted</span></td></tr>")
            else:
                h.append("<td class='r'><span class='muted'>waiting</span></td></tr>")
        h.append("</table>")
    if b["problems"]:
        h.append("<p class='muted'><b>Couldn't read:</b></p><ul class='muted'>")
        for p in b["problems"][:8]:
            h.append(f"<li>{E(p)}</li>")
        h.append("</ul>")
    if url.startswith("https://") and not acct:
        h.append(f"<a class='btn' href='{E(url)}'>Log a bet</a>")
    h.append("</div>")
    return "".join(h)


def render_open_bets(b):
    """Your bets still open on Kalshi: what each sells for now, and whether the
    app would sell or hold it."""
    rows = [r for r in b["rows"] if r["status"] == "open"]
    if not rows:
        return ""
    adv = b.get("advice") or {}
    h = ["<h2>Your open bets</h2><div class='card'>"
         "<p class='muted'>Sell when Kalshi pays more than the bet is worth; hold when it's worth more than "
         "the sell price. The app can only judge bets it prices (weather, games, player props). "
         "You sell on Kalshi yourself; this app can't.</p>"
         "<table><tr><th>Bet</th><th class='r'>Paid</th><th class='r'>Sells now</th><th>Call</th></tr>"]
    order = {"sell": 0, "hold": 1, "even": 2, None: 3}
    rows.sort(key=lambda r: (order.get((adv.get(r["ticker"]) or {}).get("call"), 3), -(r["contracts"] or 0)))
    for r in rows[:20]:
        a = adv.get(r["ticker"]) or {}
        what = f"{r['legs']}-leg combo" if r["kind"] == "combo" and r["legs"] else (r["label"] or r["ticker"])
        who = E(r["city"] or {"sports": "Sports", "combo": "Combo", "other": ""}.get(r["kind"] or "", ""))
        gain = "" if a.get("gain") is None else f"<br><span class='{'won' if a['gain'] >= 0 else 'lost'}'>{_money(a['gain'])} if sold</span>"
        now = "no buyers" if not a.get("bid") else _c(a["bid"])
        call = a.get("call")
        if call == "sell":
            txt = f"<b class='won'>Sell</b><br><span class='muted'>worth about {_pct(a['prob'])}</span>"
        elif call == "hold":
            txt = f"<b>Hold</b><br><span class='muted'>worth about {_pct(a['prob'])}</span>"
        elif call == "even":
            txt = f"<span class='muted'>Either way<br>worth about {_pct(a['prob'])}</span>"
        else:
            txt = "<span class='muted'>Can't judge</span>"
        h.append(f"<tr><td>{who}<br><span class='muted'>{(r['side'] or '').upper()} {E(what)}</span></td>"
                 f"<td class='r'>{r['contracts']} × {_c(r['price'])}</td>"
                 f"<td class='r'>{now}{gain}</td><td>{txt}</td></tr>")
    h.append("</table>")
    if len(rows) > 20:
        h.append(f"<p class='muted'>{len(rows) - 20} more open bet(s) not shown.</p>")
    h.append("<p class='muted'>\"If sold\" is your profit or loss after Kalshi's fee if you sold every contract "
             "at the best price right now.</p></div>")
    return "".join(h)


def render_by_kind(kinds):
    """Your settled bets split by kind, with the one comparison that tells you
    whether a kind pays: how often it won against the price you paid."""
    if not kinds:
        return ""
    h = ["<table><tr><th>By type</th><th class='r'>Bets</th><th class='r'>Paid avg</th>"
         "<th class='r'>Won</th><th class='r'>Result</th></tr>"]
    for k in kinds:
        name = KIND_NAMES.get(k["kind"], k["kind"])
        if k["kind"] == "combo" and k.get("avg_legs"):
            name += f" <span class='muted'>({k['avg_legs']:.1f} legs avg)</span>"
        cls = "won" if k["pnl"] >= 0 else "lost"
        won = "" if k["win_rate"] is None else f"{k['win_rate']:.0%}"
        h.append(f"<tr><td>{name}</td><td class='r'>{k['n']}</td>"
                 f"<td class='r'>{_c(k['avg_price'])}</td>"
                 f"<td class='r'>{won}</td>"
                 f"<td class='r'><b class='{cls}'>{_money(k['pnl'])}</b></td></tr>")
    h.append("</table><p class='muted'>Paid avg is the average price per contract on bets held to "
             "the end, which is the chance Kalshi's price gave them. Won is how often those contracts "
             "paid. A type earns money over time only when Won beats Paid avg by more than the fees. "
             "Bets sold early count in Bets and Result only.</p>")
    return "".join(h)


def _closest_table(rows, title, odds_head):
    """The best few compared this run, picks or not. Gap: expected gain per
    contract after the fee (negative means Kalshi's price is too high to buy)."""
    if not rows:
        return ""
    h = [f"<table><tr><th>{title}</th><th class='r'>{odds_head}</th><th class='r'>Kalshi</th>"
         "<th class='r'>Gap</th></tr>"]
    for r in rows:
        who = r["label"] if r["side"] == "yes" else f"No: {r['label']}"
        gap = r["ev_cents"]
        cls = "won" if r["flagged"] else "muted"
        h.append(f"<tr><td>{E(who)}<br><span class='muted'>{E(_nice(r['market_date'])[4:])}</span></td>"
                 f"<td class='r'>{_pct(r['prob'])}</td>"
                 f"<td class='r'>{_c(r['price'])}</td>"
                 f"<td class='r'><span class='{cls}'>{'+' if gap >= 0 else '−'}{abs(gap):.1f}¢</span></td></tr>")
    h.append("</table><p class='muted'>Gap: expected gain per contract after Kalshi's fee. "
             "A pick needs a gap of at least the minimum in config.yaml; below zero means "
             "Kalshi charges more than the odds say it's worth.</p>")
    return "".join(h)


def render_sports_combos(g, cfg):
    """What the sports and combo checks found this run."""
    counts = (g["notes"].get("counts") or {})
    sp, co = counts.get("_sports") or {}, counts.get("_combos") or {}
    sc, cc = cfg.get("sports") or {}, cfg.get("combos") or {}
    if not (sc.get("enabled") or cc.get("enabled")):
        return ""
    h = ["<h2>Sports and combos</h2><div class='card'>"]
    if sc.get("enabled"):
        if not sp.get("key"):
            h.append("<p class='muted'>Sports picks are off: they need a free sportsbook-odds key "
                     "(README, \"Sports and combos\"). Kalshi's game prices are being saved meanwhile.</p>")
        lines = []
        for name, c in (sp.get("leagues") or {}).items():
            meta = g["odds_meta"].get(name) or {}
            left = f", {E(str(meta['credits_left']))} odds credits left" if meta.get("credits_left") else ""
            lines.append(f"<li>{E(name)}: {c['games']} game(s) on Kalshi, {c['matched']} matched to "
                         f"sportsbooks, {c['picks']} pick(s){left}</li>")
        if lines:
            h.append("<ul class='muted'>" + "".join(lines) + "</ul>")
        h.append(_closest_table(g.get("closest", {}).get("sports"), "Closest games", "Books say"))
    pc = cfg.get("props") or {}
    if pc.get("enabled") and sc.get("enabled"):
        pr = counts.get("_props") or {}
        if not pr.get("key"):
            h.append("<p class='muted'>Player props are off: they need a free SportsGameOdds key "
                     "(README, \"Player props\").</p>")
        else:
            lines = [f"<li>{E(n)} props: {c['markets']} Kalshi prop market(s), {c['compared']} with a "
                     f"sportsbook line at the same number, {c['picks']} pick(s)</li>"
                     for n, c in (pr.get("leagues") or {}).items()]
            if lines:
                h.append("<ul class='muted'>" + "".join(lines) + "</ul>")
            h.append(_closest_table(g.get("closest", {}).get("props"), "Closest player props", "Books say"))
    if cc.get("enabled"):
        mk = co.get("markup")
        line = (f"Combos looked at: {co.get('scanned', 0)} recent ones on Kalshi, {co.get('priced', 0)} "
                f"with every leg priced ({co.get('same_game', 0)} from a single game, not compared).")
        if mk:
            line += (f" Kalshi's Yes price was typically {mk:.2f}× what the legs' own prices say "
                     "it's worth" + (", so buying Yes on a combo starts behind." if mk > 1.02 else "."))
        h.append(f"<p class='muted'>{line}</p>")
        h.append(_closest_table(g.get("closest", {}).get("combo"), "Closest combos", "Legs say"))
        mine = g["my_combos"]
        if mine:
            h.append("<table><tr><th>Your open combos</th><th class='r'>Paid</th>"
                     "<th class='r'>Legs say</th><th class='r'>Sell now</th></tr>")
            for r in mine[:10]:
                legs = (f"{_pct(r['legs_prob'])}" if r["legs_prob"] is not None
                        else f"<span class='muted'>{r['legs_priced']} of {r['legs']} legs priced</span>")
                same = " <span class='muted'>(same game)</span>" if r["same_game"] else ""
                sell = _c(r["yes_bid"]) if (r["my_side"] or "yes") == "yes" else (
                    _c(1 - r["yes_ask"]) if r["yes_ask"] else "")
                h.append(f"<tr><td>{E(r['label'] or r['ticker'])}{same}</td>"
                         f"<td class='r'>{_c(r['paid'])}</td><td class='r'>{legs}</td>"
                         f"<td class='r'>{sell or '<span class=muted>none</span>'}</td></tr>")
            h.append("</table><p class='muted'>Legs say: the combo's chance from each leg's price now "
                     "(legs from the same game move together, so treat those as rough).</p>")
    h.append("</div>")
    return "".join(h)


# Keeps the page current on a phone: reloads every 15 minutes while it's on
# screen, and when you come back to it after 5 minutes or more away.
# Email apps ignore scripts, so the emailed copy is unaffected.
REFRESH_JS = """<script>(function(){
var loaded=Date.now(),MIN=60000;
function reload(){if(navigator.onLine!==false)location.reload();}
setInterval(function(){if(!document.hidden)reload();},15*MIN);
document.addEventListener('visibilitychange',function(){
  if(!document.hidden&&Date.now()-loaded>5*MIN)reload();});
})();</script>"""


BANDS = {0: "Under 30%", 1: "30% to 49%", 2: "50% to 79%", 3: "80% or more"}


def _pick_card(p, cfg):
    side = p["side"]
    h = ["<div class='card'>"]
    if p["category"] != "weather":
        h.append(f"<div class='kind'>{E(CATEGORY_NAMES.get(p['category'], p['category']))}</div>")
    h.append(f"<div class='top'><span class='city'>{E(p['city'])}</span>"
             f"<span class='when'>{E(_nice(p['market_date']))}</span></div>")
    h.append(f"<div class='bet'><span class='side {side}'>{side.upper()}</span>{E(p['label'])}</div>")
    h.append(f"<div class='nums'><span>Our odds <b>{_pct(p['prob'])}</b></span>"
             f"<span>Kalshi <b>{_c(p['price'])}</b></span>"
             f"<span class='gain'>+{p['ev_cents']:.1f}¢ / contract</span>"
             f"<span>{p['contracts_available']:.0f} available</span></div>")
    h.append(f"<div class='why'>{E(p['reason'] or '')}</div>")
    if p["logged_run"] != p["run_id"]:
        when = datetime.fromisoformat(p["logged_at"]).astimezone(EASTERN)
        h.append(f"<div class='muted'>Practice bet logged {when.strftime('%a')} "
                 f"{when.strftime('%I:%M %p').lstrip('0')} at {_c(p['logged_price'])}.</div>")
    else:
        h.append(f"<div class='muted'>Logged as a practice bet "
                 f"({int(cfg['picks']['paper_stake'])} contracts).</div>")
    h.append("</div>")
    return "".join(h)


def render_practice(g, cfg):
    """The app's own record on its practice picks: overall, by kind and by chance."""
    out = []
    t = g["totals"]
    out.append("<h2>How the app's picks have done</h2><div class='card'>")
    if t["n"]:
        pnl = t["pnl"] or 0
        cls = "won" if pnl >= 0 else "lost"
        out.append(f"<div class='nums'><span>Settled <b>{t['n']}</b></span><span>Won <b>{t['w']}</b></span>"
                 f"<span>Open <b>{g['open']}</b></span>"
                 f"<span>Result <b class='{cls}'>{'+' if pnl >= 0 else '−'}${abs(pnl):.2f}</b></span></div>")
        out.append(f"<p class='muted'>At {int(cfg['picks']['paper_stake'])} contracts a pick, after fees.</p>")
        if len(g["by_cat"]) > 1:
            out.append("<div class='split'>")
            for c in g["by_cat"]:
                v = c["pnl"] or 0
                out.append(f"<div><span>{E(CATEGORY_NAMES.get(c['category'], c['category'] or ''))} "
                         f"({c['w']} of {c['n']} won)</span><b class='{'won' if v >= 0 else 'lost'}'>"
                         f"{_money(v)}</b></div>")
            out.append("</div>")
        if g.get("by_band"):
            out.append("<table><tr><th>By the app's chance</th><th class='r'>Won</th>"
                       "<th class='r'>Result</th></tr>")
            for b in g["by_band"]:
                v = b["pnl"] or 0
                out.append(f"<tr><td>{BANDS[b['band']]}</td><td class='r'>{b['w']} of {b['n']}</td>"
                           f"<td class='r'><span class='{'won' if v >= 0 else 'lost'}'>{_money(v)}</span></td></tr>")
            out.append("</table>")
        out.append("<table><tr><th>Pick</th><th class='r'>Price</th><th class='r'>Result</th></tr>")
        for r in g["results"][:8]:
            res = r["result"]
            val = (f" (high {E(str(r['settled_value']))}°)"
                   if r["settled_value"] and r["category"] == "weather" else "")
            out.append(f"<tr><td>{E(r['city'])} {E(_nice(r['market_date'])[4:])}<br><span class='muted'>"
                     f"{r['side'].upper()} {E(r['label'])}</span></td><td class='r'>{_c(r['price'])}</td>"
                     f"<td class='r'><span class='{res}'>{res}</span>{val}<br>"
                     f"<span class='muted'>{'+' if r['pnl_dollars'] >= 0 else '−'}${abs(r['pnl_dollars']):.2f}</span></td></tr>")
        out.append("</table>")
    else:
        out.append(f"<p class='muted'>No results yet. {g['open']} practice bet(s) waiting to settle "
                 "(weather the morning after, games once they end).</p>")
    out.append("</div>")

    return "".join(out)


def render_html(g, cfg, demo=False):
    run_time = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN)
    stamp = f"{run_time.strftime('%a %b')} {run_time.day}, {run_time.strftime('%I:%M %p').lstrip('0')} ET"
    h = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
         f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"{head_tags()}<title>{APP_NAME}</title><style>{CSS}</style></head><body><main>"]
    h.append("<h1>Today's picks</h1>")
    h.append(f"<p class='sub'>Updated {E(stamp)} · practice mode, nothing is bet for you</p>")
    if demo:
        h.append("<div class='banner'>Sample data. These markets and forecasts are made up to show "
                 "how the page works. Run <b>python run.py</b> for real ones.</div>")

    picks = g["picks"]
    cut = float(cfg["picks"].get("long_shot_below", 0.5))
    better = sorted((p for p in picks if p["prob"] >= cut), key=lambda p: (-p["prob"], -p["ev_cents"]))
    long_shots = [p for p in picks if p["prob"] < cut]
    if better:
        h.append(f"<h2>Better than even</h2><p class='sub'>Picks the app gives at least {cut:.0%} to win, "
                 "most likely first.</p>")
        h.extend(_pick_card(p, cfg) for p in better)
    elif picks:
        h.append(f"<div class='card'>No picks at {cut:.0%} or better right now. The long shots are "
                 "further down.</div>")
    else:
        h.append("<div class='card'>No picks right now. Nothing clears the bar after fees "
                 f"({cfg['picks']['min_ev_cents']}¢ a contract for weather).</div>")

    if g.get("likely"):
        lk = cfg["picks"].get("likely") or {}
        h.append("<h2>Likely, small gain</h2><div class='card'>"
                 f"<p class='muted'>Bets the app gives at least {float(lk.get('min_prob', 0.8)):.0%} to win that "
                 "still come out ahead after the fee, just by less than a pick. Each pays little, and one "
                 "loss can wipe out several wins, so keep them small. Tracked as practice bets too.</p><table>")
        h.append("<tr><th>Bet</th><th class='r'>Chance</th><th class='r'>Price</th><th class='r'>Gain on $10</th></tr>")
        for n in g["likely"]:
            kind = "" if n["category"] == "weather" else CATEGORY_NAMES.get(n["category"], "") + " · "
            where = f"{n['city']} {_nice(n['market_date'])[4:]}" if n["category"] == "weather" else ""
            ten = n["ev_cents"] / 100 * (10 / n["price"]) if n["price"] else 0
            h.append(f"<tr><td><span class='muted'>{E(kind)}{E(where)}</span><br>{n['side'].upper()} "
                     f"{E(n['label'])}</td><td class='r'>{_pct(n['prob'])}</td><td class='r'>{_c(n['price'])}</td>"
                     f"<td class='r'>+${ten:.2f}</td></tr>")
        h.append("</table><p class='muted'>Gain on $10 is the expected gain after fees if you put $10 on it "
                 "at that price.</p></div>")

    if long_shots:
        h.append(f"<h2>Long shots</h2><p class='sub'>Picks under {cut:.0%} to win. They lose more often than "
                 "they win, but cost less than their chance, so they should come out ahead over many bets. "
                 "Expect losing streaks, and keep them small.</p>")
        h.extend(_pick_card(p, cfg) for p in long_shots)

    h.append(render_practice(g, cfg))
    h.append(render_open_bets(g["bets"]))

    if g["near"]:
        h.append("<h2>Close, but not picks</h2><div class='card'><table>")
        h.append("<tr><th>Market</th><th class='r'>Odds</th><th class='r'>Price</th><th>Why not</th></tr>")
        for n in g["near"]:
            h.append(f"<tr><td>{E(n['city'])} {E(_nice(n['market_date'])[4:])}<br>"
                     f"<span class='muted'>{n['side'].upper()} {E(n['label'])}</span></td>"
                     f"<td class='r'>{_pct(n['prob'])}</td><td class='r'>{_c(n['price'])}</td>"
                     f"<td class='muted'>{E(n['skip_reason'] or '')}</td></tr>")
        h.append("</table></div>")

    groups = defaultdict(list)
    for d in g["detail"]:
        groups[(d["city"], d["market_date"])].append(d)
    if groups:
        h.append("<h2>Every range</h2><p class='sub'>Bar: our odds of Yes. Line: Kalshi's Yes price.</p>")
        for (city, md), rows in groups.items():
            h.append(f"<details><summary>{E(city)} · {E(_nice(md))}</summary><table>")
            h.append("<tr><th>Range</th><th></th><th class='r'>Ours</th><th class='r'>Kalshi</th></tr>")
            for r in rows:
                mk = r["yes_ask"] if r["yes_ask"] is not None else r["yes_bid"]
                line = f"<span class='mkt' style='left:{mk * 100:.0f}%'></span>" if mk is not None else ""
                h.append(f"<tr><td>{E(r['label'])}</td><td style='width:35%'><div class='barwrap'>"
                         f"<span class='barfill' style='width:{r['prob'] * 100:.0f}%'></span>{line}</div></td>"
                         f"<td class='r'>{_pct(r['prob'])}</td><td class='r'>{_c(mk)}</td></tr>")
            h.append("</table></details>")

    h.append(render_sports_combos(g, cfg))
    h.append(render_bets(g["bets"], cfg))

    cal = g["calibration"]
    if cal:
        h.append("<h2>Do our odds come true?</h2><div class='card'><table>"
                 "<tr><th>When we said</th><th class='r'>Ranges</th><th class='r'>It happened</th></tr>")
        for c in cal:
            h.append(f"<tr><td>{c['band']}</td><td class='r'>{c['n']}</td><td class='r'>{_pct(c['happened'])}</td></tr>")
        h.append("</table><p class='muted'>Trust the odds once each row's \"happened\" lands inside its "
                 "band, over a few weeks and a few hundred ranges.</p></div>")

    problems = g["notes"].get("problems") or []
    if problems:
        h.append("<h2>Couldn't reach</h2><div class='card'><ul class='muted'>")
        for p in problems[:12]:
            h.append(f"<li>{E(p)}</li>")
        h.append("</ul></div>")
    h.append("<p class='foot'>Read-only: this app can't place, change or cancel a bet. "
             "Odds are estimates, not advice.</p></main>" + REFRESH_JS + "</body></html>")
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
        lines.append(f"Your bets: {b['all']['won']} of {b['all']['n']} won, "
                     f"${b['all']['pnl']:+.2f} after fees. {b['open']} open.")
    return "\n".join(lines)


def write_digest(db, cfg, out_path, demo=False):
    g = gather(db, cfg)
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
