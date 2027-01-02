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
    contributes a standardized Bernoulli residual (win/loss minus the saved
    shipped probability in `prob`; legacy fixtures without that field may use
    `model_prob`). This distinction matters: `model_prob` is the raw stats
    model output, while `prob` is the canonical probability actually shipped.
    Alt lines and repeated snapshots are collapsed to the
    latest pregame snapshot per exact line, then the main line (fair market
    probability closest to 50%) per event/player/market/side is selected before player residuals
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
        p = _finite(row.get("prob") if "prob" in row else row.get("model_prob"))
        market_p = _finite(row.get("market_prob"))
        point = _finite(row.get("point"))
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
        if market_p is not None:
            if market_p > 1.0:
                market_p /= 100.0
            if not 0.001 <= market_p <= 0.999:
                market_p = None
        # First keep the latest snapshot for each exact line contract. Then
        # choose the main line (fair market probability nearest 50%) for each
        # player/market/side, so alternate lines cannot dominate the fit.
        contract = (sport, event, player, market, side, point)
        old = latest.get(contract)
        candidate = (pred_at, market_p, p, residual)
        if old is None or pred_at > old[0]:
            latest[contract] = candidate

    mainlines = {}
    for (sport, event, player, market, side, point), candidate in latest.items():
        base_key = (sport, event, player, market, side)
        market_p = candidate[1]
        line_score = abs((market_p if market_p is not None else candidate[2]) - 0.5)
        rank = (line_score, -candidate[0].timestamp(), str(point))
        old = mainlines.get(base_key)
        if old is None or rank < old[0]:
            mainlines[base_key] = (rank, candidate)

    player_values = {}
    for (sport, event, player, market, side), (_, candidate) in mainlines.items():
        key = (sport, event, market, side)
        player_values.setdefault(key, []).append(candidate[3])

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
            "eligible_player_groups": len(mainlines), "skipped": skipped,
            "source": "pregame saved probabilities + settled win/loss outcomes",
            "interpretation": "standardized pick-outcome residual dependence",
            "production_safe": False}
