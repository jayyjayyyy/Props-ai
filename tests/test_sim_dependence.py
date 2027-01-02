"""Known-truth tests for shadow-only dependence estimators."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sim_dependence  # noqa: E402


def test_shrunk_correlation_recovers_large_sample_relationship():
    rng = np.random.default_rng(42)
    x = rng.normal(size=12000)
    y = 0.55 * x + np.sqrt(1 - 0.55 ** 2) * rng.normal(size=len(x))
    fit = sim_dependence.fit_residual_correlation(zip(x, y), prior=0.0)
    assert fit["n"] == len(x)
    assert abs(fit["raw_corr"] - 0.55) < 0.04
    assert abs(fit["corr"] - 0.55) < 0.04
    assert fit["source"] == "sample"


def test_small_samples_are_shrunk_to_prior_and_degenerate_data_falls_back():
    rng = np.random.default_rng(7)
    x = rng.normal(size=12)
    y = -x + rng.normal(scale=0.2, size=12)
    fit = sim_dependence.fit_residual_correlation(zip(x, y), prior=0.12,
                                                  min_pairs=30)
    assert fit == {"corr": 0.12, "raw_corr": None, "n": 12,
                   "weight": 0.0, "source": "prior"}
    flat = sim_dependence.fit_residual_correlation([(1, i) for i in range(50)],
                                                   prior=-0.08)
    assert flat["corr"] == -0.08 and flat["source"] == "prior"


def test_pairwise_matrix_uses_shared_finite_rows_and_caps_extremes():
    columns = {"points": [1, 2, 3, 4, 5, 6],
               "assists": [2, 4, 6, 8, 10, 12],
               "rebounds": [6, 5, 4, 3, 2, 1]}
    matrix = sim_dependence.fit_correlation_matrix(
        columns, min_pairs=4, shrink_k=0, max_abs=0.7)
    assert matrix[("points", "assists")]["corr"] == 0.7
    assert matrix[("points", "rebounds")]["corr"] == -0.7
    assert matrix[("points", "assists")]["n"] == 6
