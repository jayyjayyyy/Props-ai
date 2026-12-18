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
    # The 2025-26 holdout fit (k about 5.3 for points with the shared team night) is
    # kept as OLD_SHAPE. Since Dec 2026 part of that spread sits in the minutes
    # (minSd 0.22 on a bell curve), so the per-minute draws are tighter.
    old = nba.OLD_SHAPE["gk"]
    assert abs(1 / (1 / old["pts"] + 1 / nba.DEFAULTS["teamK"]) - 5.3) < 0.15
    gk = nba.DEFAULTS["gk"]
    assert gk["pts"] == 11.0 and all(abs(gk[k] - 1.5 * old[k]) < 1e-9 for k in old if k != "pts")
    assert nba.DEFAULTS["minSd"] == 0.22 and nba.DEFAULTS["minBell"] and nba.DEFAULTS["ptsBell"]
    assert nba.DEFAULTS["b2b"] >= 0.6
    assert nba.DEFAULTS["blow"] > 0.35
    assert gk["fg3m"] > 4


def test_shared_team_night_keeps_the_marginal_and_raises_the_joint():
    gp = {"sport": "NBA", "margin": 4.0, "total": 226.0, "sd": 12.0, "tsd": 18.0}
    g = sim.Game(gp, runs=8000, seed=3)
    # phi is the model's total dispersion budget the shared night is spent
    # from; phi=0 (pure Poisson) leaves nothing to spend and the legs
    # would correctly come out independent.
    lp = lambda player: {"kind": "prop", "market": "Points", "dist": "poisson", "mu": 20.0,
                         "sd": 6.0, "phi": 0.09, "home": True, "starter": True,
                         "player": player, "side": "Over", "point": 19.5}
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


def test_bsim_bounds_minutes_rush_breakaway():
    from bsim import nfl
    # NBA: 48 regulation, +5 per overtime (was a flat 53).
    assert list(nba.minutes_cap([0, 1, 2])) == [48.0, 53.0, 58.0]
    # NFL: breakaway probability clamped at 1, rush yards floored.
    assert list(nfl.breakaway_prob([0, 15, 60, 120])) == [0.0, 0.25, 1.0, 1.0]
    assert nfl.RUSH_YDS_FLOOR == -10.0
    # NHL blowout TOI: stars cut, bench gains, team TOI preserved.
    mj = np.array([[20.0] * 4, [10.0] * 4])
    out = nhl.blowout_toi(mj, [20, 10], np.array([0, 3, 5, 10]), 0.04)
    assert out[0, 0] == 20.0 and out[0, 3] < out[0, 1] < 20.0
    assert out[1, 3] > 10.0
    assert np.allclose(out.sum(axis=0), mj.sum(axis=0))


def test_nhl_blowout_toi_cut_reaches_stats():
    # Synthetic roster: with the cut applied before stats are drawn, the
    # star's TOI and shots in blowout runs fall vs the no-cut sim at the
    # same seed, while the team total is preserved by redistribution.
    def player(i, pos, toi):
        return {"id": f"p{i}", "pos": pos, "toi": toi, "mins": 1000, "missed": 0,
                "shp": 0.12 if pos == "F" else 0.06,
                "rate": {"sog": 0.15, "g": 0.02, "a": 0.03, "blk": 0.05, "hit": 0.08}}
    def roster(base):
        return ([player(base + i, "F", 20 if i < 6 else 12) for i in range(12)]
                + [player(base + 12 + i, "D", 22 if i < 4 else 15) for i in range(6)])
    pa = {k: 0.1 for k in ("sog", "g", "a", "blk", "hit")}
    D = {"lg": {"sog": 30, "sh": 0.10, "eng": 0.4, "so": 0.09},
         "teams": {t: {"sf": 1.0, "sa": 1.0, "sh": 0.10} for t in ("H", "A")},
         "goalies": {t: [{"id": f"g{t}", "recent": 8, "svp": 0.91}] for t in ("H", "A")},
         "players": {"H": roster(0), "A": roster(100)},
         "posAvg": {"F": dict(pa), "D": dict(pa)}}
    g = {"id": "g1", "home": "H", "away": "A", "day": "2026-12-15"}
    res = {}
    for blow in (0, 0.04):
        R = nhl.simulate(D, g, n=20000, seed=3, blowToi=blow)
        s, lead = R["sides"][0], R["margin"]
        res[blow] = (float(s["stats"][0]["toi"][lead >= 3].mean()),
                     float(s["stats"][0]["hsog"][lead >= 3].mean()),
                     float(R["total"].mean()))
    assert res[0.04][0] < res[0][0] - 0.15          # star ice cut in blowouts
    assert res[0.04][1] < res[0][1]                 # and his shots follow
    assert abs(res[0.04][2] - res[0][2]) < 0.05     # team total preserved


def test_sim_cal_null_adoption_rate():
    # Current CAL already right: adoption must be rare per bucket at
    # n=400 (flat 0.002 margin adopted ~7-10%; paired-SE margin ~1-2%).
    import random
    import sim_cal
    adopt = 0
    for t in range(200):
        r = random.Random(5000 + t)
        xs = []
        for i in range(400):
            p = 0.15 + 0.7 * r.random()
            xs.append((p, 1.0 if r.random() < p else 0.0, 1.0, f"e{i}"))
        adopt += sim_cal._gate(xs)[0] is not None
    assert adopt <= 6, adopt
    cur = sim_cal.DEFAULT_CAL["pts"]
    adopt = 0
    for t in range(200):
        r = random.Random(5000 + t)
        xs = []
        for i in range(400):
            raw = 0.15 + 0.7 * r.random()
            q = sim_cal._sigmoid(sim_cal._cal_z(cur, sim_cal._logit(raw)))
            xs.append((raw, 1.0 if r.random() < q else 0.0, 1.0, f"e{i}"))
        adopt += sim_cal._gate_direct(xs, cur)[0] is not None
    assert adopt <= 6, adopt


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
