"""Stress round 8: learning adoption, calibration refit, folds, CIs, record."""

import bankroll
import experience
import learn
import sim_cal
import validation
import backtest


def test_percent_probs_normalized_in_adoption_gates():
    w, info = learn.pick_blend([(55, 80, 1)] * 200, min_n=10)
    assert info["adopted"] and w == 0.0
    assert info["holdout"] < 0.05  # was ~0.0001 at clamped 99% / 55-as-5500%
    w2, info2 = learn.pick_blend_close([(55, 80, 1, 82)] * 200, min_n=10)
    assert info2["adopted"]
    # Non-binary outcomes / negative weights never enter a gate.
    assert learn.n_eff([-1, float("nan"), 2]) == 1.0
    assert learn.pick_blend([(0.5, 0.6, 2)] * 200, min_n=1)[1]["n"] == 0


def test_blocked_split_both_slices_and_frac_sanitized():
    tr, ho = learn.blocked_split(["a"] * 99 + ["b"], frac=float("nan"))
    assert tr and ho and set(tr).isdisjoint(ho)
    tr, ho = learn.blocked_split(list(range(10)), frac=5)
    assert tr and ho


def test_sim_cal_partition_interleaved_events_no_leak():
    xs = [(0.5, 1, 1.0, e) for e in ["a", "b"] * 20]
    tr, ho = sim_cal._partition(xs)
    assert {x[3] for x in tr}.isdisjoint({x[3] for x in ho})
    assert sim_cal._clean_cal([float("nan"), 1, 1]) is None
    assert sim_cal.refit([], current_cal={"pts": ["x", None, {}]})[0] == {}
    # Corrupt samples do not crash gates.
    assert sim_cal._gate([(0.5, 2, -1, "a")] * 10)[0] is None
    assert sim_cal.fit_direct([(55, 1, 1)] * 20, [0, 1, 1])


def test_validation_percent_and_ci_bounds():
    m = validation.metrics([(55, 1), (45, 0), ("junk", 1), (0.5, 2)])
    assert m["n"] == 2 and abs(m["predicted"] - 0.5) < 1e-9
    assert 0 <= m["brier_ci95"][0] <= m["brier_ci95"][1] <= 1
    assert -1 <= m["gap_ci95"][0] <= m["gap_ci95"][1] <= 1
    rows = [{"result": "win" if i % 2 else "loss", "prob_db": 0.55,
             "commence_time": f"2026-01-{1 + i // 10:02d}T00:00:00Z"}
            for i in range(100)]
    rep = validation.walk_forward(rows, folds=float("nan"), frozen_fraction=9)
    assert rep["n"] == 100 and rep["frozen_n"] <= 50
    assert sum(f["test_n"] for f in rep["folds"]) <= rep["body_n"]


def test_backtest_folds_partition_and_metrics_sanitized():
    assert backtest._fold_bounds([{}] * 100, 4) == [(20, 40), (40, 60), (60, 80), (80, 100)]
    bounds = backtest._fold_bounds(
        [{"event_id": "a"}] * 50 + [{"event_id": str(i)} for i in range(50)], 4)
    scored = [i for lo, hi in bounds for i in range(lo, hi)]
    assert len(scored) == len(set(scored))  # no row scored twice
    m = backtest.metrics([(float("nan"), 1, 1, None), (0.5, 1, 0, None),
                          (55, 1, 1, 9), (0.5, 2, 1, None)])
    assert m["n"] == 1 and m["clv_pp"] == 100.0
    assert backtest._clv({"close_prob": 0.55, "price": -50}) is None
    _usable, _timing = backtest.point_in_time([None, "x", {"result": "win"}])
    assert _usable == [] and _timing["rows"] == 0
    assert _timing["unverifiable_excluded"] == 1


def test_bankroll_roi_drawdown_and_invalid_prices():
    curve = bankroll.bankroll_curve([
        {"result": "win", "stake": 100, "price": 100, "graded_at": "2026-01-01"},
        {"result": "loss", "stake": 100, "price": -110, "graded_at": "2026-01-02"},
        {"result": "push", "stake": 100, "price": -110, "graded_at": "2026-01-03"},
        {"result": "win", "stake": 1000, "price": 100, "graded_at": "2026-01-04"},
        {"result": "win", "stake": 500, "price": -50, "graded_at": "2026-01-05"},
        None,
    ], {"bankroll": 1000})
    assert curve["staked"] == 1200 and curve["refunded_staked"] == 100
    assert abs(curve["max_drawdown_pct"] - 100 / 11) < 0.01  # from 1100 peak
    assert bankroll.decimal_odds(-50) is None
    # Instant order across offset spellings.
    curve2 = bankroll.bankroll_curve([
        {"result": "loss", "stake": 100, "price": -110,
         "graded_at": "2026-01-01T15:30:00-05:00"},
        {"result": "win", "stake": 100, "price": 100,
         "graded_at": "2026-01-01T20:00:00Z"},
    ], {"bankroll": 1000})
    assert curve2["points"][1][1] == 1100.0


def test_tendencies_invalid_stake_price_not_strength():
    out = experience.tendencies(
        [{"sport": "NBA", "market": "Points", "result": "win",
          "stake": -100, "price": -50}] * 12 + [None],
        tickets=[None, {"result": "win", "legs": [None, {"result": "win", "market": ["x"]}]}])
    row = out["by_sport"][0]
    assert row["roi"] is None and "strength" not in row["read"]
    # ROI verdict needs 10 ROI-known bets, not 10 graded with 1 priced.
    bets = [{"sport": "NBA", "market": "Points", "result": "win",
             "stake": 100, "price": 200}] + [
        {"sport": "NBA", "market": "Points", "result": "win"}] * 11
    assert "strength" not in experience.tendencies(bets)["by_sport"][0]["read"]


def test_learning_corrupt_state_and_rows():
    learn.STATE["models"] = {"junk": 1}
    learn.STATE["sport_models"] = None
    learn.STATE["global_model"] = {"kind": "platt", "a": float("nan"), "b": "x", "n": "x"}
    learn.STATE["guard"] = {"NBA": {"cap": float("nan"), "k": 9}}
    learn.STATE["sim_lean"] = {("NBA", "Points", "full"): 99}
    assert 0.01 <= learn.calibrated(55, 50, ["NBA"], {"m": 1}) <= 0.99
    assert learn.guard(0.9, 0.5, "NBA") == 0.55
    assert learn.sim_lean("NBA", "Points", True) == learn.SIM_LEAN_MAX
    assert learn.fit([None, {"result": "win", "model_prob": 55,
                              "sport": ["NBA"], "market": {"m": 1}}]) is not None
    assert learn.roi_table(None, stake=float("nan")) == []
    assert learn.market_clv([(None, None, 55, 50), "junk"])[("", "")]["clv"] == 5.0


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
