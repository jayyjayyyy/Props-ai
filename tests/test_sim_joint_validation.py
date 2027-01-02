"""Tests for event-blocked discrete two-pick joint probability scoring."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sim_joint_validation import _joint_probs, _valid_picks, evaluate_joint_probability_folds


def test_gaussian_copula_joint_distribution_preserves_marginals():
    probs = _joint_probs(0.63, 0.41, 0.35)
    assert len(probs) == 4
    assert abs(sum(probs) - 1.0) < 1e-8
    assert abs(probs[2] + probs[3] - 0.63) < 1e-6
    assert abs(probs[1] + probs[3] - 0.41) < 1e-6
    independent = _joint_probs(0.63, 0.41, 0.0)
    assert abs(independent[3] - 0.63 * 0.41) < 1e-8


def test_discrete_joint_validation_uses_later_games_and_beats_independence():
    rng = np.random.default_rng(20270102)
    rows = []
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    total = 1100
    for i in range(total):
        start = base + timedelta(days=i, hours=19)
        pulled = start - timedelta(hours=2)
        z1 = rng.normal()
        z2 = 0.62 * z1 + np.sqrt(1 - 0.62 ** 2) * rng.normal()
        for selection, market, z in (
            ("Player A", "points", z1), ("Player B", "assists", z2)
        ):
            rows.append({
                "sport": "NBA", "event_id": f"game-{i}",
                "selection": selection, "market": market, "side": "over",
                "model_prob": 0.5,
                "result": "win" if z > 0 else "loss",
                "board_pulled_at": pulled.isoformat(),
                "commence_time": start.isoformat(),
                "graded_at": (start + timedelta(hours=3)).isoformat(),
            })
    train_end = base + timedelta(days=800)
    test_end = base + timedelta(days=total + 1)
    report = evaluate_joint_probability_folds(rows, [{
        "train_end": train_end.isoformat(), "test_end": test_end.isoformat()
    }], min_train_events=40, bootstrap_draws=250)
    fold = report["folds"][0]
    assert fold["train_games"] == 800
    assert fold["test_games_scored"] == 300
    assert fold["eligible_pick_pairs"] == 300
    assert fold["mean_game_logloss_gain"] > 0.02
    assert fold["mean_game_brier_gain"] > 0
    assert report["production_safe"] is False


def test_joint_validation_rejects_bad_folds():
    try:
        evaluate_joint_probability_folds([], [{
            "train_end": "2026-02-01T00:00:00Z",
            "test_end": "2026-01-01T00:00:00Z",
        }])
    except ValueError:
        pass
    else:
        raise AssertionError("reversed folds must be rejected")


def test_joint_probs_matches_exact_bernoulli_correlation_and_frechet_bounds():
    p1, p2, corr = 0.63, 0.41, 0.35
    probs = _joint_probs(p1, p2, corr)
    expected_p11 = p1 * p2 + corr * np.sqrt(p1 * (1 - p1) * p2 * (1 - p2))
    assert abs(probs[3] - expected_p11) < 1e-10
    assert abs(probs[2] + probs[3] - p1) < 1e-8
    assert abs(probs[1] + probs[3] - p2) < 1e-8

    # An infeasible negative correlation must be clipped to the valid 2x2 table.
    extreme = _joint_probs(0.95, 0.90, -0.999)
    assert min(extreme) >= 0
    assert abs(sum(extreme) - 1.0) < 1e-8
    assert abs(extreme[2] + extreme[3] - 0.95) < 1e-8
    assert abs(extreme[1] + extreme[3] - 0.90) < 1e-8


def test_joint_validation_uses_shipped_probability_when_both_fields_exist():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = {
        "sport": "NBA", "event_id": "ship-prob", "selection": "Player A",
        "market": "points", "side": "over", "prob": 0.61,
        "model_prob": 0.94, "result": "win",
        "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
        "commence_time": start.isoformat(),
        "graded_at": (start + timedelta(hours=3)).isoformat(),
    }
    picks = _valid_picks([row], start - timedelta(days=1), start + timedelta(days=1))
    assert len(picks) == 1
    assert picks[0]["p"] == 0.61


def test_valid_picks_selects_main_line_not_an_arbitrary_alt_line():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    common = {
        "sport": "NBA", "event_id": "alt-lines", "selection": "Player A",
        "market": "points", "side": "over", "result": "win",
        "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
        "commence_time": start.isoformat(),
        "graded_at": (start + timedelta(hours=3)).isoformat(),
    }
    rows = [
        dict(common, point=19.5, prob=0.70, market_prob=0.75),
        dict(common, point=24.5, prob=0.56, market_prob=0.51),
        dict(common, point=24.5, prob=0.57, market_prob=0.50,
             board_pulled_at=(start - timedelta(hours=1)).isoformat()),
    ]
    picks = _valid_picks(rows, start - timedelta(days=1), start + timedelta(days=1))
    assert len(picks) == 1
    assert picks[0]["point"] == 24.5
    assert picks[0]["p"] == 0.57
