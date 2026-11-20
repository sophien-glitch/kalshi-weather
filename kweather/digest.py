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


from .flag import pct as _pct
from .icon import APP_NAME, head_tags, write_icons
from .bets import summary as bets_summary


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
    near = db.q("""SELECT * FROM evaluations WHERE run_id=? AND flagged=0 AND ev_cents IS NOT NULL
                   ORDER BY ev_cents DESC LIMIT ?""", (rid, int(cfg["picks"]["near_misses_to_show"])))
    detail = db.q("""SELECT e.*, s.yes_ask, s.yes_bid FROM evaluations e
                     JOIN market_snapshots s ON s.run_id=e.run_id AND s.ticker=e.ticker
                     WHERE e.run_id=? AND e.side='yes'
                     ORDER BY e.city, e.market_date, s.floor IS NULL DESC, s.floor, s.cap""", (rid,))
    results = db.q("""SELECT * FROM picks WHERE result IS NOT NULL
                      ORDER BY market_date DESC, city LIMIT 20""")
    totals = db.q("""SELECT COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl,
                     SUM(price*stake) staked FROM picks WHERE result IS NOT NULL""")[0]
    open_n = db.q("SELECT COUNT(*) n FROM picks WHERE result IS NULL")[0]["n"]
    return {"run": run, "notes": notes, "picks": picks, "near": near, "detail": detail,
            "results": results, "totals": totals, "open": open_n, "calibration": calibration(db),
            "bets": bets_summary(db)}


def calibration(db):
    """For every settled range, take the last probability the app gave it and
    check how often ranges in each 10% band actually happened."""
    rows = db.q("""SELECT e.prob, s.result FROM evaluations e
                   JOIN (SELECT ticker, MAX(evaluated_at) ts FROM evaluations
                         WHERE side='yes' GROUP BY ticker) l
                     ON l.ticker=e.ticker AND l.ts=e.evaluated_at
                   JOIN settlements s ON s.ticker=e.ticker
                   WHERE e.side='yes'""")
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
h1{font-size:22px;margin:4px 0 2px}h2{font-size:17px;margin:26px 0 8px}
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
    elif rows:
        h.append(f"<p class='muted'>{b['open']} bet(s) logged, waiting on Kalshi's result.</p>")
    elif acct:
        h.append("<p class='muted'>No bets found in your Kalshi account for the last few months.</p>")
    else:
        h.append("<p class='muted'>No bets logged yet. Add a line to bets.csv after you place one, "
                 "and it shows up here, graded the morning after.</p>")
    shown = [r for r in rows if r["status"] != "problem"][:12]
    if shown:
        h.append("<table><tr><th>Bet</th><th class='r'>Paid</th><th class='r'>Result</th></tr>")
        for r in shown:
            day = E(_nice(r["day"])[4:]) if r["day"] else ""
            tag = " <span class='tag'>app pick</span>" if r["followed_pick"] else ""
            note = f"<br><span class='muted'>{E(r['note'])}</span>" if r["note"] else ""
            who = E(r["city"] or "")
            h.append(f"<tr><td>{who} {day}{tag}<br><span class='muted'>{(r['side'] or '').upper()} "
                     f"{E(r['label'] or '')}</span>{note}</td>"
                     f"<td class='r'>{r['contracts']} × {_c(r['price'])}</td>")
            st = r["status"]
            if st in ("won", "lost"):
                val = f" (high {E(str(r['settled_value']))}°)" if r["settled_value"] else ""
                h.append(f"<td class='r'><span class='{st}'>{st}</span>{val}<br>"
                         f"<span class='muted'>{_money(r['pnl'])}</span></td></tr>")
            elif st == "sold":
                h.append(f"<td class='r'>sold at {_c(r['sold_price'])}<br>"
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


def render_html(g, cfg, demo=False):
    run_time = datetime.fromisoformat(g["run"]["started_at"]).astimezone(EASTERN)
    stamp = f"{run_time.strftime('%a %b')} {run_time.day}, {run_time.strftime('%I:%M %p').lstrip('0')} ET"
    h = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
         f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"{head_tags()}<title>{APP_NAME}</title><style>{CSS}</style></head><body><main>"]
    h.append("<h1>Today's weather picks</h1>")
    h.append(f"<p class='sub'>Updated {E(stamp)} · practice mode, nothing is bet for you</p>")
    if demo:
        h.append("<div class='banner'>Sample data. These markets and forecasts are made up to show "
                 "how the page works. Run <b>python run.py</b> for real ones.</div>")

    picks = g["picks"]
    if picks:
        for p in picks:
            side = p["side"]
            h.append("<div class='card'>")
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
    else:
        h.append("<div class='card'>No picks right now. Nothing clears your "
                 f"{cfg['picks']['min_ev_cents']}¢ bar after fees.</div>")

    if g["near"]:
        h.append("<h2>Close, but not picks</h2><div class='card'><table>")
        h.append("<tr><th>Range</th><th class='r'>Odds</th><th class='r'>Price</th><th>Why not</th></tr>")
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

    h.append(render_bets(g["bets"], cfg))

    t = g["totals"]
    h.append("<h2>Practice tracker</h2><div class='card'>")
    if t["n"]:
        pnl = t["pnl"] or 0
        cls = "won" if pnl >= 0 else "lost"
        h.append(f"<div class='nums'><span>Settled <b>{t['n']}</b></span><span>Won <b>{t['w']}</b></span>"
                 f"<span>Open <b>{g['open']}</b></span>"
                 f"<span>Result <b class='{cls}'>{'+' if pnl >= 0 else '−'}${abs(pnl):.2f}</b></span></div>")
        h.append(f"<p class='muted'>At {int(cfg['picks']['paper_stake'])} contracts a pick, after fees.</p>")
        h.append("<table><tr><th>Pick</th><th class='r'>Price</th><th class='r'>Result</th></tr>")
        for r in g["results"][:8]:
            res = r["result"]
            val = f" (high {E(str(r['settled_value']))}°)" if r["settled_value"] else ""
            h.append(f"<tr><td>{E(r['city'])} {E(_nice(r['market_date'])[4:])}<br><span class='muted'>"
                     f"{r['side'].upper()} {E(r['label'])}</span></td><td class='r'>{_c(r['price'])}</td>"
                     f"<td class='r'><span class='{res}'>{res}</span>{val}<br>"
                     f"<span class='muted'>{'+' if r['pnl_dollars'] >= 0 else '−'}${abs(r['pnl_dollars']):.2f}</span></td></tr>")
        h.append("</table>")
    else:
        h.append(f"<p class='muted'>No results yet. {g['open']} practice bet(s) waiting on the "
                 "official climate report.</p>")
    h.append("</div>")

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
        lines.append(f"{len(g['picks'])} weather pick(s) today (practice mode):")
        for p in g["picks"]:
            lines.append(f"- {p['city']} {_nice(p['market_date'])}: {p['side'].upper()} {p['label']} "
                         f"at {_c(p['price'])}, our odds {_pct(p['prob'])}, +{p['ev_cents']:.1f}¢ per contract")
    else:
        lines.append("No weather picks right now.")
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
    msg["Subject"] = f"Weather picks: {n} today" if n else "Weather picks: none today"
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
