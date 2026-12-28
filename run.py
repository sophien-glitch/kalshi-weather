#!/usr/bin/env python3
"""Kalshi weather app. Read-only: it can never place, change or cancel a bet.
With an optional view-only key it reads your own fills and settlements.

  python run.py check    test the live data sources once (saves nothing)
  python run.py review   print an honest scorecard: forecasts, picks and your bets
  python run.py          update: collect, price, log practice bets, grade results, write the page
  python run.py demo     try the whole thing on made-up data, no internet needed
  python run.py bets     grade your own bets in bets.csv now and print them
  python run.py report   print the practice tracker, your bets and calibration
  python run.py test     run the built-in tests
  python run.py pagesecrets FILE   write the live-bets reader's Cloudflare secrets to FILE (cloud runs)
"""
import argparse
import os
import shutil
import sys
import unittest
import webbrowser
from datetime import datetime, timedelta, timezone

from kweather.config import ROOT, load_config, user_agent
from kweather.digest import calibration, send_email, write_digest
from kweather.storage import DB

DB_PATH = os.path.join(ROOT, "data", "weather.db")
PAGE_PATH = os.path.join(ROOT, "output", "today.html")
ALERTS_PATH = os.path.join(ROOT, "data", "pending_alerts.json")


def _held(g, p):
    """True when your Kalshi account shows this pick (held, sold, settled or waiting to fill)."""
    m = (g.get("mine") or {}).get((p["ticker"], p["side"]))
    return bool(m and (m.get("open") or m.get("done") or m.get("waiting")))


def cmd_update(cfg, open_page):
    from kweather.http import Http
    from kweather.pipeline import Updater
    db = DB(DB_PATH)
    up = Updater(cfg, Http(user_agent(cfg)), db, root=ROOT)
    up.run()
    try:  # Dec 14: learning step, watch-only. Logs what it would change; Bet now is untouched.
        from kweather.learning import log_today
        for line in log_today(db, cfg):
            print(line)
    except Exception as e:
        print(f"  note: learning step log failed: {e}")
    try:  # Dec 28 (her yes, "Started" fix): NBA starts saved on the wrong night are saved again.
        from kweather.closing import repair_nba_starts
        n = repair_nba_starts(db)
        if n:
            print(f"Start times: {n} NBA market starts saved on the wrong night were corrected")
    except Exception as e:
        print(f"  note: start-time repair skipped: {type(e).__name__}")
    try:  # Dec 20 (her yes): a practice pick that showed on Bet now counts as a Bet now pick from then.
        from kweather.counting import promote
        print(f"Counting: {promote(db, cfg)} practice picks now count from their first time on Bet now")
    except Exception as e:
        print(f"  note: counting step skipped: {type(e).__name__}")
    path, g = write_digest(db, cfg, PAGE_PATH)
    up.tick("Writing the page")
    try:  # Dec 14: the page must not disagree with itself (tags, shares, Record rows, combos).
        from kweather.page_check import lines as page_lines
        for line in page_lines(g, db):
            print(line)
    except Exception as e:
        print(f"  note: page check failed: {e}")
    try:  # Dec 16: the words check (old wording, Record pointers, counts that must agree).
        from kweather.page_check import text_lines
        for line in text_lines(open(path).read(), g, cfg):
            print(line)
    except Exception as e:
        print(f"  note: words check failed: {e}")
    try:  # Dec 27 (her yes): the tab check. If Picks or Reflect disagree with Record about a practice
        # kind on this page, the update isn't published (the publish step sees output/HOLD).
        from kweather.page_check import hold_if_disagree
        for line in hold_if_disagree(open(path).read(), os.path.dirname(path)):
            print(line)
    except Exception as e:
        print(f"  note: tab check failed: {e}")
    try:  # Dec 20 (her ask): the look check (sizes, folds, names, words, numbers), log only.
        from kweather.look_check import lines as look_lines
        for line in look_lines(open(path).read()):
            print(line)
    except Exception as e:
        print(f"  note: look check failed: {e}")
    try:  # Dec 18 (her yes): new Bet now picks wait here for the phone alert sent after publishing.
        from kweather.alerts import queue
        queue(db, g, ALERTS_PATH)
        print("Bet now alerts: saved to send after publishing")
    except Exception as e:
        print(f"  note: Bet now alerts skipped: {type(e).__name__}")
    try:  # Dec 18 (her yes): Bet now picks kept after their game starts, logged once for Record's row.
        from kweather.started_keep import record as keep_record
        keep_record(db, g)   # no count in the log: which picks you hold decides what's on Bet now
        print("Kept after the start: logged")
    except Exception as e:
        print(f"  note: kept-after-start log skipped: {type(e).__name__}")
    summarize(up, g)
    print(send_email(cfg, g, open(path).read(), os.path.join(ROOT, "data", "email_sent.txt")))
    print(f"Page: {path}")
    if open_page:
        webbrowser.open("file://" + path)


