"""Temporary study (branch only, not merged): which features of a practice pick go with
winning? Reads only the app's own practice picks (the picks table), never her bets."""
import math
import re
from datetime import datetime


def _f(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def feats(r):
    reason = r["reason"] or ""
    f = {}
    f["side"] = r["side"].upper()
    f["series"] = str(r["ticker"]).split("-", 1)[0]
    p = r["price"] or 0
    f["price"] = ("<50c" if p < .5 else "50-70c" if p < .7 else "70-80c" if p < .8 else
                  "80-90c" if p < .9 else "90c+")
    gap = (r["prob"] or 0) - p
    f["gap"] = ("<4pt" if gap < .04 else "4-7pt" if gap < .07 else "7-10pt" if gap < .10 else
                "10-15pt" if gap < .15 else "15pt+")
    m = re.search(r"Going by (\d+) sportsbook", reason) or re.search(r"(\d+) sportsbooks", reason)
    nb = int(m.group(1)) if m else None
    f["books"] = ("none (recent games only)" if reason.startswith("No sportsbook") else
                  "estimated from nearby line" if reason.startswith("Estimated") else
                  "consensus (count unknown)" if nb is None else
                  "1 book" if nb == 1 else "2-3 books" if nb <= 3 else "4-6 books" if nb <= 6 else "7+ books")
    m = re.search(r"Last (\d+) games: \d+\+ in (\d+) of \d+, averaging ([\d.]+)(?: in (\d+) minutes)?", reason)
    if m:
        n, hits = int(m.group(1)), int(m.group(2))
        rate = hits / n if n else 0
        side_rate = rate if r["side"] == "yes" else 1 - rate
        d = side_rate - p
        f["form vs price"] = ("recent games agree (+10pt or more)" if d >= .10 else
                              "recent games about the same" if d > -.10 else "recent games disagree (-10pt or more)")
        mins = int(m.group(4)) if m.group(4) else None
        f["minutes"] = ("no minutes" if mins is None else "<20 min" if mins < 20 else
                        "20-28 min" if mins < 28 else "28-34 min" if mins < 34 else "34+ min")
    else:
        f["form vs price"] = "no recent games"
        f["minutes"] = "no minutes"
    f["teammate out"] = "yes" if "Out for " in reason else "no"
    f["sat out lately"] = "yes" if "sat out" in reason else "no"
    f["tonight note"] = "yes" if "Tonight:" in reason else "no"
    f["questionable"] = "yes" if "questionable" in reason.lower() else "no"
    c, o = _f(r["created_at"]), _f(r["odds_at"])
    if c and o:
        h = (c - o).total_seconds() / 3600
        f["odds age at pick"] = "<1h" if h < 1 else "1-2h" if h < 2 else "2-3h" if h < 3 else "3h+"
    else:
        f["odds age at pick"] = "unknown"
    f["tier"] = r["tier"] or "?"
    return f


def _line(name, rs):
    n = len(rs)
    w = sum(x["result"] == "won" for x in rs)
    pr = sum(x["price"] for x in rs) / n
    ap = sum(x["prob"] for x in rs) / n
    per = sum((x["pnl_dollars"] or 0) / (x["stake"] or 1) for x in rs) / n
    wr = w / n
    se = math.sqrt(max(pr * (1 - pr), 1e-6) / n)
    z = (wr - pr) / se
    return (f"    {name:38} {n:4}  won {wr:4.0%}  price {pr:4.0%}  app {ap:4.0%}  "
            f"{per * 100:+5.1f}c/share  z {z:+.1f}")


def run_study(db, out=print):
    rows = db.q("""SELECT * FROM picks WHERE result IS NOT NULL AND category IN ('props','sports')
                   AND price IS NOT NULL AND prob IS NOT NULL""")
    out(f"=== Study: {len(rows)} settled practice picks (props and games) ===")
    for label, rs in (("all", rows), ("since Dec 5", [r for r in rows if str(r["created_at"]) >= "2026-12-05"])):
        out(f"--- {label}: {len(rs)} ---")
        fs = [(r, feats(r)) for r in rs]
        for key in ("side", "series", "price", "gap", "books", "form vs price", "minutes", "teammate out",
                    "sat out lately", "tonight note", "questionable", "odds age at pick", "tier"):
            out(f"  by {key}:")
            groups = {}
            for r, f in fs:
                groups.setdefault(f[key], []).append(r)
            for k, g in sorted(groups.items(), key=lambda kv: -len(kv[1])):
                if len(g) >= 8:
                    out(_line(k, g))
        out("  by side x series (8+):")
        groups = {}
        for r, f in fs:
            groups.setdefault(f"{f['side']} {f['series']}", []).append(r)
        for k, g in sorted(groups.items()):
            if len(g) >= 8:
                out(_line(k, g))
        out("  by side x gap:")
        groups = {}
        for r, f in fs:
            groups.setdefault(f"{f['side']} {f['gap']}", []).append(r)
        for k, g in sorted(groups.items()):
            if len(g) >= 8:
                out(_line(k, g))
        out("  by side x form vs price:")
        groups = {}
        for r, f in fs:
            groups.setdefault(f"{f['side']} {f['form vs price']}", []).append(r)
        for k, g in sorted(groups.items()):
            if len(g) >= 8:
                out(_line(k, g))
        out("  by side x books:")
        groups = {}
        for r, f in fs:
            groups.setdefault(f"{f['side']} {f['books']}", []).append(r)
        for k, g in sorted(groups.items()):
            if len(g) >= 8:
                out(_line(k, g))
    # Day by day, to see streakiness of the whole props book.
    out("--- props by day (created) ---")
    days = {}
    for r in rows:
        if r["category"] == "props":
            days.setdefault(str(r["market_date"])[:10], []).append(r)
    for d, g in sorted(days.items()):
        out(_line(d, g))
    gap_study(db, out)
    out("=== End of study ===")


def gap_study(db, out=print):
    """Every settled props market (picked or not): the last Yes check before settling.
    Does the books-vs-Kalshi gap predict the result across the whole market?"""
    rows = db.q("""SELECT e.ticker, e.prob, e.price, e.reason, s.result FROM evaluations e
                   JOIN (SELECT ticker, MAX(evaluated_at) t FROM evaluations
                         WHERE category='props' AND side='yes' AND prob IS NOT NULL GROUP BY ticker) l
                     ON l.ticker=e.ticker AND l.t=e.evaluated_at AND e.side='yes'
                   JOIN settlements s ON s.ticker=e.ticker
                   WHERE e.category='props' AND e.price > 0.02 AND e.price < 0.98""")
    out(f"=== Gap study: {len(rows)} settled props markets, last Yes check ===")
    if not rows:
        return
    def brier(k):
        return sum((r[k] - (r["result"] == "yes")) ** 2 for r in rows) / len(rows)
    out(f"  accuracy (lower is better): books/app {brier('prob'):.4f}  Kalshi {brier('price'):.4f}")
    groups = {}
    for r in rows:
        g = r["prob"] - r["price"]
        b = ("Kalshi Yes 10pt+ too high" if g <= -.10 else "Kalshi Yes 5-10pt too high" if g <= -.05 else
             "within 5pt" if g < .05 else "Kalshi Yes 5-10pt too low" if g < .10 else "Kalshi Yes 10pt+ too low")
        ser = str(r["ticker"]).split("-", 1)[0]
        for key in (b, f"{b} | {ser}"):
            groups.setdefault(key, []).append(r)
    for k in sorted(groups):
        g = groups[k]
        if len(g) < 15:
            continue
        n = len(g)
        y = sum(r["result"] == "yes" for r in g) / n
        pr = sum(r["price"] for r in g) / n
        ap = sum(r["prob"] for r in g) / n
        out(f"    {k:48} {n:5}  Yes happened {y:4.0%}  Kalshi {pr:4.0%}  books {ap:4.0%}")
    # Same, Yes vs No: how often did the cheaper/pricier side win versus its price, by Kalshi price
    out("  Yes side by Kalshi price (all settled props):")
    bands = {}
    for r in rows:
        p = r["price"]
        b = f"{int(p * 10) * 10:02d}-{int(p * 10) * 10 + 10}c"
        bands.setdefault(b, []).append(r)
    for b in sorted(bands):
        g = bands[b]
        n = len(g)
        y = sum(r["result"] == "yes" for r in g) / n
        pr = sum(r["price"] for r in g) / n
        ap = sum(r["prob"] for r in g) / n
        out(f"    Yes at {b:8} {n:5}  happened {y:4.0%}  Kalshi {pr:4.0%}  books {ap:4.0%}")
