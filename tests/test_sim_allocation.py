"""Teammate allocation, bench bimodality, SGP rank threshold, alt coherence.

Synthetic validation: marginals must stay the model's (mean/sd/P-at-line)
while joints move the way the basketball/football says they should.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

import sim

GP = {"sport": "NBA", "margin": 0.0, "total": 230.0, "sd": 12.5, "tsd": 19.0,
      "src": "test", "event_id": "e1", "home": "H", "away": "A",
      "commence": "2026-12-16"}


def lp(player, market, mu, sd=None, home=True, starter=True, dist="normal",
       phi=0.0, point=None, side="Over", status=None):
    return {"kind": "prop", "market": market, "dist": dist, "mu": mu,
            "sd": sd if sd is not None else mu * 0.34, "phi": phi,
            "skew_shift": None, "home": home, "starter": starter,
            "minutes_cv": 0.15, "status": status, "player": player,
            "side": side, "point": mu - 0.5 if point is None else point,
            "had_blowout": False}


def draws(legs, runs=60000):
    g = sim.Game(GP, runs=runs)
    g.register(legs)
    return [g.stat(l) for l in legs]


def test_teammate_allocation_offsets_team_shock():
    legs = [lp("a", "Points", 25), lp("b", "Points", 20),
            lp("c", "Points", 25, home=False)]
    xa, xb, xc = draws(legs)
    corr_ab = np.corrcoef(xa, xb)[0, 1]
    corr_ac = np.corrcoef(xa, xc)[0, 1]
    # Without allocation teammates correlated ~0.14 (team shock + own-score
    # elasticity); usage allocation brings them to opponent level, not below.
    assert corr_ab < 0.09, corr_ab
    assert corr_ab > -0.05, corr_ab
    assert abs(corr_ac - 0.05) < 0.04, corr_ac
    # Marginals stay the model's.
    for x, mu in ((xa, 25), (xb, 20), (xc, 25)):
        assert abs(x.mean() - mu) < 0.35, (x.mean(), mu)
        assert abs(x.std() - mu * 0.34) < 0.35, x.std()
    joint = float(((xa > 24.5) & (xb > 19.5)).mean())
    indep = float((xa > 24.5).mean() * (xb > 19.5).mean())
    assert joint < indep + 0.02, (joint, indep)


def test_lone_player_allocation_is_identity():
    g = sim.Game(GP, runs=2000)
    leg = lp("a", "Points", 25)
    g.register([leg])
    assert g._alloc_factor(leg) == 1.0
    # A market with no pie (Steals) never allocates.
    steal = lp("a", "Steals", 1.2, dist="poisson", phi=0.3)
    g.register([leg, lp("b", "Points", 20), steal])
    assert g._alloc_factor(steal) == 1.0


def test_allocation_factor_mean_one_and_negative():
    legs = [lp("a", "Rec Yds", 70, sd=35), lp("b", "Rec Yds", 50, sd=28)]
    gp = dict(GP, sport="NFL", total=47.0, sd=13.5, tsd=13.5)
    g = sim.Game(gp, runs=40000)
    g.register(legs)
    fa, fb = g._alloc_factor(legs[0]), g._alloc_factor(legs[1])
    assert abs(fa.mean() - 1) < 0.01 and abs(fb.mean() - 1) < 0.01
    assert np.corrcoef(np.log(fa), np.log(fb))[0, 1] < -0.9


def test_combo_player_competes_for_share():
    # A PRA-only player still registers in scoring/rebounds/assists groups.
    legs = [lp("a", "Pts+Reb+Ast", 39, sd=10), lp("b", "Points", 20)]
    g = sim.Game(GP, runs=2000)
    g.register(legs)
    assert "a" in g._alloc_groups[(True, "scoring")]
    assert "a" in g._alloc_groups[(True, "rebounds")]


def test_bench_bimodality_joint_downside_marginals_kept():
    def pair(starter):
        legs = [lp("b", "Points", 8, sd=4, starter=starter),
                lp("b", "Rebounds", 4, sd=2.2, starter=starter,
                   dist="poisson", phi=0.087)]
        legs[0]["minutes_cv"] = legs[1]["minutes_cv"] = 0.25
        return draws(legs)
    xs, ys = pair(True)
    xb, yb = pair(False)
    # Same marginals, stronger same-player joint for the bench player:
    # short-stint nights sink both legs together.
    assert abs(xs.mean() - xb.mean()) < 0.3
    assert abs(xs.std() - xb.std()) < 0.3
    assert np.corrcoef(xb, yb)[0, 1] > np.corrcoef(xs, ys)[0, 1] + 0.03


def test_alt_ladder_coherent_across_sides():
    rows = []
    specs = [("Over", 20.5, 70.0), ("Under", 24.5, 45.0),   # implies Over 55
             ("Over", 24.5, 60.0),                          # contradicts Under
             ("Over", 28.5, 62.0)]                          # inverted ladder
    for side, point, prob in specs:
        rows.append({"sim_leg": {"kind": "prop", "player": "a",
                                 "market": "Points", "side": side,
                                 "point": point},
                     "sim": {"prob": prob}})
    sim._enforce_alt_monotone(rows)
    over = {}
    for r in rows:
        lp_ = r["sim_leg"]
        p = r["sim"]["prob"]
        over[lp_["point"]] = p if lp_["side"] == "Over" else 100 - p
    vals = [over[k] for k in sorted(over)]
    assert vals == sorted(vals, reverse=True), vals
    # Same line, both sides: Over + Under = 100 (push-conditional).
    same = [r["sim"]["prob"] for r in rows if r["sim_leg"]["point"] == 24.5]
    assert abs(sum(same) - 100) < 0.2, same


def test_joint_rank_threshold_exact_marginal_discrete():
    # Whole-line count leg whose canonical prob sits a full step from the
    # component hit rate: rank threshold must land the joint on canonical.
    leg = lp("a", "Rebounds", 8, sd=3, dist="poisson", phi=0.087, point=8.0)
    row = {"sim_leg": leg, "sim_game": GP, "prob": 70.0,
           "p_cal": 0.70, "side": "Over", "market": "Rebounds"}
    import core
    orig = core.canonical_prob
    core.canonical_prob = lambda l: 0.70
    try:
        p = sim.joint([row], runs=20000)
    finally:
        core.canonical_prob = orig
    assert abs(p - 0.70) < 0.005, p


def test_pra_still_equals_components():
    legs = [lp("a", "Points", 25), lp("a", "Rebounds", 8, sd=3,
               dist="poisson", phi=0.087),
            lp("a", "Assists", 6, sd=2.5, dist="poisson", phi=0.086),
            lp("b", "Points", 20),
            lp("a", "Pts+Reb+Ast", 39, sd=10)]
    xa, xr, xs, _xb, pra = draws(legs, runs=20000)
    assert np.max(np.abs(pra - (xa + xr + xs))) < 1e-9


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
