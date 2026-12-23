"""Sim bundle: fitted minutes CV, graded injury mixtures, DvP shape,
MC error reporting, calibration readiness lines. Synthetic validation;
priors labeled in code, no learned adoption."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import sim
import sim_dist


def test_fitted_usage_cv_recovers_and_shrinks():
    rng = random.Random(7)
    # True CV 0.25 around 32 min, 15 games: fitted should land near it,
    # and closer than the raw population CV on average.
    errs_fit = errs_raw = 0.0
    for _ in range(300):
        used = [max(4.0, rng.gauss(32, 8)) for _ in range(15)]
        fit = sim_dist.fitted_usage_cv(used, weights=[0.9 ** i for i in range(15)])
        mu = sum(used) / len(used)
        raw = math.sqrt(sum((x - mu) ** 2 for x in used) / len(used)) / mu
        errs_fit += abs(fit - 0.25); errs_raw += abs(raw - 0.25)
    assert errs_fit < errs_raw
    # Steady starter prices steady; thin log returns 0; cap respected.
    assert sim_dist.fitted_usage_cv([34, 35, 33, 34, 36, 34]) < 0.12
    assert sim_dist.fitted_usage_cv([30, 31, 29]) == 0.0
    assert sim_dist.fitted_usage_cv([40, 8, 38, 10, 36, 12, 34]) <= 0.35


def test_injury_mixture_graded_by_tag():
    assert sim.injury_mixture("Probable") == (0.10, 0.85)
    assert sim.injury_mixture("Questionable") == (0.30, 0.70)
    assert sim.injury_mixture("Doubtful") == (0.45, 0.60)
    assert sim.injury_mixture("Active") is None
    assert sim.injury_mixture("") is None
    # Wider tag = wider short-night scenario, mean still renormalised.
    import numpy as np
    g = sim.Game({"sport": "NBA", "margin": 0, "total": 220, "sd": 12, "tsd": 19,
                  "src": "test", "event_id": "e1", "home": "A", "away": "B"},
                 runs=20000)
    puq = g._player_draws("p")[2]
    for tag in ("probable", "questionable", "doubtful"):
        p, cut = sim.injury_mixture(tag)
        mix = g._mixture(puq, p, cut)
        assert abs(float(np.mean(mix)) - 1.0) < 0.02
    p_d, c_d = sim.injury_mixture("doubtful")
    p_p, c_p = sim.injury_mixture("probable")
    assert float(np.var(g._mixture(puq, p_d, c_d))) > \
        float(np.var(g._mixture(puq, p_p, c_p)))


def _row(dvp):
    return {"market": "Points", "selection": "Star", "side": "Over",
            "point": 24.5, "home": "A", "away": "B",
            "model": {"dist": "normal", "prob": 55.0, "sd": 7.0, "phi": 0.0,
                      "starter": True, "minutes_cv": 0.15, "dvp_scale": dvp,
                      "checks": []}}


def test_dvp_shape_preserves_prob_at_line_widens_tails():
    gp = {"sport": "NBA", "margin": 0, "total": 220, "sd": 12, "tsd": 19,
          "src": "test", "event_id": "e2", "home": "A", "away": "B"}
    lps = {}
    for dvp in (0.85, 1.0, 1.18):
        lp = sim.leg_params(_row(dvp), gp, team_key="a")
        assert lp is not None
        lps[dvp] = lp
    # Dispersion scales with DvP; mu re-solved so the line prob is held.
    assert lps[0.85]["sd"] < lps[1.0]["sd"] < lps[1.18]["sd"]
    import numpy as np
    probs, tails = {}, {}
    for dvp, lp in lps.items():
        g = sim.Game(gp, runs=40000)
        g.register([lp])
        x = g.stat(lp)
        probs[dvp] = float(np.mean(x > 24.5))
        tails[dvp] = float(np.mean(x > 38.5))
    # P(at line) roughly preserved across DvP (script effects aside),
    # ceiling tail clearly ordered by matchup softness.
    assert max(probs.values()) - min(probs.values()) < 0.04
    assert tails[0.85] < tails[1.0] < tails[1.18]


def test_mc_se_reported_and_shrinks_with_deep_runs():
    gp = {"sport": "NBA", "margin": 0, "total": 220, "sd": 12, "tsd": 19,
          "src": "test", "event_id": "e3", "home": "A", "away": "B"}
    ses = {}
    for runs in (10000, 100000):
        r = _row(1.0)
        lp = sim.leg_params(r, gp, team_key="a")
        g = sim.Game(gp, runs=runs)
        g.register([lp])
        sim._price(r, g, gp, lp)
        ses[runs] = r["sim"]["mc_se"]
        assert r["sim"]["runs"] == runs
    assert 0.3 < ses[10000] < 0.7          # ~0.5pt at 10k near 50%
    assert ses[100000] < ses[10000] / 2.5  # ~sqrt(10) shrink


def test_calibration_readiness_line():
    import sim_cal
    report = {"samples": 120, "raw_samples": 40, "adopted_buckets": [],
              "buckets": {"nba_pts": {"n_eff": 110.0, "train_eff": 77.0,
                                      "holdout_eff": 33.0,
                                      "reason": "need more", "direct": {}}}}
    lines = sim_cal.report_lines(report)
    assert any("more eff. rows to judge" in l for l in lines)
    report["buckets"]["nba_pts"].update(train_eff=300.0, holdout_eff=150.0, train_games=35, holdout_games=15)
    lines = sim_cal.report_lines(report)
    assert any("gate can judge now" in l for l in lines)
