"""Tests for Role-Shift Radar's opportunity-only signal detection."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import role_shift


def _rows(recent, baseline, metric="minutes", player="Test Player"):
    values = list(recent) + list(baseline)
    return [
        {"player_name": player, "player_key": role_shift.player_key(player),
         "espn_event_id": str(i), "game_date": f"2026-12-{20-i:02d}T12:00:00Z",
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
    assert "role_shift_shadow_panel(sport)" in app
    assert "role-feature validation" in app



def test_pregame_feature_snapshot_excludes_same_day_games():
    rows = _rows([29, 28, 30], [28, 29, 27, 30, 28, 29])
    # A same-day spike must not enter the snapshot for an event on that date.
    rows.append({
        "player_name": "Test Player", "player_key": "test_player",
        "espn_event_id": "same-day", "game_date": "2026-12-23T18:00:00Z",
        "played": True, "stats": {"minutes": 48},
    })
    feature = role_shift.feature_for_pick(
        rows, "NBA", "Test Player", "2026-12-23T23:00:00Z")
    assert feature and feature["eligible"] is True
    assert feature["direction"] == "none"
    assert feature["feature_cutoff"] < "2026-12-23"
    assert feature["games_seen"] == 9


def test_pregame_feature_snapshot_captures_sustained_signal_and_is_compact():
    rows = _rows([36, 35, 37], [28, 29, 27, 30, 28, 29])
    feature = role_shift.feature_for_pick(
        rows, "NBA", "Test Player", "2026-12-23T23:00:00Z")
    assert feature and feature["eligible"] is True
    assert feature["direction"] == "up"
    assert feature["strength_pct"] >= 20
    assert "signals" not in feature
    assert feature["feature_cutoff"] < "2026-12-23"
    assert feature["v"] == 1


def test_pregame_feature_snapshot_rejects_same_day_only_history():
    rows = _rows([36, 35, 37], [28, 29, 27, 30, 28, 29])
    same_day = [dict(r, game_date="2026-12-23T08:00:00Z") for r in rows]
    assert role_shift.feature_for_pick(
        same_day, "NBA", "Test Player", "2026-12-23T23:00:00Z") is None



def test_duplicate_rows_do_not_inflate_role_history_sample():
    rows = _rows([36, 35, 37], [28, 29, 27, 30, 28, 29])
    rows.extend(dict(rows[0]) for _ in range(5))
    feature = role_shift.feature_for_pick(
        rows, "NBA", "Test Player", "2026-12-23T23:00:00Z")
    assert feature["games_seen"] == 9

    short = rows[:5]
    short.extend(dict(short[0]) for _ in range(5))
    assert role_shift.feature_for_pick(
        short, "NBA", "Test Player", "2026-12-23T23:00:00Z") is None



def test_role_snapshot_is_saved_in_existing_book_probability_metadata():
    import core
    feature = {
        "v": 1, "eligible": True, "direction": "up",
        "strength_pct": 18.0, "games_seen": 8,
        "feature_cutoff": "2026-12-21", "signals": [],
    }
    meta = core.prob_meta({"role_shift_feature": feature})
    assert meta["_meta_role_shift"] == feature



def test_utc_offset_cannot_make_a_future_game_look_pregame():
    rows = _rows([29, 28, 30], [28, 29, 27, 30, 28, 29])
    rows.append({
        "player_name": "Test Player",
        "player_key": role_shift.player_key("Test Player"),
        "espn_event_id": "offset-future", "game_date": "2026-12-23T23:30:00-05:00",
        "played": True, "stats": {"minutes": 48},
    })
    feature = role_shift.feature_for_pick(
        rows, "NBA", "Test Player", "2026-12-24T01:00:00Z")
    assert feature and feature["direction"] == "none"
    assert feature["games_seen"] == 9
    assert feature["feature_cutoff"] < "2026-12-24"



def test_date_only_game_logs_are_not_accepted_as_proven_pregame_data():
    rows = _rows([36, 35, 37], [28, 29, 27, 30, 28, 29])
    rows = [dict(r, game_date=r["game_date"][:10]) for r in rows]
    assert role_shift.feature_for_pick(
        rows, "NBA", "Test Player", "2026-12-23T23:00:00Z") is None



def test_role_feature_is_market_specific_for_nfl_opportunity():
    rows = []
    usage = [(8, 1), (9, 1), (8, 1),
             (3, 6), (3, 7), (2, 6), (3, 6), (2, 7), (3, 6)]
    for i, (targets, carries) in enumerate(usage):
        rows.append({
            "player_name": "Receiver",
            "player_key": role_shift.player_key("Receiver"),
            "espn_event_id": str(i),
            "game_date": f"2026-12-{20-i:02d}T12:00:00Z",
            "played": True,
            "stats": {"targets": targets, "rushingAttempts": carries},
        })
    target = "2026-12-23T23:00:00Z"
    receiving = role_shift.feature_for_pick(rows, "NFL", "Receiver", target, "Rec Yds")
    rushing = role_shift.feature_for_pick(rows, "NFL", "Receiver", target, "Rush Yds")
    combo = role_shift.feature_for_pick(rows, "NFL", "Receiver", target, "Rush+Rec Yds")
    assert receiving["direction"] == "up"
    assert rushing["direction"] == "down"
    assert combo["direction"] == "mixed"


def test_role_feature_uses_market_relevant_nba_metrics():
    rows = []
    usage = [(36, 8), (35, 8), (37, 9),
             (28, 13), (29, 14), (27, 12),
             (30, 13), (28, 12), (29, 14)]
    for i, (minutes, attempts) in enumerate(usage):
        rows.append({
            "player_name": "Guard", "player_key": role_shift.player_key("Guard"),
            "espn_event_id": str(i),
            "game_date": f"2026-12-{20-i:02d}T12:00:00Z",
            "played": True,
            "stats": {"minutes": minutes, "fieldGoalsAttempted": attempts},
        })
    target = "2026-12-23T23:00:00Z"
    points = role_shift.feature_for_pick(rows, "NBA", "Guard", target, "Points")
    rebounds = role_shift.feature_for_pick(rows, "NBA", "Guard", target, "Rebounds")
    assert points["direction"] == "mixed"
    assert rebounds["direction"] == "up"