def summarize(up, g):
    for city, c in up.counts.items():
        if city.startswith("_"):
            continue
        print(f"{city}: {c.get('markets', 0)} ranges, {c.get('forecast_values', 0)} forecast highs, "
              f"{c.get('readings', 0)} readings, {c.get('picks', 0)} pick(s)")
    sp = up.counts.get("_sports") or {}
    for name, c in (sp.get("leagues") or {}).items():
        print(f"{name}: {c['games']} game(s) on Kalshi, {c['matched']} matched to sportsbooks, "
              f"{c['picks']} pick(s)" + ("" if sp.get("key") else " (no odds key, so no picks)"))
        nw = c.get("news")
        if nw is not None:
            print(f"  {name} news: {nw.get('games', 0)} recent games saved (+{nw.get('box_added', 0)} this run), "
                  f"{nw.get('injuries', 'no new')} injury list entries, {nw.get('goalies', 'no new')} goalie entries; "
                  f"{c.get('late_news', 0)} game(s) skipped for news after the odds were read")
    pr = up.counts.get("_props") or {}
    for name, c in (pr.get("leagues") or {}).items():
        print(f"{name} props: {c['markets']} Kalshi market(s), {c['compared']} compared, {c['picks']} pick(s)")
        st = c.get("stats")
        if st is not None:
            inj = st.get("injuries") or {}
            print(f"  {name} recent games: {st.get('games', 0)} games saved (+{st.get('added', 0)} this run); "
                  f"used for {c.get('with_recent_games', 0)} prop(s), {c.get('recent_games_only', 0)} with no book line"
                  + (f"; injury news: {inj['players']} player(s) from {' + '.join(inj['sources'])}" if inj else "")
                  + f"; skipped {c.get('injury_skipped', 0)} listed out/doubtful, "
                  f"{c.get('injury_flagged', 0)} questionable or limited, "
                  f"{c.get('teammate_flagged', 0)} with a key teammate out")
    co = up.counts.get("_combos")
    if co:
        print(f"Combos: {co['scanned']} scanned, {co['priced']} priced, {co['same_game']} same-game, "
              f"{co['picks']} pick(s)" + (f", Kalshi's Yes typically {co['markup']:.2f}x the legs"
                                          if co.get("markup") else ""))
    wp = up.counts.get("_waiting_practice")
    if wp:
        print(f"Waiting-order practice: {wp} prop pick(s) checked against Kalshi's trade history")
    hp = up.counts.get("_hourly_practice")
    if hp:
        print(f"Hourly weather practice: {hp} settled hourly market(s) checked against Kalshi's trade history")
    ns = up.counts.get("_new_sources")
    if ns:   # counts and error kinds only; never names or prices
        print("New sources practice: " + ", ".join(f"{k} {v}" for k, v in ns.items()))
    s = up.counts.get("_settled")
    if s:
        print(f"Results: {s['ranges_recorded']} ranges settled, {s['picks_graded']} practice bet(s) graded")
    pr = up.counts.get("_pruned")
    if pr:
        print(f"Cleared {pr['raw_replies']} saved raw replies older than the keep_raw_days setting")
    b = up.counts.get("_bets")
    from kweather.privacy import hide_my_bets, HIDDEN_LINE
    if b and hide_my_bets():
        print(HIDDEN_LINE)
    elif b:
        where = "your Kalshi account" if b.get("source") == "account" else "bets.csv"
        print(f"Your bets (from {where}): {b['bets']} found, {b['graded']} graded, "
              f"{b.get('pnl', 0):+.2f} dollars after fees"
              + (f", {b['partial']} older one(s) left out" if b.get("partial") else "")
              + (f", {b['problems']} line(s) need a look (see the page)" if b["problems"] else ""))
        for n in b.get("notes") or []:
            print(f"  note: {n}")
    bt = up.counts.get("_bet_types")
    if bt and not hide_my_bets() and any(t["n"] for t in bt["kinds"].values()):
        from kweather.bet_types import print_breakdown
        print_breakdown(bt)
    for p in up.problems:
        print(f"  note: {p}")
    if g:
        print(f"{len(g['picks'])} pick(s) on the page.")
        for p in sorted(g["picks"], key=lambda p: -p["prob"]):
            print(f"  {p['prob']:.0%} {p['side'].upper()} {p['city']} {p['market_date']}: {p['label']} "
                  f"at {p['price'] * 100:.0f}c, +{p['ev_cents']:.1f}c"
                  + (" [you bet this]" if _held(g, p) and not hide_my_bets() else ""))
        t = g["totals"]
        print(f"Practice record: {t['w'] or 0} of {t['n']} won, {t['pnl'] or 0:+.2f} dollars after fees, "
              f"{g['open']} open.")
    try:
        from kweather.nightly_log import last_day
        for line in last_day(up.db, up.cfg):
            print(line)
    except Exception as e:  # the log is a convenience; never stop the update for it
        print(f"  note: last-day practice log failed: {e}")


