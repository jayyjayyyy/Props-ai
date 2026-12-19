"""bsim/mlb.py: the plate-appearance MLB sim (Dec 19 2026)."""
from datetime import date, timedelta

import numpy as np

from bsim import mlb


def _logs():
    bat, pit, hands = {}, {}, {}
    d0 = date(2026, 4, 1)
    for t in ("NYA", "BOS"):
        for i in range(9):
            pid = f"{t}b{i}"
            hands[pid] = ("L" if i % 3 == 0 else "R", "R")
            power = 1 if i == 3 else 0
            bat[pid] = [(d0 + timedelta(days=j), t, {"PA": 4, "AB": 4 - (j % 2), "H": int(j % 4 != 0), "2B": int(j % 6 == 0),
                                                     "3B": 0, "HR": power * int(j % 3 == 0), "BB": int(j % 3 == 0), "SO": 1, "HBP": 0})
                        for j in range(60)]
        for name, so in (("ace", 9), ("soft", 3)):
            pid = f"{t}{name}"
            hands[pid] = ("R", "R")
            pit[pid] = [(d0 + timedelta(days=5 * j), t, {"TBF": 25, "H": 5, "2B": 1, "3B": 0, "HR": 1, "BB": 2,
                                                         "SO": so, "HBP": 0, "OUT": 18, "GS": 1}) for j in range(12)]
        pit[f"{t}pen"] = [(d0 + timedelta(days=j), t, {"TBF": 5, "H": 1, "2B": 0, "3B": 0, "HR": 0, "BB": 1, "SO": 1,
                                                       "HBP": 0, "OUT": 3, "GS": 0}) for j in range(60)]
    return bat, pit, hands


def _game(sp_home="BOSsoft", sp_away="NYAsoft"):
    return {"id": "t", "home": "BOS", "away": "NYA", "park": "BOS",
            "lineups": {t: [f"{t}b{i}" for i in range(9)] for t in ("NYA", "BOS")},
            "sp": {"NYA": sp_away, "BOS": sp_home}}


def _D():
    bat, pit, hands = _logs()
    return mlb.build(bat, pit, hands, date(2026, 6, 15), date(2026, 3, 20))


def test_tables_load_and_cover_every_state():
    T = mlb.tables()
    assert T["cdf"].shape[0] == 9 * 8 * 3 and np.allclose(T["cdf"][:, -1], 1.0)
    assert abs(T["lg"].sum() - 1) < 1e-6 and 0.2 < T["lg"][mlb.K_] < 0.25
    assert len(T["park"]) >= 30


def test_a_game_looks_like_baseball():
    R = mlb.simulate(_D(), _game(), n=6000, seed=1)
    tot = R["total"].astype(float)
    assert 6.0 < tot.mean() < 12.0 and 3.0 < tot.std() < 6.0
    assert (R["margin"] != 0).all()                          # no ties: extras, then a coin flip
    pa = [float(st["PA"].mean()) for st in R["sides"][0]["stats"]]
    assert pa[0] > pa[8] and 3.4 < np.mean(pa) < 4.6         # the leadoff man bats most
    # the home team does not bat in the ninth when it is already ahead
    assert float((R["runs"][1] > R["runs"][0]).mean()) > 0.4


def test_a_strikeout_pitcher_strikes_out_more():
    D = _D()
    soft = mlb.simulate(D, _game(sp_home="BOSsoft"), n=6000, seed=2)
    ace = mlb.simulate(D, _game(sp_home="BOSace"), n=6000, seed=2)
    k = lambda R: float(R["sides"][1]["gStats"]["K"].mean())   # side 1 = home: its own starter's line
    assert R_goalie(ace) == "BOSace" and R_goalie(soft) == "BOSsoft"
    assert k(ace) > 1.6 * k(soft)
    # and the visitors score less against him
    assert ace["runs"][0].mean() < soft["runs"][0].mean()


def R_goalie(R):
    return R["sides"][1]["goalie"]["id"]


def test_power_hitter_hits_more_home_runs_and_park_matters():
    D = _D()
    R = mlb.simulate(D, _game(), n=6000, seed=3)
    hr = [float(st["HR"].mean()) for st in R["sides"][1]["stats"]]
    assert hr[3] == max(hr)
    g = _game()
    T = mlb.tables()
    hi = max(T["park"], key=lambda t: T["park"][t][mlb.HR_])
    lo = min(T["park"], key=lambda t: T["park"][t][mlb.HR_])
    a = mlb.simulate(D, {**g, "park": hi}, n=6000, seed=4)
    b = mlb.simulate(D, {**g, "park": lo}, n=6000, seed=4)
    tot_hr = lambda R: sum(float(st["HR"].mean()) for s in R["sides"] for st in s["stats"])
    assert tot_hr(a) > 1.15 * tot_hr(b)


def test_hits_runs_rbis_add_up():
    R = mlb.simulate(_D(), _game(), n=3000, seed=5)
    for s in R["sides"]:
        for st in s["stats"]:
            assert (st["HRR"] == st["H"] + st["R"] + st["RBI"]).all()
            assert (st["TB"] >= st["H"]).all() and (st["H"] <= st["PA"]).all()
    # a team's runs are at least the runs its listed batters scored
    for k, s in enumerate(R["sides"]):
        scored = sum(st["R"].astype(int) for st in s["stats"])
        assert (scored <= R["runs"][k]).all()
