"""Dec 19 2026 (second pass): NHL team goals no longer short (teamLvl), regulars' shots 2%
lower without moving team shots, saves or goals (sogLvl); NFL one-catch yards less spread
out (catchSd) and the market blend anchored to the books' price, not the line (anchorPrice)."""
import numpy as np

from tests.test_sim_level_dec18 import _nfl_fixture, _nhl_data


def test_nhl_depth_goals_count_for_the_team_not_a_prop():
    from bsim import nhl
    assert nhl.DEFAULTS["teamLvl"] == 1.04 and nhl.OLD_SHAPE["teamLvl"] == 1.0
    D, g = _nhl_data()
    off = nhl.simulate(D, g, n=30000, seed=7, teamLvl=1.0)
    on = nhl.simulate(D, g, n=30000, seed=7)
    lift = float(np.mean(on["total_final"])) / float(np.mean(off["total_final"])) - 1
    assert 0.02 < lift < 0.06
    for s in on["sides"]:
        listed = s["hg"].sum(axis=0)
        assert np.all(s["score_count"] == listed + s["unl"])  # the extra goals are no skater's
        assert int(s["unl"].sum()) > 0


def test_nhl_sog_level_moves_shots_not_goals_or_saves():
    from bsim import nhl
    assert nhl.DEFAULTS["sogLvl"] == 0.98 and nhl.OLD_SHAPE["sogLvl"] == 1.0
    D, g = _nhl_data()
    a = nhl.simulate(D, g, n=30000, seed=3, sogLvl=1.0, teamLvl=1.0)
    b = nhl.simulate(D, g, n=30000, seed=3, teamLvl=1.0)
    m = lambda R, k: sum(float(np.mean(st[k])) for st in R["sides"][0]["stats"])
    assert 0.96 < m(b, "hsog") / m(a, "hsog") < 0.995      # regulars' shots about 2% lower
    assert abs(m(b, "hg") / m(a, "hg") - 1) < 0.02          # their goals are kept
    sv = lambda R: float(np.mean(R["sides"][0]["gStats"]["hsv"]))
    assert abs(sv(b) / sv(a) - 1) < 0.02                    # team shots, so saves, are kept


def test_nfl_catch_spread_and_version():
    from bsim import engine, nfl
    import sim_cal
    assert nfl.DEFAULTS["catchSd"] == 0.6 and nfl.OLD_SHAPE["catchSd"] == 0.75
    assert nfl.VERSION == 6 and sim_cal.MIN_SIM_V["NFL"] == 6 == engine.SIM_VERSION["NFL"]
    D, g = _nfl_fixture()
    wide = nfl.simulate(D, g, n=6000, seed=2, catchSd=0.75)
    tight = nfl.simulate(D, g, n=6000, seed=2)
    j = int(np.argmax([float(np.mean(st["recyds"])) for st in tight["sides"][0]["stats"]]))
    yw, yt = wide["sides"][0]["stats"][j]["recyds"], tight["sides"][0]["stats"][j]["recyds"]
    assert abs(float(np.mean(yt)) / float(np.mean(yw)) - 1) < 0.04   # same average
    assert float(np.std(yt)) < float(np.std(yw))                     # less spread


def test_nfl_market_blend_matches_the_books_chance_at_the_line():
    from bsim import nfl
    D, g = _nfl_fixture()
    line = round(float(np.mean(nfl.simulate(D, g, n=4000, seed=9)["total"]))) + 0.5
    g2 = {**g, "total": line, "spread": 3.0}
    over = lambda R: float(np.mean(R["total"] > line)) / max(float(np.mean(R["total"] != line)), 1e-9)
    old = nfl.simulate(D, g2, n=20000, seed=9, marketWeight=1.0, anchorPrice=False)
    new = nfl.simulate(D, g2, n=20000, seed=9, marketWeight=1.0)
    assert abs(over(new) - 0.5) < abs(over(old) - 0.5) + 0.005
    assert abs(over(new) - 0.5) < 0.03
    g3 = {**g2, "fairO": 0.6}
    assert over(nfl.simulate(D, g3, n=20000, seed=9, marketWeight=1.0)) > over(new) + 0.05
