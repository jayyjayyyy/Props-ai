"""Player accordions must not call a non-playable row the best bet."""
import ast
from pathlib import Path

import ui_guard


def _summary_function():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                and n.name == "player_summary")
    module = ast.Module(body=[node], type_ignores=[])
    namespace = {"ui_guard": ui_guard}
    exec(compile(ast.fix_missing_locations(module), "app.py", "exec"), namespace)
    return namespace["player_summary"]


def test_play_and_high_take_priority_over_higher_raw_probability():
    summary = _summary_function()
    rows = [
        {"verdict": "NO", "prob": 0.99, "market": "Points"},
        {"verdict": "OUT", "prob": 0.98, "market": "Assists"},
        {"verdict": "HIGH", "prob": 0.82, "market": "Rebounds"},
        {"verdict": "PLAY", "prob": 0.57, "market": "Threes"},
    ]
    top, label = summary(rows)
    assert top["market"] == "Threes"
    assert label == "top rated"


def test_without_playable_rows_summary_says_highest_estimate():
    summary = _summary_function()
    rows = [
        {"verdict": "OUT", "prob": 0.99, "market": "Assists"},
        {"verdict": "NO", "prob": 0.74, "market": "Points"},
    ]
    top, label = summary(rows)
    assert top["market"] == "Points"
    assert label == "highest estimate"
