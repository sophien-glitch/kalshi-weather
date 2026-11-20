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
