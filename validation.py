"""Joint walk-forward validation of the final canonical probability.

The graded record is scored as the app actually bet it: final p_cal /
p_canonical when saved, otherwise true_prob/prob. Evaluation is expanding
window multi-fold (train/calibrate on older folds, score the next fold),
plus a frozen newest slice that is never used to choose anything here.

Reports reliability bins, ECE, log-loss and Brier overall and by sport,
market, price bucket and verdict, with n and 95% CIs. Feed it whole-board
outcomes (core.validation_rows), not only PLAY/HIGH picks: scoring only
the highlighted subset measures the selection, not the probability, and
the report says so when the input looks selection-only.
Pure functions; no network or database access.
"""
import math
from collections import defaultdict

import learn as learn_mod
import signals as signals_mod
from pricing import canonical_prob, instant, post_tip, time_key

FROZEN_FRACTION = 0.15
PRICE_BUCKETS = ((0.0, 0.40), (0.40, 0.50), (0.50, 0.60), (0.60, 0.70),
                 (0.70, 0.80), (0.80, 1.01))


def _finite_prob(v):
    """Probability or None. Pandas turns SQL NULL into NaN, and NaN is not
    None -- every saved-probability read must fall through past it."""
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    v = v / 100.0 if v > 1 else v
    return v if 0 < v < 1 else None


def _p(row):
    # The one canonical reader (pricing): DB prob/prob_db are fractions,
    # board prob is a percent, decided by row shape -- no local copy.
    return canonical_prob(row)


def _y(row):
    if row.get("result") in ("win", "hit"):
        return 1.0
    if row.get("result") == "loss":
        return 0.0
    return None


def _when(row):
    return time_key(row.get("commence_time") or row.get("date"))


def _event_group_key(row, index=0):
    """Stable event identity for folds and uncertainty clusters.

    Event IDs are scoped by sport. If an ID is unavailable, use a parsed
    start instant plus an explicit matchup. A kickoff timestamp alone is
    not a game identity: many unrelated games share slate start times.
    Without enough identity, keep the row independent rather than merging
    unrelated games into one artificial cluster.
    """
    sport = str(row.get("sport") or row.get("league") or "?").strip().casefold()
    event_id = row.get("event_id")
    if event_id not in (None, ""):
        return (sport, "id", str(event_id).strip().casefold())
    matchup = row.get("game") or row.get("matchup") or row.get("event_name")
    if not matchup:
        away = row.get("away_team") or row.get("away")
        home = row.get("home_team") or row.get("home")
        if away and home:
            matchup = f"{away} @ {home}"
    start = row.get("commence_time") or row.get("date")
    if start and matchup:
        parsed = instant(start)
        when = parsed.isoformat() if parsed is not None else str(start).strip()
        return (sport, "time_matchup", when, " ".join(str(matchup).casefold().split()))
    return (sport, "row", index)


def usable(rows):
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        p, y = _p(r), _y(r)
        if p is None or y is None or not 0 < p < 1:
            continue
        if post_tip(r.get("board_pulled_at"), r.get("commence_time")):
            continue  # post-tip board: leakage, same guard as sim_cal/backtest
        out.append({**r, "_p": min(0.995, max(0.005, p)), "_y": y})
    out.sort(key=lambda r: (_when(r), str(r.get("pick_key") or "")))
    return out


def _finite_prob_y(y):
    try:
        y = float(y)
    except (TypeError, ValueError):
        return False
    return y in (0.0, 1.0)


