import slate_ui


def _games():
    return [
        {"id": "late", "away_team": "Boston Celtics", "home_team": "Miami Heat",
         "commence_time": "2026-12-24T01:00:00Z"},
        {"id": "early", "away_team": "New York Knicks", "home_team": "Chicago Bulls",
         "commence_time": "2026-12-23T23:00:00Z"},
        {"id": "mid", "away_team": "Dallas Mavericks", "home_team": "Phoenix Suns",
         "commence_time": "2026-12-24T00:00:00Z"},
    ]


def _status():
    return {
        "late": {"pulled": True, "plays": 2, "high": 1, "props": 15},
        "early": {"pulled": True, "plays": 0, "high": 3, "props": 22},
        "mid": {"pulled": False, "plays": 0, "high": 0, "props": 0},
    }


def test_slate_search_matches_either_team_case_insensitively():
    rows = slate_ui.filter_games(_games(), _status(), query="bOsToN")
    assert [x[0]["id"] for x in rows] == ["late"]


def test_slate_filters_keep_only_requested_verdict_or_unpulled_games():
    assert [x[0]["id"] for x in slate_ui.filter_games(
        _games(), _status(), show="PLAY")] == ["late"]
    assert [x[0]["id"] for x in slate_ui.filter_games(
        _games(), _status(), show="HIGH")] == ["early", "late"]
    assert [x[0]["id"] for x in slate_ui.filter_games(
        _games(), _status(), show="Unpulled")] == ["mid"]


def test_slate_sorting_is_deterministic_and_does_not_mutate_input():
    games = _games()
    assert [x[0]["id"] for x in slate_ui.filter_games(
        games, _status(), sort="Start time")] == ["early", "mid", "late"]
    assert [x[0]["id"] for x in slate_ui.filter_games(
        games, _status(), sort="Most PLAYs")] == ["late", "early", "mid"]
    assert [x[0]["id"] for x in slate_ui.filter_games(
        games, _status(), sort="Most props")] == ["early", "late", "mid"]
    assert [g["id"] for g in games] == ["late", "early", "mid"]


def test_slate_filter_handles_missing_and_malformed_status_rows():
    games = [{"id": "x", "away_team": "A", "home_team": "B",
              "commence_time": "2026-12-23T20:00:00Z"}]
    rows = slate_ui.filter_games(
        games, {"x": {"pulled": True, "plays": "bad", "high": None,
                      "props": object()}}, show="All")
    assert len(rows) == 1
    assert rows[0][2:] == (0, 0, 0)
