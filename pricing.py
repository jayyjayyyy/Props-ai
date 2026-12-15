"""Odds math: power de-vig, American/decimal odds, and Kalshi's taker fee.

Kalshi charges a taker fee of 7% of price × (1 − price), rounded up to the next
cent, on top of the contract price. The number that has to beat the model is
the all-in cost of one contract, which is also the break-even probability.
"""
import math


def implied(odds):
    """American odds → implied probability (with the vig still in it)."""
    odds = float(odds)
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def decimal(odds):
    odds = float(odds)
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def fmt_odds(odds):
    odds = int(round(float(odds)))
    return f"+{odds}" if odds > 0 else str(odds)


def devig(prices):
    """Power method: raise both implied probs to the power k that makes them sum to 1.

    Unlike splitting the vig evenly, this takes more of it from the longshot, which is
    where books actually put it.
    """
    raw = [implied(x) for x in prices]
    lo, hi = 0.3, 4.0
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(p ** k for p in raw) > 1:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2
    return [p ** k for p in raw]


FEE_RATE = 0.07


def kalshi_fee(price, contracts=1.0, rate=FEE_RATE):
    """Taker fee in dollars for `contracts` bought at `price` (dollars per contract, 0–1).

    Fee = ceil(rate × contracts × P × (1 − P) to the next cent). One contract at 50¢
    costs 2¢. A price of 0 or 1 has no fee because nothing is at risk.
    """
    price = float(price)
    contracts = float(contracts)
    if price <= 0 or price >= 1 or contracts <= 0:
        return 0.0
    raw = rate * contracts * price * (1.0 - price)
    cents = math.ceil(raw * 100 - 1e-9)
    return cents / 100.0


def cost_per_contract(ask, contracts=1.0, rate=FEE_RATE):
    """Dollars paid per $1 of payout: the ask plus the fee. Also the break-even probability."""
    ask = float(ask)
    contracts = float(contracts or 1.0)
    return ask + kalshi_fee(ask, contracts, rate) / max(contracts, 1e-9)


def beats_ask(model_p, ask, rate=FEE_RATE, contracts=1.0, margin=0.0):
    """True when model probability clears fee-adjusted ask by `margin` probability points.

    Fee rounding is evaluated at the actual contract count when supplied; the
    one-contract default preserves the historical conservative check.
    """
    if model_p is None or ask is None:
        return False
    ask = float(ask)
    if ask <= 0 or ask >= 1:
        return False
    return float(model_p) > cost_per_contract(ask, contracts, rate) + float(margin or 0.0)


def ev_pct(model_p, ask, rate=FEE_RATE, contracts=1.0):
    """Expected value in percent of cost, with fee rounding at `contracts`."""
    if model_p is None or ask is None:
        return None
    ask = float(ask)
    if ask <= 0 or ask >= 1:
        return None
    cost = cost_per_contract(ask, contracts, rate)
    if cost <= 0:
        return None
    return (float(model_p) / cost - 1.0) * 100.0


def contracts_for_stake(stake_dollars, ask):
    """Approximate contracts bought by a dollar stake (at least one)."""
    try:
        ask = float(ask); stake = float(stake_dollars)
    except (TypeError, ValueError):
        return 1.0
    return max(1.0, stake / ask) if ask > 0 and stake > 0 else 1.0


def american_from_prob(p):
    """Fair American odds for a probability. Empty string when p is 0 or 1."""
    p = float(p)
    if not 0 < p < 1:
        return ""
    return f"{round(-100 * p / (1 - p))}" if p >= 0.5 else f"+{round(100 * (1 - p) / p)}"