def metrics(pairs, groups=None):
    """Reliability/ECE/log-loss/Brier; optionally cluster CIs by event.

    Point estimates remain row-weighted for compatibility. When event
    groups are supplied, uncertainty intervals use event-level means so
    multiple player props/alternate lines from one game are not independent.
    """
    clean, clean_groups = [], []
    supplied_groups = list(groups) if groups is not None else None
    for i, pair in enumerate(pairs or []):
        if not isinstance(pair, (tuple, list)) or len(pair) < 2:
            continue
        p, y = _finite_prob(pair[0]), pair[1]
        if p is not None and _finite_prob_y(y):
            clean.append((min(0.995, max(0.005, p)), float(y)))
            if supplied_groups is not None:
                clean_groups.append(supplied_groups[i] if i < len(supplied_groups)
                                    else ("__row__", i))
    pairs = clean
    n = len(pairs)
    if not n:
        return {"n": 0, "ece": None, "log_loss": None, "brier": None, "reliability": [],
                "predicted": None, "actual": None, "gap": None,
                "actual_ci95": None, "gap_ci95": None, "brier_ci95": None}
    bins = []
    ece = 0.0
    for lo, hi in PRICE_BUCKETS:
        xs = [(p, y) for p, y in pairs if lo <= p < hi]
        if not xs:
            continue
        pred = sum(p for p, _ in xs) / len(xs)
        actual = sum(y for _, y in xs) / len(xs)
        ece += len(xs) / n * abs(pred - actual)
        bins.append({"lo": lo, "hi": min(hi, 1.0), "n": len(xs),
                     "predicted": round(pred, 4), "actual": round(actual, 4)})
    ll = -sum(y * math.log(p) + (1 - y) * math.log(1 - p) for p, y in pairs) / n
    br = sum((p - y) ** 2 for p, y in pairs) / n
    pred = sum(p for p, _ in pairs) / n
    actual = sum(y for _, y in pairs) / n
    z = 1.96
    def _ci(vals, lower, upper):
        if groups is not None:
            ci, _count = _cluster_mean_ci(vals, clean_groups)
            if ci is None:
                return None
            return [round(max(lower, ci[0]), 4),
                    round(min(upper, ci[1]), 4)]
        if n < 2:
            return None
        mean = sum(vals) / n
        se = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1) / n)
        return [round(max(lower, mean - z * se), 4),
                round(min(upper, mean + z * se), 4)]
    if groups is not None:
        # Keep the clustered Wald interval symmetric around the same
        # row-weighted estimand reported above. Clipping at 0/1 would shift
        # its midpoint for highly imbalanced outcomes and unequal game sizes.
        actual_ci = _ci([y for _, y in pairs], float("-inf"), float("inf"))
        ci_unit = "game"
    else:
        den = 1 + z * z / n
        centre = (actual + z * z / (2 * n)) / den
        half = z * math.sqrt(actual * (1 - actual) / n + z * z / (4 * n * n)) / den
        actual_ci = [round(max(0.0, centre - half), 4),
                     round(min(1.0, centre + half), 4)]
        ci_unit = "row"
    return {"n": n, "ece": round(ece, 4), "log_loss": round(ll, 4),
            "brier": round(br, 4), "reliability": bins,
            "predicted": round(pred, 4), "actual": round(actual, 4),
            "gap": round(actual - pred, 4),
            "actual_ci95": actual_ci,
            "gap_ci95": _ci([y - p for p, y in pairs], -1.0, 1.0),
            "brier_ci95": _ci([(p - y) ** 2 for p, y in pairs], 0.0, 1.0),
            "ci_unit": ci_unit}


def edge_realization(rows, min_n=100):
    """How much of the app's lean away from the books shows up in results.

    Least-squares slope of (result - market) on (final p - market) over rows
    that saved a market chance: 1.0 means the app's edges are fully real,
    0 means they carry no information, negative means they point the
    wrong way. Also the raw stats model's slope, since the calibration's
    model share is what turns one into the other. Reported with a 95% CI
    (rows from one game are correlated, so the width is a floor)."""
    xs, ys, mx = [], [], []
    for r in rows or []:
        m = _finite_prob(r.get("market_prob"))
        if m is None:
            m = _finite_prob(r.get("prob_market"))
        if m is None:
            m = _finite_prob((r.get("book_probs") or {}).get("_meta_consensus_prob")) \
                if isinstance(r.get("book_probs"), dict) else None
        if m is None or "_p" not in r or "_y" not in r:
            continue
        xs.append(r["_p"] - m)
        ys.append(r["_y"] - m)
        md = _finite_prob(r.get("model_prob"))
        mx.append(None if md is None else md - m)

    def slope(x, y):
        pairs = [(a, b) for a, b in zip(x, y) if a is not None]
        n = len(pairs)
        if n < min_n:
            return {"n": n, "slope": None, "ci95": None, "mean_dev": None}
        sxx = sum(a * a for a, _ in pairs)
        if sxx <= 0:
            return {"n": n, "slope": None, "ci95": None, "mean_dev": 0.0}
        b = sum(a * c for a, c in pairs) / sxx
        resid = [c - b * a for a, c in pairs]
        se = math.sqrt(sum(e * e for e in resid) / max(n - 1, 1) / sxx)
        return {"n": n, "slope": round(b, 3), "ci95": [round(b - 1.96 * se, 3), round(b + 1.96 * se, 3)],
                "mean_dev": round(sum(abs(a) for a, _ in pairs) / n, 4)}
    return {"app": slope(xs, ys), "model": slope(mx, ys)}


