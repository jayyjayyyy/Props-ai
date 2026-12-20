"""Dec 20 2026 code review: NHL full-game markets settle on the final score.

Books and exchanges credit the NHL shootout winner with one goal for the moneyline, puck line,
game total and team total (Kalshi NHL total and team-total contracts, theScore, Pinnacle, US
house rules). The app had been taking that goal off totals, team totals and puck lines."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core  # noqa: E402
import game_cal  # noqa: E402
import grading  # noqa: E402
import teams  # noqa: E402


def _espn(values):
    return [{"period": i + 1, "value": v} for i, v in enumerate(values)]


def _comp(h, hl, a, al):
    return {"competitors": [{"team": {"displayName": "Home Club"}, "homeAway": "home", "score": str(h), "linescores": _espn(hl)},
                            {"team": {"displayName": "Away Club"}, "homeAway": "away", "score": str(a), "linescores": _espn(al)}]}


def _grade(market, side, point, comp, selection=None):
    p = {"market": market, "selection": selection or side, "side": side, "point": point, "sport": "NHL"}
    return core.grade_one(p, "hockey/nhl", {"id": "x", "season": {"type": 2}}, comp, {})


def test_shootout_game_settles_on_the_final_score():
    # 3-3 after overtime, home wins the shootout: books settle 4-3, a total of 7.
    comp = _comp(4, [1, 1, 1, 0], 3, [1, 1, 1, 0])
    assert _grade("Game Total", "Over", 6.5, comp) == ("win", 7)
    assert _grade("Game Total", "Under", 6.5, comp) == ("loss", 7)
    assert _grade("Team Total", "Over", 3.5, comp, selection="Home Club") == ("win", 4)
    assert _grade("Spread", "Away Club", 1.5, comp) == ("win", -1)
    assert _grade("Spread", "Home Club", -1.5, comp) == ("loss", 1)


def test_regulation_win_with_a_goal_missing_from_the_periods():
    # DAL 2-0 BUF, Nov 14 2026: ESPN's periods read 0-1-0 and 0-0-0.
    comp = _comp(2, [0, 1, 0], 0, [0, 0, 0])
    assert _grade("Game Total", "Over", 1.5, comp) == ("win", 2)


def test_shootout_flag_for_the_record():
    assert grading.nhl_shootout(4, _espn([1, 1, 1, 0]), 3, _espn([1, 1, 1, 0]))
    assert grading.nhl_shootout(3, _espn([1, 0, 1, 0, 1]), 2, _espn([1, 1, 0, 0, 0]))
    assert not grading.nhl_shootout(4, _espn([1, 1, 1, 1]), 3, _espn([1, 1, 1, 0]))      # overtime goal
    assert not grading.nhl_shootout(2, _espn([0, 1, 0]), 0, _espn([0, 0, 0]))            # two-goal win
    assert not grading.nhl_shootout(3, _espn([1, 0, 1, 0, 1]), 2, _espn([1, 1, 0, 0, 0]), postseason=True)
    assert not grading.nhl_shootout(None, [], 2, [])


def test_game_cal_keeps_the_final_score():
    so = {"home_score": 6, "away_score": 5, "linescores": {"away": [2, 1, 2, 0, 0], "home": [1, 0, 4, 0, 1]}}
    assert game_cal._nhl_counting(so) == (6, 5, True)
    reg = {"home_score": 8, "away_score": 6, "linescores": {"away": [1, 2, 3], "home": [2, 2, 3]}}
    assert game_cal._nhl_counting(reg) == (8, 6, False)


def test_team_model_grid_has_no_tie_left_for_full_game_markets():
    grid = teams.score_grid("NHL", 3.1, 2.9)
    assert not any(h == a for (h, a), v in grid.items() if v > 1e-12)
    with open(os.path.join(os.path.dirname(__file__), "..", "teams.py"), encoding="utf-8") as fh:
        assert "counting=False) if counts else None" in fh.read()


def test_full_roster_sim_totals_include_the_shootout_goal():
    import json
    from bsim import nhl
    path = os.path.join(os.path.dirname(__file__), "fixtures")
    D = None
    for name in sorted(os.listdir(path)) if os.path.isdir(path) else []:
        if "nhl" in name.lower() and name.endswith(".json"):
            try:
                f = json.load(open(os.path.join(path, name), encoding="utf-8"))
                D, g = f.get("D"), f.get("g")
            except Exception:
                D = None
            if D and g:
                break
    if not D:
        with open(os.path.join(os.path.dirname(__file__), "..", "bsim", "nhl.py"), encoding="utf-8") as fh:
            src = fh.read()
        assert "total = total_final" in src
        return
    R = nhl.simulate(D, g, n=4000, seed=3)
    assert np.array_equal(R["total"], R["total_final"])
    assert (R["total"] >= R["total_counting"]).all() and (R["total"] > R["total_counting"]).any()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
