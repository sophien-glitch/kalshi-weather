"""Kalshi's taker fee: 0.07 x contracts x P x (1 - P), rounded up to the next cent,
where P is the price in dollars. Check Kalshi's fee schedule if this ever looks off."""
import math


def taker_fee_total(price, contracts, rate=0.07):
    raw = rate * contracts * price * (1 - price)
    return math.ceil(round(raw * 100, 6)) / 100


def fee_per_contract(price, contracts, rate=0.07):
    contracts = max(1, int(contracts))
    return taker_fee_total(price, contracts, rate) / contracts


def break_even_sell(paid, contracts, fees_paid=None, rate=0.07):
    """The lowest price (in whole cents, as dollars) you can sell at and still
    come out ahead after Kalshi's fees on both the buy and the sell. fees_paid is
    what the buy actually cost in fees (a resting limit order can be free); when
    it isn't known, the taker fee is assumed. None if even 99c doesn't cover it."""
    if paid is None or not contracts:
        return None
    n = max(1, int(round(contracts))) if contracts >= 1 else contracts
    cost = paid * contracts + (taker_fee_total(paid, n, rate) if fees_paid is None else fees_paid)
    for c in range(1, 100):
        s = c / 100
        if s * contracts - taker_fee_total(s, n, rate) >= cost - 1e-9:
            return s
    return None
