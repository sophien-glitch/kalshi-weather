"""Likely winners and build-your-own combos.

Likely winners: bets the app gives a high chance of winning (85%+ by default)
where its chance is at least Kalshi's price, so Kalshi isn't overcharging by
the app's numbers. They don't beat Kalshi's price after the fee, so they're no
pick: each pays a little and one loss wipes out many wins. Listed so you can
see the near-sure options, with risk and win per contract.

Your own combos: Kalshi lets you build a combo from any legs. The app builds
2 and 3 leg combos from the legs it likes most this hour (its picks, its
"likely, small gain" bets and the likely winners) and says the chance all of
them win and the most to pay so the combo still clears the bar. Legs from
different games are treated as unrelated, so their chances multiply. Legs from
the same game tend to win or lose together, so that chance is rough.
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
                   AND flagged=0 AND skip_reason IS NULL AND ev_cents IS NOT NULL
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


def max_price(chance, bar_cents, rate=0.07, stake=10):
    """The most to pay for a contract with this chance and still expect bar_cents
    after the fee, in whole cents as dollars. None if even 1¢ doesn't clear it."""
    for c in range(99, 0, -1):
        p = c / 100
        if (chance - p - fee_per_contract(p, stake, rate)) * 100 >= bar_cents:
            return p
    return None


def build_combos(legs, cfg, day_of):
    """legs: rows with ticker, side, prob, price, label, category, city,
    market_date. day_of(market_date) gives the day a leg is about. Returns
    {day: [combo, ...]}, each combo {legs, chance, kalshi, max_price, same_game,
    games}."""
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
    by_day, seen = {}, set()
    for leg in sorted(legs, key=lambda r: -(r["prob"] or 0)):
        if (leg["prob"] or 0) < min_leg or not leg["price"] or not leg["ticker"]:
            continue
        k = (_group(leg["ticker"]), leg["side"])
        if k in seen:
            continue
        seen.add(k)
        by_day.setdefault(day_of(leg["market_date"]), []).append(leg)
    out = {}
    for day, ls in by_day.items():
        ls = ls[:pool]
        cands = []
        for n in (2, 3):
            for combo in combinations(ls, n):
                chance, kalshi = 1.0, 1.0
                for leg in combo:
                    chance *= leg["prob"]
                    kalshi *= leg["price"]
                mp = max_price(chance, bars.get(n, bar), rate)
                if mp is None or mp < 0.10:
                    continue
                games = {_game(leg["ticker"]) for leg in combo}
                cands.append({"legs": list(combo), "chance": chance, "kalshi": kalshi, "max_price": mp,
                              "same_game": len(games) < len(combo), "games": len(games)})
        cands.sort(key=lambda c: -c["chance"])
        chosen = []

        def take(pred):
            for c in cands:
                if c not in chosen and pred(c):
                    chosen.append(c)
                    return

        # Two-leg combos across different games first: fewer legs, less of Kalshi's markup.
        take(lambda c: len(c["legs"]) == 2 and not c["same_game"])
        take(lambda c: len(c["legs"]) == 2 and not c["same_game"])
        take(lambda c: len(c["legs"]) == 3 and not c["same_game"])
        take(lambda c: len(c["legs"]) == 2)
        take(lambda c: True)
        if chosen:
            out[day] = sorted(chosen[:show], key=lambda c: -c["chance"])
    return out
