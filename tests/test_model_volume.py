"""Regression tests for weighted volume features in player prop projections."""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import model


def test_weighted_attempt_moments_keep_weights_attached_to_game():
    # Game 2 has no attempt log. Its missing value must not shift Game 3's
    # 0.25 weight into the second slot (which would over-weight Game 3).
    mean, variance = model._weighted_mean_var([10, 20], [1.0, 0.25])
    assert math.isclose(mean, 12.0, rel_tol=1e-12)
    assert math.isclose(variance, 16.0, rel_tol=1e-12)


def test_weighted_attempt_moments_ignore_invalid_and_zero_weight_pairs():
    mean, variance = model._weighted_mean_var(
        [10, float("nan"), 30, 40], [1.0, 1.0, 0.0, -1.0]
    )
    assert mean == 10.0
    assert variance == 0.0


def test_weighted_attempt_moments_empty_is_safe():
    assert model._weighted_mean_var([], []) == (0.0, 0.0)
