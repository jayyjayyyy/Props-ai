"""Tests for point-in-time historical prop systems."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import system_builder as sb

NOW = datetime(2026, 12, 22, 20, 0, tzinfo=timezone.utc)


def row(i, result="win", **extra):
    return {
        "pick_key": str(i), "sport": "NBA", "market": "Points",
        "verdict": "PLAY", "side": "Over", "prob": 65,
        "price": -110, "result": result,
        "commence_time": f"2026-12-{i:02d}T18:00:00+00:00",
        "board_pulled_at": f"2026-12-{i:02d}T17:00:00+00:00",
        **extra,
    }


def test_filters_and_flat_stake_roi():
    rows = [row(1), row(2, "loss"), row(3, "win", sport="NFL")]
    out = sb.evaluate(rows, sport="NBA", market="Points", verdict="PLAY",
                      side="Over", min_prob=0.60, now=NOW)
    assert out["n"] == 2 and out["wins"] == 1 and out["losses"] == 1
    assert abs(out["roi"] - (((100 / 110) - 1) / 2)) < 1e-9
    assert out["sample_strength"] == "not meaningful"


def test_post_tip_and_missing_data_are_excluded():
    rows = [
        row(1),
        row(2, board_pulled_at="2026-12-02T19:00:00+00:00"),
        row(3, board_pulled_at=None),
        row(4, price=None),
        row(5, result="pending"),
    ]
    out = sb.evaluate(rows, now=NOW)
    assert out["n"] == 1
    assert out["excluded"]["post_tip"] == 1
    assert out["excluded"]["missing_timestamp"] == 1
    assert out["excluded"]["missing_price"] == 1
    assert out["excluded"]["missing_outcome"] == 1


def test_probability_normalization_and_price_signs():
    assert sb._prob(65) == 0.65
    assert sb._prob(0.65) == 0.65
    assert sb._decimal_odds(100) == 2.0
    assert abs(sb._decimal_odds(-200) - 1.5) < 1e-9


def test_empty_system_is_explicit():
    out = sb.evaluate([], now=NOW)
    assert out["n"] == 0 and out["roi"] is None
    assert out["sample_strength"] == "not meaningful"


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
    print("system builder tests passed")


def test_calibration_buckets_compare_expected_and_actual_rates():
    rows = [row(1, "win", prob=62), row(2, "loss", prob=64),
            row(3, "win", prob=72)]
    out = sb.evaluate(rows, now=NOW)
    assert out["calibration"] == [
        {"Probability band": "60–65%", "Picks": 2,
         "Average chance": 0.63, "Actual hit rate": 0.5},
        {"Probability band": "70–75%", "Picks": 1,
         "Average chance": 0.72, "Actual hit rate": 1.0},
    ]


def test_pushes_and_voids_are_not_losses_or_missing_outcomes():
    rows = [row(1, "win"), row(2, "loss"), row(3, "push"),
            row(4, "void"), row(5, "tie"), row(6, "refunded")]
    out = sb.evaluate(rows, now=NOW)
    assert out["n"] == 2
    assert out["wins"] == 1 and out["losses"] == 1
    assert out["excluded"]["push"] == 2
    assert out["excluded"]["void"] == 2
    assert out["excluded"]["missing_outcome"] == 0
    assert abs(out["roi"] - (((100 / 110) - 1) / 2)) < 1e-9
    assert len(out["calibration"]) == 1


def test_chronological_holdout_keeps_game_starts_separate():
    rows = [row(i, "win" if i % 2 else "loss") for i in range(1, 21)]
    out = sb.evaluate(rows, now=NOW)
    holdout = out["holdout"]
    assert holdout["available"] is True
    assert holdout["split"].startswith("Chronological 70/30")
    assert holdout["train"]["n"] == 14
    assert holdout["test"]["n"] == 6
    assert holdout["train"]["wins"] + holdout["train"]["losses"] == 14
    assert holdout["test"]["wins"] + holdout["test"]["losses"] == 6
    assert holdout["test"]["brier"] >= 0


def test_chronological_holdout_requires_enough_distinct_games():
    out = sb.evaluate([row(i) for i in range(1, 7)], now=NOW)
    assert out["holdout"]["available"] is False
    assert "10 distinct game start times" in out["holdout"]["reason"]


def test_cutoff_accepts_naive_and_offset_aware_timestamps():
    rows = [
        row(21, commence_time="2026-12-21T18:00:00",
            board_pulled_at="2026-12-21T17:00:00"),
        row(22, commence_time="2026-12-21T13:00:00-05:00",
            board_pulled_at="2026-12-21T12:00:00-05:00"),
    ]
    out = sb.evaluate(rows, days=2, now=NOW)
    assert out["n"] == 2
    assert sb._parse_time("2026-12-21T18:00:00Z") == sb._parse_time(
        "2026-12-21T13:00:00-05:00")


def test_holdout_collapses_equivalent_timezone_spellings():
    rows = [row(i, "win" if i % 2 else "loss") for i in range(1, 21)]
    # These are the same kickoff instant, despite different string spellings.
    rows[1]["commence_time"] = "2026-12-01T13:00:00-05:00"
    rows[1]["board_pulled_at"] = "2026-12-01T12:00:00-05:00"
    out = sb.evaluate(rows, now=NOW)
    holdout = out["holdout"]
    assert holdout["available"] is True
    assert holdout["distinct_start_times"] == 19
    assert holdout["train"]["n"] == 14
    assert holdout["test"]["n"] == 6
    assert holdout["test_start"].endswith("+00:00")


def test_invalid_timestamp_and_non_american_prices_are_excluded():
    rows = [
        row(1, board_pulled_at="not-a-time"),
        row(2, commence_time="not-a-time"),
        row(3, price=-50),
        row(4, price=0),
        row(5, price=50),
        row(6, price=-110),
    ]
    out = sb.evaluate(rows, now=NOW)
    assert out["n"] == 1
    assert out["excluded"]["missing_timestamp"] == 2
    assert out["excluded"]["missing_price"] == 3
    assert sb._decimal_odds(-50) is None
    assert sb._decimal_odds(50) is None
    assert sb._decimal_odds(-110) == 1 + 100 / 110
