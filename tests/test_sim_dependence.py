"""Known-truth and point-in-time tests for shadow-only dependence estimators."""
import os
import sys
from datetime import datetime, timedelta, timezone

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


def _row(event, player, market, side, predicted_at, event_start,
         predicted_mean, actual, graded_at=None):
    row = {"event_id": event, "player_id": player, "market": market,
           "team_side": side, "predicted_at": predicted_at,
           "event_start": event_start, "predicted_mean": predicted_mean,
           "actual": actual}
    if graded_at:
        row["graded_at"] = graded_at
    return row


def test_event_builder_is_point_in_time_and_counts_games_not_players():
    rows = []
    base = datetime(2026, 2, 1, tzinfo=timezone.utc)
    for i in range(40):
        start_dt = base + timedelta(days=i, hours=19)
        pred_dt = start_dt - timedelta(hours=2)
        start, pred = start_dt.isoformat(), pred_dt.isoformat()
        graded = (start_dt + timedelta(hours=3)).isoformat()
        for side in ("home", "away"):
            for player in range(2):
                value = float(i) + (1 if side == "home" else -1) * 0.1 * player
                rows.append(_row(f"g{i}", f"{side}{player}", "points", side,
                                 pred, start, 10.0, 10.0 + value, graded))
        rows.append(_row(f"g{i}", "late", "assists", "home",
                         start, start, 1, 9))
    fit = sim_dependence.fit_event_dependence(
        rows, "2026-04-01T00:00:00Z", min_events=30)
    assert fit["events"] == 40
    assert fit["eligible_player_rows"] == 160
    assert fit["skipped"]["late_prediction"] == 40
    assert fit["production_safe"] is False
    assert len(fit["columns"]["points|home"]) == 40


def test_event_builder_excludes_events_after_training_cutoff_and_rejects_bad_cutoff():
    rows = [_row("future", "p1", "points", "home",
                 "2026-04-01T17:00:00Z", "2026-04-01T19:00:00Z", 10, 12)]
    fit = sim_dependence.fit_event_dependence(
        rows, "2026-04-01T18:00:00Z", min_events=4)
    assert fit["events"] == 0
    assert fit["skipped"]["future_event"] == 1
    try:
        sim_dependence.fit_event_dependence(rows, "not-a-date")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid cutoff should be rejected")


def test_matrix_rejects_misaligned_column_lengths():
    try:
        sim_dependence.fit_correlation_matrix({"points|home": [1, 2, 3],
                                               "points|away": [1, 2]})
    except ValueError:
        pass
    else:
        raise AssertionError("misaligned columns should be rejected")


def test_event_builder_rejects_malformed_grade_timestamp():
    rows = [_row("g1", "p1", "points", "home",
                 "2026-02-01T17:00:00Z", "2026-02-01T19:00:00Z",
                 10, 12, "not-a-timestamp")]
    fit = sim_dependence.fit_event_dependence(
        rows, "2026-03-01T00:00:00Z", min_events=4)
    assert fit["events"] == 0
    assert fit["skipped"]["late_grade"] == 1


def test_pick_outcome_dependence_learns_from_point_in_time_graded_archive():
    rng = np.random.default_rng(81)
    latent = rng.multivariate_normal([0, 0], [[1, 0.6], [0.6, 1]], size=120)
    rows = []
    for i, (a, b) in enumerate(latent):
        day = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)
        start = (day + timedelta(hours=19)).isoformat()
        pulled = (day + timedelta(hours=17)).isoformat()
        graded = (day + timedelta(hours=23)).isoformat()
        for player, market, z in (("Player A", "Points", a),
                                  ("Player B", "Assists", b)):
            result = "win" if z > 0 else "loss"
            row = {"sport": "NBA", "event_id": f"g{i}",
                   "selection": player, "market": market, "side": "Over",
                   "model_prob": 0.5, "result": result,
                   "board_pulled_at": pulled, "commence_time": start,
                   "graded_at": graded, "point": 10.5}
            rows.append(row)
            # Same player, same market and snapshot, alternate line: it must
            # not create another event/player sample.
            rows.append({**row, "point": 11.5})
        rows.append({"sport": "NBA", "event_id": f"g{i}",
                     "selection": "Player A", "market": "Points", "side": "Under",
                     "model_prob": 0.5, "result": "loss" if result == "win" else "win",
                     "board_pulled_at": pulled, "commence_time": start,
                     "graded_at": graded, "point": 9.5})
        rows.append({"sport": "NBA", "event_id": f"g{i}",
                     "selection": "Home Team", "market": "Game Total", "side": "Over",
                     "model_prob": 0.5, "result": result,
                     "board_pulled_at": pulled, "commence_time": start,
                     "graded_at": graded, "point": 220.5})
        rows.append({"sport": "NBA", "event_id": f"late{i}",
                     "selection": "Late Player", "market": "Points",
                     "side": "Over", "model_prob": 0.5, "result": "win",
                     "board_pulled_at": start, "commence_time": start,
                     "graded_at": graded})
    fit = sim_dependence.fit_pick_outcome_dependence(
        rows, "2026-06-01T00:00:00Z", min_events=30)
    pair = fit["correlations"][("NBA|assists|over", "NBA|points|over")]
    assert fit["events"] == 120
    assert fit["eligible_player_groups"] == 360
    assert not any("game total" in name for name in fit["columns"])
    assert fit["skipped"]["late_prediction"] == 120
    assert pair["n"] == 120
    assert pair["corr"] > 0.20
    assert not any({a, b} == {"NBA|points|over", "NBA|points|under"}
                   for a, b in fit["correlations"])
    assert fit["production_safe"] is False


