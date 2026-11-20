"""Kalshi's taker fee: 0.07 x contracts x P x (1 - P), rounded up to the next cent,
where P is the price in dollars. Check Kalshi's fee schedule if this ever looks off."""
import math


def taker_fee_total(price, contracts, rate=0.07):
    raw = rate * contracts * price * (1 - price)
    return math.ceil(round(raw * 100, 6)) / 100


def fee_per_contract(price, contracts, rate=0.07):
    contracts = max(1, int(contracts))
    return taker_fee_total(price, contracts, rate) / contracts
