"""Shadow-only estimators for learning dependence between player-stat residuals.

Inputs must be point-in-time, out-of-sample residual pairs from the same games.
This module deliberately does not fetch data or alter production simulation.
"""
import math
from datetime import datetime, timezone


def _dt(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
                else parsed.astimezone(timezone.utc))
    except (TypeError, ValueError):
        return None


def _finite(value):
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def fit_residual_correlation(pairs, prior=0.0, shrink_k=40.0,
                             min_pairs=30, max_abs=0.85):
    """Estimate a conservative Pearson residual correlation.

    The estimate is shrunk in Fisher-z space toward a supplied prior. Below
    min_pairs, or with a degenerate series, the prior is returned unchanged.
    """
    try:
        prior = float(prior)
        shrink_k = max(float(shrink_k), 0.0)
        max_abs = float(max_abs)
        min_pairs = max(int(min_pairs), 4)
    except (TypeError, ValueError, OverflowError):
        prior, shrink_k, max_abs, min_pairs = 0.0, 40.0, 0.85, 30
    if not math.isfinite(prior):
        prior = 0.0
    if not math.isfinite(shrink_k):
        shrink_k = 40.0
    if not math.isfinite(max_abs):
        max_abs = 0.85
    max_abs = min(max(max_abs, 0.0), 0.999)
    prior = min(max(prior, -max_abs), max_abs)
    xs, ys = [], []
    for pair in pairs or ():
        try:
            x, y = _finite(pair[0]), _finite(pair[1])
        except (TypeError, IndexError):
            continue
        if x is not None and y is not None:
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
    corr = math.tanh(weight * math.atanh(raw)
                     + (1.0 - weight) * math.atanh(prior))
    return {"corr": corr, "raw_corr": raw, "n": n, "weight": weight,
            "source": "sample+prior" if prior else "sample"}


def fit_correlation_matrix(residual_columns, prior=0.0, shrink_k=40.0,
                           min_pairs=30, max_abs=0.85):
    """Fit named columns already aligned to the same ordered event IDs."""
    names = list(residual_columns or {})
    lengths = {len(residual_columns[name]) for name in names}
    if len(lengths) > 1:
        raise ValueError("residual columns must have equal event-aligned lengths")
    out = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            av, bv = residual_columns[a], residual_columns[b]
            pairs = []
            for x, y in zip(av, bv):
                fx, fy = _finite(x), _finite(y)
                if fx is not None and fy is not None:
                    pairs.append((fx, fy))
            out[(a, b)] = fit_residual_correlation(
                pairs, prior=prior, shrink_k=shrink_k,
                min_pairs=min_pairs, max_abs=max_abs)
    return out


def fit_event_dependence(rows, train_cutoff, prior=0.0, shrink_k=40.0,
                         min_events=30, max_abs=0.85, min_players=2):
    """Build and fit event-level residual columns from historical predictions.

    Required row fields: event_id, player_id, market, team_side (home/away),
    predicted_at, event_start, predicted_mean, actual. Optional graded_at must
    be at/after event_start. Only predictions made before their event and
    events strictly before train_cutoff are admitted. For duplicate
    event/player/market rows, the latest valid pregame prediction wins.

    Player residuals are averaged within event x market x team_side, then
    paired by event ID. Thus each event contributes at most one observation
    to a given market/side column, rather than inflating n with every player.
    Returns correlations, aligned columns/event IDs, and audit counts.
    """
    cutoff = _dt(train_cutoff)
    if cutoff is None:
        raise ValueError("train_cutoff must be a valid timestamp")
    latest = {}
    skipped = {"invalid": 0, "late_prediction": 0, "future_event": 0,
               "late_grade": 0}
    for row in rows or ():
        if not isinstance(row, dict):
            skipped["invalid"] += 1
            continue
        event = str(row.get("event_id") or "").strip()
        player = str(row.get("player_id") or "").strip()
        market = " ".join(str(row.get("market") or "").split()).casefold()
        side = str(row.get("team_side") or "").strip().casefold()
        pred_at, start = _dt(row.get("predicted_at")), _dt(row.get("event_start"))
        mean, actual = _finite(row.get("predicted_mean")), _finite(row.get("actual"))
        if (not event or not player or not market or side not in ("home", "away")
                or pred_at is None or start is None or mean is None or actual is None):
            skipped["invalid"] += 1
            continue
        if pred_at >= start:
            skipped["late_prediction"] += 1
            continue
        if start >= cutoff:
            skipped["future_event"] += 1
            continue
        raw_graded = row.get("graded_at")
        graded = _dt(raw_graded)
        if raw_graded not in (None, "") and (graded is None or graded < start):
            skipped["late_grade"] += 1
            continue
        key = (event, player, market)
        previous = latest.get(key)
        if previous is None or pred_at > previous[0]:
            latest[key] = (pred_at, side, actual - mean)

    buckets = {}
    for (event, player, market), (_, side, residual) in latest.items():
        key = (event, market, side)
        buckets.setdefault(key, []).append(residual)

    event_values = {}
    for (event, market, side), values in buckets.items():
        if len(values) < max(1, int(min_players)):
            continue
        col = market + "|" + side
        event_values.setdefault(event, {})[col] = sum(values) / len(values)

    columns = {}
    event_ids = sorted(event_values)
    names = sorted({name for values in event_values.values() for name in values})
    for name in names:
        columns[name] = [event_values[event].get(name) for event in event_ids]
    correlations = fit_correlation_matrix(
        columns, prior=prior, shrink_k=shrink_k,
        min_pairs=min_events, max_abs=max_abs)
    return {"correlations": correlations, "columns": columns,
            "event_ids": event_ids, "events": len(event_ids),
            "eligible_player_rows": len(latest), "skipped": skipped,
            "source": "point-in-time historical prediction residuals",
            "production_safe": False}


