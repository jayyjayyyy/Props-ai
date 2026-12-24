"""Point-in-time engine diagnostics built from the existing prediction and market archive.

This module is deliberately pure: it never changes live probabilities, verdicts,
or staking. It scores graded predictions, checks calibration, measures tracked
unit returns, and estimates same-line market movement only when a matching
pre-game snapshot exists.
"""
import math
from collections import defaultdict
from datetime import datetime, timezone


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def probability(value):
    n = _number(value)
    if n is None:
        return None
    if n > 1:
        n /= 100.0
    return n if 0.001 <= n <= 0.999 else None


def _price_profit(price):
    n = _number(price)
    # This archive stores American odds. Values inside (-100, 100) are
    # malformed feed data, not executable prices; accepting -50 implied
    # +200% profit and badly distorted historical ROI.
    if n is None or abs(n) < 100:
        return None
    return n / 100.0 if n > 0 else 100.0 / abs(n)


def _timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # Archive rows can contain both naive UTC timestamps and explicit
        # offsets. Normalize before sorting/comparing so mixed feeds cannot
        # raise TypeError or silently use the host's local timezone.
        return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
                else parsed.astimezone(timezone.utc))
    except (TypeError, ValueError):
        return None


def _outcome(row):
    result = str(row.get("result") or "").strip().lower()
    if result in ("win", "hit", "over"):
        return 1.0
    if result in ("loss", "miss", "under"):
        return 0.0
    return None


def _identity_text(value, default=""):
    """Normalize feed labels used to join independently captured snapshots."""
    value = " ".join(str(value or "").split()).casefold()
    return value or default


def _market_key(row):
    return (_identity_text(row.get("sport"), "unknown"),
            _identity_text(row.get("event_id")),
            _identity_text(row.get("market"), "unknown"),
            _identity_text(row.get("selection")),
            _identity_text(row.get("side")),
            _number(row.get("point")))


def _contract_key(row):
    return (_identity_text(row.get("sport"), "unknown"),
            _identity_text(row.get("event_id")),
            _identity_text(row.get("market"), "unknown"),
            _identity_text(row.get("selection")),
            _identity_text(row.get("side")))


def _event_cluster_key(row):
    """Stable game identity for sample-size calculations across feed variants."""
    sport = _identity_text(row.get("sport"), "unknown")
    event = _identity_text(row.get("event_id"))
    return (sport, event) if event else None


def _movement_index(snapshots):
    indexed = defaultdict(list)
    for row in snapshots or ():
        if not isinstance(row, dict):
            continue
        when = _timestamp(row.get("taken_at"))
        point = _number(row.get("point"))
        key = _contract_key(row)
        if when and point is not None and key[1] and key[3]:
            indexed[key].append((when, point))
    for values in indexed.values():
        values.sort(key=lambda x: x[0])
    return indexed


def _snapshot_index(snapshots):
    indexed = defaultdict(list)
    for row in snapshots or ():
        if not isinstance(row, dict):
            continue
        key = _market_key(row)
        when = _timestamp(row.get("taken_at"))
        p = probability(row.get("fair_prob"))
        if when and p is not None and key[1] and key[3]:
            indexed[key].append((when, p))
    for values in indexed.values():
        values.sort(key=lambda x: x[0])
    return indexed


def _wilson(wins, n, z=1.96):
    """95% Wilson interval for observed hit rate; avoids false precision."""
    if not n:
        return None
    p = wins / n
    z2 = z * z
    den = 1 + z2 / n
    center = (p + z2 / (2 * n)) / den
    margin = z * math.sqrt((p * (1 - p) / n) + z2 / (4 * n * n)) / den
    return (max(0.0, center - margin), min(1.0, center + margin))


def _effective_n(cluster_ids, outcomes=None):
    """Effective sample size when several observations share a game.

    With outcomes (0/1, same order): cluster-robust (CR1) variance of the hit
    rate, n_eff = p(1-p) / var, capped at n. Without them: Kish n^2 / sum(m^2),
    which assumes every prop in a game lands the same way, so 13,916 independent
    picks over 500 games read as 232 and the interval was ~8x too wide
    (Dec 24 2026 review). Rows without an event id are their own cluster.
    """
    keys = [cid if cid else ("__row__", i) for i, cid in enumerate(cluster_ids)]
    n = len(keys)
    if not n:
        return 0.0
    if outcomes is not None and len(outcomes) == n:
        p = sum(outcomes) / n
        if 0 < p < 1:
            resid = defaultdict(float)
            for k, y in zip(keys, outcomes):
                resid[k] += y - p
            G = len(resid)
            if G > 1:
                var = sum(r * r for r in resid.values()) / (n * n) * G / (G - 1)
                if var > 0:
                    return min(float(n), max(1.0, p * (1 - p) / var))
        # all wins or all losses: no spread to read the clustering from, so
        # keep the conservative Kish figure below
    counts = defaultdict(int)
    for k in keys:
        counts[k] += 1
    squared = sum(c * c for c in counts.values())
    return (n * n / squared) if squared else 0.0


