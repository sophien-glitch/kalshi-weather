#!/usr/bin/env python3
"""Kalshi weather app. Read-only: it never signs in to Kalshi or places a bet.

  python run.py check    test the live data sources once (saves nothing)
  python run.py          update: collect, price, log practice bets, grade results, write the page
  python run.py demo     try the whole thing on made-up data, no internet needed
  python run.py report   print the practice tracker and calibration
  python run.py test     run the built-in tests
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


def cmd_update(cfg, open_page):
    from kweather.http import Http
    from kweather.pipeline import Updater
    db = DB(DB_PATH)
    up = Updater(cfg, Http(user_agent(cfg)), db)
    up.run()
    path, g = write_digest(db, cfg, PAGE_PATH)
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
    s = up.counts.get("_settled")
    if s:
        print(f"Results: {s['ranges_recorded']} ranges settled, {s['picks_graded']} practice bet(s) graded")
    pr = up.counts.get("_pruned")
    if pr:
        print(f"Cleared {pr['raw_replies']} saved raw replies older than the keep_raw_days setting")
    for p in up.problems:
        print(f"  note: {p}")
    if g:
        print(f"{len(g['picks'])} pick(s) on the page.")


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
    now = datetime.now(timezone.utc).replace(microsecond=0)
    up = None
    for i, when in enumerate([now - timedelta(days=2), now - timedelta(days=1), now]):
        up = Updater(cfg, FakeHttp(when, cities), db, now_utc=when)
        up.run()
    db.x("UPDATE runs SET kind='demo' WHERE id=(SELECT MAX(id) FROM runs)")
    db.commit()
    path, g = write_digest(db, cfg, os.path.join(ROOT, "output", "demo.html"), demo=True)
    summarize(up, g)
    print(f"Sample page: {path}")
    if open_page:
        webbrowser.open("file://" + path)


def cmd_check(cfg):
    from kweather.check import run_check
    from kweather.http import Http
    return run_check(cfg, Http(user_agent(cfg)), datetime.now(timezone.utc))


def cmd_report(cfg):
    db = DB(DB_PATH)
    t = db.q("""SELECT COUNT(*) n, SUM(result='won') w, SUM(pnl_dollars) pnl FROM picks
                WHERE result IS NOT NULL""")[0]
    open_n = db.q("SELECT COUNT(*) n FROM picks WHERE result IS NULL")[0]["n"]
    if t["n"]:
        print(f"Practice bets: {t['w']} of {t['n']} won, {t['pnl']:+.2f} dollars after fees. {open_n} open.")
    else:
        print(f"No settled practice bets yet. {open_n} open.")
    for c in calibration(db):
        print(f"  said {c['band']:>8}: {c['n']:4d} ranges, happened {c['happened']:.0%}")


def cmd_test():
    suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="update",
                    choices=["update", "check", "demo", "report", "test"])
    ap.add_argument("--open", action="store_true", help="open the page in your browser afterwards")
    args = ap.parse_args()
    os.chdir(ROOT)
    if args.command == "test":
        sys.exit(cmd_test())
    cfg = load_config()
    if args.command == "check":
        sys.exit(1 if cmd_check(cfg) else 0)
    if args.command == "demo":
        cmd_demo(cfg, args.open)
    elif args.command == "report":
        cmd_report(cfg)
    else:
        cmd_update(cfg, args.open)


if __name__ == "__main__":
    main()
