"""Tests for Role-Shift Radar's opportunity-only signal detection."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import role_shift


def _rows(recent, baseline, metric="minutes", player="Test Player"):
    values = list(recent) + list(baseline)
    return [
        {"player_name": player, "player_key": player.lower().replace(" ", "_"),
         "espn_event_id": str(i), "game_date": f"2026-12-{20-i:02d}",
         "played": True, "stats": {metric: value}}
        for i, value in enumerate(values)
    ]


def test_nba_minutes_increase_requires_sustained_opportunity_change():
    rows = _rows([36, 35, 37], [28, 29, 27, 30, 28, 29])
    out = role_shift.analyze(rows, "NBA")
    assert len(out) == 1
    signal = out[0]["signals"][0]
    assert signal["metric"] == "Minutes"
    assert signal["direction"] == "up"
    assert signal["recent_n"] == 3 and signal["baseline_n"] == 6


def test_one_game_spike_does_not_trigger():
    rows = _rows([45, 28, 29], [28, 29, 27, 30, 28, 29])
    assert role_shift.analyze(rows, "NBA") == []


def test_insufficient_history_does_not_trigger():
    rows = _rows([36, 35, 37], [28, 29])
    assert role_shift.analyze(rows, "NBA") == []


def test_nfl_targets_and_carries_are_opportunity_signals():
    rows = []
    for i, (targets, carries) in enumerate([(8, 3), (9, 2), (8, 4),
                                             (3, 2), (3, 3), (2, 2),
                                             (3, 2), (2, 3), (3, 2)]):
        rows.append({"player_name": "Receiver", "espn_event_id": str(i),
                     "game_date": f"2026-12-{20-i:02d}", "played": True,
                     "stats": {"targets": targets, "rushingAttempts": carries}})
    out = role_shift.analyze(rows, "NFL")
    assert len(out) == 1
    assert out[0]["direction"] == "up"
    assert out[0]["signals"][0]["metric"] == "Targets"


def test_mixed_usage_is_not_flattened_into_one_direction():
    rows = _rows([36, 35, 37], [28, 29, 27, 30, 28, 29])
    # Add field-goal attempts with a sustained decline while minutes rise.
    for i, row in enumerate(rows):
        row["stats"]["fieldGoalsAttempted"] = [8, 8, 9, 13, 14, 12, 13, 12, 14][i]
    out = role_shift.analyze(rows, "NBA")
    assert out[0]["direction"] == "mixed"
    assert {s["direction"] for s in out[0]["signals"]} == {"up", "down"}


def test_unsupported_league_and_malformed_rows_are_safe():
    assert role_shift.analyze([None, {"player_name": "x", "stats": []}], "MLS") == []


def test_radar_is_wired_as_a_sport_aware_tools_view():
    root = os.path.join(os.path.dirname(__file__), "..")
    app = open(os.path.join(root, "app.py"), encoding="utf-8").read()
    assert '"📡 Role-Shift Radar"' in app
    assert 'elif section == "📡 Role-Shift Radar"' in app
    assert 'role_shift.analyze(rows or [], sport)' in app
    assert "never changes live probabilities or recommendations" in app
