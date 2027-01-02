"""Shadow-only event-blocked scoring for discrete same-game prop pairs.

Maps learned standardized Bernoulli-residual correlation to a Gaussian-copula
latent correlation for each pair's saved marginal probabilities. Scores the
four mutually exclusive joint outcomes against an independence baseline.
No live simulation or production probability code is imported or modified.
"""
from datetime import datetime, timezone
import math

import numpy as np

import sim_dependence


def _dt(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _finite(value):
    try:
        x = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def _joint_probs(p1, p2, residual_corr):
    """Return the exact 2x2 joint table from Bernoulli marginals/correlation.

    For binary outcomes, the joint distribution has one free parameter:
    P(1,1). The standardized Bernoulli-residual correlation determines it
    directly as p1*p2 + corr*sqrt(p1*(1-p1)*p2*(1-p2)). A Gaussian-copula
    solve followed by conversion back to this table is algebraically
    redundant, expensive, and can introduce numerical integration error.
    """
    p1 = min(max(float(p1), 1e-5), 1 - 1e-5)
    p2 = min(max(float(p2), 1e-5), 1 - 1e-5)
    corr = min(max(float(residual_corr), -0.999), 0.999)
    p11 = p1 * p2 + corr * math.sqrt(
        p1 * (1 - p1) * p2 * (1 - p2))
    p11 = min(max(p11, max(0.0, p1 + p2 - 1.0)), min(p1, p2))
    probs = [1.0 - p1 - p2 + p11, p2 - p11, p1 - p11, p11]
    total = sum(probs)
    return [max(1e-12, p / total) for p in probs]


def _valid_picks(rows, start_inclusive, end_exclusive):
    latest = {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        sport = " ".join(str(row.get("sport") or "").split()).upper()
        event = str(row.get("event_id") or "").strip()
        selection = " ".join(str(row.get("selection") or "").split())
        market = " ".join(str(row.get("market") or "").split()).casefold()
        side = " ".join(str(row.get("side") or "").split()).casefold()
        pulled, start, graded = (_dt(row.get(k)) for k in
                                 ("board_pulled_at", "commence_time", "graded_at"))
        p = _finite(row.get("prob") if "prob" in row else row.get("model_prob"))
        market_p = _finite(row.get("market_prob"))
        point = _finite(row.get("point"))
        result = str(row.get("result") or "").strip().lower()
        if not sport or not event or not selection or not market or side not in ("over", "under"):
            continue
        if pulled is None or start is None or graded is None or p is None:
            continue
        if p > 1:
            p /= 100
        if not 0.001 <= p <= 0.999 or pulled >= start or graded < start:
            continue
        if not start_inclusive <= start < end_exclusive or result not in ("win", "loss"):
            continue
        p = min(max(p, 0.01), 0.99)
        if market_p is not None:
            if market_p > 1.0:
                market_p /= 100.0
            if not 0.001 <= market_p <= 0.999:
                market_p = None
        key = (sport, event, selection.casefold(), market, side, point)
        old = latest.get(key)
        if old is None or pulled > old[0]:
            latest[key] = (pulled, {
                "sport": sport, "event_id": event, "selection": selection,
                "market": market, "side": side, "point": point,
                "market_p": market_p, "p": p,
                "y": 1 if result == "win" else 0,
            })
    # One main-line contract per player/market/side. Alt lines are highly
    # dependent copies of the same outcome and must not be selected
    # arbitrarily or counted as separate pick opportunities.
    mainlines = {}
    for (sport, event, player, market, side, point), (pulled, pick) in latest.items():
        base = (sport, event, player, market, side)
        anchor = pick["market_p"] if pick["market_p"] is not None else pick["p"]
        rank = (abs(anchor - 0.5), -pulled.timestamp(), str(point))
        old = mainlines.get(base)
        if old is None or rank < old[0]:
            mainlines[base] = (rank, pick)
    return [value[1] for value in mainlines.values()]


def _logloss(prob, outcome):
    return -math.log(max(1e-12, prob[outcome]))


def _event_scores(picks, correlations, min_train_events):
    by_event = {}
    for pick in picks:
        by_event.setdefault(pick["sport"] + "|" + pick["event_id"], []).append(pick)
    event_gains, event_briers = [], []
    pair_count = 0
    pair_details = {}
    for event, group in by_event.items():
        group = sorted(group, key=lambda x: (x["market"], x["selection"], x["side"]))
        gains, briers = [], []
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a["market"] == b["market"]:
                    continue
                ka = a["sport"] + "|" + a["market"] + "|" + a["side"]
                kb = b["sport"] + "|" + b["market"] + "|" + b["side"]
                key = tuple(sorted((ka, kb)))
                fit = correlations.get(key)
                if not fit or fit.get("n", 0) < min_train_events:
                    continue
                independent = _joint_probs(a["p"], b["p"], 0.0)
                dependent = _joint_probs(a["p"], b["p"], fit["corr"])
                outcome = a["y"] * 2 + b["y"]
                # Outcome index mapping: 00, 01, 10, 11.
                gain = _logloss(independent, outcome) - _logloss(dependent, outcome)
                actual = [0, 0, 0, 0]
                actual[outcome] = 1
                brier_i = sum((p - y) ** 2 for p, y in zip(independent, actual))
                brier_d = sum((p - y) ** 2 for p, y in zip(dependent, actual))
                gains.append(gain)
                briers.append(brier_i - brier_d)
                pair_count += 1
                pair_details.setdefault(key, []).append(gain)
        if gains:
            event_gains.append(sum(gains) / len(gains))
            event_briers.append(sum(briers) / len(briers))
    return event_gains, event_briers, pair_count, pair_details


def _bootstrap_ci(values, seed=2027, draws=2000):
    if len(values) < 2:
        return None
    rng = np.random.default_rng(seed)
    sample = np.asarray(values, dtype=float)
    means = np.mean(rng.choice(sample, size=(draws, len(sample)), replace=True), axis=1)
    return [float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))]


