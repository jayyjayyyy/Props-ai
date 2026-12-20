"""Dec 20 2026 code review: NHL shootout goals are judged on both teams at once."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import game_cal  # noqa: E402
import grading  # noqa: E402


def _espn(values):
    return [{"period": i + 1, "value": v} for i, v in enumerate(values)]


def test_shootout_goal_dropped_only_for_a_real_shootout():
    # Regular-season shootout, ESPN lists it as a fifth period: 3-2 shown, 2-2 after overtime.
    assert grading.nhl_counting_pair(3, _espn([1, 0, 1, 0, 1]), 2, _espn([1, 1, 0, 0, 0])) == (2, 2)
    # ...or does not list it at all.
    assert grading.nhl_counting_pair(3, _espn([1, 1, 0, 0]), 2, _espn([1, 1, 0, 0])) == (2, 2)
    # A shootout period labelled "SO".
    so = _espn([1, 1, 0, 0]) + [{"period": "SO", "value": 1}]
    assert grading.nhl_counting_pair(3, so, 2, _espn([1, 1, 0, 0])) == (2, 2)
    # Overtime winner: the goal counts.
    assert grading.nhl_counting_pair(4, _espn([1, 1, 1, 1]), 3, _espn([1, 1, 1, 0])) == (4, 3)


def test_two_goal_win_with_a_missing_period_goal_is_not_a_shootout():
    # STL 8-6 ANA on Nov 17 2026: periods 2-2-3 and 1-2-3 (an empty-net goal missing from them).
    assert grading.nhl_counting_pair(8, _espn([2, 2, 3]), 6, _espn([1, 2, 3])) == (8, 6)
    # DAL 2-0 BUF on Nov 14 2026: periods 0-1-0 and 0-0-0.
    assert grading.nhl_counting_pair(2, _espn([0, 1, 0]), 0, _espn([0, 0, 0])) == (2, 0)
    # The old one-team rule dropped that goal.
    assert grading.regulation_score(2, _espn([0, 1, 0])) == 1


def test_playoff_overtime_goals_all_count():
    # Double overtime in the playoffs: the fifth period is real hockey, not a shootout.
    assert grading.nhl_counting_pair(3, _espn([1, 0, 1, 0, 1]), 2, _espn([1, 1, 0, 0, 0]),
                                     postseason=True) == (3, 2)


def test_unreadable_scores_fall_back_to_the_display():
    assert grading.nhl_counting_pair(3, None, 2, None) == (3, 2)
    assert grading.nhl_counting_pair(3, [{"period": 1, "value": "x"}], 2, _espn([2])) == (3, 2)
    assert grading.nhl_counting_pair(None, [], 2, []) == (None, 2)


def test_game_cal_uses_the_same_rule():
    # Stored rows (plain period lists): the shootout goal in the fifth entry is dropped.
    so = {"home_score": 6, "away_score": 5, "linescores": {"away": [2, 1, 2, 0, 0], "home": [1, 0, 4, 0, 1]}}
    assert game_cal._nhl_counting(so) == (5, 5, True)
    reg = {"home_score": 8, "away_score": 6, "linescores": {"away": [1, 2, 3], "home": [2, 2, 3]}}
    assert game_cal._nhl_counting(reg) == (8, 6, False)
    post = {**so, "season_type": 3}
    assert game_cal._nhl_counting(post) == (6, 5, False)


def test_grader_reads_both_teams_and_the_season_type():
    with open(os.path.join(os.path.dirname(__file__), "..", "core.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert "grading.nhl_counting_pair(" in src and 'postseason=str(stype) == "3"' in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
