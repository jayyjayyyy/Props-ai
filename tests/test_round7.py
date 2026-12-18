"""Wider spread from few games, tonight's tweaks together, the sim's curves, best-bets order. No network."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from test_round6 import _games  # noqa: E402


def test_few_games_mean_a_wider_spread():
    import model
    vals = [20, 26, 18, 24, 22, 30, 16, 21, 25, 19, 23, 27, 17, 22, 24, 20, 28, 18, 21, 23]

    def raw_sd(v):
        w = [0.9 ** i for i in range(len(v))]
        mu = sum(a * b for a, b in zip(w, v)) / sum(w)
        return math.sqrt(sum(a * (x - mu) ** 2 for a, x in zip(w, v)) / sum(w))

    _, sd20, _ = model.outcome_spread(vals, "Points", "NBA")
    _, sd5, _ = model.outcome_spread(vals[:5], "Points", "NBA")
    r20, r5 = sd20 / raw_sd(vals), sd5 / raw_sd(vals[:5])
    assert 1.05 < r20 < 1.10      # twenty games are worth about fifteen
    assert r5 > r20 + 0.1         # five games: a lot less sure
    # Counts: the curve gets wider too, more with fewer games.
    goals = [0, 1, 0, 0, 2, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1]
    _, _, phi20 = model.outcome_spread(goals, "Goals", "NHL")
    _, _, phi6 = model.outcome_spread(goals[:6], "Goals", "NHL")
    # The base spread now comes from his own games (shrunk toward the league
    # prior), so it can sit below the league number; fewer games still widen it.
    assert phi20 < phi6
    # A line well above his average is less of a lock for the Under than before.
    p_under, mu = model.model_prob(vals, 30.5, "Under", "Points", sport="NBA")
    old = model.normal_cdf(30.5, mu, raw_sd(vals))
    assert 0.5 < p_under < old


def test_tonights_tweaks_are_tried_together():
    import model
    games = _games(pts=lambda i: 22 + (i % 5) * 2)
    kw = dict(games=games, spread=-20.0, game_time="2026-12-15T00:00Z")
    out = model.evaluate("NBA", "1", "P", "F", "Points", 23.5, "Over", **kw)
    ch = {c["key"]: c for c in out["checks"]}
    assert "blowout" in ch and "rest" in ch
    st = ch["stack"]
    # The tweaks are applied together once, always (not a trial any more).
    # Rest is shown only since Dec 17 (graded bets: its nudge pointed the
    # wrong way), so it is flagged off and stays out of the stack.
    assert not st.get("trial") and "Blowout risk" in st["detail"] and "Rest & travel" not in st["detail"]
    assert ch["rest"].get("off") and "shown only" in ch["rest"]["detail"]
    assert st["prob"] <= ch["blowout"]["prob"] + 1e-9
    # With rest shown only, the game-time rest read no longer changes the final chance.
    one = model.evaluate("NBA", "1", "P", "F", "Points", 23.5, "Over", games=games, spread=-20.0)
    assert abs(out["prob"] - one["prob"]) < 0.11
    one_st = next(c for c in one["checks"] if c["key"] == "stack")
    assert "Rest & travel" not in one_st["detail"]


def test_sim_uses_the_stats_models_curves():
    import model
    import sim
    # Solving the average with the model's own wider curve gives back the model's chance.
    phi = 1.5
    mu = sim._solve_mu("poisson", 0.5, "Over", 0.40, 1.0, phi)
    assert abs((1 - model.nb_cdf(0, mu, phi)) - 0.40) < 1e-3
    assert mu > sim._solve_mu("poisson", 0.5, "Over", 0.40, 1.0)   # a plain Poisson needs less
    mu_s = sim._solve_mu("normal", 60.5, "Over", 0.45, 25.0, shift=5.0)
    assert abs((1 - model.skew_cdf(60.5, mu_s, 25.0, 5.0)) - 0.45) < 1e-3
    # In the simulated games the goal scorer lands at the model's chance, with the wide spread.
    gp = {"sport": "NBA", "margin": 0.0, "total": 220.0, "sd": 12.0, "tsd": 18.0}
    g = sim.Game(gp, runs=40000)
    lp = {"kind": "prop", "market": "Blocked Shots", "dist": "poisson", "mu": mu, "sd": 1.0, "phi": phi,
          "skew_shift": None, "home": True, "starter": False, "player": "p", "side": "Over", "point": 0.5}
    x = g.stat(lp)
    assert abs(float(np.mean(x > 0.5)) - 0.40) < 0.02
    assert float(np.var(x)) > 1.3 * float(np.mean(x))      # wider than a Poisson
    lp2 = {**lp, "market": "Rec Yds", "dist": "normal", "mu": mu_s, "sd": 25.0, "skew_shift": 5.0, "point": 60.5,
           "player": "q"}
    y = g.stat(lp2)
    assert abs(float(np.mean(y > 60.5)) - 0.45) < 0.03
    assert float(np.mean(y)) > float(np.median(y))           # long right tail


def test_best_bets_rank_by_edge_one_line_per_prop():
    import core
    def row(sel, mk, pt, prob, price, verdict, p_cal=None, eid="e1", side="Over",
            alt_only=False):
        return {"event_id": eid, "selection": sel, "market": mk, "point": pt, "prob": prob, "price": price,
                "verdict": verdict, "p_cal": p_cal, "side": side,
                "alt": alt_only, "alt_only": alt_only}
    rows = [
        row("Al", "Points", 10.5, 92.0, -900, "HIGH", 0.89, alt_only=True),  # deep alt lock, no edge
        row("Al", "Points", 14.5, 80.0, -300, "HIGH", 0.80, alt_only=True),  # same prop, another alt line
        row("Al", "Points", 18.5, 64.0, -150, "HIGH", 0.66),     # main line: the card headline, best edge
        row("Bo", "Rebounds", 7.5, 61.0, +110, "HIGH", 0.61),
        row("Cy", "Assists", 5.5, 58.0, +120, "PLAY", 0.58),
        row("Di", "Points", 20.5, 70.0, -110, "NO", 0.70),
    ]
    best = core.rank_best(rows)
    assert [r["selection"] for r in best] == ["Cy", "Bo", "Al"]   # PLAY first, then by edge
    assert best[2]["point"] == 18.5                              # Al's main line headlines, once
    assert len(best[2]["options"]) == 3                          # alt lines ride along as options
    assert core.edge_of(rows[0]) < 0 < core.edge_of(rows[2])
    # A Kalshi ask counts after fees.
    k = {**rows[3], "kalshi": {"ask": 0.5, "implied": 0.52}}
    assert abs(core.edge_of(k) - 9.0) < 1e-9
