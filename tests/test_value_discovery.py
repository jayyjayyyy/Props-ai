import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import value_discovery as vd


def test_american_odds_break_even_and_ev():
    assert abs(vd.implied_probability(-110) - 110 / 210) < 1e-12
    assert abs(vd.implied_probability(150) - 0.4) < 1e-12
    assert abs(vd.expected_value_per_unit(0.55, 100) - 0.10) < 1e-12
    assert vd.implied_probability(-50) is None


def test_discovery_ranks_by_ev_and_requires_market_edge():
    rows = [
        {"name": "A", "model_prob": 0.55, "market_prob": 0.48, "price": 100},
        {"name": "B", "model_prob": 0.60, "market_prob": 0.58, "price": -110},
        {"name": "No market", "model_prob": 0.70, "price": 120},
        {"name": "Invalid", "model_prob": 0.8, "market_prob": 0.5, "price": 50},
    ]
    found = vd.discover(rows)
    assert [row["name"] for row in found] == ["B", "A"]
    assert abs(found[1]["edge_pp"] - 7) < 1e-9
    assert all(row["value_positive"] for row in found)


def test_longshot_discovery_requires_positive_ev_and_market_edge():
    rows = [
        {"name": "Diamond", "model_prob": 0.30, "market_prob": 0.22, "price": 300},
        {"name": "Bad price", "model_prob": 0.25, "market_prob": 0.30, "price": 300},
        {"name": "Not a longshot", "model_prob": 0.60, "market_prob": 0.50, "price": 100},
    ]
    found = vd.discover(rows, longshot_only=True)
    assert [row["name"] for row in found] == ["Diamond"]
    assert found[0]["longshot_value"] is True


def test_conservative_ev_is_only_reported_when_supplied():
    row = vd.score_candidate({"model_prob": 0.60, "lower_prob": 0.52,
                             "market_prob": 0.50, "price": 100})
    assert abs(row["conservative_ev_per_unit"] - 0.04) < 1e-12
    assert vd.score_candidate({"model_prob": 0.6, "price": 100})[
        "conservative_ev_per_unit"] is None


def test_malformed_candidates_are_rejected_without_guessing():
    assert vd.score_candidate(None) is None
    assert vd.score_candidate({"model_prob": float("nan"), "price": 120}) is None
    assert vd.discover([{"model_prob": 0.6, "price": 120}]) == []


def test_board_adapter_uses_canonical_and_no_vig_callbacks():
    rows = [
        {"selection": "Good", "price": 120, "p_cal": 0.60},
        {"selection": "No anchor", "price": 150, "p_cal": 0.70},
        {"selection": "Bad price", "price": -50, "p_cal": 0.80},
    ]
    found = vd.discover_board(
        rows,
        probability_fn=lambda row: row["p_cal"],
        market_probability_fn=lambda row: 0.45 if row["selection"] == "Good" else None,
    )
    assert [row["selection"] for row in found] == ["Good"]
    assert found[0]["market_prob"] == 0.45
