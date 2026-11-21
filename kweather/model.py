"""Turns forecast highs into a probability for every temperature range.

1. Every ensemble member's forecast high is one plausible outcome (100+ of them).
2. Each is shifted by the city's bias setting, then spread a little either side,
   because ensembles tend to be more confident than reality.
3. Climate reports use whole degrees, so the chance of each whole degree is
   added up, then summed over the degrees each range covers.
4. On the day itself, the final high can't end below the highest reading so
   far, so lower degrees are dropped and the rest scaled back up to 100%.
"""
import math


def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def member_pmf(highs, spread_f=1.5, bias_f=0.0):
    """{whole degree: probability} from member highs."""
    highs = [h + bias_f for h in highs if h is not None]
    if not highs:
        return {}
    spread_f = max(spread_f, 0.01)
    lo = int(math.floor(min(highs) - 5 * spread_f)) - 1
    hi = int(math.ceil(max(highs) + 5 * spread_f)) + 1
    pmf = {}
    n = len(highs)
    for k in range(lo, hi + 1):
        p = 0.0
        for h in highs:
            p += _norm_cdf((k + 0.5 - h) / spread_f) - _norm_cdf((k - 0.5 - h) / spread_f)
        pmf[k] = p / n
    total = sum(pmf.values())
    return {k: v / total for k, v in pmf.items() if v > 1e-9}


def apply_floor(pmf, floor_f):
    """Drop degrees below what has already been observed today."""
    if floor_f is None or not pmf:
        return pmf
    kept = {k: v for k, v in pmf.items() if k >= floor_f}
    total = sum(kept.values())
    if total <= 0:
        return {int(floor_f): 1.0}
    return {k: v / total for k, v in kept.items()}


def yes_wins(value, strike_type, floor, cap):
    """Does a final high of `value` settle this range Yes? "Between" includes
    both ends; "greater" and "less" are strict, per Kalshi's rules."""
    if strike_type == "between":
        return floor <= value <= cap
    if strike_type == "greater":
        return value > floor
    if strike_type == "greater_or_equal":
        return value >= floor
    if strike_type == "less":
        return value < cap
    if strike_type == "less_or_equal":
        return value <= cap
    raise ValueError(f"unsupported strike type {strike_type!r}")


def range_prob(pmf, strike_type, floor, cap):
    return sum(p for k, p in pmf.items() if yes_wins(k, strike_type, floor, cap))


def pmf_summary(pmf):
    """Most likely degree and a rough 80% range, for plain-English reasons."""
    if not pmf:
        return None
    ks = sorted(pmf)
    cum, lo, hi = 0.0, None, None
    for k in ks:
        cum += pmf[k]
        if lo is None and cum >= 0.10:
            lo = k
        if hi is None and cum >= 0.90:
            hi = k
    mode = max(pmf, key=pmf.get)
    return {"most_likely": mode, "low": lo, "high": hi}


_NUM = r"(-?\d+(?:\.\d+)?)"


def label_range(label):
    """Reads the whole-degree range a Yes covers from Kalshi's own label,
    e.g. "56° to 57°" -> (56, 57), "61° or above" -> (61, None),
    "52° or below" -> (None, 52). None if the label isn't one of these."""
    import re
    s = (label or "").lower().replace("º", "°").replace("–", "-").replace("—", "-")
    m = re.search(_NUM + r"\s*°?\s*(?:to|-)\s*" + _NUM, s)
    if m:
        return (math.ceil(float(m.group(1))), math.floor(float(m.group(2))))
    m = re.search(_NUM + r"\s*°?\s*(?:or above|or higher|or more|\+)", s)
    if m:
        return (math.ceil(float(m.group(1))), None)
    m = re.search(_NUM + r"\s*°?\s*(?:or below|or lower|or less)", s)
    if m:
        return (None, math.floor(float(m.group(1))))
    m = re.search(r">\s*" + _NUM, s)
    if m:
        return (math.floor(float(m.group(1))) + 1, None)
    m = re.search(r"<\s*" + _NUM, s)
    if m:
        return (None, math.ceil(float(m.group(1))) - 1)
    return None


def strike_range(strike_type, floor, cap):
    """The same whole-degree range, worked out from the strike fields."""
    if strike_type == "between":
        return (math.ceil(floor), math.floor(cap))
    if strike_type == "greater":
        return (math.floor(floor) + 1, None)
    if strike_type == "greater_or_equal":
        return (math.ceil(floor), None)
    if strike_type == "less":
        return (None, math.ceil(cap) - 1)
    if strike_type == "less_or_equal":
        return (None, math.floor(cap))
    return None


