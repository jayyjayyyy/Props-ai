"""Offline checks for the sim changes: dispersion, empty nets, goalie mixture, shared nights."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bsim import nba, nhl  # noqa: E402
import sim  # noqa: E402


def test_empty_net_only_adds_a_goal_in_one_goal_games():
    rng = np.random.default_rng(0)
    margin = np.array([0.0, 1, 1, -1, 3, -2, 1])
    home, away = nhl.empty_net_addons(margin, rng, p_pull=1, p_lead=1, p_trail=0)
    assert home[1] == 1 and away[1] == 0
    assert away[3] == 1 and home[3] == 0
    assert home[0] == away[0] == 0
    assert home[4] == away[4] == home[5] == away[5] == 0
    rng = np.random.default_rng(1)
    h, a = nhl.empty_net_addons(np.ones(4000), rng)
    assert np.all(h + a <= 1)


def test_goalie_mixture_collapses_when_the_starter_is_clear():
    clear = [{"id": "a", "recent": 8, "svp": 0.91}, {"id": "b", "recent": 1, "svp": 0.89}]
    mix = nhl.starter_mixture(clear)
    assert len(mix) == 1 and mix[0][0]["id"] == "a"
    named = nhl.starter_mixture(clear, confirmed_id="b")
    assert len(named) == 1 and named[0][0]["id"] == "b" and named[0][1] == 1
    split = [{"id": "a", "recent": 4, "svp": 0.91}, {"id": "b", "recent": 4, "svp": 0.90}]
    mix = nhl.starter_mixture(split)
    assert len(mix) == 2 and abs(sum(w for _, w in mix) - 1) < 1e-9
    rested = [{"id": "a", "recent": 8, "svp": 0.91}, {"id": "b", "recent": 3, "svp": 0.89}]
    b2b = nhl.starter_mixture(rested, rest=1)
    assert b2b[0][0]["id"] == "b"


def test_defensemen_shrink_toward_a_lower_shooting_rate():
    # Same 2 goals on 20 shots. A forward prior stays higher than a defense prior.
    assert nhl.shrunk_sh(2, 20, 0.12) > nhl.shrunk_sh(2, 20, 0.055)
    assert abs(nhl.shrunk_sh(0, 0, 0.06) - 0.06) < 1e-9


def test_goal_scale_lifts_shrunk_player_rates_to_the_team_total():
    assert nhl.goal_scale(2.4, 3.0) == 1.25
    assert nhl.goal_scale(0, 3.0) == 1.0


def test_blend_weight_changes_only_when_the_holdout_agrees():
    import learn
    # Market is the outcome; the model is a coin flip. The holdout should prefer the market.
    pairs = [(1.0 if i % 2 == 0 else 0.0, 0.5, 1.0 if i % 2 == 0 else 0.0) for i in range(200)]
    w, info = learn.pick_blend(pairs, prior=0.2, min_n=80)
    assert w is not None and w >= 0.8 and info["adopted"]
    # Prior already matches. No change when the holdout does not improve.
    same = [(0.7, 0.7, 1.0 if i % 3 else 0.0) for i in range(200)]
    w2, info2 = learn.pick_blend(same, prior=0.8, min_n=80)
    assert w2 is None and info2["adopted"] is False


def test_dispersion_shapes_match_the_holdout_fit():
    gk = nba.DEFAULTS["gk"]
    k_pts = 1 / (1 / gk["pts"] + 1 / nba.DEFAULTS["teamK"])
    assert abs(k_pts - 5.3) < 0.15
    assert nba.DEFAULTS["b2b"] >= 0.6
    assert nba.DEFAULTS["blow"] > 0.35
    assert gk["fg3m"] > 4


def test_shared_team_night_keeps_the_marginal_and_raises_the_joint():
    gp = {"sport": "NBA", "margin": 4.0, "total": 226.0, "sd": 12.0, "tsd": 18.0}
    g = sim.Game(gp, runs=8000, seed=3)
    lp = lambda player: {"kind": "prop", "market": "Points", "dist": "poisson", "mu": 20.0,
                         "sd": 6.0, "home": True, "starter": True, "player": player,
                         "side": "Over", "point": 19.5}
    sa, sb = g.stat(lp("a")), g.stat(lp("b"))
    pa, pb = float(np.mean(sa > 19.5)), float(np.mean(sb > 19.5))
    joint = float(np.mean((sa > 19.5) & (sb > 19.5)))
    assert abs(pa - 0.5) < 0.08 and abs(pb - 0.5) < 0.08
    assert joint > pa * pb + 0.01


def test_nhl_light_sim_scores_are_whole_numbers_on_the_projection():
    gp = {"sport": "NHL", "margin": 0.2, "total": 6.0, "sd": 2.2, "tsd": 2.0}
    g = sim.Game(gp, runs=20000, seed=9)
    assert np.all(g.H == np.round(g.H)) and np.all(g.A == np.round(g.A))
    assert np.all(g.H != g.A)                       # a tie ends with one more goal
    assert abs(float(g.T.mean()) - 6.0) < 0.12
    assert abs(float(g.M.mean()) - 0.2) < 0.12


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
