"""Tests for discrete joint-probability validation helpers."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sim_dependence  # noqa: E402


def test_bernoulli_joint_distribution_preserves_marginals():
    for rho in (-0.9, -0.2, 0.0, 0.4, 0.95):
        fit = sim_dependence.bernoulli_joint_probabilities(0.72, 0.31, rho)
        p00, p01, p10, p11 = fit["probabilities"]
        assert abs(sum(fit["probabilities"]) - 1.0) < 1e-10
        assert abs(p10 + p11 - 0.72) < 1e-10
        assert abs(p01 + p11 - 0.31) < 1e-10
        assert min(fit["probabilities"]) >= 0.0


def test_bernoulli_joint_distribution_clips_infeasible_tail_correlation():
    fit = sim_dependence.bernoulli_joint_probabilities(0.98, 0.97, -0.9)
    assert fit["rho_clipped"] is True
    assert min(fit["probabilities"]) >= 0.0
    assert abs(sum(fit["probabilities"]) - 1.0) < 1e-10


def test_joint_scorer_compares_against_independence_and_skips_bad_rows():
    rows = [
        {"p1": 0.5, "p2": 0.5, "rho": 0.6, "y1": 1, "y2": 1},
        {"p1": 0.5, "p2": 0.5, "rho": 0.6, "y1": 0, "y2": 0},
        {"p1": 0.5, "p2": 0.5, "rho": 0.6, "y1": 1, "y2": 1},
        {"p1": 0.5, "p2": 0.5, "rho": 0.6, "y1": 0, "y2": 0},
        {"p1": 0.5, "p2": 0.5, "rho": 0.6, "y1": 1, "y2": 0},
        {"p1": 0.5, "p2": 0.5, "rho": 0.6, "y1": 0, "y2": 1},
        {"p1": 0.0, "p2": 0.5, "rho": 0.6, "y1": 1, "y2": 1},
    ]
    score = sim_dependence.score_joint_outcome_pairs(rows)
    assert score["n"] == 6
    assert score["skipped"] == 1
    assert score["joint_log_loss_gain"] > 0
    assert score["dependent_joint_log_loss"] < score["independent_joint_log_loss"]
    assert score["production_safe"] is False


def test_joint_scorer_rejects_non_binary_results():
    score = sim_dependence.score_joint_outcome_pairs([
        {"p1": 0.5, "p2": 0.5, "rho": 0.2, "y1": 2, "y2": 1},
    ])
    assert score["n"] == 0 and score["skipped"] == 1
    assert score["improved_fraction"] is None
