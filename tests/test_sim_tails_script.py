"""Synthetic known-truth checks: dispersion tails + script coherence.

- Fitted phi: the population-form weighted variance understated NB
  dispersion at realistic log sizes; the unbiased correction recovers the
  generating phi in mean at n=10-40 with recency weights.
- Pace loads on the game-total draw, so player overs cohere with the
  Game Total leg, marginals preserved.
- NHL player stats read the counting score (regulation+OT), not the
  shootout winner, and the empty-net tilt concentrates at a one-goal
  margin instead of growing linearly into blowouts.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sim  # noqa: E402
import sim_dist  # noqa: E402


def _lp(player, mk="Points", mu=20.0, sd=6.0, home=True, dist="normal", **kw):
    d = {"kind": "prop", "market": mk, "dist": dist, "mu": mu, "sd": sd,
         "home": home, "starter": True, "player": player, "side": "Over",
         "point": mu - 0.5, "phi": 0.05}
    d.update(kw)
    return d


def _corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def test_phi_moment_unbiased_at_realistic_log_sizes():
    rng = np.random.default_rng(11)
    for n, mu_t, phi_t in [(10, 8.0, 0.5), (20, 8.0, 0.09), (20, 8.0, 0.5),
                           (40, 0.6, 1.33)]:
        w = [0.9 ** i for i in range(n)]
        est = [sim_dist.phi_moment(
            rng.poisson(rng.gamma(1 / phi_t, phi_t * mu_t, n)), w)
            for _ in range(4000)]
        # Mean recovery within ratio/clamp bias; the old population form
        # ran 0.44 at (20, 0.5) and 0.72 at (10, 1.33).
        assert abs(float(np.mean(est)) - phi_t) < 0.22 * phi_t + 0.02


def test_league_phi_pooled_unbiased():
    rng = np.random.default_rng(3)
    rows = [{"player": f"p{i}", "value": float(v)}
            for i in range(40)
            for v in rng.poisson(rng.gamma(1 / 0.1, 0.1 * 8.0, 12))]
    agg = sim_dist.league_phi_from_logs(rows)
    assert agg and abs(agg["phi"] - 0.1) < 0.04


def test_pace_coheres_with_game_total():
    gp = {"sport": "NBA", "margin": 0, "total": 226, "sd": 12.5, "tsd": 19}
    g = sim.Game(gp, runs=60000, seed=9)
    a = g.stat(_lp("a"))
    b = g.stat(_lp("b", home=False))
    assert _corr(a, g.T) > 0.10          # overs ride the total script
    assert _corr(a, b) > 0.05            # and each other, across teams
    assert abs(a.mean() - 20) < 0.3 and abs(a.std() - 6) < 0.3


def test_nhl_player_stats_exclude_shootout_goal():
    gp = {"sport": "NHL", "margin": 0, "total": 6.0, "sd": 2.4, "tsd": 2.3}
    g = sim.Game(gp, runs=100000, seed=3)
    x = g.stat(_lp("w", "Goals", 0.6, 0.9, dist="poisson", phi=1.33))
    shootout = (g.H != g.H_count) | (g.A != g.A_count)
    assert shootout.mean() > 0.03
    # Shootout runs are tied counting games: a scorer's mean there sits
    # BELOW his overall mean, not above it (the old final-score elasticity
    # paid the shootout winner's skaters for a goal that never counts).
    assert x[shootout].mean() < x.mean()
    assert abs(x.mean() - 0.6) < 0.03


def test_empty_net_tilt_concentrated_at_one_goal():
    gp = {"sport": "NHL", "margin": 0, "total": 6.0, "sd": 2.4, "tsd": 2.3}
    g = sim.Game(gp, runs=100000, seed=5)
    saves = g.stat(_lp("g1", "Saves", 28.0, 6.5, dist="poisson", phi=0.02))
    # Leading by one (goalie-pull push) faces more than tied; leading by
    # three (no pull, shell) faces less -- non-monotone in the margin.
    assert saves[g.M_count == 1].mean() > saves[g.M_count == 0].mean()
    assert saves[g.M_count == 3].mean() < saves[g.M_count == 1].mean()
    assert abs(saves.mean() - 28.0) < 0.4
    shots = g.stat(_lp("w", "Shots on Goal", 3.0, 1.8, dist="poisson", phi=0.1))
    assert shots[g.M_count == -1].mean() > shots[g.M_count == 0].mean()
    assert abs(shots.mean() - 3.0) < 0.08


def test_seed_reproducible_same_runs():
    gp = {"sport": "NBA", "margin": 3, "total": 226, "sd": 12.5, "tsd": 19,
          "event_id": "e1", "home": "H", "away": "A", "commence": "2026-12-16"}
    x1 = sim.Game(gp, runs=10000).stat(_lp("a"))
    x2 = sim.Game(gp, runs=10000).stat(_lp("a"))
    assert np.array_equal(x1, x2)
