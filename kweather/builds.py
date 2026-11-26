"""Likely winners and build-your-own combos.

Likely winners: bets the app gives a high chance of winning (85%+ by default)
that fell short of the pick bar ("expected gain ... is under ...")
where its chance is at least Kalshi's price, so Kalshi isn't overcharging by
the app's numbers. They don't beat Kalshi's price after the fee, so they're no
pick: each pays a little and one loss wipes out many wins. Listed so you can
see the near-sure options, with risk and win per contract.

Your own combos: Kalshi lets you build a combo from any legs. The app builds
2 and 3 leg combos with an edge from its picks and "likely, small gain" bets,
keeping only those that clear the bar at Kalshi's own leg prices, and says the chance all of
them win and the most to pay so the combo still clears the bar. Legs from
different games are treated as unrelated, so their chances multiply. Legs from
the same game tend to win or lose together, so that chance is rough.
A leg is used in at most `max_leg_uses` shown combos a day (1 by default), so
the combos don't all repeat the same top legs.

Safer combos: 2 or 3 legs from different games, each very likely (80%+), with
at least one sure thing (a likely winner, or a bet both the app and Kalshi call
85%+), and picks may join them. No edge bar: they're shown for steadier wins, with their edge at
Kalshi's leg prices (often below zero) and the break-even price.
Read-only. Nothing is bet.
"""
from itertools import combinations

from .fees import fee_per_contract


def _group(ticker):
    """One player's (or one game's) line, without the threshold at the end."""
    return (ticker or "").rpartition("-")[0] or ticker


def _game(ticker):
    parts = (ticker or "").split("-")
    return parts[1] if len(parts) > 2 else ticker


def likely_winners(db, run_id, cfg, hidden=()):
    """High-chance bets with no edge after the fee. One per player line: the
    cheapest one that still meets the bar, since it pays the most."""
    lw = (cfg.get("picks") or {}).get("likely_winners") or {}
    if not lw.get("enabled"):
        return []
    lo = float(lw.get("min_prob", 0.85))
    hi = float(lw.get("max_price_cents", 97)) / 100
    rows = db.q("""SELECT * FROM evaluations WHERE run_id=? AND category IN ('props','sports')
                   AND flagged=0 AND (skip_reason IS NULL OR skip_reason LIKE 'expected gain%') AND ev_cents IS NOT NULL
                   AND prob >= ? AND price IS NOT NULL AND price <= ? AND prob >= price
                   ORDER BY price""", (run_id, lo, hi))
    best = {}
    for r in rows:
        kind = f"props-{r['side']}" if r["category"] == "props" else r["category"]
        if kind in hidden or r["category"] in hidden:
            continue
        k = (_group(r["ticker"]), r["side"])
        if k not in best:
            best[k] = r
    out = sorted(best.values(), key=lambda r: (-r["prob"], r["price"]))
    return out[:int(lw.get("show", 10))]


def sure_things(db, run_id, cfg, hidden=()):
    """Legs for safer combos: bets both the app and Kalshi call very likely, even
    when Kalshi's price is a little above the app's chance (Kalshi's prices have
    been the better guide so far). Not picks; their edge is shown, often below 0.
    One per player line: the cheapest that still qualifies, since it pays most."""
    st = (((cfg.get("combos") or {}).get("build") or {}).get("safer") or {}).get("sure") or {}
    if not st.get("enabled", True):
        return []
    lo = float(st.get("min_prob", 0.85))
    p_lo = float(st.get("min_price_cents", 80)) / 100
    p_hi = float(st.get("max_price_cents", 97)) / 100
    rows = db.q("""SELECT * FROM evaluations WHERE run_id=? AND category IN ('props','sports')
                   AND flagged=0 AND (skip_reason IS NULL OR skip_reason LIKE 'expected gain%') AND prob >= ? AND price IS NOT NULL
                   AND price >= ? AND price <= ? ORDER BY price""", (run_id, lo, p_lo, p_hi))
    best = {}
    for r in rows:
        kind = f"props-{r['side']}" if r["category"] == "props" else r["category"]
        if kind in hidden or r["category"] in hidden:
            continue
        best.setdefault((_group(r["ticker"]), r["side"]), r)
    out = sorted(best.values(), key=lambda r: (-r["prob"], r["price"]))
    return out[:int(st.get("max", 20))]


def max_price(chance, bar_cents, rate=0.07, stake=10):
    """The most to pay for a contract with this chance and still expect bar_cents
    after the fee, in whole cents as dollars. None if even 1¢ doesn't clear it."""
    for c in range(99, 0, -1):
        p = c / 100
        if (chance - p - fee_per_contract(p, stake, rate)) * 100 >= bar_cents:
            return p
    return None


def _edge(chance, price, rate):
    """Expected gain per contract in cents at this price, after the fee."""
    return (chance - price - fee_per_contract(price, 10, rate)) * 100


def _by_day(legs, min_leg, day_of):
    """Legs at or above min_leg, most likely first, one per player line and side."""
    by_day, seen = {}, set()
    for leg in sorted(legs, key=lambda r: -(r["prob"] or 0)):
        if (leg["prob"] or 0) < min_leg or not leg["price"] or not leg["ticker"]:
            continue
        k = (_group(leg["ticker"]), leg["side"])
        if k in seen:
            continue
        seen.add(k)
        by_day.setdefault(day_of(leg["market_date"]), []).append(leg)
    return by_day


