"""Variance-budget audit: stacked factors must spend the model's
dispersion, not add to it -- including the bimodal mixtures that sit
outside the smooth budget scaling, phi=0 count markets, extreme
mu/line/sd inputs, extreme-margin score coherence, and large-rate
Poisson quantiles. Synthetic validation; strengths are priors."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

import sim


def _lp(market, player, mu, home=True, dist="poisson", phi=0.3, sd=None,
        starter=True, status=None, cv=0.15):
    if sd is None:
        sd = float(np.sqrt(mu + phi * mu * mu)) if dist == "poisson" else mu * 0.35
    return {"kind": "prop", "market": market, "player": player, "mu": mu,
            "sd": sd, "phi": phi, "dist": dist, "home": home,
            "starter": starter, "minutes_cv": cv, "status": status,
            "side": "Over", "point": mu - 0.5,
            "skew_shift": None, "had_blowout": False}


def _game(sport="NBA", margin=0.0, total=224.0, sd=12.5, tsd=19.0, eid="vb"):
    return sim.Game({"sport": sport, "margin": margin, "total": total,
                     "sd": sd, "tsd": tsd, "src": "test", "event_id": eid,
                     "home": "A", "away": "B"}, runs=40000)


def _corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def test_mixture_cannot_overshoot_tiny_budget():
    # Model sd 1.0 at mu 25: foul mixture alone used to price sd 2.07
    # and P(over 24.5) 80%+ against the model's ~69%.
    g = _game(eid="tiny-sd")
    lp = _lp("Points", "star", 25.0, dist="normal", sd=1.0, phi=0.0)
    g.register([lp])
    x = g.stat(lp)
    assert abs(float(np.mean(x)) - 25.0) < 0.15
    assert abs(float(np.std(x)) - 1.0) < 0.12, np.std(x)
    assert 0.60 < float(np.mean(x > 24.5)) < 0.78, np.mean(x > 24.5)


def test_doubtful_mixture_keeps_model_dispersion():
    for starter, mu in ((True, 8.0), (False, 4.0)):
        g = _game(eid=f"doubtful-{starter}")
        lp = _lp("Rebounds", "big", mu, phi=0.087, starter=starter,
                 status="doubtful")
        g.register([lp])
        x = g.stat(lp)
        target = float(np.sqrt(mu + 0.087 * mu * mu))
        assert abs(float(np.mean(x)) - mu) < 0.25
        assert abs(float(np.std(x)) - target) < 0.08 * target, (starter, np.std(x), target)


def test_phi_zero_counts_still_correlate_same_player():
    # phi=0 used to zero the variance budget and delete every shared
    # factor: same-player count legs priced as independent.
    g = _game(eid="phi0")
    ast = _lp("Assists", "guard", 6.0, phi=0.0)
    pts = _lp("Points", "guard", 20.0, dist="normal", sd=7.0, phi=0.0)
    g.register([ast, pts])
    a, p = g.stat(ast), g.stat(pts)
    assert _corr(a, p) > 0.06, _corr(a, p)
    assert abs(float(np.std(a)) - float(np.sqrt(6.0))) < 0.25


def test_correlation_matrix_sane_across_sports():
    # Empirical matrices from shared draws are PSD by construction;
    # assert the economically-signed entries and bounded magnitudes.
    legs = [_lp("Points", "star", 27.0, dist="normal", sd=8.0, phi=0.0),
            _lp("Rebounds", "star", 7.0, phi=0.087),
            _lp("Points", "mate", 18.0, dist="normal", sd=6.0, phi=0.0),
            _lp("Points", "opp", 24.0, dist="normal", sd=7.5, phi=0.0, home=False)]
    g = _game(eid="matrix")
    g.register(legs)
    xs = [g.stat(l) for l in legs]
    assert 0.10 < _corr(xs[0], xs[1]) < 0.55          # same player
    assert -0.15 < _corr(xs[0], xs[2]) < 0.30         # teammate (alloc vs pace)
    assert -0.15 < _corr(xs[0], xs[3]) < 0.30         # opponent
    for x, l in zip(xs, legs):                        # marginals stay model's
        assert abs(float(np.mean(x)) - l["mu"]) < 0.04 * l["mu"] + 0.1
        assert abs(float(np.std(x)) - l["sd"]) < 0.08 * l["sd"] + 0.1
    # NFL: QB-WR positive, QB-RB not strongly positive (script branch).
    legs = [_lp("Pass Yds", "qb", 250.0, dist="normal", sd=55.0, phi=0.0),
            _lp("Rec Yds", "wr", 75.0, dist="normal", sd=38.0, phi=0.0),
            _lp("Rush Yds", "rb", 70.0, dist="normal", sd=32.0, phi=0.0)]
    g = _game("NFL", total=45.0, sd=13.5, tsd=13.5, eid="matrix-nfl")
    g.register(legs)
    qb, wr, rb = (g.stat(l) for l in legs)
    assert 0.12 < _corr(qb, wr) < 0.55, _corr(qb, wr)
    assert _corr(qb, rb) < 0.12, _corr(qb, rb)


def test_extreme_margin_scores_coherent():
    g = _game(margin=60.0, total=100.0, eid="extreme-margin")
    assert np.all(g.H >= 0) and np.all(g.A >= 0)
    assert np.allclose(g.T, g.H + g.A)
    assert np.allclose(g.M, g.H - g.A)
    lp = {"kind": "team", "base": "Team Total", "period": None,
          "home": False, "side": "Over", "point": 20.5}
    # Away team total score is A - point, never below -point.
    assert float(np.min(g.score(lp))) >= -20.5 - 1e-9


def test_poisson_ppf_large_rate_and_speed():
    rng = np.random.default_rng(7)
    u = rng.random(100000)
    for lam in (150.0, 300.0, 800.0):
        t0 = time.time()
        out = sim.Game._poisson_ppf(u, np.full(100000, lam))
        assert time.time() - t0 < 0.5, lam
        assert abs(float(np.mean(out)) - lam) < 0.02 * lam, (lam, np.mean(out))
        assert abs(float(np.std(out)) - float(np.sqrt(lam))) < 0.05 * float(np.sqrt(lam))
    # Monotone in u (nesting) at large rates too.
    uu = np.linspace(0.001, 0.999, 2000)
    out = sim.Game._poisson_ppf(uu, np.full(2000, 300.0))
    assert np.all(np.diff(out) >= 0)


def test_extreme_mu_and_phi_marginals():
    cases = [("Goals", 0.05, 1.33, "NHL", 6.2, 2.4, 2.3),
             ("Goals", 0.5, 3.0, "NHL", 6.2, 2.4, 2.3),
             ("Assists", 0.8, 0.0, "NBA", 224.0, 12.5, 19.0)]
    for mk, mu, phi, sport, total, sd, tsd in cases:
        g = _game(sport, total=total, sd=sd, tsd=tsd, eid=f"ext-{mk}-{mu}-{phi}")
        lp = _lp(mk, "p", mu, phi=phi)
        g.register([lp])
        x = g.stat(lp)
        target = float(np.sqrt(mu + phi * mu * mu))
        assert np.all(np.isfinite(x)) and float(np.min(x)) >= 0
        assert abs(float(np.mean(x)) - mu) < 0.25 * mu + 0.05, (mk, mu, np.mean(x))
        assert abs(float(np.std(x)) - target) < 0.18 * target + 0.05, (mk, mu, np.std(x), target)


def test_sixty_legs_performance():
    legs = ([_lp("Points", f"p{i}", 15.0 + i % 15, dist="normal", sd=6.0, phi=0.0)
             for i in range(30)]
            + [_lp("Rebounds", f"p{i}", 6.0, phi=0.087) for i in range(30)])
    g = sim.Game({"sport": "NBA", "margin": 0.0, "total": 224.0, "sd": 12.5,
                  "tsd": 19.0, "src": "test", "event_id": "perf",
                  "home": "A", "away": "B"}, runs=10000)
    g.register(legs)
    t0 = time.time()
    for l in legs:
        g.stat(l)
    assert time.time() - t0 < 2.0
