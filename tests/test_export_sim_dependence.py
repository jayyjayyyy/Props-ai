"""Tests for the read-only Supabase dependence exporter."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.export_sim_dependence import to_residual_rows


def test_exporter_joins_by_player_and_date_and_uses_saved_pregame_mean():
    boards = [{
        "event_id": "odds-game-1", "sport": "NBA",
        "commence_time": "2026-12-20T19:00:00Z",
        "pulled_at": "2026-12-20T17:00:00Z",
        "rows": [
            {"selection": "Player One", "market": "Points",
             "model": {"proj": 22.5}, "side": "Over"},
            {"selection": "Player Two", "market": "Points",
             "proj": 18.0},
            {"selection": "Ambiguous Player", "market": "Points",
             "proj": 10.0},
        ],
    }]
    logs = {("NBA", "2026-12-20"): [
        {"player_id": "p1", "player_key": "player one", "player_name": "Player One",
         "home_away": "home", "played": True, "stats": {"points": "28"},
         "fetched_at": "2026-12-20T23:00:00Z"},
        {"player_id": "p2", "player_key": "player two", "player_name": "Player Two",
         "home_away": "away", "played": True, "stats": {"points": "16"},
         "fetched_at": "2026-12-20T23:00:00Z"},
        {"player_id": "p3", "player_key": "ambiguous player", "player_name": "Ambiguous Player",
         "home_away": "home", "played": True, "stats": {"points": "11"},
         "fetched_at": "2026-12-20T23:00:00Z"},
        {"player_id": "p4", "player_key": "ambiguous player", "player_name": "Ambiguous Player",
         "home_away": "away", "played": True, "stats": {"points": "8"},
         "fetched_at": "2026-12-20T23:00:00Z"},
    ]}
    rows = to_residual_rows(
        boards, logs,
        lambda stats, market: float(stats["points"]) if market == "Points" else None,
        lambda name: str(name or "").strip().lower())
    assert len(rows) == 2
    assert {(r["player_id"], r["team_side"], r["predicted_mean"], r["actual"])
            for r in rows} == {("p1", "home", 22.5, 28.0),
                               ("p2", "away", 18.0, 16.0)}
    assert all(r["event_id"] == "odds-game-1" for r in rows)
    assert all(r["predicted_at"] < r["event_start"] for r in rows)


def test_exporter_skips_unplayed_and_missing_model_means():
    boards = [{
        "event_id": "g", "sport": "NBA",
        "commence_time": "2026-12-20T19:00:00Z",
        "pulled_at": "2026-12-20T17:00:00Z",
        "rows": [{"selection": "Player", "market": "Points",
                  "model": {"prob": 0.6}}],
    }]
    logs = {("NBA", "2026-12-20"): [
        {"player_id": "p", "player_key": "player", "played": False,
         "home_away": "home", "stats": {"points": "0"},
         "fetched_at": "2026-12-20T23:00:00Z"},
    ]}
    rows = to_residual_rows(
        boards, logs, lambda stats, market: stats.get("points"),
        lambda name: str(name or "").lower())
    assert rows == []
