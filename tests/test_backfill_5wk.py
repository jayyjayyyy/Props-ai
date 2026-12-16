"""5-week backfill: parsing, window/leagues, dry-run vs upsert, off-season. No network."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import backfill_5wk as bf  # noqa: E402

END = date(2026, 12, 15)

EVENT = {
    "id": "401700001", "date": "2026-12-14T00:30Z",
    "season": {"year": 2026, "type": 2},
    "competitions": [{
        "neutralSite": False, "conferenceCompetition": True,
        "venue": {"fullName": "TD Garden"},
        "status": {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}},
        "competitors": [
            {"homeAway": "home", "score": "112",
             "team": {"id": "2", "displayName": "Boston Celtics", "abbreviation": "BOS"},
             "records": [{"summary": "20-5"}],
             "linescores": [{"value": 30}, {"value": 28}, {"value": 27}, {"value": 27}]},
            {"homeAway": "away", "score": {"value": 104.0, "displayValue": "104"},
             "team": {"id": "18", "displayName": "New York Knicks", "abbreviation": "NY"},
             "records": [{"summary": "18-7"}],
             "linescores": [{"value": 25}, {"value": 26}, {"value": 28}, {"value": 25}]},
        ]}],
}

SUMMARY = {"boxscore": {
    "teams": [
        {"team": {"id": "2"}, "statistics": [{"name": "fieldGoalPct", "displayValue": "48.1"}]},
        {"team": {"id": "18"}, "statistics": [{"name": "fieldGoalPct", "displayValue": "44.0"}]},
    ],
    "players": [
        {"team": {"id": "2", "displayName": "Boston Celtics", "abbreviation": "BOS"},
         "statistics": [{"keys": ["minutes", "points", "totalRebounds", "assists",
                                 "threePointFieldGoalsMade-threePointFieldGoalsAttempted"],
                         "athletes": [
                             {"athlete": {"id": "4065648", "displayName": "Jayson Tatum Jr.",
                                          "position": {"abbreviation": "SF"}},
                              "starter": True, "didNotPlay": False,
                              "stats": ["36", "31", "9", "5", "4-9"]},
                             {"athlete": {"id": "999", "displayName": "Bench Warmer",
                                          "position": {"abbreviation": "G"}},
                              "starter": False, "didNotPlay": True,
                              "stats": ["0:00", "0", "0", "0", "0-0"]},
                         ]}]},
        {"team": {"id": "18", "displayName": "New York Knicks", "abbreviation": "NY"},
         "statistics": [{"keys": ["minutes", "points", "totalRebounds", "assists"],
                         "athletes": [
                             {"athlete": {"id": "3934672", "displayName": "Jalen Brunson",
                                          "position": {"abbreviation": "PG"}},
                              "starter": True, "didNotPlay": False,
                              "stats": ["38", "28", "4", "7"]},
                         ]}]},
    ]}}


def fake_fetch_factory(boards):
    """boards: {league_path: {yyyymmdd: [events]}}; summary always SUMMARY."""
    calls = []

    def fetch(url, params=None):
        calls.append((url, dict(params or {})))
        if url.endswith("/summary"):
            return SUMMARY
        for path, days in boards.items():
            if f"/{path}/scoreboard" in url:
                return {"events": days.get((params or {}).get("dates"), [])}
        return {"events": []}
    fetch.calls = calls
    return fetch


def test_window_and_leagues():
    start, end = bf.window(5, END)
    assert (start, end) == (date(2026, 11, 11), END)  # 35 days inclusive
    assert bf.window(1, END)[0] == date(2026, 12, 9)
    assert bf.parse_leagues("nba, NHL,,nba") == ["NBA", "NHL"]
    assert bf.parse_leagues("") == bf.DEFAULT_LEAGUES
    assert set(bf.DEFAULT_LEAGUES) == {"NBA", "NHL", "NFL", "NCAAB", "NCAAF", "MLB"}
    try:
        bf.parse_leagues("NBA,WNBA")
        raise AssertionError("unknown league must raise")
    except ValueError:
        pass
    # ESPN paths mirror core.SPORTS
    assert bf.LEAGUES["NCAAB"][0] == "basketball/mens-college-basketball"
    assert bf.LEAGUES["NCAAF"][0] == "football/college-football"
    assert bf.LEAGUES["MLB"][0] == "baseball/mlb"


def test_game_row_parsing():
    g = bf.game_row("NBA", EVENT)
    assert g["espn_event_id"] == "401700001" and g["completed"] is True
    assert (g["home_team"], g["home_score"], g["home_abbr"]) == ("Boston Celtics", 112.0, "BOS")
    assert (g["away_team"], g["away_score"]) == ("New York Knicks", 104.0)  # dict score
    assert g["linescores"] == {"home": [30.0, 28.0, 27.0, 27.0],
                               "away": [25.0, 26.0, 28.0, 25.0]}
    assert g["season_year"] == 2026 and g["venue"] == "TD Garden"
    assert bf.game_row("NBA", {"id": "x", "competitions": [{"competitors": []}]}) is None


def test_player_rows_parsing_and_dnp():
    g = bf.game_row("NBA", EVENT)
    rows = bf.player_rows("NBA", g, SUMMARY)
    assert len(rows) == 3
    tatum = next(r for r in rows if r["player_name"].startswith("Jayson"))
    assert tatum["player_key"] == "jayson tatum"  # suffix stripped, like core.pkey
    assert tatum["home_away"] == "home" and tatum["opponent_abbr"] == "NY"
    assert tatum["played"] is True and tatum["starter"] is True
    assert tatum["stats"]["points"] == "31"  # raw ESPN names/values, core.stat_value-ready
    bench = next(r for r in rows if r["player_name"] == "Bench Warmer")
    assert bench["did_not_play"] is True and bench["played"] is False  # void, not a zero
    brunson = next(r for r in rows if r["player_name"] == "Jalen Brunson")
    assert brunson["home_away"] == "away" and brunson["opponent_id"] == "2"


def test_player_rows_merge_groups_and_pitching_prefix():
    g = bf.game_row("MLB", EVENT)
    summary = {"boxscore": {"players": [
        {"team": {"id": "2", "displayName": "Boston Celtics", "abbreviation": "BOS"},
         "statistics": [
             {"keys": ["atBats", "hits"], "athletes": [
                 {"athlete": {"id": "1", "displayName": "Two Way"}, "starter": True,
                  "stats": ["4", "2"]}]},
             {"keys": ["earnedRuns", "strikeouts"], "athletes": [
                 {"athlete": {"id": "1", "displayName": "Two Way"}, "starter": True,
                  "stats": ["1", "8"]}]},
         ]}]}}
    rows = bf.player_rows("MLB", g, summary)
    assert len(rows) == 1  # one merged row per player per game
    assert rows[0]["stats"] == {"atBats": "4", "hits": "2",
                                "p_earnedRuns": "1", "p_strikeouts": "8"}


def test_dry_run_fetches_but_never_writes():
    fetch = fake_fetch_factory({"basketball/nba": {"20261214": [EVENT]}})
    writes = []
    out = bf.run_backfill(leagues=["NBA"], weeks=1, end=END, dry_run=True,
                          fetch_json=fetch, upsert=lambda *a: writes.append(a),
                          delay=0, log=lambda *a: None)
    assert writes == []
    assert out["NBA"]["games"] == 1 and out["NBA"]["completed"] == 1
    assert out["NBA"]["player_rows"] == 3 and out["NBA"]["failures"] == 0
    assert out["NBA"]["sample_game"]["home_team"] == "Boston Celtics"
    assert out["NBA"]["sample_player"]["player_name"] == "Jayson Tatum Jr."
    # 7 scoreboard days + 1 summary, all public ESPN, no odds endpoint touched
    assert len(fetch.calls) == 8
    assert all("espn.com" in u and "odds" not in u for u, _ in fetch.calls)


def test_write_mode_upserts_idempotent_keys():
    fetch = fake_fetch_factory({"basketball/nba": {"20261214": [EVENT]}})
    writes = []
    out = bf.run_backfill(leagues=["NBA"], weeks=1, end=END, dry_run=False,
                          fetch_json=fetch,
                          upsert=lambda t, rows, c: writes.append((t, list(rows), c)),
                          delay=0, log=lambda *a: None)
    assert out["NBA"]["failures"] == 0
    by_table = {t: (rows, c) for t, rows, c in writes}
    games, gconf = by_table[bf.GAMES_TABLE]
    players, pconf = by_table[bf.PLAYERS_TABLE]
    assert gconf == "league,espn_event_id"
    assert pconf == "league,espn_event_id,player_id"
    assert len(games) == 1 and games[0]["team_stats"]["home"]["fieldGoalPct"] == "48.1"
    assert len(players) == 3
    # Re-running produces the same natural keys -> merge-duplicates, no dupes.
    keys = {(r["league"], r["espn_event_id"], r["player_id"]) for r in players}
    assert len(keys) == 3


def test_offseason_league_is_graceful_and_max_games_caps():
    fetch = fake_fetch_factory({})  # MLB in December: no events at all
    logs = []
    out = bf.run_backfill(leagues=["MLB"], weeks=5, end=END, dry_run=True,
                          fetch_json=fetch, delay=0, log=logs.append)
    assert out["MLB"] == {"games": 0, "completed": 0, "player_rows": 0,
                          "summaries": 0, "failures": 0, "thin_games": 0,
                          "skipped_summaries": 0,
                          "sample_game": None, "sample_player": None}
    assert any("off-season" in line for line in logs)
    # max_games caps box-score fetches but still records every game result;
    # a repeated event id (ESPN day-board overlap) is deduped, not double-counted
    other = dict(EVENT, id="401700002")
    fetch = fake_fetch_factory({"basketball/nba": {"20261214": [EVENT, other, EVENT]}})
    out = bf.run_backfill(leagues=["NBA"], weeks=1, end=END, dry_run=True,
                          max_games=1, fetch_json=fetch, delay=0, log=lambda *a: None)
    assert out["NBA"]["games"] == 2 and out["NBA"]["summaries"] == 1


def test_failures_are_counted_not_fatal():
    def fetch(url, params=None):
        if url.endswith("/summary"):
            raise RuntimeError("boom")
        return {"events": [EVENT] if (params or {}).get("dates") == "20261214" else []}
    out = bf.run_backfill(leagues=["NBA"], weeks=1, end=END, dry_run=True,
                          fetch_json=fetch, delay=0, log=lambda *a: None)
    assert out["NBA"]["games"] == 1 and out["NBA"]["failures"] == 1


def test_write_mode_requires_supabase_env():
    old = {k: os.environ.pop(k, None) for k in ("SUPABASE_URL", "SUPABASE_KEY")}
    try:
        bf.run_backfill(leagues=["NBA"], weeks=1, end=END, dry_run=False,
                        fetch_json=lambda *a: {"events": []}, delay=0,
                        log=lambda *a: None)
        raise AssertionError("missing Supabase env must raise")
    except RuntimeError as e:
        assert "SUPABASE_URL" in str(e)
    finally:
        for k, v in old.items():
            if v is not None:
                os.environ[k] = v


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
