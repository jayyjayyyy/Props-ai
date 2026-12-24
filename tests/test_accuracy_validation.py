"""Accuracy pack 2: validation + calibration pooling/regularization."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import learn  # noqa: E402
import validation  # noqa: E402


def _rows(n=240):
    rows = []
    for i in range(n):
        p = 0.45 + (i % 10) * 0.04
        rows.append({
            "sport": "NBA" if i % 2 else "NFL",
            "market": "Points" if i % 3 else "Pass Yds",
            "side": "Over", "p_cal": p, "model_prob": min(0.95, p + 0.05),
            "market_prob": p, "result": "win" if (i * 37) % 100 < p * 100 else "loss",
            "commence_time": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T18:00:00Z",
            "pick_key": f"k{i}"})
    return rows


def test_walk_forward_frozen_and_groups():
    rep = validation.walk_forward(_rows(), folds=4)
    assert rep["n"] == 240
    assert rep["frozen_n"] == 36
    assert rep["folds"] and all(f["test_n"] > 0 for f in rep["folds"])
    assert rep["overall"]["ece"] is not None
    assert rep["overall"]["log_loss"] is not None
    assert set(rep["by_sport"]) == {"NBA", "NFL"}
    assert rep["by_market"] and rep["by_price_bucket"]
    # App and market are scored on the same held-out rows, not separate samples.
    comparison = rep["market_comparison"]
    assert comparison["n"] > 0
    assert comparison["app"]["n"] == comparison["market"]["n"] == comparison["n"]
    assert comparison["delta_log_loss"] is not None
    assert rep["frozen_market_comparison"]["n"] > 0
    assert any("Frozen newest-slice market check" in line for line in validation.report_lines(rep))
    assert set(rep["market_by_sport"]) == {"NBA", "NFL"}
    assert rep["market_by_market"]
    assert validation.report_lines(rep)


def test_paired_market_comparison_reports_uncertainty_and_evidence():
    rows = []
    for i in range(120):
        y = 1.0 if i % 2 else 0.0
        rows.append({"_p": 0.9 if y else 0.1, "_y": y, "market_prob": 0.5})
    result = validation.market_comparison(rows)
    assert result["n"] == 120
    assert result["delta_log_loss"] < 0
    assert result["delta_brier"] < 0
    assert result["delta_log_loss_ci95"][1] < 0
    assert result["delta_brier_ci95"][1] < 0
    assert result["evidence"].startswith("app better")
    assert result["games"] == 120
    assert result["ci_unit"] == "game"
    assert "game-clustered" in result["evidence"]

def test_metrics_uses_event_clustered_intervals_when_groups_are_supplied():
    pairs = [(0.9, 1.0)] * 10 + [(0.1, 0.0)]
    groups = ["game-a"] * 10 + ["game-b"]
    row_metrics = validation.metrics(pairs)
    game_metrics = validation.metrics(pairs, groups)
    assert game_metrics["n"] == 11
    assert game_metrics["ci_unit"] == "game"
    assert abs(sum(game_metrics["actual_ci95"]) / 2 - game_metrics["actual"]) < 0.0001
    assert abs(sum(game_metrics["gap_ci95"]) / 2 - game_metrics["gap"]) < 0.0001
    assert game_metrics["gap_ci95"] != row_metrics["gap_ci95"]


def test_clustered_interval_stays_centered_on_row_weighted_estimate():
    pairs = [(0.9, 1.0)] * 10 + [(0.1, 0.0)]
    groups = ["game-a"] * 10 + ["game-b"]
    result = validation.metrics(pairs, groups)
    # The point estimate is row weighted (10/11), and the clustered CI
    # must be centered on that same estimand despite unequal cluster sizes.
    lo, hi = result["actual_ci95"]
    assert abs((lo + hi) / 2 - result["actual"]) < 0.0001


def test_metrics_reliability():
    m = validation.metrics([(0.9, 1), (0.9, 1), (0.1, 0), (0.1, 0)])
    assert m["n"] == 4 and m["ece"] < 0.11 and m["brier"] < 0.02
    assert m["reliability"]


def test_platt_regularized_and_isotonic_smoothed():
    a, b = learn.fit_platt([0.01] * 20 + [0.99] * 20, [0] * 20 + [1] * 20)
    assert 0.15 <= b <= 2.0  # prior keeps separable data from exploding
    fn = learn.fit_isotonic([0.3] * 100 + [0.7] * 100, [0] * 100 + [1] * 100)
    assert 0.005 < fn(0.3) < 0.25
    assert 0.75 < fn(0.7) < 0.995


def test_hierarchical_pooling_and_zero_shrink():
    learn.STATE["models"] = {}; learn.STATE["sport_models"] = {}; learn.STATE["global_model"] = None
    assert abs(learn.calibrated(0.8, 0.5, "NBA", "Points") - 0.56) < 1e-9
    rows = [{"sport": "NBA", "market": "Rebounds", "model_prob": 0.8, "market_prob": 0.55,
             "result": "win" if i % 2 else "loss"} for i in range(60)]
    learn.fit(rows)
    assert learn.STATE["sport_models"].get("NBA")
    assert learn.STATE["global_model"]
    # Thin/unseen market in same sport borrows parent instead of raw model.
    p = learn.calibrated(0.8, 0.55, "NBA", "Points")
    assert 0.55 < p < 0.8
    learn.STATE["models"] = {}; learn.STATE["sport_models"] = {}; learn.STATE["global_model"] = None


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("accuracy validation tests passed")


def test_market_comparison_confidence_intervals_cluster_correlated_props_by_game():
    rows = []
    # Three identical player/alternate-line results from each game are not
    # six independent observations for the confidence interval.
    for event, y in (("game-a", 1.0), ("game-b", 0.0)):
        for _ in range(3):
            rows.append({"event_id": event, "_p": 0.8, "_y": y, "market_prob": 0.6})
    result = validation.market_comparison(rows)
    assert result["n"] == 6
    assert result["games"] == 2
    assert result["delta_brier"] > 0  # row-weighted point estimate favors market
    assert result["delta_brier_ci95"][0] < 0 < result["delta_brier_ci95"][1]
    assert result["ci_unit"] == "game"
    assert result["app"]["ci_unit"] == "game"
    assert result["market"]["ci_unit"] == "game"


def test_validation_market_tables_show_game_count_not_only_row_count():
    app_source = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert '"Paired rows": item.get("n")' in app_source
    assert '"Games": item.get("games", 0)' in app_source
    assert 'item.get("games", 0) < 30' in app_source
    assert "intervals are clustered by game" in app_source


def test_market_comparison_event_clusters_do_not_merge_same_kickoff_games():
    rows = []
    for game, event_id, sport in (
        ("Alpha @ Beta", "shared-provider-id", "NBA"),
        ("Gamma @ Delta", "other-id", "NBA"),
        ("Alpha @ Beta", "shared-provider-id", "NHL"),
    ):
        rows.append({
            "sport": sport, "game": game, "event_id": event_id,
            "commence_time": "2026-12-23T19:00:00Z",
            "_p": 0.7, "_y": 1.0, "market_prob": 0.6,
        })
    result = validation.market_comparison(rows)
    # Same kickoff does not collapse distinct games; event IDs are sport-scoped.
    assert result["n"] == 3
    assert result["games"] == 3


def test_event_cluster_fallback_requires_matchup_not_kickoff_alone():
    rows = [
        {"sport": "NBA", "game": "A @ B", "commence_time": "2026-12-23T19:00:00Z",
         "_p": 0.7, "_y": 1.0, "market_prob": 0.6},
        {"sport": "NBA", "game": "A @ B", "commence_time": "2026-12-23T14:00:00-05:00",
         "_p": 0.6, "_y": 0.0, "market_prob": 0.5},
        {"sport": "NBA", "commence_time": "2026-12-23T19:00:00Z",
         "_p": 0.7, "_y": 1.0, "market_prob": 0.6},
        {"sport": "NBA", "commence_time": "2026-12-23T19:00:00Z",
         "_p": 0.7, "_y": 1.0, "market_prob": 0.6},
    ]
    result = validation.market_comparison(rows)
    # First two rows are one game despite different offset spellings;
    # the two rows with no matchup identity remain separate.
    assert result["games"] == 3
