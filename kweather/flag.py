"""Prices every range on both sides and decides which are worth showing you.

A pick needs all of these: expected gain per contract after fees at or above
your minimum, enough contracts at that price, a price that isn't a near-sure
thing, and a fresh forecast. Every range is saved either way, flagged or not,
so the log can later show whether the app's percentages come true."""
from .fees import fee_per_contract


def _cents(x):
    return f"{x * 100:.0f}¢"


def pct(x):
    """Percent for people: never shows a flat 0% or 100% for something uncertain."""
    if x is None:
        return ""
    if x >= 0.995:
        return "99%+"
    if x < 0.005:
        return "under 1%"
    return f"{x:.0%}"


def about(x):
    if x >= 0.995:
        return "over 99%"
    if x < 0.005:
        return "less than 1%"
    return f"about {x:.0%}"


def describe(side, city, date_str, label, prob, p_yes, price, fee, ev_cents, ctx):
    app, mkt = ctx.get("app_yes"), ctx.get("market_yes")
    if app is not None and mkt is not None:
        a, k = (app, mkt) if side == "yes" else (1 - app, 1 - mkt)
        s = (f"Forecasts alone give this {about(a)}; Kalshi's prices say {about(k)}. "
             f"Leaning mostly on Kalshi, the app puts it at {about(prob)}, and Kalshi sells "
             f"{side.capitalize()} at {_cents(price)}.")
    elif side == "yes":
        s = (f"Forecasts put {city}'s high on {date_str} at {label} {about(prob)} of the time. "
             f"Kalshi sells Yes at {_cents(price)}.")
    else:
        s = (f"Forecasts give {city}'s high on {date_str} {about(p_yes)} odds of landing at {label}, "
             f"so No should win {about(prob)} of the time. Kalshi sells No at {_cents(price)}.")
    s += f" After the {fee * 100:.1f}¢ fee, that's about {ev_cents:.1f}¢ expected gain per contract."
    extras = []
    summ = ctx.get("summary")
    if summ:
        extras.append(f"Most likely high {summ['most_likely']}°F, likely range "
                      f"{summ['low']} to {summ['high']}°F ({ctx.get('members', 0)} forecast runs)")
    if ctx.get("nbm_high") is not None:
        extras.append(f"NOAA's blend (NBM) {ctx['nbm_high']:.0f}°F")
    if ctx.get("nws_high") is not None:
        extras.append(f"official NWS forecast {ctx['nws_high']:.0f}°F")
    if ctx.get("hrrr_high") is not None:
        extras.append(f"HRRR {ctx['hrrr_high']:.0f}°F")
    if ctx.get("obs_max") is not None:
        extras.append(f"highest reading so far today {ctx['obs_max']:.0f}°F")
    if extras:
        s += " " + "; ".join(extras)[0].upper() + "; ".join(extras)[1:] + "."
    return s


def evaluate(market, p_yes, ctx, picks_cfg, describe_fn=None, min_ev_cents=None, likely=True, no_trust=None):
    """Returns two evaluations (Yes and No) for one market.
    no_trust (0 to 1), when given, pulls the No side's chance part of the way back
    toward Kalshi's price: 1 keeps the app's chance, 0 would be Kalshi's own. Player
    props use it because their No chances ran higher than they won.
    describe_fn(side, prob, price, fee, ev_cents) writes the reason for a pick
    (weather's wording is used when it's not given). min_ev_cents overrides
    the weather bar, for sports and combos.

    flagged=1 is a pick. flagged=2 is a "likely, small gain" bet: one the app
    gives a high chance of winning that still comes out ahead after the fee,
    just by less than the pick bar. Those pay little each and one loss wipes out
    several wins, so they're listed separately (likely=False turns them off,
    for rougher estimates like combos)."""
    stake = int(picks_cfg.get("paper_stake", 10))
    rate = float(picks_cfg.get("fee_rate", 0.07))
    lo = picks_cfg.get("min_price_cents", 3) / 100
    hi = picks_cfg.get("max_price_cents", 97) / 100
    lk = picks_cfg.get("likely") or {}
    likely = likely and bool(lk.get("enabled", True))
    lk_prob = float(lk.get("min_prob", 0.8))
    lk_ev = float(lk.get("min_ev_cents", 1.5))
    lk_hi = float(lk.get("max_price_cents", 97)) / 100
    # Near-certain odds are where a model is least sure of itself, so a likely bet's
    # gain is counted as if its chance were no higher than this.
    lk_cap = float(lk.get("max_trusted_prob", 0.97))
    out = []
    no_ask = market.get("no_ask")
    if no_ask is None and market.get("yes_bid") is not None:
        no_ask = 1 - market["yes_bid"]
    sides = [
        ("yes", p_yes, market.get("yes_ask"), market.get("yes_ask_size")),
        ("no", 1 - p_yes, no_ask, market.get("no_ask_size")),
    ]
    for side, prob, price, size in sides:
        if side == "no" and no_trust is not None and price is not None and 0 < price < 1:
            w = min(max(float(no_trust), 0.0), 1.0)
            prob = price + w * (prob - price)
        ev = {"side": side, "prob": prob, "price": price, "fee": None, "ev_cents": None,
              "contracts_available": size, "flagged": 0, "skip_reason": None, "reason": None}
        if price is None or price <= 0 or price >= 1:
            ev["skip_reason"] = "no one is selling at the moment"
        elif not (lo <= price <= max(hi, lk_hi if likely else hi)):
            ev["skip_reason"] = f"price {_cents(price)} is outside {_cents(lo)} to {_cents(hi)}"
        else:
            fee = fee_per_contract(price, stake, rate)
            ev_c = (prob - price - fee) * 100
            ev["fee"], ev["ev_cents"] = fee, ev_c
            bar = min_ev_cents if min_ev_cents is not None else picks_cfg.get("min_ev_cents", 5)
            lk_ev_c = (min(prob, lk_cap) - price - fee) * 100
            is_likely = (likely and prob >= lk_prob and lk_ev_c >= lk_ev and price <= lk_hi
                         and (ev_c < bar or price > hi))
            if not ctx.get("fresh", True):
                ev["skip_reason"] = ctx.get("stale_reason") or "forecast is out of date"
            elif price > hi and not is_likely:
                ev["skip_reason"] = f"price {_cents(price)} is outside {_cents(lo)} to {_cents(hi)}"
            elif ev_c < bar and not is_likely:
                ev["skip_reason"] = f"expected gain {ev_c:.1f}¢ is under {bar}¢"
            elif size is None or size < picks_cfg.get("min_contracts_available", 20):
                have = "unknown" if size is None else f"{size:.0f}"
                ev["skip_reason"] = f"only {have} contracts available at that price"
            else:
                ev["flagged"] = 2 if is_likely else 1
                if is_likely:
                    ev["ev_cents"] = lk_ev_c  # the cautious gain, as shown and tracked
                ev["reason"] = (describe_fn(side, prob, price, fee, ev_c) if describe_fn else
                                describe(side, ctx["city"], ctx["date_str"], market["label"],
                                         prob, p_yes, price, fee, ev_c, ctx))
        out.append(ev)
    return out
