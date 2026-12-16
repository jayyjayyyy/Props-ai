"""Calibration-focus bundle: efficiency/pace decomposition, discrete
injury zero-events with status cross-check, score-state tempo, and
Beta parameter-uncertainty sampling. Synthetic; strengths are priors."""
import os
import sys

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


def _game(sport="NBA", margin=0.0, total=224.0, sd=12.5, tsd=19.0, eid="cal"):
    return sim.Game({"sport": sport, "margin": margin, "total": total,
                     "sd": sd, "tsd": tsd, "src": "test", "event_id": eid,
                     "home": "A", "away": "B"}, runs=40000)


def test_injury_zero_event_atom_and_mean():
    g = _game(eid="zero")
    lp = _lp("Points", "star", 25.0, dist="normal", sd=8.0, phi=0.0,
             status="doubtful")
    g.register([lp])
    x = g.stat(lp)
    # Discrete atom at exactly zero near the prior rate, mean preserved.
    assert 0.025 < float(np.mean(x == 0.0)) < 0.06, np.mean(x == 0.0)
    assert abs(float(np.mean(x)) - 25.0) < 0.4, np.mean(x)
    # No tag: no atom.
    g2 = _game(eid="zero-none")
    lp2 = _lp("Points", "star", 25.0, dist="normal", sd=8.0, phi=0.0)
    g2.register([lp2])
    assert float(np.mean(g2.stat(lp2) == 0.0)) < 0.01


def test_status_crosscheck_takes_more_severe():
    assert sim.crosscheck_status("probable", "doubtful") == ("doubtful", True)
    assert sim.crosscheck_status("questionable", "questionable") == \
        ("questionable", False)
    assert sim.crosscheck_status(None, "probable") == ("probable", False)
    assert sim.injury_zero_prob("Questionable (ankle)") == 0.03
    assert sim.injury_zero_prob("active") == 0.0


def test_beta_efficiency_factor_shape():
    g = _game(eid="beta")
    lp = _lp("3PM", "shooter", 3.0, phi=0.3)
    f = g._beta_factor(lp)
    assert f is not None
    assert abs(float(np.mean(f)) - 1.0) < 0.01
    assert 0.04 < float(np.std(f)) < 0.16, np.std(f)
    assert float(np.min(f)) > 0.0            # bounded rate, never negative
    # Same player+market: identical draw shared across legs.
    assert g._beta_factor(lp) is f
    # Non-rate market: no beta factor (lognormal form remains).
    assert g._beta_factor(_lp("Rebounds", "big", 8.0)) is None


def test_score_state_tempo_drops_in_blowout():
    g = _game(eid="tempo")
    f = g._state_tempo_factor("Points")
    assert abs(float(np.mean(f)) - 1.0) < 0.01
    blow = np.abs(g.M) >= 25
    close = np.abs(g.M) <= 3
    assert float(np.mean(f[blow])) < float(np.mean(f[close])) - 0.01


def test_efficiency_decomposition_isolates_pace():
    import core
    # Two efficient teams (score 120, allow 120): raw totals say 240,
    # efficiency expects ~240, so a 240 market total is pace-neutral.
    eff = [[{"for": 120.0, "against": 120.0}] * 10,
           [{"for": 120.0, "against": 120.0}] * 10]
    expected = core.efficiency_expected_total(eff)
    assert expected is not None and abs(expected - 240.0) < 6.0, expected
    # Schedule-inflated scoring (130 vs weak defences, 110 vs strong):
    # raw average total is 240, but opponent-adjusted efficiency
    # expects less, so a 240 market total implies a faster game.
    mixed = [[{"for": 130.0, "against": 90.0}] * 10,
             [{"for": 110.0, "against": 130.0}] * 10]
    exp2 = core.efficiency_expected_total(mixed)
    assert exp2 is not None and exp2 < expected - 5.0, exp2
    assert core.efficiency_expected_total([[{"for": 1, "against": 1}]]) is None


def test_injury_zero_mean_exact_across_tags():
    # Zero runs nest inside the short-night mixture, so naive
    # 1/(1-p) rescaling overshot the mean by +0.3-1.2%.
    for status in ("pending", "questionable", "doubtful"):
        means = []
        for s in range(6):
            g = _game(eid=f"zero-mean-{s}")
            lp = _lp("Points", "star", 25.0, dist="normal", sd=8.0,
                     phi=0.0, status=status)
            g.register([lp])
            means.append(float(np.mean(g.stat(lp))))
        assert abs(float(np.mean(means)) - 25.0) < 0.12, (status, means)


def test_status_crosscheck_out_wins_and_flags():
    assert sim.crosscheck_status("out", "questionable") == ("out", True)
    assert sim.crosscheck_status("Inactive", None) == ("out", False)
    assert sim.crosscheck_status("without restriction", "probable") == \
        ("probable", False)
    assert sim.injury_zero_prob("out") == sim.injury_zero_prob("doubtful")


def test_efficiency_robust_and_recency_weighted():
    import core
    even = [[{"for": 120.0, "against": 120.0}] * 10,
            [{"for": 120.0, "against": 120.0}] * 10]
    assert abs(core.efficiency_expected_total(even) - 240.0) < 1.0
    # Bad data returns None (pace falls back), never NaN/KeyError.
    assert core.efficiency_expected_total(
        [[{"for": float("nan"), "against": 1.0}] * 10, even[1]]) is None
    assert core.efficiency_expected_total(
        [[{"for": 120.0}] * 10, even[1]]) is None
    # Newest-first: recent scoring surge rates higher than the same
    # games in reverse order.
    surge = [{"for": 135.0 - i * 5, "against": 120.0} for i in range(10)]
    hi = core.efficiency_expected_total([surge, even[1]])
    lo = core.efficiency_expected_total([list(reversed(surge)), even[1]])
    assert hi > lo + 2.0, (hi, lo)
