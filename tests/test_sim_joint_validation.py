"""Tests for event-blocked discrete two-pick joint probability scoring."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sim_joint_validation import _joint_probs, _valid_picks, evaluate_joint_probability_folds
import sim_dependence


def test_gaussian_copula_joint_distribution_preserves_marginals():
    probs = _joint_probs(0.63, 0.41, 0.35)
    assert len(probs) == 4
    assert abs(sum(probs) - 1.0) < 1e-8
    assert abs(probs[2] + probs[3] - 0.63) < 1e-6
    assert abs(probs[1] + probs[3] - 0.41) < 1e-6
    independent = _joint_probs(0.63, 0.41, 0.0)
    assert abs(independent[3] - 0.63 * 0.41) < 1e-8
    direct = sim_dependence.bernoulli_joint_probabilities(0.63, 0.41, 0.35)
    p00, p01, p10, p11 = direct["probabilities"]
    assert abs(sum(direct["probabilities"]) - 1.0) < 1e-10
    assert abs(p10 + p11 - 0.63) < 1e-10
    assert abs(p01 + p11 - 0.41) < 1e-10
    assert min(direct["probabilities"]) >= 0.0


def test_exact_bernoulli_mapping_clips_infeasible_correlation():
    fit = sim_dependence.bernoulli_joint_probabilities(0.98, 0.97, -0.9)
    p00, p01, p10, p11 = fit["probabilities"]
    assert fit["rho_clipped"] is True
    assert min(fit["probabilities"]) >= 0.0
    assert abs(sum(fit["probabilities"]) - 1.0) < 1e-10
    assert abs(p10 + p11 - 0.98) < 1e-10
    assert abs(p01 + p11 - 0.97) < 1e-10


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
    assert fold["mean_game_direct_logloss_gain"] > 0.02
    assert fold["mean_game_direct_brier_gain"] > 0
    assert fold["game_block_direct_logloss_gain_95ci"] is not None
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



def test_heldout_pick_dedup_uses_latest_snapshot_then_canonical_line():
    start = datetime(2026, 5, 1, 19, tzinfo=timezone.utc)
    rows = [
        {"sport": "NBA", "event_id": "g1", "selection": "Player A",
         "market": "Points", "side": "Over", "model_prob": 0.50,
         "result": "loss", "board_pulled_at": (start - timedelta(hours=4)).isoformat(),
         "commence_time": start.isoformat(), "graded_at": (start + timedelta(hours=3)).isoformat(),
         "point": 20.5},
        {"sport": "NBA", "event_id": "g1", "selection": "Player A",
         "market": "Points", "side": "Over", "model_prob": 0.80,
         "result": "win", "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
         "commence_time": start.isoformat(), "graded_at": (start + timedelta(hours=3)).isoformat(),
         "point": 22.5},
        {"sport": "NBA", "event_id": "g1", "selection": "Player A",
         "market": "Points", "side": "Over", "model_prob": 0.51,
         "result": "loss", "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
         "commence_time": start.isoformat(), "graded_at": (start + timedelta(hours=3)).isoformat(),
         "point": 24.5},
        {"sport": "NBA", "event_id": "g1", "selection": "Home Team",
         "market": "Game Total", "side": "Over", "model_prob": 0.5,
         "result": "win", "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
         "commence_time": start.isoformat(), "graded_at": (start + timedelta(hours=3)).isoformat(),
         "point": 220.5},
    ]
    picks = _valid_picks(
        rows, start - timedelta(days=1), start + timedelta(days=1))
    assert len(picks) == 1
    assert picks[0]["p"] == 0.51
    assert picks[0]["y"] == 0



def test_exact_bernoulli_mapping_reports_out_of_range_requested_rho():
    fit = sim_dependence.bernoulli_joint_probabilities(0.5, 0.5, 2.0)
    assert fit["requested_rho"] == 2.0
    assert fit["used_rho"] == 1.0
    assert fit["rho_clipped"] is True
    assert fit["probabilities"] == (0.5, 0.0, 0.0, 0.5)



def test_validation_excludes_period_totals_from_player_prop_pairs():
    start = datetime(2026, 5, 1, 19, tzinfo=timezone.utc)
    rows = []
    for market, selection in (("1H Total", "Full Game"),
                              ("1Q Total", "Full Game"),
                              ("1P Total", "Full Game"),
                              ("Points", "Player A"),
                              ("Total Bases", "Player B")):
        rows.append({
            "sport": "NBA", "event_id": "g1", "selection": selection,
            "market": market, "side": "Over", "model_prob": 0.5,
            "result": "win", "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
            "commence_time": start.isoformat(),
            "graded_at": (start + timedelta(hours=3)).isoformat(),
        })
    picks = _valid_picks(rows, start - timedelta(days=1), start + timedelta(days=1))
    assert {p["market"] for p in picks} == {"points", "total bases"}
