"""Tests for chronological event-blocked dependence validation."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sim_dependence_validation import evaluate_rolling_folds


def test_rolling_fold_fits_only_earlier_games_and_scores_later_games():
    rng = np.random.default_rng(2027)
    rows = []
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(100):
        start = base + timedelta(days=i, hours=19)
        pred = start - timedelta(hours=2)
        latent = rng.normal()
        other = 0.65 * latent + 0.76 * rng.normal()
        for market, side, residual in (
            ("points", "home", latent), ("assists", "away", other)
        ):
            for player in range(2):
                rows.append({
                    "event_id": f"g{i}", "player_id": f"{market}-{player}",
                    "market": market, "team_side": side,
                    "predicted_at": pred.isoformat(),
                    "event_start": start.isoformat(),
                    "predicted_mean": 10.0,
                    "actual": 10.0 + residual + 0.01 * player,
                    "graded_at": (start + timedelta(hours=3)).isoformat(),
                })
    report = evaluate_rolling_folds(rows, [{
        "train_end": "2026-02-10T00:00:00Z",
        "test_end": "2026-04-11T00:00:00Z",
    }], min_events=30)
    fold = report["folds"][0]
    assert fold["train_games"] == 40
    assert fold["test_games"] == 60
    assert fold["eligible_pairs"] == 1
    assert fold["pairs"][0]["train_events"] == 40
    assert fold["pairs"][0]["test_events"] == 60
    assert report["production_safe"] is False


def test_rolling_fold_rejects_invalid_or_empty_fold_specification():
    try:
        evaluate_rolling_folds([], [])
    except ValueError:
        pass
    else:
        raise AssertionError("empty folds must be rejected")
    try:
        evaluate_rolling_folds([], [{
            "train_end": "2026-02-01T00:00:00Z",
            "test_end": "2026-01-01T00:00:00Z",
        }])
    except ValueError:
        pass
    else:
        raise AssertionError("reversed fold must be rejected")
