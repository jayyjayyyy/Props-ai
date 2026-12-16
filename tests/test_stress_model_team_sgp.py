"""Stress round 7: model mu construction, thin logs, opponent extremes,
alt ladders, team-market coherence, nested SGP legs."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core
import model
import sim

NAN, INF = float("nan"), float("inf")


def games(vals, stat="points"):
    return [{"id": str(i), "date": f"2026-12-{15-i:02d}T00:00:00+00:00",
             "home": True, "away": False, "opp_id": "2", "opp": "vs X",
             "team_pts": 110, "stats": {stat: str(v)}, "nums": {"minutes": 30}}
            for i, v in enumerate(vals)]


def ev(**kw):
    return model.evaluate("NBA", "1", "A B", "G", "Points", 20.5, "Over",
                          games=games([20, 22, 24, 21, 23]), **kw)


def test_model_math_guards():
    assert model.model_prob([20, 22, 24], 21.5, "Over", "Points", scale=0, sport="NBA")[0] > 0
    p, mu = model.model_prob([2, 3, 4], 2.5, "Over", "Assists", scale=NAN, sport="NBA")
    assert math.isfinite(p) and math.isfinite(mu)
    p, mu = model.model_prob([20, 22, 24], 21.5, "Over", "Points", scale=-1, sport="NBA")
    assert mu > 0 and p < 0.99
    assert model.model_prob([2, 3], NAN, "Over", "Assists", sport="NBA")[0] == 0.5
    assert model.model_prob([2, 3], 2.5, "Banana", "Assists", sport="NBA")[0] == 0.5
    assert math.isfinite(model.model_prob([2, 3], 2.5, "Over", "Assists",
                                          sport="NBA", weights=[0, 0])[0])
    assert math.isfinite(model.model_prob([2, 3], 2.5, "Over", "Assists",
                                          sport="NBA", weights=[NAN, 1])[1])
    assert model.normal_cdf(1, 1, 0) == 1.0
    # Large-rate Poisson must not underflow to 0 at its own mean.
    assert 0.45 < model.poisson_cdf(800, 800) < 0.60
    assert 0.45 < model.nb_cdf(800, 800, 0.1) < 0.65
    w = model.date_weights(["2026-12-15T00:00:00", "2026-12-14T00:00:00+00:00"],
                           30, as_of="2026-12-16T00:00:00+00:00")
    assert all(math.isfinite(x) and 0 < x <= 1 for x in w)
    assert model.hit_rate([1, 2, NAN], NAN, "Over") is None


def test_evaluate_corrupt_context_and_thin_logs():
    base = ev()["prob"]
    assert ev(team_total=NAN)["prob"] == base
    assert ev(pace_ratio=INF)["prob"] == base
    assert ev(team_total=-110)["prob"] == base
    assert ev(pace_ratio=-2)["prob"] == base
    assert ev(usage_pct=INF)["prob"] == base
    assert ev(minutes=-10)["prob"] == base
    assert model.evaluate("XXX", "1", "A", "G", "Points", 20.5, "Over",
                          games=games([20, 22, 24])) is None
    assert model.evaluate("NBA", "1", "A", "G", "Points", 20.5, "Banana",
                          games=games([20, 22, 24])) is None
    # Text line coerces; missing nums/stats dicts do not crash.
    assert model.evaluate("NBA", "1", "A B", "G", "Points", "20.5", "Over",
                          games=games([20, 22, 24, 21, 23]))["prob"] == base
    thin = [{"stats": {"points": "20"}}, {"stats": {"points": "22"}},
            {"stats": {"points": "24"}}, "junk", None]
    out = model.evaluate("NBA", "1", "A B", "G", "Points", 20.5, "Over", games=thin)
    assert out and math.isfinite(out["prob"]) and out["confidence"] == "Low"
    zero = model.evaluate("NBA", "1", "A B", "G", "Points", 0.5, "Over",
                          games=games([0, 0, 0]))
    assert zero and 0 < zero["prob"] < 50


def test_opponent_adjustment_extremes():
    rows = [{"played": True, "stats": {"points": "20"}, "position": "G",
             "opponent_id": str(i % 12), "espn_event_id": str(i),
             "game_date": "2026-12-15T00:00:00+00:00"} for i in range(60)]
    rows += ["junk", {"stats": "junk"}, {"stats": {"points": "-5"}, "position": "G",
             "opponent_id": "1", "espn_event_id": "x",
             "game_date": "2026-12-15T00:00:00+00:00"}]
    from datetime import datetime, timezone
    tbl = model.dvp_from_logs(rows, "nba", "G", "Points",
                              now=datetime(2026, 12, 16, tzinfo=timezone.utc))
    assert tbl and all(0.6 <= t["factor"] <= 1.5 for t in tbl["teams"].values())


def test_alt_ladders_sanitize_and_order():
    rows = [
        {"event_id": 1, "selection": "A", "market": "Points", "side": "Over",
         "point": NAN, "prob": 60},
        {"event_id": "1", "selection": "A", "market": "points", "side": "Over",
         "point": 20.5, "prob": 150},
        {"event_id": 1, "selection": "A", "market": "Points", "side": "Over",
         "point": 22.5, "prob": 70},
        {"event_id": 1, "selection": "A", "market": "Points", "side": "Over",
         "point": 24.5, "prob": 80},
        "junk",
    ]
    core.order_ladders(rows)
    probs = [r["prob"] for r in rows[1:4]]
    assert probs[0] >= probs[1] >= probs[2] and max(probs) <= 100


def test_team_market_coherence_and_validation():
    gp = {"sport": "NBA", "margin": 4.5, "total": 220.5, "sd": 12, "tsd": 15}
    assert sim.leg_params({"market": "Spread", "selection": "Home", "side": "Home",
                           "home": "Home", "away": "Away", "point": NAN}, gp) is None
    assert sim.leg_params({"market": "Game Total", "selection": "Over", "side": "Banana",
                           "home": "Home", "away": "Away", "point": 220.5}, gp) is None
    assert sim.leg_params({"market": "Spread", "selection": "Nobody", "side": "Nobody",
                           "home": "Home", "away": "Away", "point": -4.5}, gp) is None
    rows = []
    for market, sel, side, pt in [("Moneyline", "Home", "Home", None),
                                  ("Spread", "Home", "Home", -4.5),
                                  ("Game Total", "Over", "Over", 220.5),
                                  ("Team Total", "Home", "Over", 112.5)]:
        rows.append({"event_id": 1, "market": market, "selection": sel, "side": side,
                     "point": pt, "home": "Home", "away": "Away",
                     "prob": 50, "price": -110})
    sim.run("NBA", rows)
    probs = {r["market"]: r["sim"]["prob"] for r in rows}
    assert probs["Moneyline"] > probs["Spread"]  # win outright easier than cover -4.5
    assert 40 < probs["Game Total"] < 60 and 40 < probs["Team Total"] < 60
    joint = sim.joint(rows, runs=10000)
    assert 0 < joint < min(probs.values()) / 100
    gp2 = sim.game_params("NBA", [
        {"market": "Game Total", "point": "220.5", "home": "Home", "away": "Away"},
        {"market": "Spread", "point": "-4.5", "side": "Home",
         "home": "Home", "away": "Away"}, "junk"])
    assert gp2["margin"] == 4.5 and gp2["total"] == 220.5


def test_nested_sgp_and_conflicts():
    legs = [{"event_id": 1, "market": "Points", "selection": "A", "side": "Over",
             "point": 20.5, "prob": 50, "price": -110},
            {"event_id": "1", "market": "points", "selection": "A", "side": "Over",
             "point": 24.5, "prob": 60, "price": -110}]
    d = core.parlay_detail(legs)
    assert d["nested"] and d["prob"] <= 0.50  # never above the easier leg
    spread = [{"event_id": 1, "market": "Spread", "selection": "Home", "side": "Home",
               "point": -3.5, "prob": 55, "price": -110},
              {"event_id": 1, "market": "Spread", "selection": "Home", "side": "Home",
               "point": -7.5, "prob": 40, "price": -110}]
    assert core.parlay_detail(spread)["prob"] == 0.40
    assert core.conflict({"event_id": 1, "market": "Points"},
                         {"event_id": 1, "market": "Points"}) is False
    assert core.conflict(
        {"event_id": 1, "market": "Points", "selection": "A", "side": "Over", "point": 24.5},
        {"event_id": "1", "market": "Points", "selection": "A", "side": "Under", "point": 20.5})
    a = {"event_id": 1, "market": "Team Total", "selection": "Home", "side": "Over"}
    b = {"event_id": 1, "market": "Team Total", "selection": "Away", "side": "Over"}
    rho, kind = core.leg_corr_kind(a, b)
    assert kind == "team_totals" and rho == 0.35
    assert sim.joint([{"sim_leg": {}, "sim_game": {}, "prob": NAN}]) is None


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