def _mean_ci(values):
    """Normal 95% CI for independent paired differences."""
    values = [float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / (n - 1)
    half = 1.96 * math.sqrt(variance / n)
    return [round(mean - half, 4), round(mean + half, 4)]


def _cluster_mean_ci(values, groups):
    """Cluster-robust 95% CI centered on the row-weighted point estimate.

    The sandwich variance sums within-event residual totals, preserving the
    reported row-weighted estimand while treating each game as independent.
    """
    buckets = defaultdict(list)
    for i, (value, group) in enumerate(zip(values or [], groups or [])):
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            continue
        key = group if group not in (None, "") else ("__row__", i)
        buckets[key].append(float(value))
    clean = [value for bucket in buckets.values() for value in bucket]
    n, games = len(clean), len(buckets)
    if n == 0 or games < 2:
        return None, games
    mean = sum(clean) / n
    cluster_sums = [sum(value - mean for value in bucket)
                    for bucket in buckets.values()]
    variance = (games / (games - 1)) * sum(x * x for x in cluster_sums) / (n * n)
    half = 1.96 * math.sqrt(max(0.0, variance))
    return [round(mean - half, 4), round(mean + half, 4)], games


def market_comparison(rows):
    """Paired app vs no-vig market scoring on identical rows.
    Point estimates remain row-weighted; confidence intervals treat each
    event as one independent cluster so alternate lines do not inflate n.
    """
    pairs = []
    for row_index, r in enumerate(rows or []):
        app_p = _finite_prob(r.get("_p"))
        market_p = _finite_prob(r.get("market_prob"))
        if market_p is None:
            market_p = _finite_prob(r.get("prob_market"))
        if market_p is None and isinstance(r.get("book_probs"), dict):
            market_p = _finite_prob(r["book_probs"].get("_meta_consensus_prob"))
        y = r.get("_y")
        if app_p is None or market_p is None or not _finite_prob_y(y):
            continue
        y = float(y)
        app_p = min(0.995, max(0.005, app_p))
        market_p = min(0.995, max(0.005, market_p))
        app_loss = -(y * math.log(app_p) + (1 - y) * math.log(1 - app_p))
        market_loss = -(y * math.log(market_p) + (1 - y) * math.log(1 - market_p))
        app_brier = (app_p - y) ** 2
        market_brier = (market_p - y) ** 2
        group = _event_group_key(r, row_index)
        pairs.append((app_p, market_p, y, app_loss - market_loss, app_brier - market_brier, group))
    if not pairs:
        return {"n": 0, "games": 0, "app": metrics([]), "market": metrics([]),
                "delta_log_loss": None, "delta_brier": None,
                "delta_log_loss_ci95": None, "delta_brier_ci95": None,
                "ci_unit": "game", "evidence": "no paired market prices"}
    groups = [x[5] for x in pairs]
    app = metrics([(x[0], x[2]) for x in pairs], groups)
    market = metrics([(x[1], x[2]) for x in pairs], groups)
    delta_ll = sum(x[3] for x in pairs) / len(pairs)
    delta_br = sum(x[4] for x in pairs) / len(pairs)
    ll_ci, games = _cluster_mean_ci([x[3] for x in pairs], groups)
    br_ci, _ = _cluster_mean_ci([x[4] for x in pairs], groups)
    evidence = "inconclusive"
    if ll_ci and ll_ci[1] < 0 and br_ci and br_ci[1] < 0:
        evidence = "app better on both metrics (game-clustered CI)"
    elif ll_ci and ll_ci[0] > 0 and br_ci and br_ci[0] > 0:
        evidence = "market better on both metrics (game-clustered CI)"
    return {"n": len(pairs), "games": games, "app": app, "market": market,
            "delta_log_loss": round(delta_ll, 4),
            "delta_brier": round(delta_br, 4),
            "delta_log_loss_ci95": ll_ci, "delta_brier_ci95": br_ci,
            "ci_unit": "game", "evidence": evidence,
            "interpretation": "negative favors app; positive favors market"}
def _group_metrics(rows, key_fn):
    groups = defaultdict(list)
    for r in rows:
        groups[key_fn(r)].append(r)
    return {
        str(k): metrics([(r["_p"], r["_y"]) for r in grouped],
                        [_event_group_key(r, i) for i, r in enumerate(grouped)])
        for k, grouped in sorted(groups.items(), key=lambda kv: str(kv[0]))
    }


def _by(rows, key_fn):
    groups = defaultdict(list)
    for r in rows:
        groups[key_fn(r)].append(r)
    return dict(sorted(groups.items(), key=lambda kv: str(kv[0])))


def price_bucket(p):
    for lo, hi in PRICE_BUCKETS:
        if lo <= p < hi:
            return f"{lo:.0%}-{min(hi, 1.0):.0%}"
    return "other"


def walk_forward(rows, folds=4, frozen_fraction=FROZEN_FRACTION):
    """Expanding-window folds over the non-frozen record + frozen newest slice.

    Each fold refits calibration (hierarchically pooled via learn.fit) on all
    older rows, then scores the next fold's final probability. When a row has
    model_prob + market_prob, the fold calibrator is applied to it; otherwise
    the saved final p_cal/prob is scored as-is. That distinction is reported.
    """
    folds = int(folds) if isinstance(folds, (int, float)) and not isinstance(folds, bool) \
        and math.isfinite(folds) else 4
    folds = max(0, min(20, folds))
    frozen_fraction = frozen_fraction if isinstance(frozen_fraction, (int, float)) \
        and not isinstance(frozen_fraction, bool) and math.isfinite(frozen_fraction) else FROZEN_FRACTION
    frozen_fraction = min(0.5, max(0.0, float(frozen_fraction)))
    data = usable(rows)
    n = len(data)
    frozen_n = int(n * frozen_fraction) if n >= 40 else 0
    if frozen_n:
        # Snap the frozen cut to an event boundary: rows from one game
        # share an outcome, so a game straddling body/frozen leaks into
        # both and the "never used to choose anything" slice is not clean.
        # Nearest boundary to the target size; ties take the larger frozen
        # slice. Rows without an event id fall back to commence_time, then
        # to their own row (no blocking).
        keys = [_event_group_key(r, i) for i, r in enumerate(data)]
        target_cut = n - frozen_n
        last_pos = {}
        for i, k in enumerate(keys):
            last_pos[k] = i
        cuts, prefix_last = [], -1
        for i in range(n):
            # Cut before i is clean when no group seen so far reappears.
            if 0 < i and prefix_last < i:
                cuts.append(i)
            prefix_last = max(prefix_last, last_pos[keys[i]])
        if cuts:
            cut = min(cuts, key=lambda i: (abs(i - target_cut), i))
            frozen_n = n - cut
    frozen = data[n - frozen_n:] if frozen_n else []
    body = data[:n - frozen_n] if frozen_n else data
    fold_reports = []
    scored = []
    recalibrated = 0
    if len(body) >= 40 and folds >= 2:
        # First fold is training-only; remaining body split into test folds.
        first_test = max(20, len(body) // (folds + 1))
        def _grp_key(r, i):
            return _event_group_key(r, i)
        def _snap(i):
            # Snap forward only while the SAME event continues; rows with
            # no event/time are their own group, not one giant "None" game.
            while 0 < i < len(body) and _grp_key(body[i], i) == _grp_key(body[i-1], i-1):
                i += 1
            return i
        edges = [_snap(first_test)]
        for k in range(1, folds + 1):
            e = _snap(len(body) if k == folds else first_test + (len(body)-first_test)*k//folds)
            if e > edges[-1]: edges.append(e)
        if edges[-1] < len(body):
            edges.append(len(body))
        saved_state = (learn_mod.STATE.get("models"), learn_mod.STATE.get("sport_models"),
                       learn_mod.STATE.get("global_model"),
                       learn_mod.STATE.get("global_models"))
        try:
            for i in range(len(edges) - 1):
                train, test = body[:edges[i]], body[edges[i]:edges[i + 1]]
                if not test:
                    continue
                learn_mod.fit(train)
                fold_pairs = []
                fold_groups = []
                for row_index, r in enumerate(test):
                    p = r["_p"]
                    mp = _finite_prob(r.get("model_prob"))
                    mk = _finite_prob(r.get("market_prob"))
                    if mk is None:
                        mk = _finite_prob(r.get("prob_market"))
                    if mp is not None and mk is not None:
                        cal = learn_mod.calibrated(mp, mk, r.get("sport"), r.get("market"), r.get("side"))
                        if _finite_prob(cal) is not None:
                            p = cal
                            recalibrated += 1
                    rr = {**r, "_p": p}
                    scored.append(rr)
                    fold_pairs.append((p, r["_y"]))
                    fold_groups.append(_event_group_key(r, row_index))
                fold_reports.append({"fold": i + 1, "train_n": len(train),
                                     "test_n": len(test),
                                     **metrics(fold_pairs, fold_groups)})
        finally:
            (learn_mod.STATE["models"], learn_mod.STATE["sport_models"],
             learn_mod.STATE["global_model"],
             learn_mod.STATE["global_models"]) = saved_state
    else:
        scored = body
    def verdict_of(r):
        v = str(r.get("verdict") or "").strip().upper()
        return v or "BOARD"
    verdict_counts = {}
    for r in data:
        verdict_counts[verdict_of(r)] = verdict_counts.get(verdict_of(r), 0) + 1
    highlighted = sum(c for v, c in verdict_counts.items() if v in ("PLAY", "HIGH"))
    selection_only = bool(data) and highlighted == len(data)
    return {
        "n": n,
        "by_verdict": _group_metrics(scored, verdict_of),
        "verdict_counts": verdict_counts,
        "highlighted_n": highlighted,
        "selection_only": selection_only,
        "selection_note": (
            "Input is PLAY/HIGH only: this scores the highlighted selection, "
            "not the whole board. Feed core.validation_rows() for the "
            "unbiased whole-board sample." if selection_only else
            f"Whole-board sample: {highlighted} of {len(data)} rows are "
            "PLAY/HIGH; the rest are unhighlighted board outcomes."),
        "body_n": len(body),
        "frozen_n": len(frozen),
        "frozen_events": len({_event_group_key(r, i)
                              for i, r in enumerate(frozen)}),
        "frozen_split": "event-blocked",
        "frozen": metrics([(r["_p"], r["_y"]) for r in frozen],
                          [_event_group_key(r, i) for i, r in enumerate(frozen)]),
        "frozen_market_comparison": market_comparison(frozen),
        "overall": metrics([(r["_p"], r["_y"]) for r in scored],
                           [_event_group_key(r, i) for i, r in enumerate(scored)]),
        "folds": fold_reports,
        "by_sport": _group_metrics(scored, lambda r: r.get("sport") or "?"),
        "by_market": _group_metrics(scored, lambda r: r.get("market") or "?"),
        "by_price_bucket": _group_metrics(scored, lambda r: price_bucket(r["_p"])),
        "recalibrated_rows": recalibrated,
        "edge": edge_realization(scored),
        "market_comparison": market_comparison(scored),
        "market_by_sport": {k: market_comparison(v) for k, v in _by(scored, lambda r: r.get("sport") or "?").items()},
        "market_by_market": {k: market_comparison(v) for k, v in _by(scored, lambda r: r.get("market") or "?").items()},
        "edge_by_sport": {k: edge_realization(v) for k, v in _by(scored, lambda r: r.get("sport") or "?").items()},
        # Steam/stale slices on the whole graded record (display only;
        # signals.signal_slices never feeds a verdict or probability).
        "signals": signals_mod.signal_slices(data),
        "note": ("Expanding-window multi-fold scoring of final p_cal/canonical; "
                 "newest 15% frozen and scored separately. Rows without saved "
                 "model+market probabilities are scored as saved."),
    }


def report_lines(report):
    """Short plain lines for the Record screen."""
    if not isinstance(report, dict) or not report.get("n"):
        return ["No graded rows with a final probability yet."]
    o = report.get("overall") if isinstance(report.get("overall"), dict) else {}
    f = report.get("frozen") if isinstance(report.get("frozen"), dict) else {}
    if not o.get("n"):
        return ["No graded rows with a final probability yet."]
    lines = [
        f"Walk-forward: {o['n']} scored · ECE {o['ece']} · log-loss {o['log_loss']} · Brier {o['brier']}",
        f"Frozen newest slice: {f['n']} · ECE {f['ece']} · log-loss {f['log_loss']} · Brier {f['brier']}",
    ]
    market = report.get("market_comparison") or {}
    if market.get("n"):
        ll_ci = market.get("delta_log_loss_ci95")
        br_ci = market.get("delta_brier_ci95")
        ci_text = (f" · paired 95% CI log-loss {ll_ci[0]:+.4f} to {ll_ci[1]:+.4f}; "
                   f"Brier {br_ci[0]:+.4f} to {br_ci[1]:+.4f}"
                   if ll_ci and br_ci else "")
        lines.append(
            f"Same-pick market benchmark (n={market['n']} rows / {market.get('games', 0)} games): app minus market "
            f"log-loss {market['delta_log_loss']:+.4f}, Brier {market['delta_brier']:+.4f}"
            f"{ci_text} · {market.get('evidence', 'inconclusive')}")
        lines.append("Point estimates are row-weighted; 95% intervals are clustered by game.")
    frozen_market = report.get("frozen_market_comparison") or {}
    if frozen_market.get("n"):
        lines.append("Frozen newest-slice market check (n={}): app minus market log-loss {:+.4f}, Brier {:+.4f} · {}".format(
            frozen_market["n"], frozen_market["delta_log_loss"], frozen_market["delta_brier"],
            frozen_market.get("evidence", "inconclusive")))
    if report.get("selection_note"):
        lines.append(report["selection_note"])
    for v in ("PLAY", "HIGH", "BOARD"):
        m = (report.get("by_verdict") or {}).get(v)
        if m and m["n"]:
            ci = m.get("actual_ci95") or [None, None]
            lines.append(
                f"{v}: n={m['n']} · predicted {m['predicted']:.0%} · actual "
                f"{m['actual']:.0%} (95% CI {ci[0]:.0%}-{ci[1]:.0%}) · "
                f"ECE {m['ece']} · Brier {m['brier']}")
    lines.extend(signals_mod.signal_report_lines(report.get("signals") or {}))
    lines.extend(edge_lines(report))
    worst = sorted(
        ((k, v) for k, v in report["by_market"].items() if v["n"] >= 20 and v["ece"] is not None),
        key=lambda kv: -kv[1]["ece"])[:3]
    if worst:
        lines.append("Worst-calibrated markets (n>=20): " +
                     "; ".join(f"{k} ECE {v['ece']} (n={v['n']})" for k, v in worst))
    return lines


def _edge_word(b):
    if b is None:
        return ""
    if b >= 0.8:
        return "the app's leans away from the books are about fully real"
    if b >= 0.4:
        return "about half of the app's lean away from the books is real"
    if b > 0.1:
        return "only a small part of the app's lean away from the books is real"
    if b > -0.1:
        return "the app's lean away from the books carries no information"
    return "the app's leans away from the books point the wrong way"


def edge_lines(report):
    """'Edge realized: 0.18 of the app's lean vs the books is real (95% CI ...)' lines."""
    out = []
    e = report.get("edge") if isinstance(report, dict) else None
    if not isinstance(e, dict):
        return out
    app, mdl = e.get("app") or {}, e.get("model") or {}
    if app.get("slope") is not None:
        ci = app.get("ci95") or [None, None]
        out.append(f"Edge realized (app vs books, n={app['n']}): slope {app['slope']:.2f} "
                   f"(95% CI {ci[0]:.2f} to {ci[1]:.2f}) -- {_edge_word(app['slope'])}; "
                   f"average lean {app['mean_dev']:.1%}")
    if mdl.get("slope") is not None:
        out.append(f"Stats model alone (n={mdl['n']}): slope {mdl['slope']:.2f}, average lean {mdl['mean_dev']:.1%}"
                   " -- the calibration's model share should sit near this slope")
    worst = []
    for sp, es in (report.get("edge_by_sport") or {}).items():
        a = (es or {}).get("app") or {}
        if a.get("slope") is not None:
            worst.append((sp, a["slope"], a["n"]))
    if worst:
        out.append("By sport: " + "; ".join(f"{sp} {b:+.2f} (n={n})" for sp, b, n in sorted(worst)))
    return out