def cmd_demo(cfg, open_page):
    """Runs yesterday and today on made-up data so the page shows picks,
    graded results and the tracker. Uses its own database (data/demo.db)."""
    from kweather.demo import FakeHttp
    from kweather.pipeline import Updater
    demo_db = os.path.join(ROOT, "data", "demo.db")
    if os.path.exists(demo_db):
        os.remove(demo_db)
    db = DB(demo_db)
    cities = [c for c in cfg["cities"]]
    for c in cities:
        c["enabled"] = c["name"] in ("New York", "Chicago") or c.get("enabled")
    # Noon Eastern today, whatever the clock says: the app reads some odds only at set hours,
    # so a demo built late at night lost its Pinnacle and NBA examples (Dec 10).
    now = datetime.now(timezone.utc).replace(hour=17, minute=0, second=0, microsecond=0)
    up = None
    for i, when in enumerate([now - timedelta(days=2), now - timedelta(days=1), now]):
        up = Updater(cfg, FakeHttp(when, cities), db, now_utc=when,
                     environ={"ODDS_API_KEY": "demo-key", "SPORTSGAMEODDS_API_KEY": "demo-key"})  # the demo's made-up odds need no real key
        up.run()
    # Made-up bets, graded the same way your real bets.csv is.
    from kweather.bets import grade_bets
    from kweather.demo import demo_bets_csv
    from kweather.sources.kalshi import KalshiClient
    bets_path = os.path.join(ROOT, "data", "demo_bets.csv")
    with open(bets_path, "w") as f:
        f.write(demo_bets_csv(db))
    up.counts["_bets"] = grade_bets(db, KalshiClient(FakeHttp(now, cities), cfg["kalshi"]["base_urls"]),
                                    cfg, now, ROOT, bets_path)
    # Price the demo's own open combo too (a real run does this right after grading).
    from kweather.combos import run_combos
    up.cfg = dict(cfg, combos=dict(cfg["combos"], scan=False))
    run_combos(up, db.q("SELECT MAX(id) id FROM runs")[0]["id"])
    up.cfg = cfg
    db.x("UPDATE runs SET kind='demo' WHERE id=(SELECT MAX(id) FROM runs)")
    db.commit()
    path, g = write_digest(db, cfg, os.path.join(ROOT, "output", "demo.html"), demo=True)
    from kweather.page_check import text_lines
    for line in text_lines(open(path).read(), g, cfg):
        print(line)
    from kweather.look_check import lines as look_lines
    for line in look_lines(open(path).read()):
        print(line)
    summarize(up, g)
    print(f"Sample page: {path}")
    if open_page:
        webbrowser.open("file://" + path)


