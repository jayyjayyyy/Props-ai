"""Dec 19 2026: the stats model prices MLB hits as a binomial over the batter's at-bats."""
import math

import model


def test_binomial_tail_matches_the_formula():
    p, n = 0.27, 4
    assert abs(model._binom_tail(0, n, p) - (1 - (1 - p) ** n)) < 1e-12
    p1 = n * p * (1 - p) ** (n - 1)
    assert abs(model._binom_tail(1, n, p) - (1 - (1 - p) ** n - p1)) < 1e-12
    assert model._binom_tail(-1, n, p) == 1.0 and model._binom_tail(n, n, p) < 1e-12


def test_hits_over_half_is_higher_than_the_poisson_said():
    vals = [1, 0, 1, 2, 0, 1, 1, 0, 1, 2, 0, 1]           # 0.83 hits a game
    pois, mu = model.model_prob(vals, 0.5, "Over", "Hits", sport="MLB")
    binom, mu2 = model.model_prob(vals, 0.5, "Over", "Hits", sport="MLB", trials=3.8)
    assert abs(mu - mu2) < 1e-9
    assert binom > pois + 0.02                              # fewer hitless nights than a Poisson
    assert abs(binom - (1 - (1 - mu / 3.8) ** 3.8)) < 0.02   # close to the plain binomial
    under, _ = model.model_prob(vals, 0.5, "Under", "Hits", sport="MLB", trials=3.8)
    assert abs(binom + under - 1) < 1e-9
    # other markets and sports are untouched by trials
    a, _ = model.model_prob(vals, 0.5, "Over", "Total Bases", sport="MLB", trials=3.8)
    b, _ = model.model_prob(vals, 0.5, "Over", "Total Bases", sport="MLB")
    assert a == b
    # too few tries to mean anything: the old curve
    c, _ = model.model_prob(vals, 0.5, "Over", "Hits", sport="MLB", trials=1.0)
    assert c == pois and not math.isnan(c)


def test_total_bases_spread_wider_than_a_poisson():
    assert model.nb_phi("Total Bases", "MLB") > 0.6
    vals = [0, 1, 4, 0, 2, 1, 0, 5, 1, 0, 2, 1]
    p, _ = model.model_prob(vals, 0.5, "Over", "Total Bases", sport="MLB")
    lam = sum(vals) / len(vals)
    assert p < 1 - math.exp(-lam)            # more 0-for nights than a Poisson


def test_recent_average_pulled_toward_the_league():
    """Dec 19 2026: model.REGRESS_MEAN."""
    hot = [30, 28, 32, 27, 31, 29, 30, 33, 26, 30]              # averaging about 30
    off = dict(model.REGRESS_MEAN)
    try:
        model.REGRESS_MEAN.clear()
        p0, mu0 = model.model_prob(hot, 29.5, "Over", "Points", sport="NBA")
    finally:
        model.REGRESS_MEAN.update(off)
    p1, mu1 = model.model_prob(hot, 29.5, "Over", "Points", sport="NBA")
    share, level = model.REGRESS_MEAN["NBA"]["Points"]
    assert abs(mu1 - (mu0 - share * (mu0 - level))) < 1e-6 and p1 < p0
    assert "Assists" not in model.REGRESS_MEAN["NBA"] and set(model.REGRESS_MEAN["NHL"]) == {"Shots on Goal"}
