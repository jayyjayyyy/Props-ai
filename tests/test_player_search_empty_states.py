"""Player search tolerates whitespace and gives clear no-match guidance."""
import ast
from pathlib import Path


def _filter_function():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                and n.name == "filter_player_items")
    module = ast.Module(body=[node], type_ignores=[])
    namespace = {}
    exec(compile(ast.fix_missing_locations(module), "app.py", "exec"), namespace)
    return namespace["filter_player_items"]


def test_player_search_trims_whitespace_and_ignores_case():
    filt = _filter_function()
    items = [("Jalen Brunson", [1, 2]), ("Julius Randle", [3])]
    assert filt(items, "  JALEN  ") == [items[0]]
    assert filt(items, "   ") == items
    assert filt(items, "not a player") == []


def test_game_board_explains_empty_search_and_filter_results():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert '"No players found"' in source
    assert '"No props match these filters"' in source
    assert "clear the player search above" in source
    assert "use Clear filters to reset the board" in source
