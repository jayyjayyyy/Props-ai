"""Shadow-only event-blocked comparison of discrete same-game joint models.

Compares a Gaussian-copula mapping with an exact Frechet-bounded Bernoulli
table, using the same train-only residual correlations and held-out games.
No live simulation or production probability code is imported or modified.
"""
from datetime import datetime, timezone
from statistics import NormalDist
import math

import numpy as np

import sim_dependence

_NORMAL = NormalDist()
_GL_X, _GL_W = np.polynomial.legendre.leggauss(48)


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


def _phi2(a, b, rho):
    """Deterministic bivariate standard-normal CDF by Gauss-Legendre quadrature."""
    if rho >= 0.999999:
        return _NORMAL.cdf(min(a, b))
    if rho <= -0.999999:
        return max(0.0, _NORMAL.cdf(a) - _NORMAL.cdf(-b))
    upper = _NORMAL.cdf(a)
    if upper <= 0.0:
        return 0.0
    if upper >= 1.0:
        return _NORMAL.cdf(b)
    t = 0.5 * upper * (_GL_X + 1.0)
    z = np.array([_NORMAL.inv_cdf(float(v)) for v in t])
    conditional = np.array([_NORMAL.cdf((b - rho * float(v)) /
                                        math.sqrt(1.0 - rho * rho)) for v in z])
    return min(max(0.5 * upper * float(np.dot(_GL_W, conditional)), 0.0),
               min(upper, _NORMAL.cdf(b)))


def _joint_probs(p1, p2, residual_corr):
    """Return P(00), P(01), P(10), P(11) from marginals and residual corr.

    The supplied correlation is for standardized Bernoulli residuals, not
    latent Gaussian variables. A bisection maps it to the copula parameter
    separately for the actual pair of marginal probabilities.
    """
    p1, p2 = min(max(float(p1), 1e-5), 1 - 1e-5), min(max(float(p2), 1e-5), 1 - 1e-5)
    target = min(max(float(residual_corr), -0.999), 0.999)
    scale = math.sqrt(p1 * (1 - p1) * p2 * (1 - p2))
    independent = p1 * p2
    if abs(target) < 1e-10:
        p11 = independent
    else:
        def implied(rho):
            return (_phi2(_NORMAL.inv_cdf(p1), _NORMAL.inv_cdf(p2), rho)
                    - independent) / scale
        lo, hi = -0.95, 0.95
        target = min(max(target, implied(lo)), implied(hi))
        for _ in range(42):
            mid = (lo + hi) / 2
            if implied(mid) < target:
                lo = mid
            else:
                hi = mid
        p11 = _phi2(_NORMAL.inv_cdf(p1), _NORMAL.inv_cdf(p2), (lo + hi) / 2)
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
        if market in {"game total", "team total", "moneyline", "spread"}:
            continue
        pulled, start, graded = (_dt(row.get(k)) for k in
                                 ("board_pulled_at", "commence_time", "graded_at"))
        p = _finite(row.get("model_prob"))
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
        key = (sport, event, selection.casefold(), market, side)
        item = {
            "sport": sport, "event_id": event, "selection": selection,
            "market": market, "side": side, "p": p,
            "y": 1 if result == "win" else 0,
            "point": _finite(row.get("point")),
        }
        old = latest.get(key)
        candidate_rank = (
            abs(p - 0.5),
            str(item["point"]) if item["point"] is not None else "",
        )
        old_rank = (abs(old[1]["p"] - 0.5),
                    str(old[1]["point"]) if old[1]["point"] is not None else "") if old else None
        if (old is None or pulled > old[0]
                or (pulled == old[0] and candidate_rank < old_rank)):
            latest[key] = (pulled, item)
    return [value[1] for value in latest.values()]


def _logloss(prob, outcome):
    return -math.log(max(1e-12, prob[outcome]))


def _event_scores(picks, correlations, min_train_events):
    by_event = {}
    for pick in picks:
        by_event.setdefault(pick["sport"] + "|" + pick["event_id"], []).append(pick)
    event_gains, event_briers = [], []
    direct_event_gains, direct_event_briers = [], []
    pair_count = 0
    pair_details = {}
    for event, group in by_event.items():
        group = sorted(group, key=lambda x: (x["market"], x["selection"], x["side"]))
        gains, briers = [], []
        direct_gains, direct_briers = [], []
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
                direct = sim_dependence.bernoulli_joint_probabilities(
                    a["p"], b["p"], fit["corr"])["probabilities"]
                outcome = a["y"] * 2 + b["y"]
                # Outcome index mapping: 00, 01, 10, 11.
                gain = _logloss(independent, outcome) - _logloss(dependent, outcome)
                actual = [0, 0, 0, 0]
                actual[outcome] = 1
                brier_i = sum((p - y) ** 2 for p, y in zip(independent, actual))
                brier_d = sum((p - y) ** 2 for p, y in zip(dependent, actual))
                direct_gains.append(_logloss(independent, outcome) - _logloss(direct, outcome))
                direct_brier = sum((p - y) ** 2 for p, y in zip(direct, actual))
                direct_briers.append(brier_i - direct_brier)
                gains.append(gain)
                briers.append(brier_i - brier_d)
                pair_count += 1
                pair_details.setdefault(key, []).append(gain)
        if gains:
            event_gains.append(sum(gains) / len(gains))
            event_briers.append(sum(briers) / len(briers))
            direct_event_gains.append(sum(direct_gains) / len(direct_gains))
            direct_event_briers.append(sum(direct_briers) / len(direct_briers))
    return (event_gains, event_briers, direct_event_gains,
            direct_event_briers, pair_count, pair_details)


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
    deduplicated by event/player/market/side; all pair metrics are averaged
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
        (gains, briers, direct_gains, direct_briers,
         pair_count, pair_details) = _event_scores(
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
            "mean_game_direct_logloss_gain": (sum(direct_gains) / len(direct_gains)) if direct_gains else None,
            "game_block_direct_logloss_gain_95ci": _bootstrap_ci(
                direct_gains, seed=2029, draws=bootstrap_draws),
            "mean_game_direct_brier_gain": (sum(direct_briers) / len(direct_briers)) if direct_briers else None,
            "game_block_direct_brier_gain_95ci": _bootstrap_ci(
                direct_briers, seed=2030, draws=bootstrap_draws),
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
            "Gaussian-copula and exact Frechet-bounded Bernoulli mappings are compared; both remain pairwise",
            "event-block bootstrap is approximate when folds overlap",
            "marginal probabilities are held fixed; this tests dependence only",
            "no odds, vig, expected value, or ROI evaluation",
        ],
    }
