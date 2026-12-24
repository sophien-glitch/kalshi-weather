"""Dec 24 (her yes): make The Odds API's free monthly credits last the whole month.

The free plan gives `monthly_credits` (500) a month, reset on the 1st. In December the
app used them all by Dec 23 (NBA every 6 hours, college every 12, plus Pinnacle's extra
credit per check), so every league's game winners went without sportsbook odds.

Now the app keeps a pace line: by any moment, at most that share of the month's credits
should be used (a third of the way through the month, a third of the credits). When the
plan is ahead of that line, practice-only leagues (game winners in
picks.practice_only.sports_series) and Pinnacle's extra read wait, so the leagues that
can show on Bet now keep their credits. When the plan says the credits are used up, no
league asks again until the 1st.
"""
from datetime import datetime, timezone

CREDITS_SCHEMA = """CREATE TABLE IF NOT EXISTS odds_credits (at TEXT, credits_left INTEGER)"""


def _t(s):
    x = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return x if x.tzinfo else x.replace(tzinfo=timezone.utc)


def _month(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m")


def next_reset(now):
    """The 1st of next month (UTC), when the plan's credits come back."""
    u = now.astimezone(timezone.utc)
    return datetime(u.year + (u.month == 12), u.month % 12 + 1, 1, tzinfo=timezone.utc)


def month_fraction(now):
    """How far through this month (UTC) now is, 0 to 1."""
    u = now.astimezone(timezone.utc)
    start = datetime(u.year, u.month, 1, tzinfo=timezone.utc)
    return (u - start).total_seconds() / (next_reset(now) - start).total_seconds()


def record(db, now_iso, left):
    """Saves the plan's credits left, as the odds site reported it."""
    try:
        n = int(float(left))
    except (TypeError, ValueError):
        return
    db.x(CREDITS_SCHEMA)
    db.x("INSERT INTO odds_credits VALUES (?,?)", (now_iso, n))


def credits_left(db, now):
    """The newest credits-left count from this month, or None when none is known yet
    (a new month starts full)."""
    db.x(CREDITS_SCHEMA)
    seen = []
    for r in db.q("SELECT at, credits_left FROM odds_credits"):
        seen.append((r["at"], r["credits_left"]))
    for r in db.q("SELECT fetched_at, credits_left FROM sports_meta WHERE credits_left IS NOT NULL"):
        seen.append((r["fetched_at"], r["credits_left"]))
    month = _month(now)
    best = None
    for at, left in seen:
        try:
            if not at or _month(_t(at)) != month:
                continue
            n = int(float(left))
        except (TypeError, ValueError):
            continue
        if best is None or at > best[0]:
            best = (at, n)
    return None if best is None else best[1]


def status(sc, db, now):
    """{'left', 'monthly', 'allowed', 'used', 'out', 'over'} for this moment.
    over: more credits used than the pace line allows by now."""
    monthly = int(sc.get("monthly_credits") or 500)
    left = credits_left(db, now)
    used = None if left is None else max(0, monthly - left)
    allowed = monthly * month_fraction(now)
    return {"left": left, "monthly": monthly, "allowed": allowed, "used": used,
            "out": left is not None and left <= 0,
            "over": used is not None and used > allowed}


def practice_league(lg, cfg):
    """True for a league whose game winners are practice only right now."""
    po = ((cfg.get("picks") or {}).get("practice_only") or {})
    return lg.get("kalshi_series") in set(po.get("sports_series") or [])


def out_of_credits(e):
    """True when the odds site refused a request because the month's credits are used up."""
    d = str(getattr(e, "detail", "") or "")
    return "OUT_OF_USAGE_CREDITS" in d or "quota has been reached" in d.lower()


def out_note(now):
    r = next_reset(now)
    return ("Sportsbook game odds: the odds plan's free credits for this month are used up, "
            f"so game winner picks wait until they come back on {r.strftime('%b')} {r.day}")
