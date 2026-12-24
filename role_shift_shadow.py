"""Leakage-safe walk-forward evaluation of role-shift residual adjustments.

This module is shadow-only. It learns a tiny, capped residual correction from
prior graded games for the same sport/market/role direction, then scores it on
later calendar days. It never writes live probabilities or settings.
"""
import math
from collections import defaultdict
from datetime import datetime, timezone


MIN_TRAIN_GAMES = 50
MIN_TEST_GAMES = 200
SHRINK_GAMES = 100.0
MAX_ADJUSTMENT = 0.03


def _prob(value):
    try:
        p = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(p):
        return None
    if p > 1:
        p /= 100.0
    return p if 0.001 <= p <= 0.999 else None


def _when(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
                else parsed.astimezone(timezone.utc))
    except (TypeError, ValueError):
        return None


def _row(row):
    if not isinstance(row, dict):
        return None
    feature = row.get("role_shift")
    if isinstance(feature, str):
        import json
        try:
            feature = json.loads(feature)
        except (TypeError, ValueError):
            return None
    if not isinstance(feature, dict) or feature.get("eligible") is not True:
        return None
    commence = _when(row.get("commence_time"))
    cutoff = _when(feature.get("feature_cutoff"))
    if commence is None or cutoff is None or cutoff >= commence:
        return None
    direction = str(feature.get("direction") or "").lower()
    if direction not in ("up", "down", "mixed", "none"):
        return None
    result = row.get("outcome")
    if result not in (0, 1, 0.0, 1.0, "0", "1"):
        return None
    base = _prob(row.get("challenger_prob"))
    if base is None:
        return None
    event = str(row.get("event_id") or "")
    if not event:
        return None
    return {
        "sport": str(row.get("league") or row.get("sport") or "Unknown"),
        "market": str(row.get("market") or "Unknown"),
        "direction": direction, "day": commence.date().isoformat(),
        "event": event, "outcome": float(result), "base": base,
        "current": _prob(row.get("current_prob")),
        "market_prob": _prob(row.get("market_prob")),
    }


def _score(rows, field):
    pairs = [(r[field], r["outcome"]) for r in rows
             if r.get(field) is not None]
    if not pairs:
        return {"n": 0, "brier": None, "log_loss": None}
    n = len(pairs)
    brier = sum((p-y) ** 2 for p, y in pairs) / n
    loss = -sum(y * math.log(max(.005, min(.995, p)))
                + (1-y) * math.log(max(.005, min(.995, 1-p)))
                for p, y in pairs) / n
    ece = 0.0
    for bucket in range(10):
        low, high = bucket / 10, (bucket + 1) / 10
        selected = [(p, y) for p, y in pairs
                    if low <= p < high or (bucket == 9 and p == 1)]
        if selected:
            ece += len(selected) / n * abs(
                sum(p for p, _ in selected) / len(selected)
                - sum(y for _, y in selected) / len(selected))
    return {"n": n, "brier": brier, "log_loss": loss, "ece": ece}



def _event_brier_improvement(rows, baseline_field):
    """Paired Brier improvement, averaged once per independent event.

    Positive values mean the adjusted forecast is better. A normal-approximation
    95% lower confidence bound is reported only with at least two events; the
    promotion gate requires that bound to be positive for every comparator.
    """
    by_event = defaultdict(list)
    for row in rows:
        baseline = row.get(baseline_field)
        adjusted = row.get("adjusted")
        if baseline is None or adjusted is None:
            continue
        outcome = row["outcome"]
        by_event[row["event"]].append(
            (baseline - outcome) ** 2 - (adjusted - outcome) ** 2)
    event_deltas = [sum(values) / len(values)
                    for values in by_event.values() if values]
    n = len(event_deltas)
    if not n:
        return {"events": 0, "mean_pp": None, "lower_95_pp": None}
    mean = sum(event_deltas) / n
    if n < 2:
        lower = None
    else:
        variance = sum((value - mean) ** 2 for value in event_deltas) / (n - 1)
        standard_error = math.sqrt(variance / n)
        lower = mean - 1.96 * standard_error
    return {
        "events": n,
        "mean_pp": round(mean * 100, 4),
        "lower_95_pp": round(lower * 100, 4) if lower is not None else None,
    }


