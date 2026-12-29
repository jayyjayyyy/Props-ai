"""Odds math: power de-vig, American/decimal odds, and Kalshi's taker fee.

Kalshi charges a taker fee of 7% of price × (1 − price), rounded up to the next
cent, on top of the contract price. The number that has to beat the model is
the all-in cost of one contract, which is also the break-even probability.

This module is also the leaf home of canonical_prob: the ONE shipped
probability every consumer (gates, Kelly, parlays, watchlist, grading,
learning) reads. It lives here so no consumer needs its own copy that can
drift from the others.
"""
import functools
import math
from datetime import datetime, timezone


def _finite(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def instant(value):
    """ISO timestamp -> aware datetime, or None. Naive stamps are read as
    UTC (how the app writes them); offsets are honoured, so comparing two
    instants never depends on which timezone spelling a feed used.
    String comparison misordered mixed offsets: a board pulled 15:30-05:00
    (20:30Z, post-tip) sorted BEFORE a 20:00Z commence and leaked into
    learning, while a 19:30Z pre-tip pull sorted after a 15:00-05:00
    commence and was wrongly excluded."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def post_tip(pulled, start):
    """True only when both stamps parse and the pull was at/after tip.
    Missing/unparseable stamps keep the old behaviour (row stays usable;
    unstamped rows are counted separately where that matters)."""
    a, b = instant(pulled), instant(start)
    return a is not None and b is not None and a >= b


def time_key(value):
    """Sort key ordering timestamps by instant across offset spellings;
    unparseable/missing sorts first, matching the old empty-string order."""
    dt = instant(value)
    return dt.timestamp() if dt is not None else float("-inf")


def valid_american(odds):
    """True for a real American price: finite and |odds| >= 100. A feed
    glitch like -50 or NaN must never be crowned the best price."""
    v = _finite(odds)
    return v is not None and abs(v) >= 100


def implied(odds):
    """American odds → implied probability (with the vig still in it).
    Invalid prices return NaN so comparisons fail closed instead of
    pricing a glitch as a huge edge."""
    if not valid_american(odds):
        return float("nan")
    odds = float(odds)
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def decimal(odds):
    if not valid_american(odds):
        return float("nan")
    odds = float(odds)
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def fmt_odds(odds):
    v = _finite(odds)
    if v is None:
        return ""
    odds = int(round(v))
    return f"+{odds}" if odds > 0 else str(odds)


def devig(prices):
    """Fair chances for one market's prices (see _devig). A board asks for the
    same few hundred price pairs thousands of times, so answers are kept."""
    prices = tuple(prices)
    try:
        return list(_devig(prices))
    except TypeError:            # an unhashable junk price
        return list(_devig.__wrapped__(prices))


@functools.lru_cache(maxsize=8192)
def _devig(prices):
    """Power method: raise both implied probs to the power k that makes them sum to 1.

    Unlike splitting the vig evenly, this takes more of it from the longshot, which is
    where books actually put it. Markets whose raw implied sum is at or under
    1 (an arb, a stale or one-sided quote) or so extreme the power bracket
    can't normalize them fall back to proportional normalization, so the
    fair probs always sum to 1. Invalid prices de-vig to NaN, never to a
    usable-looking number.
    """
    raw = [implied(x) for x in prices]
    # One price cannot be de-vigged: proportional normalization would call
    # a lone -110 a 100% fair chance. Fail closed with NaN instead.
    if len(raw) < 2 or any(not math.isfinite(p) or p <= 0 for p in raw):
        return [float("nan")] * len(raw)
    total = sum(raw)
    if total <= 1.0:
        return [p / total for p in raw]
    lo, hi = 0.3, 4.0
    if sum(p ** hi for p in raw) > 1:
        return [p / total for p in raw]  # bracket can't reach; normalize
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(p ** k for p in raw) > 1:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2
    out = [p ** k for p in raw]
    s = sum(out)
    return [p / s for p in out] if s > 0 else out


# Field scales are decided by NAME, not magnitude: p_cal/p_canonical are
# fractions, prob_canonical/true_prob/prob/model.prob are percents. The old
# magnitude guess turned an invalid 150% into 1.5% and let p_cal=1 read as
# 100% in one consumer and fall through in another.
_FRACTION_FIELDS = ("p_cal", "p_canonical")
_PERCENT_FIELDS = ("prob_canonical", "true_prob")


def _prob_field(r, bp, key, percent):
    for src in (r, bp):
        if not isinstance(src, dict):
            continue
        v = _finite(src.get(key) if key in src else src.get("_meta_" + key))
        if v is None:
            continue
        v = v / 100.0 if percent else v
        if 0 < v < 1:
            return v
    return None


# Saved (DB) rows store `prob` as a FRACTION (core._pick_payload /
# grade_boards: round(canonical, 4)); board rows store it as a PERCENT.
# A bare {prob: 0.62} is therefore ambiguous -- 62% saved or a 0.62% board
# longshot -- so the scale is decided by row SHAPE, never magnitude:
# DB rows carry pick_key/commence_time/created_at, a model_prob fraction
# column, _meta_ keys inside book_probs, or a p_cal/p_canonical column
# (board rows carry those too, but only alongside a percent prob >= 1 in
# practice and valid mirrors that win above; a board row whose mirrors are
# all invalid and whose prob is under 1% is the one casualty, and it
# reads as the saved fraction instead of 0.00x). The validation boundary
# (core.validation_rows) also renames prob -> prob_db, which is read as a
# fraction unconditionally, so graded rows never depend on shape at all.
_DB_MARKERS = ("pick_key", "commence_time", "created_at", "model_prob",
               "p_cal", "p_canonical")


def _is_db_row(r, bp):
    if any(k in r for k in _DB_MARKERS):
        return True
    return any(str(k).startswith("_meta_") for k in bp)


def canonical_prob(r):
    """The one shipped probability (0-1) for PLAY, Kelly, edge, parlays,
    watchlist and learning, or None. p_cal is the source; the mirrors
    follow; saved rows carry it in book_probs _meta_ keys. NaN/garbage and
    out-of-range values fall through to the next field instead of being
    rescaled into a plausible-looking number. `prob` is a percent on board
    rows and a fraction on saved rows (see _DB_MARKERS); prob_db (the
    validation boundary's rename) and model_prob are always fractions."""
    if not isinstance(r, dict):
        return None
    bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
    for k in _FRACTION_FIELDS:
        v = _prob_field(r, bp, k, percent=False)
        if v is not None:
            return v
    for k in _PERCENT_FIELDS:
        v = _prob_field(r, bp, k, percent=True)
        if v is not None:
            return v
    v = _finite(r.get("prob_db"))
    if v is not None and 0 < v < 1:
        return v
    v = _finite(r.get("prob"))
    if v is not None and 0 < v < 1 and _is_db_row(r, bp):
        return v
    # A board row's own `prob` (percent) is the shipped number: for
    # model-only rows core drops the canonical mirrors but still updates
    # prob and EV. Reading the raw stats model first returned its unblended
    # number (92% on a row whose prob and EV say 62.6%), so Kelly, parlays
    # and the watchlist disagreed with the card. The raw model is only a
    # last resort for rows with no prob at all.
    if v is not None and 0 < v < 100 and not _is_db_row(r, bp):
        return v / 100.0
    m = _finite((r.get("model") or {}).get("prob")) \
        if isinstance(r.get("model"), dict) else None
    if m is not None and 0 < m < 100:
        return m / 100.0
    if v is not None and 0 < v < 100:
        return v / 100.0
    v = _finite(r.get("model_prob"))
    return v if v is not None and 0 < v < 1 else None


FEE_RATE = 0.07


def kalshi_fee(price, contracts=1.0, rate=FEE_RATE):
    """Taker fee in dollars for `contracts` bought at `price` (dollars per contract, 0–1).

    Fee = ceil(rate × contracts × P × (1 − P) to the next cent). One contract at 50¢
    costs 2¢. A price of 0 or 1 has no fee because nothing is at risk.
    """
    price = _finite(price)
    contracts = _finite(contracts)
    rate = _finite(rate)
    if price is None or contracts is None or price <= 0 or price >= 1 or contracts <= 0:
        return 0.0
    if rate is None or rate < 0 or rate > 1:
        # A corrupted fee rate (NaN crashed ceil; negative paid the buyer;
        # 7 instead of 0.07 inflated the fee 100x) must fail closed, not
        # silently price as a zero fee.
        return float("nan")
    raw = rate * contracts * price * (1.0 - price)
    cents = math.ceil(raw * 100 - 1e-9)
    return cents / 100.0


def cost_per_contract(ask, contracts=1.0, rate=FEE_RATE):
    """Dollars paid per $1 of payout: the ask plus the fee. Also the break-even probability.
    A non-finite ask costs NaN, so every comparison against it fails closed."""
    ask = _finite(ask)
    contracts = _finite(contracts)
    if ask is None or ask <= 0 or ask >= 1 or contracts is None or contracts <= 0:
        return float("nan")
    return ask + kalshi_fee(ask, contracts, rate) / contracts


def beats_ask(model_p, ask, rate=FEE_RATE, contracts=1.0, margin=0.0):
    """True when model probability clears fee-adjusted ask by `margin` probability points.

    Fee rounding is evaluated at the actual contract count when supplied; the
    one-contract default preserves the historical conservative check.
    """
    model_p, ask = _finite(model_p), _finite(ask)
    margin = _finite(margin)
    if (model_p is None or not 0 < model_p < 1 or ask is None
            or ask <= 0 or ask >= 1 or margin is None or margin < 0):
        return False
    return model_p > cost_per_contract(ask, contracts, rate) + margin


def ev_pct(model_p, ask, rate=FEE_RATE, contracts=1.0):
    """Expected value in percent of cost, with fee rounding at `contracts`."""
    model_p, ask = _finite(model_p), _finite(ask)
    if model_p is None or not 0 < model_p < 1 or ask is None or ask <= 0 or ask >= 1:
        return None
    cost = cost_per_contract(ask, contracts, rate)
    if not math.isfinite(cost) or cost <= 0:
        return None
    return (model_p / cost - 1.0) * 100.0


def contracts_for_stake(stake_dollars, ask):
    """Approximate contracts bought by a dollar stake (at least one)."""
    ask, stake = _finite(ask), _finite(stake_dollars)
    if ask is None or stake is None or not 0 < ask < 1 or stake <= 0:
        return 1.0
    return max(1.0, stake / ask)


# Maker fee is 0.0175 on series that charge makers (quadratic_with_maker_fees).
# Combo maker series use 0.035. Plain quadratic series charge makers nothing.
# If the series fee_type is unknown, makers fall back to the taker formula so a
# missing fee never prices a resting order as free.
MAKER_FEE_RATE = 0.0175
COMBO_MAKER_FEE_RATE = 0.035
TICK = 0.01


def _fee_multiplier(value):
    v = _finite(value)
    if v is None or v < 0 or v > 10:
        return None
    return v


def series_fee_rates(fee_type=None, fee_multiplier=None):
    """(taker_rate, maker_rate, known) for a Kalshi series.

    known is False when fee_type is missing: taker stays at the historical
    7% formula and maker uses that same taker rate instead of assuming free.
    fee_multiplier scales both rates (1 is the default; 0 means no fee).
    """
    kind = str(fee_type or "").strip().lower()
    mult = _fee_multiplier(fee_multiplier)
    if not kind:
        taker = FEE_RATE if fee_multiplier is None or mult is None else FEE_RATE * mult
        return taker, taker, False
    if mult is None:
        mult = 1.0
    taker = FEE_RATE * mult
    if kind == "quadratic":
        maker = 0.0
    elif kind == "quadratic_with_maker_fees":
        maker = MAKER_FEE_RATE * mult
    elif kind == "quadratic_with_combo_maker_fees":
        maker = COMBO_MAKER_FEE_RATE * mult
    elif kind == "flat":
        maker = taker
    else:
        maker = taker
        return taker, maker, False
    return taker, maker, True


def kalshi_maker_fee(price, contracts=1.0, rate=MAKER_FEE_RATE):
    """Maker fee in dollars. Same rounding as the taker fee. Rate 0 is free."""
    rate = _finite(rate)
    if rate is None:
        return float("nan")
    if rate == 0:
        price = _finite(price)
        contracts = _finite(contracts)
        if price is None or contracts is None or price <= 0 or price >= 1 or contracts <= 0:
            return 0.0
        return 0.0
    return kalshi_fee(price, contracts, rate)


def _edge_pts(model_p, price, contracts, rate):
    model_p = _finite(model_p)
    if model_p is None or not 0 < model_p < 1:
        return None
    cost = cost_per_contract(price, contracts, rate)
    if not math.isfinite(cost):
        return None
    return (model_p - cost) * 100.0


def _max_bid_for_edge(model_p, ask, maker_rate, min_edge, contracts):
    """Highest whole-cent bid strictly below `ask` that still clears min_edge."""
    ask = _finite(ask)
    min_edge = _finite(min_edge) or 0.0
    if ask is None or not 0 < ask < 1:
        return None
    cap_cents = int(math.floor(ask * 100 - 1e-9)) - 1
    best = None
    for cents in range(1, max(1, cap_cents) + 1):
        price = cents / 100.0
        if price >= ask:
            break
        edge = _edge_pts(model_p, price, contracts, maker_rate)
        if edge is None:
            continue
        if edge + 1e-9 >= min_edge * 100.0:
            best = price
    return best


def kalshi_entry_plan(ask, bid=None, model_p=None, fee_type=None, fee_multiplier=None,
                      min_edge=0.0, contracts=1.0):
    """Buy-now (taker) vs post-limit (maker) prices, fees, and net EV/edge.

    Suggested maker bid is 1¢ above the best bid, or the highest bid that still
    clears `min_edge`, whichever is more aggressive, capped 1¢ below the ask.
    Passive fills are not guaranteed.
    """
    ask = _finite(ask)
    bid = _finite(bid)
    contracts = _finite(contracts) or 1.0
    min_edge = _finite(min_edge) or 0.0
    taker_rate, maker_rate, known = series_fee_rates(fee_type, fee_multiplier)
    if ask is None or not 0 < ask < 1:
        return None
    taker_fee = kalshi_fee(ask, contracts, taker_rate)
    taker_cost = cost_per_contract(ask, contracts, taker_rate)
    taker_ev = ev_pct(model_p, ask, taker_rate, contracts) if model_p is not None else None
    taker_edge = _edge_pts(model_p, ask, contracts, taker_rate)
    suggested = None
    if bid is not None and 0 < bid < 1:
        suggested = min(ask - TICK, round(bid + TICK, 2))
    edge_bid = _max_bid_for_edge(model_p, ask, maker_rate, min_edge, contracts)
    if edge_bid is not None:
        suggested = edge_bid if suggested is None else max(suggested, edge_bid)
    if suggested is None:
        suggested = max(TICK, round(ask - TICK, 2))
    suggested = min(suggested, round(ask - TICK, 2))
    if suggested < TICK or suggested >= ask:
        suggested = None
    maker_fee = maker_cost = maker_ev = maker_edge = None
    if suggested is not None:
        maker_fee = kalshi_maker_fee(suggested, contracts, maker_rate)
        maker_cost = suggested + (maker_fee / contracts if contracts else maker_fee)
        maker_ev = None
        mp = _finite(model_p)
        if mp is not None and 0 < mp < 1 and math.isfinite(maker_cost) and maker_cost > 0:
            maker_ev = (mp / maker_cost - 1.0) * 100.0
        maker_edge = None if mp is None else (mp - maker_cost) * 100.0
    return {
        "taker_rate": taker_rate,
        "maker_rate": maker_rate,
        "fee_known": known,
        "buy_now": {
            "price": ask,
            "cents": int(round(ask * 100)),
            "fee": taker_fee,
            "cost": taker_cost,
            "ev": None if taker_ev is None else round(taker_ev, 1),
            "edge": None if taker_edge is None else round(taker_edge, 1),
            "role": "taker",
        },
        "post_limit": {
            "price": suggested,
            "cents": None if suggested is None else int(round(suggested * 100)),
            "fee": maker_fee,
            "cost": maker_cost,
            "ev": None if maker_ev is None else round(maker_ev, 1),
            "edge": None if maker_edge is None else round(maker_edge, 1),
            "role": "maker",
            "note": "Passive fills aren't guaranteed.",
        },
    }


