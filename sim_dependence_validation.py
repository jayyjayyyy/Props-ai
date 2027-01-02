"""Rolling event-blocked validation for shadow game-dependence estimates.

This scores the Gaussian residual diagnostic only. It is not a discrete
same-game-parlay probability score and must not be used to promote live code.
"""
from datetime import datetime, timezone
import math

import sim_dependence


def _dt(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _mean_sd(values):
    xs = [float(x) for x in values if x is not None and math.isfinite(float(x))]
    if len(xs) < 2:
        return None
    mean = sum(xs) / len(xs)
    variance = sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)
    sd = math.sqrt(variance)
    return (mean, sd) if sd > 1e-9 else None


def evaluate_rolling_folds(rows, folds, min_events=30, shrink_k=40.0,
                           min_players=2):
    """Evaluate pairwise residual Gaussian NLL on later, disjoint game blocks.

    Each fold is {"train_end": ISO timestamp, "test_end": ISO timestamp}.
    Training events are strictly before train_end; test events are in
    [train_end, test_end). Every event contributes at most once per
    market/side pair through fit_event_dependence's event aggregation.
    """
    parsed = []
    for fold in folds or ():
        train_end, test_end = _dt(fold.get("train_end")), _dt(fold.get("test_end"))
        if train_end is None or test_end is None or test_end <= train_end:
            raise ValueError("each fold needs valid train_end < test_end")
        parsed.append((train_end, test_end))
    if not parsed:
        raise ValueError("at least one rolling fold is required")

    results = []
    for train_end, test_end in parsed:
        train_rows, test_rows = [], []
        for row in rows or ():
            start = _dt(row.get("event_start")) if isinstance(row, dict) else None
            if start is None:
                continue
            if start < train_end:
                train_rows.append(row)
            elif start < test_end:
                test_rows.append(row)
        train = sim_dependence.fit_event_dependence(
            train_rows, train_end.isoformat(), min_events=min_events,
            shrink_k=shrink_k, min_players=min_players)
        test = sim_dependence.fit_event_dependence(
            test_rows, test_end.isoformat(), min_events=min_events,
            shrink_k=shrink_k, min_players=min_players)
        train_ids = {event for event in train["event_ids"]}
        test_ids = set(test["event_ids"])
        pair_rows = []
        names = sorted(train["columns"])
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                corr_fit = train["correlations"].get((a, b))
                if not corr_fit or corr_fit["n"] < min_events:
                    continue
                stats_a = _mean_sd(train["columns"][a])
                stats_b = _mean_sd(train["columns"][b])
                if not stats_a or not stats_b:
                    continue
                ma, sa = stats_a
                mb, sb = stats_b
                av = dict(zip(train["event_ids"], train["columns"][a]))
                bv = dict(zip(train["event_ids"], train["columns"][b]))
                at = dict(zip(test["event_ids"], test["columns"].get(a, [])))
                bt = dict(zip(test["event_ids"], test["columns"].get(b, [])))
                gains = []
                for event in sorted(test_ids & set(at) & set(bt)):
                    if at[event] is None or bt[event] is None:
                        continue
                    x, y = (at[event] - ma) / sa, (bt[event] - mb) / sb
                    rho = max(-0.85, min(0.85, float(corr_fit["corr"])))
                    denom = max(1e-8, 1.0 - rho * rho)
                    independent = 0.5 * (x * x + y * y)
                    dependent = (0.5 * math.log(denom)
                                 + (x * x - 2.0 * rho * x * y + y * y)
                                 / (2.0 * denom))
                    gains.append(independent - dependent)
                if gains:
                    pair_rows.append({
                        "column_a": a, "column_b": b,
                        "train_events": corr_fit["n"],
                        "test_events": len(gains),
                        "mean_nll_gain": sum(gains) / len(gains),
                        "improved_fraction": sum(g > 0 for g in gains) / len(gains),
                    })
        total = sum(p["test_events"] for p in pair_rows)
        weighted_gain = (sum(p["mean_nll_gain"] * p["test_events"]
                             for p in pair_rows) / total) if total else None
        results.append({
            "train_end": train_end.isoformat(),
            "test_end": test_end.isoformat(),
            "train_games": len(train_ids),
            "test_games": len(test_ids),
            "eligible_pairs": len(pair_rows),
            "pair_event_observations": total,
            "mean_gaussian_nll_gain": weighted_gain,
            "pairs": pair_rows,
        })
    return {
        "folds": results,
        "total_test_games": sum(f["test_games"] for f in results),
        "interpretation": "exploratory Gaussian residual diagnostic only",
        "production_safe": False,
        "limitations": [
            "folds may overlap; do not treat them as independent replications",
            "pair-event observations within a game are correlated",
            "not discrete prop, Brier, log-loss, ROI, or parlay calibration",
        ],
    }
