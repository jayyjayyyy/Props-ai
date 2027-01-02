"""Tests for visible prop-card insight calculations."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import prop_insights


def test_summary_excludes_pushes():
    got = prop_insights._summary([10, 12, 11], 11, "Over")
    assert got["hits"] == 2
    assert got["n"] == 2
    assert got["pushes"] == 1


def test_recent_card_uses_newest_five_and_ten():
    games = [("OPP", v) for v in range(12, 0, -1)]  # newest-first in the board payload
    row = {"market": "Points", "point": 7.5, "side": "Over",
           "recent_games": [("Points", games)]}
    html = prop_insights.card_html(row)
    assert "LAST 5" in html
    assert "LAST 10" in html
    assert "5/5" in html
    assert "10/10" in html


def test_teammate_split_requires_both_samples():
    row = {"market": "Points", "point": 20.5, "side": "Over",
           "recent_games": [("Points", [("BOS", 22), ("NYK", 25)])],
           "form": {"with": [{"name": "Teammate A", "hits": 4, "n": 6, "avg": 24, "rate": .667}],
                    "without": [{"name": "Teammate A", "hits": 3, "n": 4, "avg": 28, "rate": .75}]}}
    html = prop_insights.card_html(row)
    assert "With vs without Teammate A" in html
    assert "WITH" in html and "WITHOUT" in html


def test_missing_logs_do_not_invent_insights():
    assert prop_insights.card_html({"market": "Points", "point": 10.5}) == ""