def yes_range(market):
    """Returns ((lo, hi), note). The label is what Kalshi shows people, so it
    wins; the strike fields are the fallback. A note means the two disagree."""
    from_label = label_range(market.get("label"))
    try:
        from_strikes = strike_range(market.get("strike_type"), market.get("floor"), market.get("cap"))
    except TypeError:
        from_strikes = None
    note = None
    if from_label and from_strikes and from_label != from_strikes:
        note = (f"{market.get('ticker')}: label '{market.get('label')}' reads as {from_label} "
                f"but strike fields read as {from_strikes}; using the label")
    return (from_label or from_strikes), note


def prob_in(pmf, rng):
    lo, hi = rng
    return sum(p for k, p in pmf.items()
               if (lo is None or k >= lo) and (hi is None or k <= hi))


# ---------- v2: anchored on NOAA's best guesses, fatter tails, blended with Kalshi ----------

def anchor_high(sources, weights):
    """Weighted average of the forecasts that are available.
    sources: {name: high_f or None}; weights: {name: weight}. None if nothing to go on."""
    num = den = 0.0
    for name, w in weights.items():
        v = sources.get(name)
        if v is None or not w:
            continue
        num += w * v
        den += w
    return num / den if den else None


def anchored_pmf(highs, anchor=None, spread_f=1.5, min_sd_f=0.0, tail_weight=0.0, tail_scale=2.5,
                 bias_f=0.0):
    """Like member_pmf, but:
    - the members are slid as a group so their average sits on `anchor` (the
      ensembles keep their shape, NOAA's blend decides the middle);
    - the total spread is never smaller than `min_sd_f`, because forecasts
      are more confident than they've earned;
    - a `tail_weight` share of every member is spread `tail_scale` times wider,
      so a 3-4°F miss is not treated as nearly impossible."""
    highs = [h for h in highs if h is not None]
    if not highs:
        if anchor is None:
            return {}
        highs = [anchor]
    mean = sum(highs) / len(highs)
    shift = (anchor - mean) if anchor is not None else 0.0
    var = sum((h - mean) ** 2 for h in highs) / len(highs)
    s = max(spread_f, math.sqrt(max(min_sd_f ** 2 - var, 0.0)), 0.01)
    moved = [h + shift + bias_f for h in highs]
    core = member_pmf(moved, s)
    if tail_weight <= 0:
        return core
    tail = member_pmf(moved, s * tail_scale)
    out = {}
    for k in set(core) | set(tail):
        out[k] = (1 - tail_weight) * core.get(k, 0.0) + tail_weight * tail.get(k, 0.0)
    total = sum(out.values())
    return {k: v / total for k, v in out.items()}


def market_mid(m):
    """Kalshi's own chance for one range: the middle of the Yes bid and ask."""
    bid, ask = m.get("yes_bid"), m.get("yes_ask")
    if bid is not None and ask is not None and 0 < ask <= 1:
        return (bid + ask) / 2
    if ask is not None and 0 < ask < 1:
        return ask / 2  # nobody bidding: somewhere between nothing and the ask
    if bid is not None and 0 < bid < 1:
        return bid
    return None


def market_probs(markets):
    """Kalshi's chance for every range of one day, scaled so they add to 100%.
    Returns {ticker: prob}, or {} if fewer than half the ranges have prices."""
    mids = {m["ticker"]: market_mid(m) for m in markets}
    have = {t: v for t, v in mids.items() if v is not None}
    if not have or len(have) * 2 < len(markets):
        return {}
    total = sum(have.values())
    if total <= 0:
        return {}
    return {t: v / total for t, v in have.items()}


def blend(app_p, mkt_p, app_weight):
    """The chance the app uses: mostly Kalshi's, nudged by the app's own."""
    if mkt_p is None:
        return app_p
    return app_weight * app_p + (1 - app_weight) * mkt_p


def decided_by_reading(rng, obs_max, margin=1.5):
    """Has today's measured high already settled this range? The final high can
    only be at or above what's been measured, so a range that tops out below it
    can't win, and an "X or above" range it has passed can't lose. margin allows
    for rounding and for readings converted from Celsius.
    Returns "no" (Yes can't win), "yes" (Yes has won) or None."""
    if obs_max is None or rng is None:
        return None
    lo, hi = rng
    if hi is not None and obs_max >= hi + 0.5 + margin:
        return "no"
    if hi is None and lo is not None and obs_max >= lo + margin:
        return "yes"
    return None


def min_spread(cfg_spread, days_ahead, local_hour):
    """How unsure to be, at least: wider the day before, narrower as the day goes on."""
    if days_ahead >= 1:
        return float(cfg_spread.get("day_before", 2.8))
    if local_hour < 11:
        return float(cfg_spread.get("morning_of", 2.2))
    if local_hour < 15:
        return float(cfg_spread.get("afternoon_of", 1.6))
    return float(cfg_spread.get("late_day", 1.0))
