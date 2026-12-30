"""scripts/statcast_trial.py: Statcast rows -> the box-score lines the MLB sim reads, and the pass rule."""
import os
import sys

import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import statcast_trial as S  # noqa: E402


def _row(ab, n, bat, pit, half="Top", ev=None, desc="ball", typ="B", ls=None, la=None, stand="R"):
    nan = float("nan")
    return {"game_pk": 1, "game_date": pd.Timestamp("2025-05-01"), "game_type": "R", "at_bat_number": ab, "pitch_number": n,
            "inning_topbot": half, "home_team": "BOS", "away_team": "NYY", "batter": bat, "pitcher": pit, "stand": stand,
            "p_throws": "L", "events": ev, "description": desc, "type": typ,
            "launch_speed": nan if ls is None else ls, "launch_angle": nan if la is None else la}


ROWS = [
    _row(1, 1, 10, 90, desc="swinging_strike", typ="S"),
    _row(1, 2, 10, 90, ev="strikeout", desc="called_strike", typ="S"),
    _row(2, 1, 11, 90, ev="home_run", desc="hit_into_play", typ="X", ls=105.0, la=28.0),
    _row(3, 1, 12, 90, ev="caught_stealing_2b", desc="ball"),
    _row(3, 2, 12, 90, ev="double", desc="hit_into_play", typ="X"),                      # not tracked
    _row(4, 1, 20, 80, half="Bot", ev="walk", desc="ball", stand="L"),
    _row(5, 1, 20, 81, half="Bot", ev="field_out", desc="hit_into_play", typ="X", ls=80.0, la=60.0, stand="R"),
]


def _game():
    return S.games_from(pd.DataFrame(ROWS))[1]


def test_plate_appearances_starters_and_order():
    g = _game()
    assert g["sp"] == {"BOS": "90", "NYY": "80"}
    assert g["order"] == {"NYY": ["10", "11", "12"], "BOS": ["20"]}
    p = g["pit"]["90"]
    assert (p["PA"], p["SO"], p["HR"], p["2B"]) == (3, 1, 1, 1)      # the caught stealing is not a plate appearance
    assert (p["whiff"], p["called"]) == (1, 1)
    assert S.hands({1: g})["20"][0] == "B"


def test_weight_zero_is_the_box_score():
    ln = S.line(_game()["pit"]["90"], "pit", None, 0.0, 0.0)
    assert (ln["PA"], ln["SO"], ln["H"], ln["HR"], ln["2B"]) == (3, 1.0, 2.0, 1, 1)


def test_expected_contact_keeps_untracked_hits():
    import numpy as np
    tables = {"contact": np.zeros((20, 25, 4)), "k": {}}
    tables["contact"][S._bin(105.0, 28.0)] = [0, .1, 0, .7]
    ln = S.line(_game()["pit"]["90"], "pit", tables, 1.0, 0.0)
    assert abs(ln["HR"] - .7) < 1e-9 and abs(ln["2B"] - 1.1) < 1e-9


def test_rule():
    good, flat, bad = (.002, .001, .003), (.0, -.001, .001), (-.002, -.003, -.001)
    assert S.verdict(good, [good, flat, flat])
    assert not S.verdict(flat, [good, flat, flat])
    assert not S.verdict(good, [good, good, bad])


def test_gain_is_positive_when_the_new_arm_is_closer():
    rows = [(g, "Hits", float(g % 2), [.5, .6 if g % 2 else .4]) for g in range(200)]
    est, lo, hi = S.gain(rows, ("Hits",), 1, boots=200)
    assert abs(est - .09) < 1e-9 and lo > 0
