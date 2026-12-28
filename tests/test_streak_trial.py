"""The frozen NHL form trial: early form only, no peeking, one verdict on the first 1,000 picks."""
import json
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import streak_signal as ss  # noqa: E402
import streak_trial as t  # noqa: E402


def _rows(n, good, day="2026-12-30"):
    rng, out = np.random.default_rng(3), []
    for i in range(n):
        up = bool(rng.random() < .5)
        r = {k: (1.0 if up else -1.0) for k in ss.FEATURES}
        won = rng.random() < (.62 if good else .50)
        out.append({**r, "g": str(i // 8), "d": day, "m": "Points", "over": up == won, "fair": .5, "po": .525, "pu": .525})
    return out


MODEL = {"mean": [0] * 8, "sd": [1] * 8, "weights": [.1] * 8, "tilt": 0, "cut": .5}


def test_only_the_count_until_there_are_enough():
    got = t.judge(MODEL, _rows(999, True))
    assert got["picks"] == 999 and got["status"] == "running" and "edge" not in got
    assert t.judge(MODEL, _rows(1500, True, day="2026-12-20"))["picks"] == 0, "games before the start don't count"


def test_the_verdict_uses_the_first_thousand_and_can_fail():
    good = _rows(1000, True)
    first = t.judge(MODEL, good)
    assert first["status"] == "passed" and first["low"] > 0 and first["return_at_close"] > 0
    later = [{**r, "d": "2027-01-30"} for r in _rows(800, False)]
    assert {**t.judge(MODEL, good + later), "picks": 0} == {**first, "picks": 0}, "later games can't change it"
    assert t.judge(MODEL, _rows(1200, False))["status"] == "failed"


def test_the_saved_model_matches_the_features():
    with open(t.MODEL, encoding="utf-8") as fh:
        m = json.load(fh)
    assert m["features"] == list(ss.FEATURES) and len(m["weights"]) == len(ss.FEATURES) and m["cut"] > 0


def test_the_opener_copy_knows_nothing_from_the_close():
    past = [{"id": str(i), "start": f"2026-10-{i + 1:02d}T00:00Z", "props": [],
             "box": {"7": ["A", {"goals": "0", "assists": str(i % 3), "shotsTotal": "2", "timeOnIce": "18:00"}]}} for i in range(12)]
    prop = ["7", "Total Points", 1.5, 0.5, "+110", "-120", ""]
    close, early = ss.build(past + [{"id": "z", "start": "2026-11-20T00:00Z", "props": [prop, prop], "box": past[0]["box"]}], "NHL")
    assert early[0]["oall"] == 8 / 12 and close[0]["oall"] == 4 / 12
    assert early[0]["move"] == 0 and close[0]["move"] == 1
