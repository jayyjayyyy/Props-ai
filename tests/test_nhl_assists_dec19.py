"""Dec 19 2026: a skater's assists come only from his teammates' goals, so the sim lifts
his assist weight by his own share of the goals (nhl aOwn). Without it a team's top
scorers ran 12-15% short on assists in the walk-forward."""
import numpy as np

from tests.test_sim_level_dec18 import _nhl_data


def test_assist_weight_lifted_by_own_goal_share():
    from bsim import nhl
    assert nhl.DEFAULTS["aOwn"] is True and nhl.OLD_SHAPE["aOwn"] is False
    D, g = _nhl_data()
    old = nhl.simulate(D, g, n=30000, seed=5, aOwn=False)
    new = nhl.simulate(D, g, n=30000, seed=5)
    side_o, side_n = old["sides"][0], new["sides"][0]
    goals = np.array([float(np.mean(st["hg"])) for st in side_o["stats"]])
    ast = lambda s: np.array([float(np.mean(st["ha"])) for st in s["stats"]])
    a_old, a_new = ast(side_o), ast(side_n)
    top, low = int(np.argmax(goals)), int(np.argmin(goals))
    lift = lambda j: a_new[j] / a_old[j]
    assert lift(top) > lift(low) + 0.01                    # the top scorer gains, the lowest gives a little
    assert abs(a_new.sum() / a_old.sum() - 1.0) < 0.02     # the team's assists are not changed
    goals_new = np.array([float(np.mean(st["hg"])) for st in side_n["stats"]])
    assert np.allclose(goals, goals_new)                   # goals are untouched


def test_nhl_generation_bumped_for_the_assist_fix():
    from bsim import engine, nhl
    import sim_cal
    assert nhl.VERSION >= 4 and sim_cal.MIN_SIM_V["NHL"] == nhl.VERSION == engine.SIM_VERSION["NHL"]


def test_team_shot_spread_is_light():
    """Dec 19 2026: team shots were three times as spread out as real games. With the light
    shared noise a team's shots spread about as a count of independent shots does."""
    from bsim import nhl
    assert nhl.DEFAULTS["gkShot"] == 200 and nhl.DEFAULTS["paceK"] == 200
    assert nhl.OLD_SHAPE["gkShot"] == 15 and nhl.OLD_SHAPE["paceK"] == 30
    D, g = _nhl_data()
    new = nhl.simulate(D, g, n=20000, seed=4)
    old = nhl.simulate(D, g, n=20000, seed=4, gkShot=15, paceK=30)
    sh = lambda R: R["sides"][0]["shotsI"].astype(float)
    assert abs(sh(new).mean() / sh(old).mean() - 1) < 0.02
    assert sh(new).var() < 0.7 * sh(old).var()
    assert sh(new).var() < 1.8 * sh(new).mean()


def test_nba_game_spread_widened_without_moving_players():
    """Dec 19 2026: NBA game totals and margins were too narrow (total spread 14.3 where the
    sim's own miss was 18-19). The extra spread is on the game score only, so player stats
    still read the core team score."""
    from bsim import nba
    from tests.test_sim_level_dec18 import _nba_data
    assert nba.DEFAULTS["gameSd"] == 3.9 and nba.DEFAULTS["sideSd"] == 6.4
    assert nba.OLD_SHAPE["gameSd"] == 0.0 and nba.OLD_SHAPE["sideSd"] == 0.0
    D, g = _nba_data()
    new = nba.simulate(D, g, n=20000, seed=6)
    old = nba.simulate(D, g, n=20000, seed=6, gameSd=0.0, sideSd=0.0)
    assert 1.15 < new["total"].std() / old["total"].std() < 1.45
    assert 1.2 < new["margin"].std() / old["margin"].std() < 1.5
    assert abs(new["total"].mean() - old["total"].mean()) < 0.5
    pts = lambda R: np.array([float(np.std(st["pts"])) for st in R["sides"][0]["stats"]])
    assert np.allclose(pts(new), pts(old), rtol=0.05, atol=0.15)
