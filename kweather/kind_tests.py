"""Practice only (Dec 16, on her "yes build the rest"): one test for each of four practice kinds
that had none, to learn whether a simple filter would have helped. None of them changes Bet now.

1. NFL weather ("nflwx"): NFL passing yards, receiving yards and catches picks, split by the
   kickoff forecast the app already reads for outdoor stadiums: wind of 15 mph or more, rain or
   snow, a calm outdoor game, or an indoor game.
2. Team favored ("nflfav"): NFL rushing yards Yes picks, split by the player's team's point
   spread from the ESPN lines the app already reads.
3. The other side ("otherside"): props whose last games point the other way. Notes the other
   side's price when the pick first shows, so Record can grade what betting against the app's
   side would have made, at 1 share after the fee.
4. Polymarket on 93c+ picks ("poly93"): NBA props and NBA game winners that cost 93c or more
   with the fee, split by whether Polymarket's chance beats the price plus the fee.

Each notes its verdict once per pick, in the same table as the Dec 15 new sources, and the
Record tab splits the picks' own practice results by that verdict.
"""
from datetime import datetime, timedelta, timezone

from .fees import fee_per_contract
from .kinds import same_market
from .new_sources import EASTERN, _note, _series_stats, prop_key, setup, ticker_day

SOURCES = ("nflwx", "nflfav", "otherside", "poly93")
OTHER_SIDE = "Props whose last games point the other way"
WX_STATS = ("passing_yards", "receiving_yards", "receptions")


def settings(cfg):
    return (cfg or {}).get("kind_tests") or {}


def enabled(cfg, name=None):
    st = settings(cfg)
    if not st.get("enabled"):
        return False
    return name is None or (st.get(name) or {}).get("enabled", True)


def _since(cfg):
    return str(settings(cfg).get("since") or "2026-12-17")


def _open(db, cfg, source, categories=("props",)):
    marks = ",".join("?" * len(categories))
    return db.q(f"""SELECT p.* FROM picks p
                    LEFT JOIN src_check c ON c.source=? AND c.ticker=p.ticker AND c.side=p.side
                    WHERE p.result IS NULL AND c.ticker IS NULL AND p.created_at >= ?
                      AND p.category IN ({marks})""", (source, _since(cfg)) + tuple(categories))


