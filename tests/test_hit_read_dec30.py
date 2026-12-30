"""Sim vs books read on the card: more / less / same / split.
Run: python tests/test_hit_read_dec30.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ui_panels  # noqa: E402


def _row(prob, books, sim, **sm):
    return {"prob": prob, "prob_market": books, "sim": {"prob": sim, **sm}}


def test_more_when_sim_and_combined_both_beat_books():
    h = ui_panels.hit_read(_row(60.0, 55.0, 63.0))
    assert h["call"] == "more" and h["gap"] == 5.0
    html = ui_panels.hit_read_html(_row(60.0, 55.0, 63.0))
    assert "More likely to hit" in html and "(+5 pts)" in html
    assert "Sim <b>63%</b> vs books <b>55%</b>" in html


def test_less_when_both_under_books():
    h = ui_panels.hit_read(_row(50.0, 55.0, 46.0))
    assert h["call"] == "less" and h["gap"] == -5.0
    assert "Less likely to hit" in ui_panels.hit_read_html(_row(50.0, 55.0, 46.0))


def test_same_inside_the_gap():
    assert ui_panels.hit_read(_row(56.0, 55.0, 70.0))["call"] == "same"
    assert "pts)" not in ui_panels.hit_read_html(_row(56.0, 55.0, 70.0))


def test_split_when_sim_points_the_other_way():
    assert ui_panels.hit_read(_row(58.0, 55.0, 52.0))["call"] == "split"
    assert ui_panels.hit_read(_row(52.0, 55.0, 60.0))["call"] == "split"


def test_uses_the_lean_corrected_sim():
    h = ui_panels.hit_read(_row(60.0, 55.0, 52.0, prob_adj=58.0))
    assert h["sim"] == 58.0 and h["call"] == "more"


def test_nothing_without_sim_or_books_or_on_garbage():
    nan = float("nan")
    assert ui_panels.hit_read({"prob": 60.0, "prob_market": 55.0}) is None
    assert ui_panels.hit_read({"prob": 60.0, "sim": {"prob": 61.0}}) is None
    assert ui_panels.hit_read(_row(60.0, 55.0, nan)) is None
    assert ui_panels.hit_read(_row(nan, 55.0, 60.0)) is None
    assert ui_panels.hit_read(_row(60.0, 55.0, 0.0)) is None
    assert ui_panels.hit_read(None) is None
    assert ui_panels.hit_read_html({"prob": 60.0}) == ""


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "ok")
    print("test_hit_read_dec30 ok")