def evaluate(rows, *, min_train_games=MIN_TRAIN_GAMES,
             min_test_games=MIN_TEST_GAMES,
             shrink_games=SHRINK_GAMES,
             max_adjustment=MAX_ADJUSTMENT):
    """Expanding-window, whole-day holdout evaluation grouped by sport/market/direction.

    Each test day's adjustment is learned only from earlier calendar days.
    The correction is mean(outcome - base probability), shrunk toward zero
    and capped at +/-3 percentage points. This is a deliberately simple
    challenger feature, not a claim that role changes cause outcomes.
    """
    groups = defaultdict(list)
    rejected = 0
    for raw in rows or ():
        item = _row(raw)
        if item is None:
            rejected += 1
            continue
        key = (item["sport"], item["market"], item["direction"])
        groups[key].append(item)

    reports = []
    total_test = 0
    for (sport, market, direction), items in sorted(groups.items()):
        by_day = defaultdict(list)
        for item in items:
            by_day[item["day"]].append(item)
        train_events = {}
        train_residual_total = 0.0
        scored = []
        adjustments = []
        for day in sorted(by_day):
            day_rows = by_day[day]
            train_games = len(train_events)
            if train_games >= min_train_games:
                residual = train_residual_total / train_games
                shrink = train_games / (train_games + max(1.0, shrink_games))
                adjustment = max(-max_adjustment,
                                 min(max_adjustment, residual * shrink))
                for row in day_rows:
                    scored.append({
                        **row, "adjusted": max(.001, min(.999,
                                                          row["base"] + adjustment))})
                    adjustments.append(adjustment)
            # All events on the same calendar day enter training together,
            # so a later game that day can never train an earlier one.
            # Each event contributes one mean residual regardless of how
            # many alternate prop lines were graded for it.
            day_events = defaultdict(list)
            for row in day_rows:
                day_events[row["event"]].append(row["outcome"] - row["base"])
            for event, residuals in day_events.items():
                event_mean = sum(residuals) / len(residuals)
                previous = train_events.get(event)
                if previous is None:
                    train_events[event] = event_mean
                    train_residual_total += event_mean
                else:
                    train_events[event] = event_mean
                    train_residual_total += event_mean - previous

        if not scored:
            continue
        base_rows = [{"base": r["base"], "outcome": r["outcome"]}
                     for r in scored]
        adjusted_rows = [{"adjusted": r["adjusted"],
                          "outcome": r["outcome"]} for r in scored]
        base = _score(base_rows, "base")
        adjusted = _score(adjusted_rows, "adjusted")
        current = _score(scored, "current")
        market_score = _score(scored, "market_prob")
        test_games = len({r["event"] for r in scored})
        n = len(scored)
        beats_base = (adjusted["brier"] < base["brier"]
                      and adjusted["log_loss"] < base["log_loss"]
                      and adjusted["ece"] <= base["ece"] + 0.01)
        beats_current = (current["n"] == n and adjusted["brier"] < current["brier"]
                         and adjusted["log_loss"] < current["log_loss"]
                         and adjusted["ece"] <= current["ece"] + 0.01)
        beats_market = (market_score["n"] == n
                        and adjusted["brier"] < market_score["brier"]
                        and adjusted["log_loss"] < market_score["log_loss"]
                        and adjusted["ece"] <= market_score["ece"] + 0.01)
        event_brier = {
            "base": _event_brier_improvement(scored, "base"),
            "current": _event_brier_improvement(scored, "current"),
            "market": _event_brier_improvement(scored, "market_prob"),
        }
        statistically_supported = all(
            item["lower_95_pp"] is not None and item["lower_95_pp"] > 0
            for item in event_brier.values())
        meaningful = n >= min_test_games and test_games >= min_test_games
        reports.append({
            "sport": sport, "market": market, "direction": direction,
            "test_rows": n, "test_games": test_games,
            "train_games_min": min_train_games,
            "base_brier": base["brier"], "adjusted_brier": adjusted["brier"],
            "base_log_loss": base["log_loss"],
            "adjusted_log_loss": adjusted["log_loss"],
            "base_ece": base["ece"], "adjusted_ece": adjusted["ece"],
            "current_brier": current["brier"], "current_ece": current["ece"],
            "current_n": current["n"],
            "market_brier": market_score["brier"], "market_ece": market_score["ece"],
            "market_n": market_score["n"],
            "mean_adjustment_pp": (sum(adjustments) / len(adjustments) * 100
                                   if adjustments else 0.0),
            "beats_base": beats_base, "beats_current": beats_current,
            "beats_market": beats_market, "meaningful": meaningful,
            "event_weighted_brier_improvement": event_brier,
            "event_weighted_confidence_pass": statistically_supported,
            "promotion_gate": bool(direction != "none" and meaningful and beats_base
                                   and beats_current and beats_market
                                   and statistically_supported),
        })
        total_test += n

    reports.sort(key=lambda r: (r["promotion_gate"] is False,
                                r["sport"], r["market"], r["direction"]))
    return {
        "version": 1, "groups": reports, "groups_n": len(reports),
        "evaluated_rows": total_test, "eligible_groups": len(groups),
        "rejected_rows": rejected,
        "policy": {
            "minimum_training_games": min_train_games,
            "minimum_test_games": min_test_games,
            "maximum_adjustment_pp": round(max_adjustment * 100, 2),
            "same_day_events_are_held_out_together": True,
            "live_probabilities_changed": False,
        },
    }
