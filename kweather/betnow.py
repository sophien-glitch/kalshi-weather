"""Dec 28 (her 4-part plan, typed yes Dec 28): strict Bet now.

- One frozen rule set until Jan 17, 2027 (picks.rule_set). Every pick first saved from go-live on
  carries that ID; it's written only when the pick is first saved and never changed after.
- Bet now is real-money picks only: a pick shows there only when it gains at least
  picks.betnow.min_gain_cents (1.1c) a share after Kalshi's fee at Kalshi's price. Small picks
  (the thin-day "smaller" tier) never show there. They go to Watchlist / Practice, a closed
  section on Game day kept apart from her real bets, counts and totals.
- Each Bet now card shows a Max price: the most to pay and still gain the bar after the fee, with
  the app's chance capped at 97% as for likely picks, and never past the 93c-with-fee line that
  makes a pick practice only (so 92c at most).
Read-only: nothing here places, changes or cancels an order.
"""
from .fees import fee_per_contract

WATCH = "Watchlist / Practice"


def settings(cfg):
    return (((cfg or {}).get("picks") or {}).get("betnow")) or {}


def rule_set(cfg):
    """The rule-set ID new picks are saved with, or None."""
    v = ((cfg or {}).get("picks") or {}).get("rule_set")
    return str(v) if v else None


def strict(cfg):
    return bool(settings(cfg).get("watchlist"))


def bar_cents(cfg):
    return float(settings(cfg).get("min_gain_cents", 1.1))


def top_prob(cfg):
    return float((((cfg or {}).get("picks") or {}).get("likely") or {}).get("max_trusted_prob", 0.97))


def entry_cap_cents(cfg):
    """The highest whole-cent price that stays under the practice-only line (93c with the fee)."""
    po = (((cfg or {}).get("picks") or {}).get("practice_only")) or {}
    cut = po.get("max_entry_cents")
    if cut is None:
        return 99
    for c in range(99, 0, -1):
        if (c / 100 + fee_per_contract(c / 100, 10)) * 100 < float(cut) - 1e-9:
            return c
    return 1


def max_price_cents(prob, cfg):
    """Max price to pay, in whole cents, or None when even 1c doesn't clear the bar."""
    if prob is None:
        return None
    from .builds import max_price
    p = max_price(min(float(prob), top_prob(cfg)), bar_cents(cfg))
    if p is None:
        return None
    return min(int(round(p * 100)), entry_cap_cents(cfg))


def gain_cents(prob, price, cfg):
    """Expected gain a share after Kalshi's fee (10-share order, as on the card), in cents."""
    return (min(float(prob), top_prob(cfg)) - float(price) - fee_per_contract(float(price), 10)) * 100


def _get(row, key):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def tagged(row, cfg=None):
    return bool(_get(row, "rule_set"))


def is_small(row):
    return _get(row, "tier") == "smaller"


def watch(row, cfg):
    """True for a tagged pick that the strict Bet now keeps off and Watchlist / Practice follows:
    a small pick, or one under the bar at its own price."""
    if not strict(cfg) or not tagged(row):
        return False
    if _get(row, "category") not in ("props", "sports", "combo"):
        return False   # weather and other practice-only categories keep their own rows
    if is_small(row):
        return True
    prob, price = _get(row, "prob"), _get(row, "price")
    if prob is None or price is None:
        return False
    return gain_cents(prob, price, cfg) < bar_cents(cfg) - 1e-9


def off_bet_now(row, cfg):
    """For the page: true for any open pick, tagged or saved before go-live, that the strict Bet
    now keeps off (a small pick). Record goes by the tag (watch), so past totals don't move."""
    return strict(cfg) and is_small(row) and _get(row, "category") in ("props", "sports", "combo")