def _ece(pairs, bins=10):
    if not pairs:
        return None
    error = 0.0
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        bucket = [(p, y) for p, y in pairs
                  if lo <= p < hi or (i == bins - 1 and p == 1)]
        if bucket:
            error += len(bucket) / len(pairs) * abs(
                sum(p for p, _ in bucket) / len(bucket)
                - sum(y for _, y in bucket) / len(bucket))
    return error


def _metrics(rows, snapshots, movement=None):
    pairs, profit, returns, clv, line_moves = [], [], [], [], []
    cluster_ids = []
    seen_moves = set()
    games = set()
    wins = losses = pushes = 0
    miss_over = miss_under = 0
    disagreement = []
    for row_index, row in enumerate(rows):
        y = _outcome(row)
        p = probability(row.get("model_prob"))
        if p is None:
            p = probability(row.get("p_cal"))
        if p is None:
            p = probability(row.get("prob"))
        if y is None:
            if str(row.get("result") or "").lower() == "push":
                pushes += 1
            continue
        if p is None:
            continue
        pairs.append((p, y))
        cluster_id = _event_cluster_key(row)
        if cluster_id is not None:
            games.add(cluster_id)
        cluster_ids.append(cluster_id)
        price_profit = _price_profit(row.get("price"))
        if y:
            wins += 1
            if price_profit is not None:
                profit += [price_profit]
                returns.append(price_profit)
        else:
            losses += 1
            if price_profit is not None:
                profit += [-1.0]
                returns.append(-1.0)
            side = str(row.get("side") or "").lower()
            if side == "over":
                miss_over += 1
            elif side == "under":
                miss_under += 1
        sim = probability(row.get("sim_prob"))
        if sim is not None:
            disagreement.append(abs(p - sim))
        key = _market_key(row)
        commence = _timestamp(row.get("commence_time"))
        initial = probability(row.get("market_prob"))
        if initial is None:
            initial = probability(row.get("true_prob"))
        if commence and initial is not None:
            eligible = [v for v in snapshots.get(key, ()) if v[0] < commence]
            if eligible:
                closing = eligible[-1][1]
                clv.append(closing - initial)
        if movement is not None and commence:
            contract = _contract_key(row)
            if contract not in seen_moves:
                seen_moves.add(contract)
                history = [v for v in movement.get(contract, ()) if v[0] < commence]
                if len(history) >= 2:
                    line_moves.append(history[-1][1] - history[0][1])
    n = len(pairs)
    effective_n = _effective_n(cluster_ids, [y for _, y in pairs])
    hit_rate = wins / n if n else None
    brier = sum((p-y) ** 2 for p, y in pairs) / n if n else None
    logloss = (-sum(y * math.log(max(.005, min(.995, p)))
                    + (1-y) * math.log(max(.005, min(.995, 1-p)))
                    for p, y in pairs) / n) if n else None
    total_profit = sum(profit) if profit else None
    return {
        "n": n, "games": len(games), "wins": wins, "losses": losses,
        "pushes": pushes, "hit_rate": hit_rate,
        "effective_n": effective_n,
        "cluster_design_effect": (n / effective_n if effective_n else None),
        "hit_rate_ci95": (_wilson(hit_rate * effective_n, effective_n)
                          if n else None),
        "avg_probability": sum(p for p, _ in pairs) / n if n else None,
        "brier": brier, "log_loss": logloss, "ece": _ece(pairs),
        "profit_units": total_profit,
        "roi": total_profit / len(returns) if returns else None,
        "clv_pp": sum(clv) * 100 / len(clv) if clv else None,
        "clv_n": len(clv),
        "line_move_avg": (sum(line_moves) / len(line_moves) if line_moves else None),
        "line_move_n": len(line_moves),
        "line_move_up_pct": (sum(1 for v in line_moves if v > 0) / len(line_moves)
                             if line_moves else None),
        "avg_model_sim_gap_pp": (sum(disagreement) * 100 / len(disagreement)
                                  if disagreement else None),
        "over_misses": miss_over, "under_misses": miss_under,
        "sample": ("meaningful" if len(games) >= 200 and n >= 200 else
                   "early" if len(games) >= 50 and n >= 50 else "thin"),
    }