def cmd_check(cfg):
    from kweather.check import run_check
    from kweather.http import Http
    return run_check(cfg, Http(user_agent(cfg)), datetime.now(timezone.utc))


def print_bets(db):
    from kweather.bets import summary
    from kweather.privacy import hide_my_bets, HIDDEN_LINE
    if hide_my_bets():
        print(HIDDEN_LINE)
        return
    b = summary(db)
    a = b["all"]
    if a["n"]:
        print(f"Your bets: {a['won']} of {a['n']} won, {a['pnl']:+.2f} dollars after fees. {b['open']} open.")
        for label, t in (("  following picks", b["followed"]), ("  your own calls", b["own"])):
            if t["n"]:
                print(f"{label}: {t['won']} of {t['n']} won, {t['pnl']:+.2f} dollars")
    elif b["rows"]:
        print(f"Your bets: {b['open']} logged, none settled yet.")
    else:
        print("Your bets: none in bets.csv yet.")
    for r in b["rows"]:
        if r["status"] == "problem":
            continue
        res = f"{r['status']} {r['pnl']:+.2f}" if r["pnl"] is not None else r["status"]
        print(f"  {r['day'] or '':10} {r['city'] or '':9} {(r['side'] or '').upper():3} "
              f"{r['label'] or '':16} {r['contracts']} x {round((r['price'] or 0) * 100)}c  {res}")
    for p in b["problems"]:
        print(f"  !! {p}")


def cmd_bets(cfg):
    """Grades bets.csv right away, without the rest of the update."""
    from kweather.bets import grade_bets
    from kweather.http import Http
    from kweather.sources.kalshi import KalshiClient
    db = DB(DB_PATH)
    grade_bets(db, KalshiClient(Http(user_agent(cfg)), cfg["kalshi"]["base_urls"]),
               cfg, datetime.now(timezone.utc), ROOT)
    print_bets(db)


def cmd_report(cfg):
    db = DB(DB_PATH)
    t = db.q("""SELECT COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl FROM picks
                WHERE result IS NOT NULL""")[0]
    open_n = db.q("SELECT COUNT(*) n FROM picks WHERE result IS NULL")[0]["n"]
    if t["n"]:
        print(f"Practice bets: {t['w']} of {t['n']} won, {t['pnl']:+.2f} dollars after fees. {open_n} open.")
    else:
        print(f"No settled practice bets yet. {open_n} open.")
    print_bets(db)
    for c in calibration(db):
        print(f"  said {c['band']:>8}: {c['n']:4d} ranges, happened {c['happened']:.0%}")


def cmd_test():
    suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="update",
                    choices=["update", "check", "demo", "report", "review", "bets", "test", "pagesecrets", "alert", "alerttest"])
    ap.add_argument("file", nargs="?", help="pagesecrets: where to write the secrets file")
    ap.add_argument("--open", action="store_true", help="open the page in your browser afterwards")
    args = ap.parse_args()
    os.chdir(ROOT)
    if args.command == "test":
        sys.exit(cmd_test())
    if args.command == "pagesecrets":
        from kweather.pagesecrets import write
        if not args.file:
            sys.exit("pagesecrets needs a file to write")
        print(write(args.file))
        return
    if args.command == "alerttest":
        from kweather.alerts import test
        print(test())
        return
    if args.command == "alert":
        from kweather.alerts import send
        # Dec 18 fix: picks are marked told only after ntfy accepts the message, so the database
        # is saved after this step (see the workflow).
        print(send(ALERTS_PATH, db=DB(DB_PATH) if os.path.exists(DB_PATH) else None))
        return
    cfg = load_config()
    if args.command == "check":
        sys.exit(1 if cmd_check(cfg) else 0)
    if args.command == "demo":
        cmd_demo(cfg, args.open)
    elif args.command == "report":
        cmd_report(cfg)
    elif args.command == "review":
        from kweather.review import run_review
        run_review(DB(DB_PATH), cfg)
    elif args.command == "bets":
        cmd_bets(cfg)
    else:
        cmd_update(cfg, args.open)


if __name__ == "__main__":
    main()
