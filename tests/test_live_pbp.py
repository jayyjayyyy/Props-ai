"""Play-by-play scoring parser and slip-player highlighter."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import live_pbp  # noqa: E402


def _summary():
    return {
        "plays": [
            {"id": "1", "text": "Jump ball", "scoringPlay": False,
             "awayScore": 0, "homeScore": 0, "period": {"number": 1},
             "clock": {"displayValue": "12:00"}},
            {"id": "2", "text": "Jayson Tatum makes 26-foot three pointer",
             "scoringPlay": True, "scoreValue": 3, "awayScore": 0, "homeScore": 3,
             "period": {"number": 1}, "clock": {"displayValue": "11:32"},
             "participants": [{"athlete": {"displayName": "Jayson Tatum"}}],
             "team": {"abbreviation": "BOS"}},
            {"id": "3", "text": "Jalen Brunson misses 12-foot jumper",
             "scoringPlay": False, "awayScore": 0, "homeScore": 3,
             "participants": [{"athlete": {"displayName": "Jalen Brunson"}}]},
            {"id": "4", "text": "Karl-Anthony Towns makes layup",
             "scoringPlay": True, "scoreValue": 2, "awayScore": 2, "homeScore": 3,
             "period": {"number": 1}, "clock": {"displayValue": "10:50"},
             "team": {"abbreviation": "NYK"}},
        ]
    }


def test_parse_plays_keeps_only_scoring_and_reads_player_clock_score():
    plays = live_pbp.parse_plays(_summary())
    assert [p["id"] for p in plays] == ["2", "4"]
    assert plays[0]["player"] == "Jayson Tatum"
    assert plays[0]["points"] == 3
    assert plays[0]["clock"] == "11:32"
    assert plays[0]["score"] == "0-3"
    assert plays[1]["player"] == "Karl-Anthony Towns"
    assert live_pbp.parse_plays({}) == []
    assert live_pbp.parse_plays(None) == []


def test_scoring_deltas_only_new_ids():
    plays = live_pbp.parse_plays(_summary())
    fresh = live_pbp.scoring_deltas(["2"], plays)
    assert [p["id"] for p in fresh] == ["4"]
    assert live_pbp.scoring_deltas(["2", "4"], plays) == []


def test_highlight_slip_players_badges_tracked_names():
    plays = live_pbp.parse_plays(_summary())
    marked = live_pbp.highlight_slip_players(plays, ["Jayson Tatum", "Someone Else"])
    assert marked[0]["on_slip"] is True
    assert marked[1]["on_slip"] is False
    from_text = live_pbp.highlight_slip_players(
        [{"player": "", "text": "Auston Matthews scores on the power play"}],
        ["Auston Matthews"])
    assert from_text[0]["on_slip"] is True


def test_kalshi_win_prob_matches_team_and_stays_empty_without_quotes():
    game = {"home": {"name": "Boston Celtics", "abbr": "BOS"},
            "away": {"name": "New York Knicks", "abbr": "NYK"}}
    quotes = [
        {"kind": "ml", "title": "Boston Celtics", "yes_ask": 0.61},
        {"kind": "ml", "title": "New York Knicks", "yes_ask": 0.41},
    ]
    view = live_pbp.kalshi_win_prob(game, quotes)
    assert view["home"] == 0.61 and view["away"] == 0.41
    assert live_pbp.kalshi_win_prob(game, []) is None


def test_demo_slate_is_labeled_sample():
    slate = live_pbp.demo_live_slate()
    assert slate["sample"] is True
    assert "not real" in slate["note"].lower()
