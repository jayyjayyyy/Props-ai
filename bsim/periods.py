"""How a first half, first quarter or first period relates to the full game, per sport.

The team model and the light simulator project a full game (margin, total and their spreads)
and scale that to a period. One share for every sport was wrong: a college basketball first
half holds 47% of the points, an NFL first quarter 19.5%, an NHL first period 30.5%, and in
every sport the favourite's lead builds faster than the scoring does (an NBA team that is 10
better over a game is 5.7 better at the half, not 5.0).

Measured from period scores (see docs/SIM_LEVEL_DEC18.md, "Halves, quarters and periods"):
NBA 4,093 games and NCAAB 20,916 (2023-24 to Dec 2026), NFL 1,025 (2023 to 2026); NHL and
NCAAF from this season's warehouse games (274 and 126), so those two lean on the prior.

Per period:
  f   share of the full-game total            fm  share of the full-game margin
  k   spread of the period total / game's     km  spread of the period margin / game's
  rt  how closely the period total tracks the full game's (correlation of the misses)
  rm  the same for the margin
"""
import math
from statistics import NormalDist

OLD_F = {"1H": 0.5, "1Q": 0.25, "1P": 1 / 3}
OLD_SD = {"1H": 0.66, "1Q": 0.45, "1P": 0.55}
OLD_RHO = {"1H": 0.75, "1Q": 0.5, "1P": 0.55}

PERIOD = {
    "NBA":   {"1H": {"f": 0.50, "fm": 0.57, "k": 0.66, "km": 0.79, "rt": 0.67, "rm": 0.64},
              "1Q": {"f": 0.25, "fm": 0.30, "k": 0.45, "km": 0.59, "rt": 0.48, "rm": 0.44}},
    "NCAAB": {"1H": {"f": 0.47, "fm": 0.55, "k": 0.60, "km": 0.76, "rt": 0.68, "rm": 0.69}},
    "NFL":   {"1H": {"f": 0.50, "fm": 0.60, "k": 0.65, "km": 0.76, "rt": 0.69, "rm": 0.70},
              "1Q": {"f": 0.195, "fm": 0.22, "k": 0.41, "km": 0.49, "rt": 0.45, "rm": 0.44}},
    "NCAAF": {"1H": {"f": 0.51, "fm": 0.58, "k": 0.68, "km": 0.74, "rt": 0.69, "rm": 0.70}},
    "NHL":   {"1P": {"f": 0.305, "fm": 0.305, "k": 0.55, "km": 0.55, "rt": 0.55, "rm": 0.55}},
}
# Goals in a period are a count: over 1.5 means two or more. A bell curve around 1.9 goals
# says 62% for that; the games say 58% and a Poisson count says 57%.
COUNT_PERIOD = {("NHL", "1P")}


def shape(sport, period):
    """The six numbers above for this sport and period (the old one-size values if unknown)."""
    got = PERIOD.get(sport, {}).get(period)
    if got:
        return got
    f, k, rho = OLD_F.get(period, 1.0), OLD_SD.get(period, 1.0), OLD_RHO.get(period, 1.0)
    return {"f": f, "fm": f, "k": k, "km": k, "rt": rho, "rm": rho}


def is_count(sport, period):
    return (sport, period) in COUNT_PERIOD


def poisson_cdf(n, mu):
    """P(count <= n) for a Poisson count with mean mu."""
    if n < 0:
        return 0.0
    mu = max(float(mu), 1e-9)
    term = total = math.exp(-mu)
    for i in range(1, int(math.floor(n)) + 1):
        term *= mu / i
        total += term
    return min(total, 1.0)


def count_over(mu, line):
    """(P(over | no push), push chance) for a count with mean mu against a line."""
    line = float(line)
    if line.is_integer():
        under = poisson_cdf(line - 1, mu)
        over = 1.0 - poisson_cdf(line, mu)
        push = max(0.0, 1.0 - over - under)
        return (over / (over + under) if over + under > 0 else 0.5), push
    return 1.0 - poisson_cdf(math.floor(line), mu), 0.0


def count_cuts(mu):
    """Where a standard bell-curve draw crosses from n goals to n + 1 for a Poisson count with
    mean mu, so a shared game-script draw can be read as a count: count = how many cuts it clears."""
    inv, cuts = NormalDist().inv_cdf, []
    for n in range(int(mu + 10 * math.sqrt(max(mu, 1e-9)) + 10)):
        c = poisson_cdf(n, mu)
        if c >= 1 - 1e-12:
            break
        cuts.append(inv(max(c, 1e-12)))
    return cuts
