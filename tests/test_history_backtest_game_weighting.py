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
    assert hb.fit_blend_weight(rows) == 1.0


def test_repeated_props_from_too_few_games_cannot_meet_fit_minimum():
    rows = [_row("same-game", 0.8, 0.5, 1) for _ in range(100)]
    assert hb.fit_blend_weight(rows) == 0.5
