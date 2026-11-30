"""Optional: sportsbook odds from The Odds API (the-odds-api.com), to compare
with Kalshi's prices on single games.

Off unless a key is set in the environment variable named in config.yaml
(ODDS_API_KEY by default; a GitHub secret in the cloud). The key goes in a
request header, never in a web address, and is never printed or saved.

Each request for one league's moneyline odds from US books costs 1 credit
(credits = markets x regions, per the docs). The app asks at most once every
`odds_every_hours` per league, and only when Kalshi has games coming up.
"""
import os

ODDS_BASE = "https://api.the-odds-api.com/v4"


def odds_key(sports_cfg, environ=None):
    env = os.environ if environ is None else environ
    return (env.get(sports_cfg.get("odds_key_env") or "ODDS_API_KEY") or "").strip()


def fetch_h2h(http, key, sport_key, regions="us"):
    """Moneyline odds for one league. Returns (events, credits_left or None)."""
    data = http.get_json(f"{ODDS_BASE}/sports/{sport_key}/odds/",
                         params={"regions": regions, "markets": "h2h", "oddsFormat": "decimal",
                                 "dateFormat": "iso"},
                         headers={"x-api-key": key})
    headers = getattr(http, "last_headers", None) or {}
    return (data if isinstance(data, list) else []), headers.get("x-requests-remaining")


def fetch_pinnacle(http, key, sport_key):
    """Pinnacle's moneyline odds for one league (1 credit: one bookmaker counts as one
    region). Returns (events, credits_left or None)."""
    data = http.get_json(f"{ODDS_BASE}/sports/{sport_key}/odds/",
                         params={"bookmakers": "pinnacle", "markets": "h2h", "oddsFormat": "decimal",
                                 "dateFormat": "iso"},
                         headers={"x-api-key": key})
    headers = getattr(http, "last_headers", None) or {}
    return (data if isinstance(data, list) else []), headers.get("x-requests-remaining")


def consensus(event, min_books=3):
    """Average no-vig chance for each team across books.
    Each book's two prices are turned into chances and scaled so they add to
    100% (that removes the book's cut). Games with a draw option are skipped.
    Returns ({team: chance}, books_used) or (None, 0)."""
    home, away = event.get("home_team"), event.get("away_team")
    sums, n = {home: 0.0, away: 0.0}, 0
    for b in event.get("bookmakers") or []:
        for mk in b.get("markets") or []:
            if mk.get("key") != "h2h":
                continue
            outs = {o.get("name"): o.get("price") for o in mk.get("outcomes") or []}
            if set(outs) != {home, away}:
                continue  # a draw option, or names that don't match the game
            try:
                inv = {t: 1 / float(p) for t, p in outs.items()}
            except (TypeError, ValueError, ZeroDivisionError):
                continue
            tot = sum(inv.values())
            if tot <= 0:
                continue
            for t in inv:
                sums[t] += inv[t] / tot
            n += 1
    if n < min_books:
        return None, n
    return {t: v / n for t, v in sums.items()}, n
