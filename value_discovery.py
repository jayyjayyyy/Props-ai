"""Price-aware discovery of mispriced props and longer-shot value.

Pure presentation/research helper: never changes production probabilities, gates,
rankings, staking, or parlay inputs. Callers must supply a model probability and
an independently calculated no-vig market probability when available.
"""
import math


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _probability(value):
    value = _number(value)
    if value is None:
        return None
    if value > 1:
        value /= 100.0
    return value if 0.001 <= value <= 0.999 else None


def implied_probability(american_odds):
    """Return the break-even probability for valid American odds."""
    odds = _number(american_odds)
    if odds is None or abs(odds) < 100:
        return None
    return (-odds / (-odds + 100.0) if odds < 0
            else 100.0 / (odds + 100.0))


def expected_value_per_unit(model_probability, american_odds):
    """Expected net profit per 1-unit stake, before limits/fees."""
    p = _probability(model_probability)
    odds = _number(american_odds)
    if p is None or odds is None or abs(odds) < 100:
        return None
    profit = odds / 100.0 if odds > 0 else 100.0 / abs(odds)
    return p * profit - (1.0 - p)


def score_candidate(row):
    """Annotate one candidate without inventing missing prices or probabilities.

    market_prob must be no-vig and same-contract. lower_prob, when supplied,
    is a caller-provided conservative probability bound from validated model
    uncertainty; it is never inferred from sample size here.
    """
    if not isinstance(row, dict):
        return None
    model = _probability(row.get("model_prob"))
    market = _probability(row.get("market_prob"))
    odds = _number(row.get("american_odds", row.get("price")))
    if model is None or odds is None or abs(odds) < 100:
        return None
    breakeven = implied_probability(odds)
    ev = expected_value_per_unit(model, odds)
    edge = (model - market) if market is not None else None
    lower = _probability(row.get("lower_prob"))
    conservative_ev = (expected_value_per_unit(lower, odds)
                       if lower is not None else None)
    longshot = odds > 0 and model <= 0.35
    return {
        **row,
        "breakeven_prob": breakeven,
        "edge_pp": edge * 100.0 if edge is not None else None,
        "ev_per_unit": ev,
        "conservative_ev_per_unit": conservative_ev,
        "longshot_value": bool(longshot and ev > 0 and edge is not None and edge > 0),
        "value_positive": bool(ev > 0 and edge is not None and edge > 0),
        "market_comparison_available": market is not None,
    }


def discover_board(rows, probability_fn, market_probability_fn, *,
                   min_ev=0.0, min_edge_pp=0.0, longshot_only=False):
    """Adapt real board rows using the engine's canonical/no-vig helpers.

    The callbacks are deliberately supplied by the caller to avoid a core
    import here. Rows missing a canonical probability, same-contract
    no-vig market anchor, or valid best American price are excluded.
    """
    candidates = []
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        try:
            model = probability_fn(row)
            market = market_probability_fn(row)
        except Exception:
            continue
        odds = row.get("price")
        if model is None or market is None:
            continue
        candidate = dict(row)
        candidate.update(model_prob=model, market_prob=market,
                         american_odds=odds)
        candidates.append(candidate)
    return discover(candidates, min_ev=min_ev, min_edge_pp=min_edge_pp,
                    longshot_only=longshot_only)


def discover(rows, *, min_ev=0.0, min_edge_pp=0.0, longshot_only=False):
    """Return price-valid, market-compared candidates, best EV first.

    Missing no-vig market probabilities remain useful diagnostics but are
    excluded from value rankings. Sorting is stable for equal scores.
    """
    candidates = []
    for index, row in enumerate(rows or ()):
        scored = score_candidate(row)
        if scored is None or scored["edge_pp"] is None:
            continue
        if scored["ev_per_unit"] < min_ev or scored["edge_pp"] < min_edge_pp:
            continue
        if longshot_only and not scored["longshot_value"]:
            continue
        scored["_source_order"] = index
        candidates.append(scored)
    candidates.sort(key=lambda item: (-item["ev_per_unit"],
        -(item["edge_pp"] if item["edge_pp"] is not None else -math.inf),
        item["_source_order"]))
    for item in candidates:
        item.pop("_source_order", None)
    return candidates