def analyze(outcomes, snapshots=(), sport=None, min_rows=1):
    """Return overall and market-level diagnostics from graded point-in-time rows.

    Same-line CLV uses the latest fair-probability snapshot strictly before
    commencement. Missing market snapshots are excluded, never imputed.
    """
    rows = [r for r in outcomes or () if isinstance(r, dict)]
    sport_filter = _identity_text(sport)
    if sport_filter and sport_filter != "all":
        rows = [r for r in rows
                if _identity_text(r.get("sport")) == sport_filter]
    index = _snapshot_index(snapshots)
    movement = _movement_index(snapshots)
    grouped = defaultdict(list)
    group_labels = {}
    for row in rows:
        group = (_identity_text(row.get("sport"), "unknown"),
                 _identity_text(row.get("market"), "unknown"))
        grouped[group].append(row)
        group_labels.setdefault(group, (
            " ".join(str(row.get("sport") or "Unknown").split()),
            " ".join(str(row.get("market") or "Unknown").split())))
    overall = _metrics(rows, index, movement)
    markets = []
    component_pairs = defaultdict(list)
    for row in rows:
        y = _outcome(row)
        checks = row.get("model_checks")
        if y is None or not isinstance(checks, dict):
            continue
        group = (_identity_text(row.get("sport"), "unknown"),
                 _identity_text(row.get("market"), "unknown"))
        for name, value in checks.items():
            p = probability(value)
            if p is not None:
                event_key = _event_cluster_key(row)
                component_pairs[group + (str(name),)].append(
                    (p, y, event_key[1] if event_key is not None else ""))
    components = []
    for (league_key, market_key, name), values in component_pairs.items():
        league, market = group_labels.get(
            (league_key, market_key), (league_key, market_key))
        pairs = [(p, y) for p, y, _ in values]
        wins = sum(y for _, y in pairs)
        n = len(pairs)
        event_ids = [(league, event) if event else None
                     for _, _, event in values]
        games = len({event for _, _, event in values if event})
        effective_n = _effective_n(event_ids, [y for _, y in pairs])
        components.append({"sport": league, "market": market,
                           "component": name, "n": n, "games": games,
                           "effective_n": effective_n,
                           "sample": ("meaningful" if games >= 200 and n >= 200 else
                                      "early" if games >= 50 and n >= 50 else "thin"),
                           "hit_rate": wins / n if n else None,
                           "hit_rate_ci95": (_wilson((wins / n) * effective_n,
                                                       effective_n)
                                             if n else None),
                           "brier": sum((p-y) ** 2 for p, y in pairs) / n,
                           "ece": _ece(pairs)})
    components.sort(key=lambda r: (r["sample"] != "meaningful", r["brier"],
                                   -r["n"], r["sport"], r["market"],
                                   r["component"]))
    for group, items in sorted(grouped.items()):
        stats = _metrics(items, index, movement)
        if stats["n"] >= min_rows:
            league, market = group_labels[group]
            markets.append({"sport": league, "market": market, **stats})
    markets.sort(key=lambda r: (r["sample"] != "meaningful", -r["n"],
                                r["sport"], r["market"]))
    return {"overall": overall, "markets": markets,
            "components": components,
            "rows_seen": len(rows), "market_snapshot_rows": sum(
                len(v) for v in index.values())}


def failure_profile(rows):
    """Summarize observed misses without inventing injury/matchup explanations."""
    out = {"over_misses": 0, "under_misses": 0, "pushes": 0,
           "missing_probability": 0, "graded": 0}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        result = str(row.get("result") or "").strip().lower()
        if result == "push":
            out["pushes"] += 1
        elif result in ("win", "hit", "over", "loss", "miss", "under"):
            out["graded"] += 1
            if result in ("loss", "miss", "under"):
                side = str(row.get("side") or "").strip().lower()
                if side == "over":
                    out["over_misses"] += 1
                elif side == "under":
                    out["under_misses"] += 1
        p = probability(row.get("model_prob"))
        if p is None:
            p = probability(row.get("p_cal"))
        if p is None:
            p = probability(row.get("prob"))
        if p is None:
            out["missing_probability"] += 1
    return out


def line_range_report(outcomes, snapshots=(), sport=None, min_rows=25):
    """Market-relative low/mid/high line bands; never compare unlike stat units."""
    rows = [r for r in outcomes or () if isinstance(r, dict)
            and _number(r.get("point")) is not None]
    sport_filter = _identity_text(sport)
    if sport_filter and sport_filter != "all":
        rows = [r for r in rows
                if _identity_text(r.get("sport")) == sport_filter]
    grouped = defaultdict(list)
    group_labels = {}
    for row in rows:
        key = (_identity_text(row.get("sport"), "unknown"),
               _identity_text(row.get("market"), "unknown"))
        grouped[key].append(row)
        group_labels.setdefault(key, (
            " ".join(str(row.get("sport") or "Unknown").split()),
            " ".join(str(row.get("market") or "Unknown").split())))
    index = _snapshot_index(snapshots)
    movement = _movement_index(snapshots)
    reports = []
    for group, items in grouped.items():
        points = sorted(_number(r.get("point")) for r in items)
        league, market = group_labels[group]
        if len(points) < min_rows or len(set(points)) < 3:
            continue
        q1 = points[int((len(points) - 1) * 0.33)]
        q2 = points[int((len(points) - 1) * 0.66)]
        bands = defaultdict(list)
        for row in items:
            point = _number(row.get("point"))
            band = "low" if point <= q1 else "high" if point > q2 else "middle"
            bands[band].append(row)
        for band, band_rows in bands.items():
            stats = _metrics(band_rows, index, movement)
            if stats["n"] >= min_rows:
                reports.append({"sport": league, "market": market,
                                "line_band": band, "from_line": min(
                                    _number(r.get("point")) for r in band_rows),
                                "to_line": max(_number(r.get("point")) for r in band_rows),
                                **stats})
    reports.sort(key=lambda r: (r["sport"], r["market"],
                                ("low", "middle", "high").index(r["line_band"])))
    return reports
