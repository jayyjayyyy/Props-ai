"""Diamond Finder price math and fail-closed candidate tests."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import diamond_finder as df


def _row(prob, odds, **extra):
    return {"sport": "NFL", "event_id": "game-1", "selection": "Player A",
            "market": "Anytime TD", "side": "Yes", "point": None,
            "prob": prob * 100, "price": odds, **extra}


def test_longshot_requires_positive_price_edge_and_ev():
    out = df.candidate(_row(0.40, 200))
    assert out is not None
    assert round(out["probability"], 3) == 0.40
    assert abs(out["listed_implied"] - 1 / 3) < 0.001
    assert round(out["ev_pct"], 2) == 20.0
    assert out["tier"] == "Higher modeled edge"


def test_rejects_missing_invalid_or_non_longshot_inputs():
    assert df.candidate(_row(0.40, None)) is None
    assert df.candidate(_row(0.40, -110)) is None
    assert df.candidate(_row(0.40, 5000)) is None
    assert df.candidate(_row(0.70, 200)) is None
    assert df.candidate(_row(0.20, 200)) is None  # negative EV / edge
    assert df.candidate({"price": 200, "prob": 0}) is None
    assert df.candidate({"price": 200, "prob": float("nan")}) is None


def test_rank_deduplicates_and_supports_likelihood_sort():
    a = _row(0.40, 200)
    b = _row(0.45, 150, event_id="game-2", selection="Player B")
    rows = [a, dict(a), b]
    value = df.rank_candidates(rows)
    likely = df.rank_candidates(rows, sort_by="probability")
    assert len(value) == 2
    assert value[0]["ev_pct"] > value[1]["ev_pct"]
    assert likely[0]["probability"] > likely[1]["probability"]


def test_trial_checks_do_not_inflate_evidence_count():
    r = _row(0.40, 200, model={"checks": [
        {"label": "Season", "prob": 0.4},
        {"label": "Trial", "prob": 0.8, "trial": True},
        {"label": "No data", "prob": None},
    ]})
    out = df.candidate(r)
    assert out["evidence_checks"] == 1


def test_best_book_price_wins_for_the_same_prop():
    weaker = _row(0.40, 120)
    stronger = _row(0.40, 200)
    out = df.rank_candidates([weaker, stronger])
    assert len(out) == 1
    assert out[0]["odds"] == 200


def test_price_quality_warns_without_suppressing_longshot():
    row = _row(0.40, 200, agreement="Low", spread_pp=9.5,
               second_gap_pp=4.2,
               best_quote_at="2026-12-23T18:00:00+00:00",
               quote_at="2026-12-23T18:45:00+00:00")
    out = df.candidate(row)
    assert out is not None
    assert out["price_quality"] == "Verify price"
    assert len(out["price_warnings"]) == 4
    assert out["quote_lag_min"] == 45.0


def test_price_quality_is_neutral_when_market_metadata_is_missing():
    out = df.candidate(_row(0.40, 200))
    assert out["price_quality"] == "Limited market confirmation"
    assert out["price_warnings"] == []
    assert out["quote_lag_min"] is None


def test_consistent_market_confirmation_is_descriptive_only():
    out = df.candidate(_row(0.40, 200, agreement="High", spread_pp=2.5))
    assert out is not None
    assert out["price_quality"] == "Consistent market"
    assert out["price_warnings"] == []


def test_explanation_surfaces_price_risks_to_the_user():
    out = df.candidate(_row(0.40, 200, agreement="Low", spread_pp=9))
    explanation = df.explain(out)
    assert "Price quality: verify price." in explanation
    assert "Books show low agreement" in explanation
    assert "Wide book spread" in explanation


def test_explanation_remains_compatible_with_legacy_candidate_shape():
    assert df.explain({"reason": "Legacy explanation"}) == "Legacy explanation"


def test_same_player_props_on_different_games_are_not_deduplicated():
    first = _row(0.40, 200, event_id=None, game="Alpha @ Beta",
                 commence_time="2026-12-23T19:00:00Z")
    second = _row(0.40, 200, event_id=None, game="Gamma @ Delta",
                  commence_time="2026-12-23T19:00:00Z")
    assert len(df.rank_candidates([first, second])) == 2


def test_event_ids_are_scoped_by_sport_in_diamond_deduplication():
    nba = _row(0.40, 200, sport="NBA", event_id="shared-id")
    nhl = _row(0.40, 200, sport="NHL", event_id="shared-id")
    assert len(df.rank_candidates([nba, nhl])) == 2


def test_missing_event_and_matchup_identity_does_not_collapse_rows():
    first = _row(0.40, 200, event_id=None, game=None, commence_time=None)
    second = _row(0.40, 200, event_id=None, game=None, commence_time=None)
    assert len(df.rank_candidates([first, second])) == 2


def test_equivalent_offset_timestamps_still_deduplicate_same_matchup():
    first = _row(0.40, 120, event_id=None, game="Alpha @ Beta",
                 commence_time="2026-12-23T19:00:00Z")
    second = _row(0.40, 200, event_id=None, game="Alpha @ Beta",
                  commence_time="2026-12-23T14:00:00-05:00")
    result = df.rank_candidates([first, second])
    assert len(result) == 1
    assert result[0]["odds"] == 200



def test_blank_event_ids_do_not_collapse_unrelated_candidates():
    first = _row(0.40, 200, event_id="   ", game=None,
                 commence_time=None, selection="Player A")
    second = _row(0.40, 200, event_id="", game=None,
                  commence_time=None, selection="Player A")
    assert len(df.rank_candidates([first, second])) == 2




def test_reversed_matchup_orientation_deduplicates_same_prop():
    first = _row(0.40, 120, event_id=None, game="Alpha @ Beta",
                 commence_time="2026-12-24T19:00:00Z")
    second = _row(0.40, 200, event_id=None, game="Beta vs Alpha",
                  commence_time="2026-12-24T14:00:00-05:00")
    result = df.rank_candidates([first, second])
    assert len(result) == 1
    assert result[0]["odds"] == 200

def test_blank_event_ids_fall_back_to_normalized_matchup_identity():
    first = _row(0.40, 120, event_id=" ", game="Alpha @ Beta",
                 commence_time="2026-12-23T19:00:00Z",
                 selection="  PLAYER A  ", market="ANYTIME TD", side="YES")
    second = _row(0.40, 200, event_id=None, game="alpha @ beta",
                  commence_time="2026-12-23T14:00:00-05:00",
                  selection="player a", market="Anytime TD", side="yes")
    result = df.rank_candidates([first, second])
    assert len(result) == 1
    assert result[0]["odds"] == 200



def test_evidence_checks_count_only_valid_non_trial_probabilities():
    row = _row(0.40, 200, model={"checks": [
        {"label": "Valid", "prob": 0.62},
        {"label": "Negative", "prob": -0.2},
        {"label": "Above range", "prob": 1.2},
        {"label": "NaN", "prob": float("nan")},
        {"label": "Named trial", "prob": 0.9},
        {"label": "Explicit trial", "prob": 0.8, "trial": True},
    ]})
    out = df.candidate(row)
    assert out["evidence_checks"] == 1


def test_evidence_check_fraction_validation_does_not_rescale_percent_values():
    row = _row(0.40, 200, model={"checks": [
        {"label": "Percent-like invalid value", "prob": 62},
    ]})
    out = df.candidate(row)
    assert out["evidence_checks"] == 0

def test_diamond_finder_includes_extreme_plus_money_but_caps_feed_outliers():
    # +1500 is a valid longshot when the shipped probability clears both
    # the raw break-even edge and expected-value floors.
    assert df.candidate(_row(0.10, 1500)) is not None
    assert df.candidate(_row(0.10, 3000)) is not None
    assert df.candidate(_row(0.10, 3001)) is None



def test_incomplete_prop_identity_does_not_collapse_distinct_rows():
    first = _row(0.40, 200, event_id="game-1", selection=None)
    second = _row(0.40, 200, event_id="game-1", selection=None)
    result = df.rank_candidates([first, second])
    assert len(result) == 2
