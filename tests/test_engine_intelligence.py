"""Tests for point-in-time engine health diagnostics."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import engine_intelligence as ei


def test_calibration_metrics_and_sample_uses_distinct_games():
    rows = []
    for i in range(60):
        rows.append({"sport": "NBA", "market": "Points",
                     "event_id": f"g{i}", "model_prob": 0.6,
                     "result": "win" if i < 36 else "loss",
                     "price": -110, "side": "Over",
                     "model_checks": {"minutes": 0.58, "usage": 0.62}})
    report = ei.analyze(rows)
    overall = report["overall"]
    assert overall["n"] == 60 and overall["games"] == 60
    assert overall["hit_rate"] == 0.6
    assert overall["sample"] == "early"
    assert overall["brier"] is not None and overall["log_loss"] is not None
    assert overall["hit_rate_ci95"][0] < 0.6 < overall["hit_rate_ci95"][1]
    assert {x["component"] for x in report["components"]} == {"minutes", "usage"}
    assert len(report["markets"]) == 1


def test_alt_lines_do_not_inflate_game_sample():
    rows = []
    for i in range(40):
        for line in (20.5, 21.5, 22.5):
            rows.append({"sport": "NBA", "market": "Points",
                         "event_id": f"g{i}", "point": line,
                         "model_prob": 0.55, "result": "win",
                         "price": 100, "side": "Over"})
    result = ei.analyze(rows)["overall"]
    assert result["n"] == 120
    assert result["games"] == 40
    assert result["effective_n"] == 40
    assert result["cluster_design_effect"] == 3
    assert result["sample"] == "thin"
    # Three correlated alternate lines per game count as one effective sample.
    assert result["hit_rate_ci95"][0] < 0.93


def test_clv_requires_matching_same_line_pre_game_snapshot():
    outcomes = [{
        "sport": "NBA", "market": "Points", "selection": "Player A",
        "side": "Over", "point": 20.5, "event_id": "g1",
        "commence_time": "2026-12-23T20:00:00Z",
        "market_prob": 0.50, "model_prob": 0.60,
        "result": "win", "price": -110,
    }]
    snapshots = [
        {"sport": "NBA", "market": "Points", "selection": "Player A",
         "side": "Over", "point": 20.5, "event_id": "g1",
         "taken_at": "2026-12-23T18:00:00Z", "fair_prob": 0.56},
        # Post-tip snapshots must never be treated as closing pregame data.
        {"sport": "NBA", "market": "Points", "selection": "Player A",
         "side": "Over", "point": 20.5, "event_id": "g1",
         "taken_at": "2026-12-23T20:01:00Z", "fair_prob": 0.80},
        # A snapshot from another event must not be reused for this player.
        {"sport": "NBA", "market": "Points", "selection": "Player A",
         "side": "Over", "point": 20.5, "event_id": "g2",
         "taken_at": "2026-12-23T19:30:00Z", "fair_prob": 0.95},
        # A different line is not a same-line CLV match.
        {"sport": "NBA", "market": "Points", "selection": "Player A",
         "side": "Over", "point": 21.5, "event_id": "g1",
         "taken_at": "2026-12-23T19:00:00Z", "fair_prob": 0.70},
    ]
    result = ei.analyze(outcomes, snapshots)["overall"]
    assert result["clv_n"] == 1
    assert abs(result["clv_pp"] - 6.0) < 1e-9
    assert result["line_move_n"] == 1
    assert result["line_move_avg"] == 1.0


def test_invalid_data_and_unknown_prices_are_not_guessed():
    rows = [
        {"sport": "NFL", "market": "Rush Yds", "event_id": "g1",
         "model_prob": float("nan"), "p_cal": 0.65,
         "result": "win", "price": None},
        {"sport": "NFL", "market": "Rush Yds", "event_id": "g2",
         "model_prob": 150.0, "result": "loss", "price": -110},
        {"sport": "NFL", "market": "Rush Yds", "event_id": "g3",
         "model_prob": 0.6, "result": "push", "price": -110},
    ]
    result = ei.analyze(rows)["overall"]
    assert result["n"] == 1
    assert result["pushes"] == 1
    assert result["profit_units"] is None


def test_failure_profile_reports_only_observed_direction():
    rows = [
        {"result": "loss", "side": "Over", "model_prob": 0.7},
        {"result": "loss", "side": "Under", "model_prob": 0.6},
        {"result": "push", "side": "Over"},
        {"result": "win", "side": "Over"},
    ]
    profile = ei.failure_profile(rows)
    assert profile == {"over_misses": 1, "under_misses": 1,
                       "pushes": 1, "missing_probability": 2,
                       "graded": 3}

def test_market_relative_line_ranges_are_separate():
    rows = []
    for i in range(90):
        rows.append({"sport": "NBA", "market": "Points", "event_id": f"g{i}",
                     "selection": f"Player {i}", "side": "Over",
                     "point": float(i % 30) + 0.5, "model_prob": 0.55,
                     "result": "win" if i % 2 else "loss", "price": -110})
    bands = ei.line_range_report(rows, min_rows=10)
    assert {r["line_band"] for r in bands} == {"low", "middle", "high"}
    assert all(r["sport"] == "NBA" and r["market"] == "Points" for r in bands)



def test_uneven_props_per_game_use_cluster_effective_sample_size():
    rows = []
    # One game contributes ten props; ten other games contribute one each.
    for line in range(10):
        rows.append({"sport": "NBA", "market": "Points", "event_id": "busy",
                     "point": 20.5 + line, "model_prob": 0.6,
                     "result": "win", "price": -110})
    for i in range(10):
        rows.append({"sport": "NBA", "market": "Points", "event_id": f"g{i}",
                     "point": 20.5, "model_prob": 0.6,
                     "result": "win", "price": -110})
    result = ei.analyze(rows)["overall"]
    expected = (20 * 20) / (10 * 10 + 10)
    assert result["n"] == 20
    assert result["games"] == 11
    assert abs(result["effective_n"] - expected) < 1e-9
    assert result["effective_n"] < result["games"]
    assert result["cluster_design_effect"] > 1
    assert result["hit_rate_ci95"][0] < 0.6 < result["hit_rate_ci95"][1]


def test_missing_event_ids_are_treated_as_independent_rows():
    rows = [{"sport": "NFL", "market": "Receptions", "model_prob": 0.6,
             "result": "win", "price": -110} for _ in range(8)]
    result = ei.analyze(rows)["overall"]
    assert result["games"] == 0
    assert result["effective_n"] == 8


def test_mixed_naive_and_offset_timestamps_are_normalized_to_utc():
    outcomes = [{
        "sport": "NBA", "market": "Points", "selection": "Player B",
        "side": "Over", "point": 18.5, "event_id": "g-time",
        "commence_time": "2026-12-23T20:00:00Z",
        "market_prob": 0.50, "model_prob": 0.60,
        "result": "win", "price": -110,
    }]
    snapshots = [
        # Naive archive timestamps are consistently interpreted as UTC.
        {"sport": "NBA", "market": "Points", "selection": "Player B",
         "side": "Over", "point": 18.5, "event_id": "g-time",
         "taken_at": "2026-12-23T18:00:00", "fair_prob": 0.54},
        # Explicit offsets are converted to UTC before the latest snapshot
        # is selected; 21:00+02:00 is 19:00Z.
        {"sport": "NBA", "market": "Points", "selection": "Player B",
         "side": "Over", "point": 18.5, "event_id": "g-time",
         "taken_at": "2026-12-23T21:00:00+02:00", "fair_prob": 0.58},
        # This is 20:30Z and must be excluded as post-commencement.
        {"sport": "NBA", "market": "Points", "selection": "Player B",
         "side": "Over", "point": 18.5, "event_id": "g-time",
         "taken_at": "2026-12-23T22:30:00+02:00", "fair_prob": 0.90},
    ]
    result = ei.analyze(outcomes, snapshots)["overall"]
    assert result["clv_n"] == 1
    assert abs(result["clv_pp"] - 8.0) < 1e-9



def test_non_american_prices_are_excluded_from_historical_roi():
    rows = [
        {"sport": "NFL", "market": "Rush Yds", "event_id": "g1",
         "model_prob": 0.6, "result": "win", "price": -110},
        {"sport": "NFL", "market": "Rush Yds", "event_id": "g2",
         "model_prob": 0.6, "result": "win", "price": -50},
        {"sport": "NFL", "market": "Rush Yds", "event_id": "g3",
         "model_prob": 0.6, "result": "win", "price": 50},
    ]
    result = ei.analyze(rows)["overall"]
    assert result["n"] == 3
    assert abs(result["profit_units"] - (100 / 110)) < 1e-9
    assert abs(result["roi"] - (100 / 110)) < 1e-9


def test_whitespace_event_ids_remain_independent_for_sample_size():
    rows = [{"sport": "NFL", "market": "Receptions", "event_id": "   ",
             "model_prob": 0.6, "result": "win", "price": -110}
            for _ in range(8)]
    result = ei.analyze(rows)["overall"]
    assert result["games"] == 0
    assert result["effective_n"] == 8


def test_blank_event_ids_cannot_match_snapshots_for_clv_or_line_movement():
    outcomes = [{
        "sport": "NBA", "market": "Points", "selection": "Player A",
        "side": "Over", "point": 20.5, "event_id": " ",
        "commence_time": "2026-12-23T20:00:00Z",
        "market_prob": 0.50, "model_prob": 0.60,
        "result": "win", "price": -110,
    }]
    snapshots = [{
        "sport": "NBA", "market": "Points", "selection": "Player A",
        "side": "Over", "point": 20.5, "event_id": " ",
        "taken_at": stamp, "fair_prob": fair,
    } for stamp, fair in (
        ("2026-12-23T18:00:00Z", 0.55),
        ("2026-12-23T19:00:00Z", 0.58),
    )]
    result = ei.analyze(outcomes, snapshots)["overall"]
    assert result["clv_n"] == 0
    assert result["line_move_n"] == 0



def test_snapshot_matching_normalizes_feed_label_whitespace_and_case():
    outcomes = [{
        "sport": " nba ", "market": " POINTS ", "selection": " Player A ",
        "side": " OVER ", "point": 20.5, "event_id": " G1 ",
        "commence_time": "2026-12-23T20:00:00Z",
        "market_prob": 0.50, "model_prob": 0.60,
        "result": "win", "price": -110,
    }]
    snapshots = [
        {"sport": "NBA", "market": "points", "selection": "player a",
         "side": "over", "point": 20.5, "event_id": "g1",
         "taken_at": "2026-12-23T18:00:00Z", "fair_prob": 0.55},
        {"sport": " nba ", "market": " POINTS ", "selection": " Player A ",
         "side": " OVER ", "point": 20.5, "event_id": " G1 ",
         "taken_at": "2026-12-23T19:00:00Z", "fair_prob": 0.58},
    ]
    result = ei.analyze(outcomes, snapshots)["overall"]
    assert result["clv_n"] == 1
    assert abs(result["clv_pp"] - 8.0) < 1e-9
    assert result["line_move_n"] == 1



def test_cluster_sample_size_normalizes_sport_and_event_id_variants():
    rows = [
        {"sport": "NBA", "market": "Points", "event_id": "Game-1",
         "point": 20.5, "model_prob": 0.6, "result": "win", "price": -110},
        {"sport": " nba ", "market": "Points", "event_id": " game-1 ",
         "point": 21.5, "model_prob": 0.6, "result": "loss", "price": -110},
    ]
    result = ei.analyze(rows)["overall"]
    assert result["n"] == 2
    assert result["games"] == 1
    assert result["effective_n"] == 1



def test_analyze_groups_market_labels_with_case_and_whitespace_variants():
    rows = [
        {"sport": "NBA", "market": "Points", "event_id": "g1",
         "selection": "Player A", "model_prob": 0.6, "result": "win"},
        {"sport": " nba ", "market": " points  ", "event_id": "g2",
         "selection": "Player B", "model_prob": 0.6, "result": "loss"},
    ]
    result = ei.analyze(rows)
    assert len(result["markets"]) == 1
    assert result["markets"][0]["n"] == 2
    assert result["markets"][0]["sport"] == "NBA"
    assert result["markets"][0]["market"] == "Points"
    assert len(ei.analyze(rows, sport=" NBA ")["markets"]) == 1



def test_failure_profile_uses_same_probability_fallbacks_as_metrics():
    rows = [
        {"result": "win", "model_prob": None, "p_cal": None, "prob": 0.63},
        {"result": "loss", "model_prob": float("nan"), "p_cal": 0.58},
        {"result": "win", "model_prob": None, "p_cal": None, "prob": None},
    ]
    profile = ei.failure_profile(rows)
    assert profile["graded"] == 3
    assert profile["missing_probability"] == 1


def test_failure_profile_normalizes_result_and_side_whitespace():
    profile = ei.failure_profile([
        {"result": " loss ", "side": " OVER ", "model_prob": 0.6},
        {"result": " PUSH "},
    ])
    assert profile["graded"] == 1
    assert profile["over_misses"] == 1
    assert profile["pushes"] == 1



def test_line_range_report_normalizes_market_and_sport_labels():
    rows = []
    for i in range(90):
        rows.append({
            "sport": "NBA" if i % 2 == 0 else " nba ",
            "market": "Points" if i % 2 == 0 else " points ",
            "event_id": f"g{i}", "selection": f"Player {i}",
            "side": "Over", "point": float(i % 30) + 0.5,
            "model_prob": 0.55, "result": "win" if i % 2 else "loss",
            "price": -110,
        })
    reports = ei.line_range_report(rows, min_rows=10)
    assert len(reports) == 3
    assert {r["sport"] for r in reports} == {"NBA"}
    assert {r["market"] for r in reports} == {"Points"}
    assert len(ei.line_range_report(rows, sport=" NBA ", min_rows=10)) == 3
