from datetime import datetime, timedelta, timezone

import sim_relation_dependence as relation
from scripts.export_sim_dependence import enrich_pick_rows_with_player_context


def _row(day, event, selection, market, result, player_id, team_id, opponent_id):
    start = day.replace(hour=19, minute=0, second=0, microsecond=0)
    return {
        "sport": "NBA", "event_id": event, "selection": selection,
        "market": market, "side": "Over", "point": 10.5,
        "prob": 0.5, "market_prob": 0.5, "result": result,
        "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
        "commence_time": start.isoformat(),
        "graded_at": (start + timedelta(hours=3)).isoformat(),
        "player_id": player_id, "team_id": team_id,
        "opponent_id": opponent_id,
    }


def _synthetic_rows(total=80):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(total):
        day = base + timedelta(days=i)
        a_result = "win" if i % 2 == 0 else "loss"
        b_result = a_result
        c_result = "loss" if a_result == "win" else "win"
        for player, team, opponent, result in (
            ("Player A", "T1", "T2", a_result),
            ("Player B", "T1", "T2", b_result),
            ("Player C", "T2", "T1", c_result),
        ):
            pid = player[-1]
            rows.append(_row(day, f"game-{i}", player, "Points", result,
                             pid, team, opponent))
            rows.append(_row(day, f"game-{i}", player, "Assists", result,
                             pid, team, opponent))
    return rows, base


def test_relation_fitter_separates_player_team_and_opponent_pairs():
    rows, base = _synthetic_rows(45)
    cutoff = base + timedelta(days=45)
    fit = relation.fit_relation_correlations(rows, cutoff.isoformat(), min_events=30)
    fits = fit["correlations"]
    same_player = fits[("NBA", "assists", "over", "points", "over", "same_player")]
    same_team = fits[("NBA", "assists", "over", "points", "over", "same_team")]
    opponents = fits[("NBA", "assists", "over", "points", "over", "opponents")]
    assert same_player["n_events"] == 45
    assert same_player["corr"] > 0.5
    assert same_team["corr"] > 0.5
    assert opponents["corr"] < -0.5
    assert fit["production_safe"] is False


def test_relation_fitter_excludes_period_totals_but_keeps_player_total_bases():
    assert relation._non_player_market("1H Total")
    assert relation._non_player_market("1Q Total")
    assert relation._non_player_market("1P Total")
    assert relation._non_player_market("1st Half Team Total")
    assert not relation._non_player_market("Total Bases")
    assert not relation._non_player_market("Points")


def test_relation_fitter_obeys_grade_cutoff():
    rows, base = _synthetic_rows(40)
    cutoff = base + timedelta(days=39, hours=21)
    fit = relation.fit_relation_correlations(rows, cutoff.isoformat(), min_events=30)
    assert fit["events"] == 39
    assert all(v["n_events"] == 39 for v in fit["correlations"].values())


def test_relation_joint_folds_compares_same_pairs_and_stays_shadow_only():
    rows, base = _synthetic_rows(80)
    train_end = base + timedelta(days=60)
    test_end = base + timedelta(days=80)
    report = relation.evaluate_relation_joint_folds(
        rows, [{"train_end": train_end.isoformat(),
                "test_end": test_end.isoformat()}],
        min_train_events=30, bootstrap_draws=250)
    fold = report["folds"][0]
    assert fold["eligible_pick_pairs"] == 20 * 9
    assert fold["models"]["relation"]["test_games_scored"] == 20
    assert fold["models"]["generic"]["test_games_scored"] == 20
    assert fold["models"]["relation"]["mean_game_logloss_gain"] > 0
    assert report["production_safe"] is False


def test_pick_context_enrichment_requires_unique_played_log():
    def key(value):
        return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())

    logs = {
        ("NBA", "2026-06-01"): [
            {"player_key": "playera", "player_name": "Player A",
             "player_id": "a1", "team_id": "T1", "opponent_id": "T2",
             "played": True},
        ],
        ("NBA", "2026-06-02"): [
            {"player_key": "playerb", "player_name": "Player B",
             "player_id": "b1", "team_id": "T1", "opponent_id": "T2",
             "played": True},
            {"player_key": "playerb", "player_name": "Player B",
             "player_id": "b1", "team_id": "T1", "opponent_id": "T2",
             "played": True},
        ],
    }
    rows = [
        {"sport": "NBA", "selection": "Player A",
         "commence_time": "2026-06-01T19:00:00Z"},
        {"sport": "NBA", "selection": "Player B",
         "commence_time": "2026-06-02T19:00:00Z"},
    ]
    enriched, counts = enrich_pick_rows_with_player_context(rows, logs, key)
    assert enriched[0]["team_id"] == "T1"
    assert "team_id" not in enriched[1]
    assert counts == {"matched": 1, "missing": 0, "ambiguous": 1}


def test_canonical_picks_uses_market_mainline_anchor_and_latest_snapshot():
    start = datetime(2026, 12, 1, 19, tzinfo=timezone.utc)
    base = {
        "sport": "NBA", "event_id": "mainline-game",
        "selection": "Player A", "market": "Points", "side": "Over",
        "commence_time": start.isoformat(),
        "graded_at": (start + timedelta(hours=3)).isoformat(),
        "result": "win", "prob": 0.6,
    }
    rows = [
        {**base, "point": 20.5, "market_prob": 0.45,
         "board_pulled_at": (start - timedelta(hours=3)).isoformat()},
        {**base, "point": 25.5, "market_prob": 0.25,
         "board_pulled_at": (start - timedelta(hours=3)).isoformat()},
        {**base, "point": 22.5, "market_prob": 0.50, "prob": 0.55,
         "board_pulled_at": (start - timedelta(hours=3)).isoformat()},
        {**base, "point": 22.5, "market_prob": 0.51, "prob": 0.58,
         "board_pulled_at": (start - timedelta(hours=1)).isoformat()},
    ]
    picks = relation._canonical_picks(rows)
    assert len(picks) == 1
    assert picks[0]["point"] == 22.5
    assert picks[0]["p"] == 0.58
    assert picks[0]["market_prob"] == 0.51


def test_canonical_picks_does_not_treat_game_or_period_totals_as_player_props():
    start = datetime(2026, 12, 1, 19, tzinfo=timezone.utc)
    base = {
        "sport": "NBA", "event_id": "totals-game",
        "selection": "Player A", "side": "Over", "point": 20.5,
        "prob": 0.55, "market_prob": 0.5, "result": "win",
        "board_pulled_at": (start - timedelta(hours=1)).isoformat(),
        "commence_time": start.isoformat(),
        "graded_at": (start + timedelta(hours=3)).isoformat(),
    }
    rows = [
        {**base, "market": "Points"},
        {**base, "market": "Game Total"},
        {**base, "market": "1H Total"},
        {**base, "market": "1Q Team Total"},
    ]
    picks = relation._canonical_picks(rows)
    assert [pick["market"] for pick in picks] == ["points"]