def fit_pick_outcome_dependence(rows, train_cutoff, prior=0.0, shrink_k=40.0,
                                min_events=30, max_abs=0.85, min_players=1):
    """Learn dependence from saved, pregame pick probabilities and settled outcomes.

    This is a distinct signal from raw-stat residual dependence: each pick
    contributes a standardized Bernoulli residual (win/loss minus its saved
    model probability). Alt lines and repeated snapshots are collapsed to the
    latest pregame snapshot per event/player/market/side, then player residuals
    are averaged to one event/market/side value. Pushes, voids, late snapshots,
    and events at/after the training cutoff are excluded.

    Useful for a shadow SGP/outcome-dependence challenger; it must not be
    interpreted as a raw player-stat correlation or fed into live marginals.
    """
    cutoff = _dt(train_cutoff)
    if cutoff is None:
        raise ValueError("train_cutoff must be a valid timestamp")
    latest = {}
    skipped = {"invalid": 0, "late_prediction": 0, "future_event": 0,
               "late_grade": 0, "ungraded_result": 0}
    for row in rows or ():
        if not isinstance(row, dict):
            skipped["invalid"] += 1
            continue
        sport = " ".join(str(row.get("sport") or "").split()).upper()
        event = str(row.get("event_id") or "").strip()
        player = " ".join(str(row.get("selection") or "").split()).casefold()
        market = " ".join(str(row.get("market") or "").split()).casefold()
        side = " ".join(str(row.get("side") or "").split()).casefold()
        pred_at = _dt(row.get("board_pulled_at"))
        start = _dt(row.get("commence_time"))
        graded = _dt(row.get("graded_at"))
        p = _finite(row.get("model_prob"))
        result = str(row.get("result") or "").strip().lower()
        if (not sport or not event or not player or not market or side not in ("over", "under")
                or pred_at is None or start is None or graded is None or p is None):
            skipped["invalid"] += 1
            continue
        if p > 1.0:
            p /= 100.0
        if not 0.001 <= p <= 0.999:
            skipped["invalid"] += 1
            continue
        if pred_at >= start:
            skipped["late_prediction"] += 1
            continue
        if start >= cutoff:
            skipped["future_event"] += 1
            continue
        if graded < start:
            skipped["late_grade"] += 1
            continue
        if result not in ("win", "loss"):
            skipped["ungraded_result"] += 1
            continue
        p = min(max(p, 0.01), 0.99)
        y = 1.0 if result == "win" else 0.0
        # Standardized Bernoulli residual; clipping p away from 0/1 above
        # keeps rare wins/losses finite and prevents extreme tails.
        residual = (y - p) / math.sqrt(p * (1.0 - p))
        key = (sport, event, player, market, side)
        old = latest.get(key)
        if old is None or pred_at > old[0]:
            latest[key] = (pred_at, [residual])
        elif pred_at == old[0]:
            old[1].append(residual)

    player_values = {}
    for (sport, event, player, market, side), (_, residuals) in latest.items():
        key = (sport, event, market, side)
        player_values.setdefault(key, []).append(sum(residuals) / len(residuals))

    event_values = {}
    for (sport, event, market, side), values in player_values.items():
        if len(values) < max(1, int(min_players)):
            continue
        event_key = sport + "|" + event
        column = sport + "|" + market + "|" + side
        event_values.setdefault(event_key, {})[column] = sum(values) / len(values)

    event_ids = sorted(event_values)
    names = sorted({name for values in event_values.values() for name in values})
    columns = {name: [event_values[event].get(name) for event in event_ids]
               for name in names}
    all_correlations = fit_correlation_matrix(
        columns, prior=prior, shrink_k=shrink_k,
        min_pairs=min_events, max_abs=max_abs)
    # Over and Under for the same market are often paired at the exact same
    # line, making their residuals mechanical negatives rather than a useful
    # cross-market dependence signal. Exclude those tautological pairs.
    correlations = {}
    for pair, fit in all_correlations.items():
        a, b = pair
        ap, bp = a.split("|"), b.split("|")
        if len(ap) >= 3 and len(bp) >= 3 and ap[0] == bp[0] and ap[1] == bp[1] and ap[2] != bp[2]:
            continue
        correlations[pair] = fit
    return {"correlations": correlations, "columns": columns,
            "event_ids": event_ids, "events": len(event_ids),
            "eligible_player_groups": len(latest), "skipped": skipped,
            "source": "pregame saved probabilities + settled win/loss outcomes",
            "interpretation": "standardized pick-outcome residual dependence",
            "production_safe": False}


