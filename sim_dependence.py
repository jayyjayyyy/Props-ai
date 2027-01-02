"""Shadow-only estimators for learning dependence between player-stat residuals.

Inputs must be point-in-time, out-of-sample residual pairs from the same games.
This module deliberately does not fetch data or alter production simulation.
"""
import math


def fit_residual_correlation(pairs, prior=0.0, shrink_k=40.0,
                             min_pairs=30, max_abs=0.85):
    """Estimate a conservative Pearson residual correlation.

    The estimate is shrunk in Fisher-z space toward a supplied prior.  The
    effective weight is (n-3)/(n-3+shrink_k), reflecting the approximate
    information in a sample correlation.  Below min_pairs, or with a
    degenerate series, the prior is returned unchanged.

    Returns corr, raw_corr, n, weight, source.  Residuals should already have
    had their point-in-time conditional means removed; do not correlate raw
    player totals with different scales or mix future observations.
    """
    try:
        prior = float(prior)
        shrink_k = max(float(shrink_k), 0.0)
        max_abs = min(max(float(max_abs), 0.0), 0.999)
        min_pairs = max(int(min_pairs), 4)
    except (TypeError, ValueError, OverflowError):
        prior, shrink_k, max_abs, min_pairs = 0.0, 40.0, 0.85, 30
    if not math.isfinite(prior):
        prior = 0.0
    prior = min(max(prior, -max_abs), max_abs)
    xs, ys = [], []
    for pair in pairs or ():
        try:
            x, y = float(pair[0]), float(pair[1])
        except (TypeError, ValueError, IndexError, OverflowError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            xs.append(x)
            ys.append(y)
    n = len(xs)
    base = {"corr": prior, "raw_corr": None, "n": n, "weight": 0.0,
            "source": "prior"}
    if n < min_pairs:
        return base
    mx, my = sum(xs) / n, sum(ys) / n
    dx, dy = [x - mx for x in xs], [y - my for y in ys]
    vx, vy = sum(x * x for x in dx), sum(y * y for y in dy)
    if vx <= 1e-12 or vy <= 1e-12:
        return base
    raw = sum(x * y for x, y in zip(dx, dy)) / math.sqrt(vx * vy)
    raw = min(max(raw, -max_abs), max_abs)
    weight = (n - 3.0) / (n - 3.0 + shrink_k) if n > 3 else 0.0
    z_raw = math.atanh(raw)
    z_prior = math.atanh(prior)
    corr = math.tanh(weight * z_raw + (1.0 - weight) * z_prior)
    return {"corr": corr, "raw_corr": raw, "n": n, "weight": weight,
            "source": "sample+prior" if prior else "sample"}


def fit_correlation_matrix(residual_columns, prior=0.0, shrink_k=40.0,
                           min_pairs=30, max_abs=0.85):
    """Fit every pair of named residual columns on their shared finite rows.

    Each column is a sequence aligned by game/event. Missing or non-finite
    values are omitted pairwise. Returns a mapping keyed by (name_a, name_b).
    """
    names = list(residual_columns or {})
    out = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            av, bv = residual_columns[a], residual_columns[b]
            pairs = []
            for x, y in zip(av, bv):
                try:
                    fx, fy = float(x), float(y)
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(fx) and math.isfinite(fy):
                    pairs.append((fx, fy))
            out[(a, b)] = fit_residual_correlation(
                pairs, prior=prior, shrink_k=shrink_k,
                min_pairs=min_pairs, max_abs=max_abs)
    return out
