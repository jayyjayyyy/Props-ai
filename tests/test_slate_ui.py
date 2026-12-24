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


def test_pick_sort_options_are_presentation_only_and_stable():
    rows = [
        {"id": "engine-first", "prob": 0.61, "ev": 4.0, "edge_pp": 2.0},
        {"id": "ev-best", "prob": 0.55, "ev": 8.0, "edge_pp": 3.0},
        {"id": "hit-best", "prob": 0.75, "ev": 1.0, "edge_pp": 1.0},
        {"id": "missing", "prob": None, "ev": "bad", "edge_pp": None},
    ]
    assert [r["id"] for r in slate_ui.sort_props(rows)] == [
        "engine-first", "ev-best", "hit-best", "missing"]
    assert [r["id"] for r in slate_ui.sort_props(
        rows, "Highest hit chance")] == [
        "hit-best", "engine-first", "ev-best", "missing"]
    assert [r["id"] for r in slate_ui.sort_props(rows, "Best EV")] == [
        "ev-best", "engine-first", "hit-best", "missing"]
    assert [r["id"] for r in slate_ui.sort_props(rows, "Biggest edge")] == [
        "ev-best", "engine-first", "hit-best", "missing"]
    assert [r["id"] for r in rows] == [
        "engine-first", "ev-best", "hit-best", "missing"]


def test_slate_filter_counts_show_games_not_raw_prop_totals():
    counts = slate_ui.filter_counts(_games(), _status())
    assert counts == {"All": 3, "PLAY": 1, "HIGH": 2, "Unpulled": 1}


def test_slate_filter_counts_handle_missing_and_malformed_status_rows():
    games = [{"id": "x"}, {"id": "y"}]
    counts = slate_ui.filter_counts(
        games, {"x": {"pulled": True, "plays": "bad", "high": None}})
    assert counts == {"All": 2, "PLAY": 0, "HIGH": 0, "Unpulled": 1}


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



def test_individual_game_filters_show_counts_from_combined_cards():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    app = (root / "app.py").read_text(encoding="utf-8")
    start = app.index("def game_view(")
    end = app.index("def _boards_fetch(", start)
    block = app[start:end]
    assert '"All": len(cards)' in block
    assert '"🔥 + ✅": sum(r.get("verdict") in ("PLAY", "HIGH") for r in cards)' in block
    assert '"✅ only": count("PLAY")' in block
    assert "format_func=_view_labels.get" in block


def test_tonight_ui_wires_search_filter_sort_and_stable_game_actions():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    app = (root / "app.py").read_text(encoding="utf-8")
    block = app[app.index("def clear_slate_filters"):app.index("def toggle_leg")]
    assert "slate_ui.filter_games(" in block
    assert "Find a matchup" in block and "Sort games" in block
    assert "list(slate_ui.FILTERS)" in block
    assert "required=True" in block
    assert "on_click=clear_slate_filters" in block
    assert 'key=f"g_{sport}_{g[\'id\']}"' in block
    assert "View props" in block
    assert "core.combine_cards" in block  # existing board only; no new odds pull


def test_tonight_filter_surface_is_responsive_and_keeps_touch_targets():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    css = (root / "app_style.py").read_text(encoding="utf-8")
    assert ".st-key-slate_controls" in css
    assert ".slate-resultbar" in css
    assert "@media (max-width:639.98px)" in css
    assert "min-height:42px" in css
    # The Aurora shell already makes the view row swipeable on phones.
    assert '.st-key-nav_views [data-testid="stButtonGroup"]' in css
    assert "overflow-x:auto" in css
    assert "flex:0 0 auto" in css
