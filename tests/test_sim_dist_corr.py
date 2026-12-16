"""Synthetic known-truth checks: fitted dispersion + sim correlations.

Dispersion: phi is recovered from generated NB game logs, shrunk toward the
market prior at small n, and its tails are fatter than Poisson where the
truth is overdispersed. Correlations: shared pace (both teams), blowout
minutes scenario (teammates together, bench opposite), foul/questionable
mixtures, NFL pass-vs-rush script, NHL score state, and a per-player minutes
draw shared across his legs -- all with marginal means preserved.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import model  # noqa: E402
import sim  # noqa: E402
import sim_dist  # noqa: E402


def _lp(player, mk="Points", mu=20.0, sd=6.0, home=True, starter=True,
        dist="poisson", **kw):
    d = {"kind": "prop", "market": mk, "dist": dist, "mu": mu, "sd": sd,
         "home": home, "starter": starter, "player": player, "side": "Over",
         "point": mu - 0.5, "phi": 0.09}
    d.update(kw)
    return d


def _corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def _nb_vals(rng, mu, phi, n):
    if phi <= 0:
        return rng.poisson(mu, n)
    return rng.poisson(rng.gamma(1 / phi, phi * mu, n))


# ---------- fitted dispersion ----------

def test_dispersion_recovery_and_shrinkage():
    rng = np.random.default_rng(0)
    for mu, phi_true in [(8.0, 0.0), (8.0, 0.1), (3.0, 0.5)]:
        vals = _nb_vals(rng, mu, phi_true, 4000)
        assert abs(sim_dist.phi_moment(vals) - phi_true) < 0.06
        # At n=4000 the prior is a rounding error.
        assert abs(sim_dist.fitted_phi(vals, 0.09)["phi"] - phi_true) < 0.06
    # Same volatile log, small n: pulled most of the way to the prior.
    volatile = [0, 20] * 5                      # phi_hat = 0.9
    small = sim_dist.fitted_phi(volatile, 0.09)
    large = sim_dist.fitted_phi(volatile * 20, 0.09)
    assert small["phi_hat"] > 0.8 and 0.09 < small["phi"] < 0.4
    assert large["phi"] > 0.75
    assert small["source"] == "player+prior" and small["n"] == 10
    # No log -> prior, untouched. No prior -> player's own fit.
    assert sim_dist.fitted_phi([], 0.09)["phi"] == 0.09
    assert sim_dist.fitted_phi(volatile * 20, 0.0)["source"] == "player"
    # Clamp: a wild tiny-mean log cannot price an absurd tail.
    assert sim_dist.fitted_phi([0, 0, 0, 9] * 30, 1.33)["phi"] <= sim_dist.PHI_MAX


def test_tail_calibration_vs_poisson():
    # Known truth NB(mu=8, phi=0.1): the fitted curve's upper tail matches the
    # generating frequency; a Poisson curve understates it badly.
    rng = np.random.default_rng(1)
    vals = _nb_vals(rng, 8.0, 0.1, 20000)
    phi = sim_dist.fitted_phi(vals, 1 / 11.5)["phi"]
    for k in (13, 16):
        truth = float(np.mean(vals >= k))
        assert abs(sim_dist.nb_sf(k, 8.0, phi) - truth) < 0.02
        assert sim_dist.nb_sf(k, 8.0, 0.0) < truth - 0.02
    # Cross-check against the model's own CDF (same curve, other tail).
    assert abs(sim_dist.nb_sf(13, 8.0, 0.1) - (1 - model.nb_cdf(12, 8.0, 0.1))) < 1e-9


def test_model_uses_player_phi_not_just_market_prior():
    steady = [8, 7, 9, 8, 7, 9, 8, 7, 9, 8] * 3
    volatile = [0, 16, 2, 14, 1, 15, 3, 13, 0, 17] * 3
    _, _, phi_steady = model.outcome_spread(steady, "Rebounds", "NBA")
    _, _, phi_volatile = model.outcome_spread(volatile, "Rebounds", "NBA")
    assert phi_volatile > phi_steady + 0.05
    info = model.dispersion_info(volatile, "Rebounds", "NBA")
    assert info["source"] == "player+prior" and info["n"] == 30
    assert info["phi_prior"] == model.nb_phi("Rebounds", "NBA")
    # Minutes CV is already inside the fitted phi (per-game totals swing
    # with minutes played): carving it out and putting it back must not
    # add cv^2 on top again. It only widens the curve when usage is more
    # volatile than the stat totals have been.
    _, _, phi_cv = model.outcome_spread(steady, "Rebounds", "NBA", minutes_cv=0.2)
    assert abs(phi_cv - phi_steady) < 0.01
    _, _, phi_cv_big = model.outcome_spread(steady, "Rebounds", "NBA", minutes_cv=0.35)
    assert phi_cv_big > phi_steady + 0.05


def test_league_phi_aggregate_and_cache_fallback():
    rng = np.random.default_rng(2)
    rows = [{"player": f"p{i}", "value": float(v)}
            for i in range(20) for v in _nb_vals(rng, 8.0, 0.1, 30)]
    agg = sim_dist.league_phi_from_logs(rows)
    assert agg and abs(agg["phi"] - 0.1) < 0.05 and agg["players"] == 20
    assert sim_dist.league_phi_from_logs(rows[:3]) is None   # too thin
    try:
        assert sim_dist.league_phi("NBA", "Rebounds") is None  # static fallback
        sim_dist.set_league_phi("NBA", "Rebounds", agg["phi"], agg["games"])
        info = model.dispersion_info([8] * 10, "Rebounds", "NBA")
        assert info["phi_prior"] == agg["phi"] and info["source"] == "player+league"
    finally:
        sim_dist.clear_league_phi()


def test_alt_ladder_monotone():
    probs = sim_dist.alt_tail_probs([5.5, 7.5, 9.5, 12.5, 15.5], 8.0, 0.1)
    assert all(a >= b for a, b in zip(probs, probs[1:]))
    assert sim_dist.enforce_monotone([0.6, 0.65, 0.4, 0.45]) == [0.6, 0.6, 0.4, 0.4]
    assert sim_dist.enforce_monotone([0.4, 0.35, 0.6], decreasing=False) == [0.4, 0.4, 0.6]
    # In sim.run pricing: an inverted ladder is repaired in line order.
    rows = [{"sim_leg": {"kind": "prop", "player": "a", "market": "Points",
                         "side": "Over", "point": pt},
             "sim": {"prob": p}} for pt, p in [(19.5, 60.0), (24.5, 65.0), (29.5, 40.0)]]
    sim._enforce_alt_monotone(rows)
    assert [r["sim"]["prob"] for r in rows] == [60.0, 60.0, 40.0]


# ---------- correlations, marginals preserved ----------

def test_shared_pace_correlates_both_teams():
    # Tight sd so the multiplier (not count noise) is what is measured.
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 2, "tsd": 2},
                 runs=40000, seed=1)
    a = g.stat(_lp("a", sd=3.0, dist="normal"))
    b = g.stat(_lp("b", sd=3.0, home=False, dist="normal"))
    assert _corr(a, b) > 0.02
    assert abs(a.mean() - 20) < 0.3 and abs(b.mean() - 20) < 0.3


def test_blowout_teammates_together_bench_opposite():
    g = sim.Game({"sport": "NBA", "margin": 28, "total": 226, "sd": 3, "tsd": 6},
                 runs=40000, seed=2)
    a = g.stat(_lp("a", "Rebounds", 10, 3))
    mate = g.stat(_lp("c", "Rebounds", 10, 3))
    bench = g.stat(_lp("d", "Rebounds", 6, 2, starter=False))
    assert _corr(a, mate) > 0.02
    assert _corr(a, bench) < -0.005
    assert a.mean() < 9.0          # starter cut in a projected blowout
    assert bench.mean() > 6.2      # bench minutes rise in the same runs


def test_foul_and_questionable_mixtures_widen_without_moving_mean():
    # The mixture variance is spent out of the phi budget, so the marginal
    # mean AND variance stay the model's; what the mixture adds is the
    # shared downside scenario: a fatter left tail and correlation across
    # the player's own legs. (With phi=0 there is no budget to spend and
    # the factors correctly shrink away -- a Poisson marginal cannot also
    # carry a shared minutes scenario.)
    saved = sim.FOUL_P
    try:
        sim.FOUL_P = 0.0
        g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12, "tsd": 18},
                     runs=40000, seed=8)
        base = g.stat(_lp("a"))
        base_ast = g.stat(_lp("a", "Assists", 6, 2.5))
        sim.FOUL_P = saved
        g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12, "tsd": 18},
                     runs=40000, seed=8)
        foul = g.stat(_lp("a"))
        foul_ast = g.stat(_lp("a", "Assists", 6, 2.5))
    finally:
        sim.FOUL_P = saved
    assert abs(foul.mean() - base.mean()) < 0.3
    assert abs(foul.var() - base.var()) < 0.12 * base.var()   # budget spent, not added
    assert float(np.mean(foul <= 12)) > float(np.mean(base <= 12))
    assert _corr(foul, foul_ast) > _corr(base, base_ast) + 0.02
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12, "tsd": 18},
                 runs=40000, seed=9)
    q = g.stat(_lp("a", status="Questionable"))
    q_ast = g.stat(_lp("a", "Assists", 6, 2.5, status="Questionable"))
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12, "tsd": 18},
                 runs=40000, seed=9)
    clean = g.stat(_lp("a"))
    clean_ast = g.stat(_lp("a", "Assists", 6, 2.5))
    assert abs(q.mean() - clean.mean()) < 0.3
    assert abs(q.var() - clean.var()) < 0.12 * clean.var()
    assert _corr(q, q_ast) > _corr(clean, clean_ast) + 0.008


def test_nfl_pass_vs_rush_negative_conditional_on_script():
    # Near-fixed margin/total: what is left is the script shock itself.
    g = sim.Game({"sport": "NFL", "margin": 0, "total": 44, "sd": 1, "tsd": 1},
                 runs=40000, seed=4)
    p = g.stat(_lp("qb", "Pass Yds", 250, 55, dist="normal"))
    r = g.stat(_lp("rb", "Rush Yds", 80, 30, dist="normal"))
    assert _corr(p, r) < -0.01
    assert abs(p.mean() - 250) < 4 and abs(r.mean() - 80) < 2
    # Trailing script: pass tilt up, rush tilt down, in the same game state.
    g = sim.Game({"sport": "NFL", "margin": -14, "total": 44, "sd": 6, "tsd": 6},
                 runs=40000, seed=10)
    p = g.stat(_lp("qb", "Pass Yds", 250, 55, dist="normal"))
    assert p[g.M < -14].mean() > p[g.M > 0].mean()


def test_nhl_trailing_team_shoots_more():
    g = sim.Game({"sport": "NHL", "margin": 0, "total": 6.0, "sd": 2.2, "tsd": 2.0},
                 runs=40000, seed=5)
    x = g.stat(_lp("w", "Shots on Goal", 3.0, 1.7, phi=0.1))
    assert x[g.M <= -2].mean() > x[g.M >= 2].mean() + 0.2
    assert abs(x.mean() - 3.0) < 0.15


def test_minutes_cv_widens_and_is_shared_across_his_legs():
    # Same phi, higher minutes CV: the minutes variance is spent as
    # correlation out of the phi budget, so the marginal variance stays
    # the model's. In production the model's phi is the total dispersion
    # for that usage volatility (intrinsic + cv^2, see outcome_spread),
    # and then the marginal is wider AND his legs move together more,
    # because the same minutes draw drives both.
    out = {}
    for cv in (0.0, 0.3):
        g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12, "tsd": 18},
                     runs=40000, seed=6)
        x = g.stat(_lp("a", minutes_cv=cv))
        y = g.stat(_lp("a", "Assists", 6, 2.5, minutes_cv=cv))
        out[cv] = (x, _corr(x, y))
    assert abs(out[0.3][0].var() - out[0.0][0].var()) < 0.12 * out[0.0][0].var()
    assert out[0.3][1] >= out[0.0][1]
    assert abs(out[0.3][0].mean() - 20) < 0.4   # mean preserved
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12, "tsd": 18},
                 runs=40000, seed=6)
    wide = g.stat(_lp("a", minutes_cv=0.3, phi=0.09 + 0.09))
    wide_ast = g.stat(_lp("a", "Assists", 6, 2.5, minutes_cv=0.3, phi=0.09 + 0.09))
    assert wide.var() > out[0.0][0].var() + 15
    assert _corr(wide, wide_ast) > out[0.0][1] + 0.03


def test_leg_params_carries_minutes_and_status():
    row = {"market": "Points", "selection": "A Player", "side": "Over", "point": 19.5,
           "home": "Boston Celtics",
           "model": {"prob": 52.0, "dist": "normal", "sd": 6.0, "phi": 0.05,
                     "starter": True, "checks": [], "minutes_cv": 0.22,
                     "status": "Questionable", "phi_source": "player+prior", "phi_n": 18}}
    lp = sim.leg_params(row, {"sport": "NBA"}, team_key=sim.tkey("Boston Celtics"))
    assert lp["minutes_cv"] == 0.22 and lp["status"] == "questionable"  # cross-check normalises case
    assert lp["phi_source"] == "player+prior" and lp["phi_n"] == 18


def test_marginal_mean_preserved_with_all_factors_on():
    g = sim.Game({"sport": "NBA", "margin": 4, "total": 226, "sd": 12, "tsd": 18},
                 runs=40000, seed=3)
    x = g.stat(_lp("a", minutes_cv=0.18, status="Questionable"))
    assert abs(x.mean() - 20) < 0.5
    assert 0.4 < float(np.mean(x > 19.5)) < 0.6


# ---------- marginal preservation (budget scaling) ----------

def test_light_sim_marginals_match_model_grid():
    # Stacked multipliers used to overshoot the phi/sd budget: Pass Yds
    # sim sd was 87 vs model 55 with P(over) 0.466 vs 0.504, and Saves
    # (opponent-driven, uncentred) averaged 26.6 against mu 28. Now the
    # multiplier log-variance is scaled into its budget share and every
    # elasticity is centred, so mean/sd/P-at-line match the model curve.
    cases = [
        ("NFL", {"margin": 0, "total": 44, "sd": 13.5, "tsd": 13.5},
         _lp("qb", "Pass Yds", 260, 55, dist="normal")),
        ("NFL", {"margin": 0, "total": 44, "sd": 13.5, "tsd": 13.5},
         _lp("qb", "Pass Yds", 260, 55, dist="normal", minutes_cv=0.2)),
        ("NFL", {"margin": 0, "total": 44, "sd": 13.5, "tsd": 13.5},
         _lp("qb", "Completions", 22, 5, dist="normal")),
        ("NHL", {"margin": 0, "total": 6.0, "sd": 2.4, "tsd": 2.3},
         _lp("g", "Saves", 28, 6, dist="normal")),
        ("NBA", {"margin": 0, "total": 226, "sd": 12.5, "tsd": 19},
         _lp("a", "Points", 25, 8.75, dist="normal")),          # CV 0.35
        ("NBA", {"margin": 0, "total": 226, "sd": 12.5, "tsd": 19},
         _lp("a", "Rebounds", 10, 3, dist="poisson", phi=0.087)),
    ]
    for sport, gp, lp in cases:
        g = sim.Game({"sport": sport, **gp}, runs=60000, seed=42)
        x = g.stat(lp)
        mu = lp["mu"]
        if lp["dist"] == "normal":
            target_sd = lp["sd"]
            p_model = 1 - model.normal_cdf(mu - 0.5, mu, lp["sd"])
        else:
            target_sd = (mu + lp["phi"] * mu * mu) ** 0.5
            p_model = 1 - model.nb_cdf(int(mu - 0.5), mu, lp["phi"])
        assert abs(x.mean() - mu) < 0.01 * mu, (lp["market"], x.mean(), mu)
        assert abs(x.std() - target_sd) < 0.05 * target_sd, (lp["market"], x.std(), target_sd)
        assert abs(float(np.mean(x > mu - 0.5)) - p_model) < 0.012, lp["market"]


def test_minutes_variance_not_double_counted_recovery():
    # Known truth: per-game totals are Poisson(rate x minutes) with known
    # minutes CV, so predictive variance is mu + cv^2 mu^2. Fitted phi from
    # those totals already contains the minutes swing; adding cv^2 again
    # inflated predictive variance ~1.5x (continuous branch worse).
    rng = np.random.default_rng(0)
    for cv in (0.15, 0.25, 0.35):
        # lognormal minutes: Var(mins) = exp(cv^2) - 1
        mins_var = float(np.exp(cv ** 2) - 1)
        ratios = []
        for _ in range(300):
            mins = np.exp(rng.normal(-cv ** 2 / 2, cv, 20))
            vals = rng.poisson(8.0 * mins)
            mu, _sd, phi = model.outcome_spread(list(vals), "Hits", "MLB",
                                                minutes_cv=cv)
            ratios.append((mu + phi * mu * mu) / (8.0 + mins_var * 64.0))
        assert 0.85 < float(np.mean(ratios)) < 1.15, (cv, np.mean(ratios))
        ratios = []
        for _ in range(300):
            mins = np.exp(rng.normal(-cv ** 2 / 2, cv, 20))
            vals = 25.0 * mins + rng.normal(0, 4, 20)
            _mu, sd, _phi = model.outcome_spread(list(vals), "Points", "NBA",
                                                 minutes_cv=cv)
            ratios.append(sd ** 2 / (625.0 * mins_var + 16.0))
        assert 0.85 < float(np.mean(ratios)) < 1.18, (cv, np.mean(ratios))


# ---------- component coherence ----------

def test_component_coherence_registered_both_orders():
    lps = [_lp("a", "Points", 25, 8, dist="normal"),
           _lp("a", "Rebounds", 10, 3, phi=0.087),
           _lp("a", "Assists", 6, 2.5, phi=0.086),
           _lp("a", "Pts+Reb+Ast", 41, 11, dist="normal"),
           _lp("a", "3PM", 3, 1.7, phi=0.116)]
    for seq in (lps, lps[::-1]):
        g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12.5,
                      "tsd": 19}, runs=40000, seed=11)
        g.register(lps)
        out = {l["market"]: g.stat(l) for l in seq}
        pra = out["Points"] + out["Rebounds"] + out["Assists"]
        assert np.max(np.abs(out["Pts+Reb+Ast"] - pra)) == 0.0
        assert np.all(3 * out["3PM"] <= out["Points"] + 1e-9)
        assert abs(out["Pts+Reb+Ast"].mean() - 41) < 0.4
        assert abs(out["Points"].mean() - 25) < 0.3
        assert abs(out["Points"].std() - 8) < 0.6
    # Goals are a binomial slice of shots on goal, either pricing order,
    # with the NB marginal variance preserved by beta heterogeneity.
    gl = _lp("w", "Goals", 0.6, 0.8, phi=1.33)
    sl = _lp("w", "Shots on Goal", 3.2, 1.8, phi=0.1)
    for seq in ([gl, sl], [sl, gl]):
        g = sim.Game({"sport": "NHL", "margin": 0, "total": 6.0, "sd": 2.4,
                      "tsd": 2.3}, runs=40000, seed=12)
        g.register([gl, sl])
        out = {l["market"]: g.stat(l) for l in seq}
        assert np.all(out["Goals"] <= out["Shots on Goal"])
        assert abs(out["Goals"].mean() - 0.6) < 0.03
        assert abs(out["Goals"].std() - (0.6 + 1.33 * 0.36) ** 0.5) < 0.06


def test_alt_legs_nest_on_same_underlying_draw():
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12.5,
                  "tsd": 19}, runs=40000, seed=14)
    x = g.stat(_lp("a", "Points", 20, 6, dist="normal"))
    x_alt = g.stat(_lp("a", "Points", 20.4, 6, dist="normal"))
    assert float(np.mean((x_alt > 25.5) & (x < 20.5))) == 0.0
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 226, "sd": 12.5,
                  "tsd": 19}, runs=40000, seed=14)
    y = g.stat(_lp("a", "Rebounds", 10, 3, phi=0.087))
    y_hi = g.stat(_lp("a", "Rebounds", 10.5, 3, phi=0.087))
    y_lo = g.stat(_lp("a", "Rebounds", 9.5, 3, phi=0.087))
    assert np.all(y_hi >= y) and np.all(y_lo <= y)
    assert abs(y_hi.mean() - 10.5) < 0.15 and abs(y_lo.mean() - 9.5) < 0.15


# ---------- seed stability ----------

def test_seed_stability_leg_order_and_margin_nudge():
    gp = {"sport": "NBA", "event_id": "e1", "home": "H", "away": "A",
          "commence": "t", "margin": 0.0, "total": 226.0, "sd": 12.5, "tsd": 19.0}
    players = ["a", "b", "c"]
    def probs(order, **over):
        g = sim.Game({**gp, **over}, runs=10000)
        return {p: float(np.mean(g.stat(
            _lp(p, "Points", 20, 6, dist="normal", home=(p != "c"))) > 19.5))
            for p in order}
    fwd, rev = probs(players), probs(players[::-1])
    assert fwd == rev                      # permutation: identical leg probs
    def joint(**over):
        g = sim.Game({**gp, **over}, runs=10000)
        a = g.stat(_lp("a", "Points", 20, 6, dist="normal"))
        b = g.stat(_lp("b", "Points", 20, 6, dist="normal", home=False))
        return float(np.mean((a > 19.5) & (b > 19.5)))
    base = joint()
    assert abs(joint(margin=0.01) - base) < 0.002    # common random numbers
    assert abs(joint(total=226.01) - base) < 0.002


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
