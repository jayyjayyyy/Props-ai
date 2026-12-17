"""The Game sim's score and player averages read numpy arrays (Dec 17 2026)."""
import numpy as np

import ui_guard


def test_score_mean_of_numpy_array():
    a = np.array([110, 114, 112], dtype=np.int16)
    assert abs(ui_guard.arr_mean(a) - 112.0) < 1e-9


def test_small_int_array_does_not_wrap():
    a = np.full(100000, 25, dtype=np.int8)
    assert abs(ui_guard.arr_mean(a) - 25.0) < 1e-9


def test_share_over_line():
    a = np.array([0, 1, 2, 0], dtype=np.int8)
    assert abs(ui_guard.arr_mean(a, over=0.5) - 0.5) < 1e-9


def test_empty_none_and_list():
    assert ui_guard.arr_mean(np.array([])) == 0.0
    assert ui_guard.arr_mean(None) == 0.0
    assert ui_guard.arr_mean([], default=1.5) == 1.5
    assert ui_guard.arr_mean([2, 4]) == 3.0


def test_non_finite_falls_back():
    assert ui_guard.arr_mean(np.array([np.nan, 1.0])) == 0.0


def test_app_uses_arr_mean_for_sim():
    src = open("app.py").read()
    assert 'ui_guard.arr_mean(sides[index].get("score"))' in src
    assert 'ui_guard.arr_mean(gstats.get("hsv"))' in src
    assert "sum(1 for _x in a if _x > 0.5)" not in src