def bernoulli_joint_probabilities(p1, p2, rho):
    """Return P(00, 01, 10, 11) for two Bernoulli outcomes.

    rho is the correlation of standardized Bernoulli residuals, not a
    correlation of continuous player stats. The requested correlation is
    clipped to the Frechet-feasible interval for the supplied marginals.
    """
    p1, p2, rho = _finite(p1), _finite(p2), _finite(rho)
    if p1 is None or p2 is None or rho is None:
        raise ValueError("p1, p2, and rho must be finite numbers")
    if not (0.0 < p1 < 1.0 and 0.0 < p2 < 1.0):
        raise ValueError("Bernoulli probabilities must be strictly between 0 and 1")
    rho = min(max(rho, -1.0), 1.0)
    scale = math.sqrt(p1 * (1.0 - p1) * p2 * (1.0 - p2))
    independent = p1 * p2
    lower = (max(0.0, p1 + p2 - 1.0) - independent) / scale
    upper = (min(p1, p2) - independent) / scale
    used_rho = min(max(rho, lower), upper)
    p11 = independent + used_rho * scale
    probs = (1.0 - p1 - p2 + p11, p2 - p11, p1 - p11, p11)
    probs = tuple(0.0 if -1e-12 < value < 0.0 else value for value in probs)
    return {"probabilities": probs, "requested_rho": rho,
            "used_rho": used_rho, "rho_clipped": abs(used_rho - rho) > 1e-10}


def score_joint_outcome_pairs(rows, epsilon=1e-12):
    """Compare dependence-aware and independent 2-pick joint forecasts.

    Each row has p1, p2, rho, y1, y2. Scores are event-pair observations;
    callers must construct them from a strictly later, event-blocked holdout.
    This function does not fit rho or choose pairs from the same data it scores.
    """
    eps_value = _finite(epsilon)
    eps = min(max(eps_value if eps_value is not None else 1e-12, 1e-15), 1e-6)
    totals = {"n": 0, "joint_log_loss_gain": 0.0,
              "independent_joint_log_loss": 0.0,
              "dependent_joint_log_loss": 0.0,
              "independent_brier": 0.0, "dependent_brier": 0.0,
              "improved_log_loss": 0, "rho_clipped": 0, "skipped": 0}
    for row in rows or ():
        if not isinstance(row, dict):
            totals["skipped"] += 1
            continue
        try:
            p1, p2 = _finite(row.get("p1")), _finite(row.get("p2"))
            rho = _finite(row.get("rho"))
            raw_y1, raw_y2 = row.get("y1"), row.get("y2")
            if raw_y1 not in (0, 1, False, True) or raw_y2 not in (0, 1, False, True):
                raise ValueError
            y1, y2 = int(raw_y1), int(raw_y2)
            if (p1 is None or p2 is None or rho is None
                    or not 0.0 < p1 < 1.0 or not 0.0 < p2 < 1.0):
                raise ValueError
            fitted = bernoulli_joint_probabilities(p1, p2, rho)
        except (TypeError, ValueError, OverflowError):
            totals["skipped"] += 1
            continue
        observed = 0 if (y1, y2) == (0, 0) else 1 if (y1, y2) == (0, 1) else 2 if (y1, y2) == (1, 0) else 3
        dependent = fitted["probabilities"]
        independent = ((1-p1)*(1-p2), (1-p1)*p2, p1*(1-p2), p1*p2)
        dl = -math.log(max(dependent[observed], eps))
        il = -math.log(max(independent[observed], eps))
        target = tuple(1.0 if i == observed else 0.0 for i in range(4))
        db = sum((a-b)**2 for a, b in zip(dependent, target))
        ib = sum((a-b)**2 for a, b in zip(independent, target))
        totals["n"] += 1
        totals["dependent_joint_log_loss"] += dl
        totals["independent_joint_log_loss"] += il
        totals["joint_log_loss_gain"] += il - dl
        totals["dependent_brier"] += db
        totals["independent_brier"] += ib
        totals["improved_log_loss"] += int(dl < il)
        totals["rho_clipped"] += int(fitted["rho_clipped"])
    n = totals["n"]
    if n:
        for key in ("joint_log_loss_gain", "independent_joint_log_loss",
                    "dependent_joint_log_loss", "independent_brier", "dependent_brier"):
            totals[key] /= n
        totals["improved_fraction"] = totals["improved_log_loss"] / n
    else:
        totals["improved_fraction"] = None
    totals["interpretation"] = "shadow-only held-out binary joint scores"
    totals["production_safe"] = False
    return totals