def test_pick_outcome_dependence_rejects_future_events_and_late_grades():
    rows = [
        {"sport": "NBA", "event_id": "future", "selection": "A",
         "market": "Points", "side": "Over", "model_prob": 0.5,
         "result": "win", "board_pulled_at": "2026-04-01T17:00:00Z",
         "commence_time": "2026-04-01T19:00:00Z",
         "graded_at": "2026-04-01T23:00:00Z"},
        {"sport": "NBA", "event_id": "bad-grade", "selection": "B",
         "market": "Points", "side": "Over", "model_prob": 0.5,
         "result": "win", "board_pulled_at": "2026-02-01T17:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": "2026-02-01T18:00:00Z"},
    ]
    fit = sim_dependence.fit_pick_outcome_dependence(
        rows, "2026-04-01T18:00:00Z", min_events=4)
    assert fit["events"] == 0
    assert fit["skipped"]["future_event"] == 1
    assert fit["skipped"]["late_grade"] == 1



def test_pick_outcome_training_excludes_grades_not_available_at_cutoff():
    cutoff = "2026-02-02T00:00:00Z"
    rows = [
        {"sport": "NBA", "event_id": "already-graded", "selection": "A",
         "market": "Points", "side": "Over", "model_prob": 0.5,
         "result": "win", "board_pulled_at": "2026-02-01T17:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": "2026-02-01T23:00:00Z"},
        {"sport": "NBA", "event_id": "not-yet-graded", "selection": "B",
         "market": "Points", "side": "Over", "model_prob": 0.5,
         "result": "win", "board_pulled_at": "2026-02-01T17:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": cutoff},
    ]
    fit = sim_dependence.fit_pick_outcome_dependence(
        rows, cutoff, min_events=4)
    assert fit["events"] == 1
    assert fit["eligible_player_groups"] == 1
    assert fit["skipped"]["not_graded_by_cutoff"] == 1
    assert fit["event_ids"] == ["NBA|already-graded"]


def test_pick_outcome_dependence_selects_one_canonical_alt_line():
    rows = [
        {"sport": "NBA", "event_id": "g1", "selection": "A",
         "market": "Points", "side": "Over", "model_prob": 0.50,
         "result": "loss", "board_pulled_at": "2026-02-01T16:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": "2026-02-01T23:00:00Z", "point": 23.5},
        {"sport": "NBA", "event_id": "g1", "selection": "A",
         "market": "Points", "side": "Over", "model_prob": 0.80,
         "result": "win", "board_pulled_at": "2026-02-01T18:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": "2026-02-01T23:00:00Z", "point": 20.5},
        {"sport": "NBA", "event_id": "g1", "selection": "A",
         "market": "Points", "side": "Over", "model_prob": 0.51,
         "result": "loss", "board_pulled_at": "2026-02-01T18:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": "2026-02-01T23:00:00Z", "point": 24.5},
        {"sport": "NBA", "event_id": "g1", "selection": "B",
         "market": "Assists", "side": "Over", "model_prob": 0.50,
         "result": "win", "board_pulled_at": "2026-02-01T17:00:00Z",
         "commence_time": "2026-02-01T19:00:00Z",
         "graded_at": "2026-02-01T23:00:00Z", "point": 4.5},
    ]
    fit = sim_dependence.fit_pick_outcome_dependence(
        rows, "2026-02-02T00:00:00Z", min_events=4)
    assert fit["eligible_player_groups"] == 2
    assert fit["columns"]["NBA|points|over"] == [
        (0.0 - 0.51) / (0.51 * 0.49) ** 0.5
    ]



def test_pick_outcome_dependence_excludes_period_totals_but_keeps_player_total_bases():
    assert sim_dependence.is_non_player_market("1H Total")
    assert sim_dependence.is_non_player_market("1Q Total")
    assert sim_dependence.is_non_player_market("1P Total")
    assert sim_dependence.is_non_player_market("1st Half Total")
    assert sim_dependence.is_non_player_market("2nd Period Team Total")
    assert not sim_dependence.is_non_player_market("Total Bases")
    assert not sim_dependence.is_non_player_market("Points")
