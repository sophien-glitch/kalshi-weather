"""Temporary study (branch only, not merged), Dec 13 pm: does a looser Bet now bar pay, and do
matchup numbers (opponent defense, game total) add anything? Practice picks and public stats only."""
import json
import math
import re
from collections import defaultdict

from .sources.sgo import norm_name

LABEL = re.compile(r"^(.*?)(?:\s*\([^)]*\))?\s+\d+\+\s")
STAT = {"KXNBAPTS": "points", "KXNBAREB": "rebounds", "KXNBAAST": "assists", "KXNBA3PT": "threes"}


def _z(w, n, e):
    return 0.0 if not n or e <= 0 or e >= 1 else (w - n * e) / math.sqrt(n * e * (1 - e))


def _line(out, label, rs):
    n = len(rs)
    if not n:
        out(f"  {label:44} n=0")
        return
    w = sum(1 for r in rs if r["result"] == "won")
    e = sum(r["price"] for r in rs) / n
    c = 100 * sum(r["pnl_dollars"] / r["stake"] for r in rs) / n
    out(f"  {label:44} n={n:4} won {w / n:5.1%} price said {e:5.1%} {c:+6.1f}c/share z {_z(w, n, e):+.1f}")


def bar_study(rows, out):
    out("=== Bar: picks by tier, and by the edge the app saw (cents after fee) ===")
    nw = [r for r in rows if r["category"] != "weather"]
    for since in ("2026-01-01", "2026-12-05"):
        rs = [r for r in nw if str(r["created_at"]) >= since]
        out(f" -- non-weather, since {since} --")
        for t in sorted({str(r["tier"]) for r in rs}):
            _line(out, f"tier {t}", [r for r in rs if str(r["tier"]) == t])
        for lo, hi in ((-99, 1), (1, 2), (2, 3.5), (3.5, 5), (5, 8), (8, 12), (12, 999)):
            _line(out, f"edge {lo}-{hi}c", [r for r in rs if r["ev_cents"] is not None and lo <= r["ev_cents"] < hi])


def defense_study(db, rows, out):
    out("=== Matchup: opponent defense and game total vs NBA prop picks ===")
    games = defaultdict(list)    # game_id -> rows
    for g in db.q("SELECT game_id, game_date, team, played, stats FROM player_games WHERE upper(league)='NBA'"):
        games[g["game_id"]].append(g)
    # per (team, game): what the team's opponents put up, by stat
    allowed = defaultdict(list)  # team -> [(date, {stat: total})]
    for gid, gr in games.items():
        teams = {g["team"] for g in gr}
        if len(teams) != 2:
            continue
        for t in teams:
            tot = defaultdict(float)
            for g in gr:
                if g["team"] != t and g["played"]:
                    for k, v in (json.loads(g["stats"] or "{}")).items():
                        if isinstance(v, (int, float)):
                            tot[k] += v
            allowed[t].append((gr[0]["game_date"], tot))
    out(f"  nba games with box scores: {len(games)}, teams {len(allowed)}")
    by_norm = defaultdict(list)
    for g in db.q("SELECT norm, game_id, game_date, team FROM player_games WHERE upper(league)='NBA'"):
        by_norm[g["norm"]].append(g)
    lines = {}
    for gl in db.q("SELECT game_id, start, home, away, total FROM game_lines WHERE upper(league)='NBA' AND total IS NOT NULL"):
        lines[(str(gl["start"])[:10], gl["home"])] = gl["total"]
        lines[(str(gl["start"])[:10], gl["away"])] = gl["total"]
    feats = []
    for r in rows:
        stat = STAT.get(r["series"])
        if not stat:
            continue
        m = LABEL.match(r["label"] or "")
        if not m:
            continue
        norm = norm_name(m.group(1))
        day = str(r["market_date"])[:10]
        mine = [g for g in by_norm.get(norm, []) if str(g["game_date"])[:10] == day]
        if not mine:
            continue
        g = mine[0]
        opp = next((x["team"] for x in games[g["game_id"]] if x["team"] != g["team"]), None)
        if not opp:
            continue
        hist = [tot.get(stat, 0) for d, tot in allowed[opp] if str(d)[:10] < day]
        league = [tot.get(stat, 0) for t, lst in allowed.items() for d, tot in lst if str(d)[:10] < day]
        if len(hist) < 5 or len(league) < 50:
            continue
        ratio = (sum(hist[-15:]) / len(hist[-15:])) / (sum(league) / len(league))
        total = None
        for (d, team), tv in lines.items():
            if d == day and team and (team == g["team"] or team == opp):
                total = tv
                break
        feats.append(dict(r=r, ratio=ratio, total=total, yes=r["side"] == "yes"))
    out(f"  NBA prop picks matched to an opponent: {len(feats)} of {sum(1 for r in rows if r['series'] in STAT)}")
    if not feats:
        return
    soft = lambda f: f["ratio"] >= 1.05
    tough = lambda f: f["ratio"] <= 0.95
    _line(out, "Yes vs soft defense (gives up 5%+ more)", [f["r"] for f in feats if f["yes"] and soft(f)])
    _line(out, "Yes vs average defense", [f["r"] for f in feats if f["yes"] and not soft(f) and not tough(f)])
    _line(out, "Yes vs tough defense (5%+ less)", [f["r"] for f in feats if f["yes"] and tough(f)])
    _line(out, "No vs soft defense", [f["r"] for f in feats if not f["yes"] and soft(f)])
    _line(out, "No vs average defense", [f["r"] for f in feats if not f["yes"] and not soft(f) and not tough(f)])
    _line(out, "No vs tough defense", [f["r"] for f in feats if not f["yes"] and tough(f)])
    _line(out, "matchup agrees with the pick", [f["r"] for f in feats if (f["yes"] and soft(f)) or (not f["yes"] and tough(f))])
    _line(out, "matchup argues against the pick", [f["r"] for f in feats if (f["yes"] and tough(f)) or (not f["yes"] and soft(f))])
    for stat in ("points", "rebounds", "assists", "threes"):
        fs = [f for f in feats if STAT[f["r"]["series"]] == stat]
        _line(out, f"{stat}: matchup agrees", [f["r"] for f in fs if (f["yes"] and soft(f)) or (not f["yes"] and tough(f))])
        _line(out, f"{stat}: matchup against", [f["r"] for f in fs if (f["yes"] and tough(f)) or (not f["yes"] and soft(f))])
    tf = [f for f in feats if f["total"]]
    if tf:
        med = sorted(f["total"] for f in tf)[len(tf) // 2]
        out(f"  game total known for {len(tf)}; middle {med}")
        _line(out, "Yes in high-total games", [f["r"] for f in tf if f["yes"] and f["total"] > med])
        _line(out, "Yes in low-total games", [f["r"] for f in tf if f["yes"] and f["total"] <= med])
        _line(out, "No in high-total games", [f["r"] for f in tf if not f["yes"] and f["total"] > med])
        _line(out, "No in low-total games", [f["r"] for f in tf if not f["yes"] and f["total"] <= med])


def run_study(db, cfg, out=print):
    out("##### STUDY Dec 13 pm (branch only) #####")
    rows = []
    for r in db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND pnl_dollars IS NOT NULL AND stake > 0"""):
        r = dict(r)
        r["series"] = str(r["ticker"]).split("-", 1)[0]
        rows.append(r)
    out(f"settled practice picks: {len(rows)}")
    for f in (lambda: bar_study(rows, out), lambda: defense_study(db, rows, out)):
        try:
            f()
        except Exception as e:
            out(f"  section failed: {type(e).__name__}: {e}")
    out("##### END STUDY #####")
