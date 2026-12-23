"""The shadow blend learns weights from distinct games, not raw prop-row volume."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import history_backtest as hb


def _row(event, challenger, market, outcome, sport="NBA"):
    return {"event_id": event, "sport": sport, "_y": outcome,
            "_probs": {"challenger": challenger, "market": market}}


def test_blend_weight_is_not_dominated_by_one_game_with_many_props():
    rows = []
    for i in range(40):
        y = 1 if i < 20 else 0
        rows.append(_row(f"game-{i}", 0.70 if y else 0.30,
                         0.55 if y else 0.45, y))
    # One unusual game has a large number of correlated props. Its outcome
    # must count once at the game level, not 200 times in the fit objective.
    rows.extend(_row("one-outlier-game", 0.99, 0.01, 0) for _ in range(200))
    assert hb.fit_blend_weight(rows) == 0.8


def test_repeated_props_from_too_few_games_cannot_meet_fit_minimum():
    rows = [_row("same-game", 0.8, 0.5, 1) for _ in range(100)]
    assert hb.fit_blend_weight(rows) == 0.5


def test_missing_event_ids_still_group_rows_by_start_and_matchup():
    start = "2026-12-01T19:00:00Z"
    a1 = {"sport": "NBA", "commence_time": start, "game": "BOS @ NYK"}
    a2 = {"sport": "NBA", "commence_time": start, "game": "BOS @ NYK"}
    b = {"sport": "NBA", "commence_time": start, "game": "MIA @ ORL"}
    assert hb._event_key(a1) == hb._event_key(a2)
    assert hb._event_key(a1) != hb._event_key(b)


def test_walk_forward_game_minimum_does_not_count_props_as_distinct_games():
    rows = []
    for game in range(6):
        for prop in range(10):
            y = (game + prop) % 2
            rows.append({
                "sport": "NBA", "game": f"TEAM{game} @ TEAM{game + 10}",
                "commence_time": f"2026-12-{game + 1:02d}T19:00:00Z",
                "current_prob": 0.55, "market_prob": 0.52,
                "challenger_prob": 0.58, "outcome": y,
                "pick_key": f"{game}-{prop}",
            })
    report = hb.walk_forward(rows, folds=2)
    assert report["test_rows"] > 0
    assert report["test_games"] == 4
    assert report["promotion_gate"]["passed"] is False
