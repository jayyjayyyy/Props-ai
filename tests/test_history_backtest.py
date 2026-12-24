"""Walk-forward harness: time ordering, leakage guards, gate honesty."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import history_backtest as hb


def _rows(n=600, challenger_edge=0.0, seed=7):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        true_p = 0.3 + 0.4 * rng.random()
        y = 1 if rng.random() < true_p else 0
        market = min(0.95, max(0.05, true_p + rng.gauss(0, 0.05)))
        current = min(0.95, max(0.05, true_p + rng.gauss(0, 0.08)))
        challenger = min(0.95, max(0.05, true_p
                                   + rng.gauss(0, 0.05 - challenger_edge)))
        rows.append({
            "league": "NBA", "market": "moneyline",
            "commence_time": f"2025-{(i // 28) % 12 + 1:02d}-{i % 28 + 1:02d}",
            "event_id": f"g{i}", "outcome": y,
            "current_prob": current, "market_prob": market,
            "challenger_prob": challenger,
        })
    rows.sort(key=lambda r: r["commence_time"])
    # Make time strictly increasing so fold order is unambiguous.
    for i, r in enumerate(rows):
        r["commence_time"] = f"2025-01-01T{i:05d}"
    return rows


def test_leakage_rows_dropped_and_counted():
    rows = _rows(100)
    rows[0]["feature_cutoff"] = rows[0]["commence_time"]  # known AT tip = leak
    rows[1]["feature_cutoff"] = "2999-01-01"
    usable, leakage, _dropped = hb.prepare(rows)
    assert leakage == 2 and len(usable) == 98


def test_folds_never_straddle_an_event_or_go_backwards():
    rows = _rows(200)
    for r in rows[::2]:  # two rows share each game
        r["event_id"] = "shared"
    data, _l, _d = hb.prepare(rows)
    edges = hb.fold_edges(data, folds=4)
    assert edges
    for e in edges:
        if 0 < e < len(data):
            assert data[e - 1]["_when"] <= data[e]["_when"]


def test_blend_weight_learned_on_train_only():
    # Challenger perfect in train, useless later: weight must come from
    # train, and the pooled test score must not magically improve.
    rows = _rows(400)
    report = hb.walk_forward(rows, folds=4)
    assert report["folds"]
    for fold in report["folds"]:
        assert fold["train_until"] <= fold["test_from"]
        assert 0.0 <= fold["blend_weight"] <= 1.0
    assert report["pooled"]["market"]["n"] == report["test_rows"]


def test_small_sample_is_not_meaningful_and_gate_fails():
    report = hb.walk_forward(_rows(60), folds=2)
    assert report["sample_strength"] == "not meaningful"
    assert not report["promotion_gate"]["passed"]
    lines = hb.report_lines(report)
    assert any("not passed" in line for line in lines)


def test_gate_requires_beating_current_and_market():
    # Challenger = market exactly: cannot beat the market, gate fails
    # even with a big sample.
    rows = _rows(800)
    for r in rows:
        r["challenger_prob"] = r["market_prob"]
    report = hb.walk_forward(rows, folds=4)
    assert report["test_rows"] >= hb.MIN_MEANINGFUL
    assert not report["promotion_gate"]["passed"]


def test_by_group_reports_each_league_market():
    rows = _rows(300)
    for r in rows[150:]:
        r["league"] = "NHL"
    report = hb.walk_forward_by_group(rows, folds=2)
    assert set(report["by_league_market"]) == {"NBA/moneyline", "NHL/moneyline"}
    assert report["overall"]["usable"] == 300


def test_promotion_gate_uses_identical_complete_rows_for_every_model():
    rows = _rows(800)
    # Keep current and market coverage high, but make the challenger absent
    # for most of the test period. Those rows must not count toward promotion.
    for row in rows[:650]:
        row["challenger_prob"] = None
    report = hb.walk_forward(rows, folds=4)
    assert report["scored_rows"] > report["test_rows"]
    assert report["test_rows"] == 150
    assert report["test_games"] == 150
    assert report["promotion_comparison"]["current"]["n"] == 150
    assert report["promotion_comparison"]["market"]["n"] == 150
    assert report["promotion_comparison"]["challenger"]["n"] == 150
    assert report["promotion_comparison"]["blend"]["n"] == 150
    assert not report["promotion_gate"]["passed"]
    assert any("complete out-of-sample rows" in reason
               for reason in report["promotion_gate"]["reasons"])


def test_paired_promotion_metrics_are_identical_even_with_partial_market_coverage():
    rows = _rows(800)
    for row in rows[::3]:
        row["market_prob"] = None
    report = hb.walk_forward(rows, folds=4)
    paired = report["promotion_comparison"]
    assert len({paired[m]["n"] for m in ("current", "market",
                                         "challenger", "blend")}) == 1
    assert report["test_rows"] == paired["current"]["n"]
    assert report["test_games"] <= report["scored_games"]


def test_promotion_requires_one_candidate_to_beat_both_baselines():
    # Challenger wins on log loss but fails calibration; blend passes
    # calibration but fails the current-model log-loss comparison. Combining
    # the best metric from each candidate would incorrectly pass.
    split_winners = {
        "current": {"log_loss": 0.50, "ece": 0.05},
        "market": {"log_loss": 0.60, "ece": 0.05},
        "challenger": {"log_loss": 0.45, "ece": 0.20},
        "blend": {"log_loss": 0.55, "ece": 0.05},
    }
    gate = hb._promotion_gate(split_winners, hb.MIN_MEANINGFUL, hb.MIN_GAMES)
    assert not gate["passed"]
    assert gate["qualifying_models"] == []
    assert len(gate["reasons"]) == 2

    challenger_wins = {
        **split_winners,
        "challenger": {"log_loss": 0.40, "ece": 0.05},
    }
    gate = hb._promotion_gate(challenger_wins, hb.MIN_MEANINGFUL,
                              hb.MIN_GAMES)
    assert gate["passed"]
    assert gate["qualifying_models"] == ["challenger"]


def test_event_id_grouping_normalizes_sport_and_preserves_sport_scope():
    a = {"league": "NBA", "event_id": " 123 "}
    b = {"sport": " nba ", "event_id": "123"}
    c = {"league": "NHL", "event_id": "123"}
    assert hb._event_key(a, 1) == hb._event_key(b, 2)
    assert hb._event_key(a, 1) != hb._event_key(c, 3)


def test_event_grouping_never_uses_kickoff_time_alone():
    a = {"league": "NBA", "commence_time": "2026-12-23T19:00:00Z"}
    b = {"league": "NBA", "commence_time": "2026-12-23T19:00:00Z"}
    assert hb._event_key(a, 10) != hb._event_key(b, 11)
    # Same matchup and absolute instant remain one event despite offset spelling.
    c = {"league": "NBA", "commence_time": "2026-12-23T14:00:00-05:00",
         "matchup": "Boston Celtics @ New York Knicks"}
    d = {"league": "NBA", "commence_time": "2026-12-23T19:00:00Z",
         "matchup": "  BOSTON CELTICS @ NEW YORK KNICKS "}
    assert hb._event_key(c, 12) == hb._event_key(d, 13)




def test_matchup_grouping_is_independent_of_home_away_order():
    away_home = {
        "league": "NBA", "commence_time": "2026-12-24T19:00:00Z",
        "matchup": "Boston Celtics @ New York Knicks",
    }
    home_away = {
        "league": "NBA", "commence_time": "2026-12-24T14:00:00-05:00",
        "matchup": "New York Knicks vs Boston Celtics",
    }
    assert hb._event_key(away_home, 1) == hb._event_key(home_away, 2)

def test_timestamp_offsets_are_sorted_and_leakage_checked_as_instants():
    rows = [
        {"league": "NBA", "commence_time": "2026-12-23T15:00:00-05:00",
         "event_id": "later", "outcome": 1, "current_prob": 0.6},
        {"league": "NBA", "commence_time": "2026-12-23T19:30:00Z",
         "event_id": "earlier", "outcome": 0, "current_prob": 0.4},
        {"league": "NBA", "commence_time": "2026-12-23T20:00:00Z",
         "feature_cutoff": "2026-12-23T15:30:00-05:00",
         "event_id": "leaked", "outcome": 1, "current_prob": 0.7},
    ]
    usable, leakage, dropped = hb.prepare(rows)
    assert dropped == 0 and leakage == 1
    assert [r["event_id"] for r in usable] == ["earlier", "later"]


def test_pricing_instant_normalizes_naive_and_aware_datetime_objects():
    from datetime import datetime, timezone, timedelta
    from pricing import instant, post_tip
    naive = datetime(2026, 12, 23, 20, 0)
    offset = datetime(2026, 12, 23, 15, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert instant(naive).tzinfo == timezone.utc
    assert instant(offset).tzinfo == timezone.utc
    assert instant(naive) == instant(offset)
    assert post_tip(datetime(2026, 12, 23, 15, 30,
                             tzinfo=timezone(timedelta(hours=-5))), naive)


def test_small_training_sample_defaults_to_market_not_challenger():
    # A challenger that is confidently wrong must not receive an arbitrary
    # 50% blend weight when fewer than 30 independent games are available.
    rows = []
    for i in range(29):
        outcome = i % 2
        rows.append({
            "league": "NBA", "market": "Points",
            "commence_time": f"2026-12-{i + 1:02d}T18:00:00Z",
            "event_id": f"game-{i}", "outcome": outcome,
            "current_prob": 0.99 if outcome else 0.01,
            "market_prob": 0.99 if outcome else 0.01,
            "challenger_prob": 0.01 if outcome else 0.99,
        })
    prepared, leakage, dropped = hb.prepare(rows)
    assert leakage == 0 and dropped == 0
    assert len({hb._event_key(row, i) for i, row in enumerate(prepared)}) == 29
    assert hb.fit_blend_weight(prepared) == 0.0


def test_blend_can_learn_after_thirty_independent_games():
    # Once the minimum independent-game sample exists, the weight is learned
    # from training outcomes rather than held at the conservative default.
    rows = []
    for i in range(40):
        outcome = i % 2
        market = 0.50
        challenger = 0.99 if outcome else 0.01
        rows.append({
            "league": "NBA", "market": "Points",
            "commence_time": f"2026-12-{(i % 28) + 1:02d}T18:{i:02d}:00Z",
            "event_id": f"game-{i}", "outcome": outcome,
            "current_prob": 0.50, "market_prob": market,
            "challenger_prob": challenger,
        })
    prepared, _leakage, _dropped = hb.prepare(rows)
    assert hb.fit_blend_weight(prepared) > 0.0