def _utc(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- NFL: the player's game
def nfl_game(db, player, day):
    """The game_lines row for an NFL player's game on `day` (Eastern), or (None, team)."""
    rows = db.q("""SELECT team_name FROM player_games WHERE league='NFL' AND norm=? AND team_name IS NOT NULL
                   ORDER BY game_date DESC LIMIT 1""", (player,))
    if not rows:
        return None, None
    team = rows[0]["team_name"]
    for g in db.q("SELECT * FROM game_lines WHERE league='NFL' AND (home=? OR away=?)", (team, team)):
        start = _utc(g["start"])
        if start and start.astimezone(EASTERN).date().isoformat() == day:
            return g, team
    return None, team


def weather_verdict(side, g, w, outdoor):
    """'with' / 'against' when wind of 15 mph+, rain or snow is forecast and points the pick's way
    or the other way (bad weather means fewer yards and catches, so it helps a No); 'calm' for a
    calm outdoor game; 'dome' indoors; None while the forecast isn't read yet."""
    if g["indoor"] or not outdoor:
        return "dome"
    if not w:
        return None
    rough = ((w["wind_mph"] or 0) >= 15 or (w["precip_in"] or 0) >= 0.15 or (w["snow_in"] or 0) >= 0.2)
    if not rough:
        return "calm"
    return "with" if side == "no" else "against"


def check_nflwx(up):
    from .context import OUTDOOR
    ss, n = _series_stats(up.cfg), 0
    for p in _open(up.db, up.cfg, "nflwx"):
        if not same_market(p["ticker"]).startswith("KXNFL"):
            continue
        key = prop_key(p["ticker"], p["label"], ss)
        day = ticker_day(p["ticker"])[0]
        if not key or key[1] not in WX_STATS or not day:
            continue
        g, _team = nfl_game(up.db, key[0], day)
        if not g:
            continue
        w = up.db.q("SELECT * FROM game_weather WHERE league='NFL' AND game_id=?", (g["game_id"],))
        v = weather_verdict(p["side"], g, w[0] if w else None, g["home"] in OUTDOOR and not g["neutral"])
        if v is None:
            start = _utc(g["start"])
            if start and up.now >= start:
                v = "none"   # kicked off with no forecast read
            else:
                continue     # the forecast is read in the last 3 days; try again next run
        _note(up.db, "nflwx", p, up.now_iso, (w[0]["wind_mph"] if w else None), v)
        n += 1
    return n


def spread_verdict(spread, band=3.0):
    if spread is None:
        return None
    return "favored" if spread <= -band else "underdog" if spread >= band else "close"


def check_nflfav(up):
    ss, n = _series_stats(up.cfg), 0
    for p in _open(up.db, up.cfg, "nflfav"):
        if p["side"] != "yes" or not same_market(p["ticker"]).startswith("KXNFL"):
            continue
        key = prop_key(p["ticker"], p["label"], ss)
        day = ticker_day(p["ticker"])[0]
        if not key or key[1] != "rushing_yards" or not day:
            continue
        g, team = nfl_game(up.db, key[0], day)
        if not g or g["home_spread"] is None:
            continue
        spread = g["home_spread"] if g["home"] == team else -g["home_spread"]
        _note(up.db, "nflfav", p, up.now_iso, spread, spread_verdict(spread))
        n += 1
    return n


# ---------------------------------------------------------------- the other side
def check_otherside(up):
    from .learning import practice_reason
    from .sources.kalshi import _dollars
    todo = [p for p in _open(up.db, up.cfg, "otherside") if practice_reason(p, up.cfg) == OTHER_SIDE]
    if not todo:
        return 0
    cap = int((settings(up.cfg).get("otherside") or {}).get("max_checks", 60))
    markets = up.kalshi.markets_by_ticker([same_market(p["ticker"]) for p in todo[:cap]])
    n = 0
    for p in todo[:cap]:
        m = markets.get(same_market(p["ticker"]))
        if not m:
            continue
        ask = _dollars(m, "no_ask" if p["side"] == "yes" else "yes_ask")
        if ask is None or not 0 < ask < 1:
            continue
        _note(up.db, "otherside", p, up.now_iso, round(ask, 4), "noted")
        n += 1
    return n


def other_side_pnl(result, ask, rate=0.07):
    """What 1 share of the other side, bought at `ask`, made after Kalshi's fee, once the app's
    side settled as `result`."""
    fee = fee_per_contract(ask, 1, rate)
    return round((1 - ask - fee) if result == "lost" else -(ask + fee), 4)


# ---------------------------------------------------------------- Polymarket on 93c+ picks
def poly_games(events):
    """NBA game winners from Polymarket's events: [{teams: (a, b), bid, ask, day}], where bid and
    ask are for the first team winning."""
    from .polymarket import _SLUG_DAY, _num
    import json
    out = []
    for e in events or []:
        for m in e.get("markets") or []:
            if m.get("closed") or (m.get("sportsMarketType") or "").lower() != "moneyline":
                continue
            try:
                teams = json.loads(m.get("outcomes") or "[]")
            except ValueError:
                continue
            day = _SLUG_DAY.search(e.get("slug") or m.get("slug") or "")
            if len(teams) == 2 and day:
                out.append({"teams": (teams[0].lower(), teams[1].lower()), "bid": _num(m.get("bestBid")),
                            "ask": _num(m.get("bestAsk")), "day": day.group(1)})
    return out


def winner_chance(ticker, side, games, max_spread=0.10):
    """Polymarket's chance for an NBA game winner pick (KXNBAGAME-26DEC16CLEORL-ORL), the middle
    of its best buy and sell; 'thin' when it isn't really trading; None when not listed."""
    from .new_sources import NBA_TEAMS, _ALIAS
    t = same_market(ticker)
    day, code = ticker_day(t)
    pick = _ALIAS.get(t.split("-")[-1], t.split("-")[-1])
    if not day or len(code) != 6:
        return None
    both = [_ALIAS.get(c, c) for c in (code[:3], code[3:])]
    names = {c: NBA_TEAMS.get(c, ())[-1:] for c in both}
    for g in games:
        if g["day"] != day:
            continue
        idx = {c: next((i for i, tm in enumerate(g["teams"]) if any(w in tm for w in names[c])), None) for c in both}
        if None in idx.values() or idx[both[0]] == idx[both[1]] or pick not in idx:
            continue
        bid, ask = g["bid"], g["ask"]
        if bid is None or ask is None or not 0 < bid < ask < 1 or ask - bid > max_spread:
            return "thin"
        first = (bid + ask) / 2
        win = first if idx[pick] == 0 else 1 - first
        return win if side == "yes" else 1 - win
    return None


def poly_verdict(chance, price, fee):
    if chance == "thin":
        return "thin"
    return "beats" if chance >= price + fee else "under"


def check_poly93(up):
    from .closing import too_pricey
    from .polymarket import BASE, NBA_SERIES, parse_market, pick_key, price_for
    po = ((up.cfg.get("picks") or {}).get("practice_only") or {})
    todo = [p for p in _open(up.db, up.cfg, "poly93", ("props", "sports"))
            if too_pricey(p, po) and (same_market(p["ticker"]).startswith("KXNBAGAME")
                                      or NBA_SERIES.get(same_market(p["ticker"]).split("-")[0]))]
    if not todo:
        return 0
    params = {"series_id": str((settings(up.cfg).get("poly93") or {}).get("series_id") or "10345"),
              "closed": "false", "limit": 100,
              "end_date_min": up.now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "end_date_max": (up.now + timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    events = up.http.get_json(BASE + "/events", params=params) or []
    props = {}
    for e in events:
        for m in e.get("markets") or []:
            r = None if m.get("closed") else parse_market(m, e.get("slug") or "")
            if r:
                props[(r["player"], r["stat"], r["line"], r["game_day"])] = r
    games = poly_games(events)
    n = 0
    for p in todo:
        price = float(p["price"] or 0)
        fee = p["fee"] if p["fee"] is not None else fee_per_contract(price, 1)
        if p["category"] == "sports":
            chance = winner_chance(p["ticker"], p["side"], games)
        else:
            key = pick_key(p["ticker"], p["label"])
            row = props.get(key) if key else None
            chance = (price_for(row, p["side"], 0.10) or "thin") if row else None
        if chance is None:
            continue
        _note(up.db, "poly93", p, up.now_iso, None if chance == "thin" else round(chance, 4),
              poly_verdict(chance, price, float(fee)))
        n += 1
    return n


# ---------------------------------------------------------------- the run's step and the page
def run(up):
    """One run's step: note each test's verdict on new picks. Never raises; a test that fails
    shows as an error in the run's counts and the others carry on."""
    if not enabled(up.cfg):
        return {}
    until = str(settings(up.cfg).get("until") or "")
    if until and up.now.astimezone(EASTERN).date().isoformat() > until:
        return {"ended": until}
    setup(up.db)
    out = {}
    for name, fn in (("nflwx", check_nflwx), ("nflfav", check_nflfav), ("otherside", check_otherside),
                     ("poly93", check_poly93)):
        if not enabled(up.cfg, name):
            continue
        try:
            out[name] = fn(up)
        except Exception as e:
            out[name] = f"error {type(e).__name__} {getattr(e, 'status', '') or ''}".strip()
    return out


def stats(db, cfg):
    """{test: {verdict: {n, won, pnl, open}}}, money at 1 share after the fee. The other side
    test has two rows: the app's side ("pick") and the other side ("other")."""
    setup(db)
    rate = float(((cfg or {}).get("picks") or {}).get("fee_rate", 0.07))
    out = {s: {} for s in SOURCES}

    def add(d, result, pnl):
        if result in ("won", "lost"):
            d["n"] += 1
            d["won"] += result == "won"
            d["pnl"] += pnl
        elif not result:
            d["open"] += 1
    marks = ",".join("?" * len(SOURCES))
    for r in db.q(f"""SELECT c.source, c.verdict, c.value, p.result, p.pnl_dollars, p.stake FROM src_check c
                      JOIN picks p ON p.ticker=c.ticker AND p.side=c.side WHERE c.source IN ({marks})""", SOURCES):
        new = lambda: {"n": 0, "won": 0, "pnl": 0.0, "open": 0}
        if r["source"] == "otherside":
            add(out["otherside"].setdefault("pick", new()), r["result"], (r["pnl_dollars"] or 0) / (r["stake"] or 1))
            flip = {"won": "lost", "lost": "won"}.get(r["result"], r["result"])
            other = other_side_pnl(r["result"], r["value"], rate) if r["value"] and r["result"] in ("won", "lost") else 0
            add(out["otherside"].setdefault("other", new()), flip, other)
            continue
        add(out[r["source"]].setdefault(r["verdict"] or "none", new()), r["result"],
            (r["pnl_dollars"] or 0) / (r["stake"] or 1))
    for groups in out.values():
        for d in groups.values():
            d["pnl"] = round(d["pnl"], 2)
    return out