def evaluate_joint_probability_folds(rows, folds, min_train_events=40,
                                     shrink_k=40.0, bootstrap_draws=2000):
    """Compare learned-copula joint probabilities with independence by game.

    Fold format: {"train_end": ISO, "test_end": ISO}. Test picks are
    reduced to the main line per event/player/market/side (market fair probability closest to 50%); all pair metrics are averaged
    within each game before reporting or bootstrapping, preventing a game
    with many picks from pretending to be many independent observations.
    """
    reports = []
    for fold in folds or ():
        train_end, test_end = _dt(fold.get("train_end")), _dt(fold.get("test_end"))
        if train_end is None or test_end is None or test_end <= train_end:
            raise ValueError("each fold requires train_end < test_end")
        train_rows = [r for r in rows or () if isinstance(r, dict)
                      and (_dt(r.get("commence_time")) or test_end) < train_end]
        train_fit = sim_dependence.fit_pick_outcome_dependence(
            train_rows, train_end.isoformat(), shrink_k=shrink_k,
            min_events=min_train_events, min_players=1)
        test_picks = _valid_picks(rows, train_end, test_end)
        gains, briers, pair_count, pair_details = _event_scores(
            test_picks, train_fit["correlations"], min_train_events)
        reports.append({
            "train_end": train_end.isoformat(), "test_end": test_end.isoformat(),
            "train_games": train_fit["events"],
            "test_games_scored": len(gains),
            "eligible_pick_pairs": pair_count,
            "mean_game_logloss_gain": (sum(gains) / len(gains)) if gains else None,
            "game_block_logloss_gain_95ci": _bootstrap_ci(
                gains, draws=bootstrap_draws),
            "mean_game_brier_gain": (sum(briers) / len(briers)) if briers else None,
            "game_block_brier_gain_95ci": _bootstrap_ci(
                briers, seed=2028, draws=bootstrap_draws),
            "market_pair_summary": [
                {"column_a": k[0], "column_b": k[1], "pairs": len(v),
                 "mean_logloss_gain": sum(v) / len(v)}
                for k, v in sorted(pair_details.items())
            ],
        })
    if not reports:
        raise ValueError("at least one fold is required")
    return {
        "folds": reports,
        "interpretation": "shadow-only discrete two-pick joint probability diagnostic",
        "production_safe": False,
        "limitations": [
            "two-pick pairs only; not higher-order SGP joint distributions",
            "pairwise outcome residual correlations are mapped through a Gaussian copula",
            "event-block bootstrap is approximate when folds overlap",
            "marginal probabilities are held fixed; this tests dependence only",
            "no odds, vig, expected value, or ROI evaluation",
        ],
    }
