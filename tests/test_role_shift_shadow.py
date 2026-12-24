"""Walk-forward tests for the role-shift shadow challenger."""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import role_shift_shadow as rs


def _rows(n=320, start=date(2026, 1, 1), direction="up",
          hit_rate_pattern=True):
    out = []
    for i in range(n):
        day = start + timedelta(days=i)
        cutoff = day - timedelta(days=1)
        outcome = 1 if (i % 10) < 7 else 0
        out.append({
            "league": "NBA", "market": "Points",
            "commence_time": day.isoformat() + "T23:00:00+00:00",
            "event_id": f"game-{i}", "outcome": outcome,
            "current_prob": 0.50, "market_prob": 0.50,
            "challenger_prob": 0.50,
            "role_shift": {
                "v": 1, "eligible": True, "direction": direction,
                "strength_pct": 25.0,
                "feature_cutoff": cutoff.isoformat(),
                "signals": [{"metric": "Minutes", "direction": "up",
                             "change_pct": 25.0}],
            },
        })
    return out


def test_walk_forward_role_adjustment_uses_only_prior_days_and_beats_controls():
    report = rs.evaluate(_rows())
    assert report["groups_n"] == 1
    row = report["groups"][0]
    # First 50 distinct games train; only later games are evaluated.
    assert row["test_games"] == 270
    assert row["test_rows"] == 270
    assert row["adjusted_brier"] < row["base_brier"]
    assert row["adjusted_log_loss"] < row["base_log_loss"]
    assert row["beats_current"] and row["beats_market"]
    assert row["promotion_gate"] is True
    assert row["mean_adjustment_pp"] <= 3.0


def test_no_adjustment_is_scored_before_minimum_training_games():
    report = rs.evaluate(_rows(49))
    assert report["groups_n"] == 0
    assert report["evaluated_rows"] == 0


def test_same_day_role_snapshots_cannot_be_used_as_pregame_features():
    rows = _rows(80)
    rows[0]["role_shift"]["feature_cutoff"] = rows[0]["commence_time"]
    rows[1]["role_shift"]["feature_cutoff"] = "2027-01-01T00:00:00+00:00"
    report = rs.evaluate(rows)
    assert report["rejected_rows"] == 2
    assert report["groups"][0]["test_games"] == 28


def test_directions_and_markets_are_evaluated_independently():
    rows = _rows(80)
    rows += _rows(80, start=date(2026, 1, 1), direction="down")
    for i, row in enumerate(rows[80:]):
        row["market"] = "Rebounds"
        row["event_id"] = f"reb-{i}"
    report = rs.evaluate(rows)
    assert {(x["market"], x["direction"]) for x in report["groups"]} == {
        ("Points", "up"), ("Rebounds", "down")}
    assert all(x["test_games"] == 30 for x in report["groups"])


def test_report_is_explicitly_shadow_only():
    report = rs.evaluate(_rows(80))
    assert report["policy"]["live_probabilities_changed"] is False
    assert report["policy"]["same_day_events_are_held_out_together"] is True



def test_no_shift_control_can_never_pass_role_promotion_gate():
    report = rs.evaluate(_rows(320, direction="none"))
    assert report["groups"]
    assert report["groups"][0]["meaningful"] is True
    assert report["groups"][0]["promotion_gate"] is False

def test_promotion_confidence_weights_independent_games_not_prop_rows():
    rows = []
    # One game has many props, all showing a modest improvement.
    for _ in range(20):
        rows.append({"event": "busy-game", "outcome": 1,
                     "base": 0.50, "adjusted": 0.52})
    # A second independent game moves in the opposite direction.
    rows.append({"event": "single-game", "outcome": 0,
                 "base": 0.50, "adjusted": 0.55})
    result = rs._event_brier_improvement(rows, "base")
    assert result["events"] == 2
    # Equal event weighting exposes that the second game got worse,
    # while row weighting would let the 20 correlated props dominate.
    row_weighted = sum(
        (row["base"] - row["outcome"]) ** 2
        - (row["adjusted"] - row["outcome"]) ** 2 for row in rows
    ) / len(rows)
    assert result["mean_pp"] < 0
    assert row_weighted > 0
    assert result["lower_95_pp"] < 0


def test_single_event_cannot_supply_promotion_confidence():
    rows = [{"event": "only-game", "outcome": 1,
             "base": 0.50, "adjusted": 0.40}]
    result = rs._event_brier_improvement(rows, "base")
    assert result["events"] == 1
    assert result["lower_95_pp"] is None