def _chooser(cands, max_uses):
    """Pick combos one at a time, using each leg in at most max_uses of them."""
    chosen, uses = [], {}

    def take(pred):
        for c in cands:
            if c in chosen or not pred(c):
                continue
            if any(uses.get(l["ticker"], 0) >= max_uses for l in c["legs"]):
                continue
            chosen.append(c)
            for l in c["legs"]:
                uses[l["ticker"]] = uses.get(l["ticker"], 0) + 1
            return True
        return False
    return chosen, take


def build_combos(legs, cfg, day_of):
    """legs: rows with ticker, side, prob, price, label, category, city,
    market_date. day_of(market_date) gives the day a leg is about. Returns
    {day: [combo, ...]}, each combo {legs, chance, kalshi, max_price, edge, bar,
    same_game, games}."""
    cc = (cfg.get("combos") or {}).get("build") or {}
    if not cc.get("enabled"):
        return {}
    min_leg = float(cc.get("min_leg_prob", 0.75))
    bar = float(cc.get("bar_cents", 8))
    # A study of Kalshi's own trades found combos across games priced further above
    # their legs' worth the more legs they have, so a 3-leg combo needs a bigger edge.
    bars = {int(k): float(v) for k, v in (cc.get("bar_cents_by_legs") or {}).items()}
    show = int(cc.get("show", 3))
    pool = int(cc.get("pool", 8))
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    max_uses = int(cc.get("max_leg_uses", 1))
    # Only the app's picks and "likely, small gain" bets carry an edge; sure things
    # go in the safer combos instead.
    kinds = set(cc.get("edge_kinds") or ("pick", "small"))
    legs = [l for l in legs if (l.get("kind") if hasattr(l, "get") else None) in kinds | {None}]
    out = {}
    for day, ls in _by_day(legs, min_leg, day_of).items():
        ls = ls[:pool]
        cands = []
        for n in (2, 3):
            for combo in combinations(ls, n):
                chance, kalshi = 1.0, 1.0
                for leg in combo:
                    chance *= leg["prob"]
                    kalshi *= leg["price"]
                need = bars.get(n, bar)
                mp = max_price(chance, need, rate)
                # The combo has to clear the bar at Kalshi's own leg prices, not just in theory.
                if mp is None or mp < 0.10 or _edge(chance, kalshi, rate) < need:
                    continue
                games = {_game(leg["ticker"]) for leg in combo}
                cands.append({"legs": list(combo), "chance": chance, "kalshi": kalshi, "max_price": mp,
                              "edge": _edge(chance, kalshi, rate), "bar": bars.get(n, bar),
                              "same_game": len(games) < len(combo), "games": len(games)})
        cands.sort(key=lambda c: -c["chance"])
        chosen, take = _chooser(cands, max_uses)
        # Two-leg combos across different games first: fewer legs, less of Kalshi's markup.
        take(lambda c: len(c["legs"]) == 2 and not c["same_game"])
        take(lambda c: len(c["legs"]) == 2 and not c["same_game"])
        take(lambda c: len(c["legs"]) == 3 and not c["same_game"])
        while len(chosen) < show and take(lambda c: True):
            pass
        if chosen:
            out[day] = sorted(chosen[:show], key=lambda c: -c["chance"])
    return out


def build_safer(legs, cfg, day_of, skip=None):
    """Steadier combos: every leg very likely, legs from different games, at least
    one leg that isn't already a pick. No edge bar. skip: {day: [combo, ...]}
    already shown, so the same set of legs isn't listed twice. Returns
    {day: [combo, ...]} like build_combos, with break_even in place of max_price."""
    sc = ((cfg.get("combos") or {}).get("build") or {}).get("safer") or {}
    if not sc.get("enabled"):
        return {}
    min_leg = float(sc.get("min_leg_prob", 0.80))
    min_chance = float(sc.get("min_chance", 0.60))
    show = int(sc.get("show", 3))
    pool = int(sc.get("pool", 10))
    max_uses = int(sc.get("max_leg_uses", 1))
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    out = {}
    for day, ls in _by_day(legs, min_leg, day_of).items():
        ls = ls[:pool]
        shown = {frozenset(l["ticker"] for l in c["legs"]) for c in (skip or {}).get(day, [])}
        cands = []
        for n in (2, 3):
            for combo in combinations(ls, n):
                if len({_game(l["ticker"]) for l in combo}) < n:
                    continue
                if not any(l.get("kind") == "sure" for l in combo):
                    continue
                if frozenset(l["ticker"] for l in combo) in shown:
                    continue
                chance, kalshi = 1.0, 1.0
                for leg in combo:
                    chance *= leg["prob"]
                    kalshi *= leg["price"]
                if chance < min_chance:
                    continue
                cands.append({"legs": list(combo), "chance": chance, "kalshi": kalshi,
                              "break_even": max_price(chance, 0, rate), "edge": _edge(chance, kalshi, rate),
                              "same_game": False, "games": n})
        cands.sort(key=lambda c: (-c["chance"], -c["edge"]))
        chosen, take = _chooser(cands, max_uses)
        # The likeliest 2-leg combo, the likeliest 3-leg one, then the best edge left.
        take(lambda c: len(c["legs"]) == 2)
        take(lambda c: len(c["legs"]) == 3)
        best_edge = sorted(cands, key=lambda c: -c["edge"])
        for c in best_edge:
            if len(chosen) >= show:
                break
            take(lambda x, c=c: x is c)
        while len(chosen) < show and take(lambda c: True):
            pass
        if chosen:
            out[day] = chosen
    return out
