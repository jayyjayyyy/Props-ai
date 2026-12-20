"""Dec 20 audit fixes: negative stats, BP duplicate counting, warehouse NaN."""


def test_negative_rushing_yards_grade_as_negative():
    import core
    assert core.stat_value({"rushingYards": "-3"}, "Rush Yds") == -3.0
    assert core.stat_value({"rushingYards": "-3", "receivingYards": "20"},
                           "Rush+Rec Yds") == 17.0
    # made-att strings still read the made number
    assert core.stat_value({"threePointFieldGoalsMade-threePointFieldGoalsAttempted": "3-7"},
                           "3PM") == 3.0


def test_bp_market_inference_counts_each_their_row_once():
    import bettingpros as bp
    ours = [{"sport": "NBA", "pkey": "x", "market": "Rebounds", "line": 5.5}] * 30
    theirs = [{"sport": "NBA", "pkey": "x", "market_id": 157, "line": 5.5}]
    assert bp.infer_market_map(theirs, ours) == {}


def test_warehouse_num_rejects_nan_inf_any_case():
    import history_warehouse as hw
    assert hw._num("nan") is None and hw._num("inf") is None
    assert hw._int("nan") is None
    assert hw._clean_stats({"a": "nan", "b": "-3"}) == {"b": -3}
