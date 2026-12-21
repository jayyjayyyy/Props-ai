"""Accuracy pack 3: model/sim."""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import model  # noqa: E402
import sim  # noqa: E402
import teams  # noqa: E402
from bsim import nba, nfl, nhl  # noqa: E402
from bsim.common import game_seed  # noqa: E402


def test_date_recency_and_minutes_uncertainty():
    w = model.date_weights(["2026-12-14", "2026-10-15"], 45, as_of="2026-12-15")
    assert w[0] > w[1] * 2
    mu1, sd1, _ = model.outcome_spread([20, 22, 21, 23], "Points", "NBA")
    mu2, sd2, _ = model.outcome_spread([20, 22, 21, 23], "Points", "NBA", minutes_cv=0.25)
    assert sd2 > sd1


def test_weather_gusts_continuous():
    calm = model.weather_check("nfl", "Pass Yds", {"wind_mph": 8, "gust_mph": 10, "temp_f": 50, "rain_pct": 0})
    gusty = model.weather_check("nfl", "Pass Yds", {"wind_mph": 8, "gust_mph": 35, "temp_f": 50, "rain_pct": 0})
    assert gusty["scale"] < (calm["scale"] or 1.0)
    fx = nfl.weather_fx({"wind": 8, "gust": 35, "temp": 50, "precip": "none"}, "outdoor")
    assert fx["pass"] < 1.0


def test_nhl_counting_grid_excludes_shootout():
    ml = teams.score_grid("NHL", 3.1, 2.9, 0.0, counting=False)
    counting = teams.score_grid("NHL", 3.1, 2.9, 0.0, counting=True)
    assert all(h != a for h, a in ml)
    assert any(h == a for h, a in counting)  # shootout leaves counting tie
    assert sum(counting.values()) > 0.999


def test_empty_net_sequential_mean():
    rng = np.random.default_rng(4)
    margin = rng.choice([-3, -2, -1, 1, 2, 3], 40000, p=[.1, .15, .25, .25, .15, .1])
    h, a, _, _ = nhl.empty_net_goals(margin, rng, 0.40)
    assert abs((h + a).mean() - 0.40) < 0.04
    assert np.all(h[margin < -2] == 0) and np.all(a[margin > 2] == 0)


def test_per_game_seeds():
    assert game_seed("NBA", "a") == game_seed("NBA", "a")
    assert game_seed("NBA", "a") != game_seed("NBA", "b")
    assert sim.game_seed("NBA", "a") != sim.game_seed("NBA", "b")


def test_sim_joint_components_canonical():
    gp = {"sport": "NBA", "margin": 2, "total": 220, "sd": 12, "tsd": 18,
          "event_id": "e1", "home": "H", "away": "A"}
    legs = []
    for i, p in enumerate((0.7, 0.6)):
        legs.append({"event_id": "e1", "prob": 50, "p_canonical": p, "sim_game": gp,
                     "sim_leg": {"kind": "prop", "market": "Points", "dist": "normal",
                                 "mu": 25, "sd": 5, "phi": 0, "skew_shift": None,
                                 "home": True, "starter": True, "player": f"p{i}",
                                 "side": "Over", "point": 20.5, "had_blowout": False}})
    joint = sim.joint(legs, runs=20000)
    assert 0.25 < joint < 0.60


def test_qmix_flags_present_in_simulators():
    # Source-level wiring check: engine passes qMix and each sim consumes pp/q.
    engine = open(os.path.join(ROOT, "bsim", "engine.py")).read()
    assert engine.count("qMix") >= 2
    for mod in (nba, nhl, nfl):
        src = open(mod.__file__).read()
        assert "qMix" in src and "pp" in src


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("accuracy model tests passed")
