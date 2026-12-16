"""History warehouse: parsers, accuracy gate, chunking, idempotency."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import history_warehouse as hw


def _bball_rows():
    players = [
        {"game_id": "1", "season": "2026", "season_type": "2",
         "game_date": "2025-11-01", "athlete_id": "10",
         "athlete_display_name": "A Star", "team_id": "5",
         "team_display_name": "Home Team", "team_abbreviation": "HOM",
         "opponent_team_id": "6", "opponent_team_display_name": "Away Team",
         "opponent_team_abbreviation": "AWY", "home_away": "home",
         "minutes": "30", "points": "20", "rebounds": "5", "assists": "4",
         "starter": "true", "did_not_play": "false"},
        {"game_id": "1", "season": "2026", "season_type": "2",
         "game_date": "2025-11-01", "athlete_id": "11",
         "athlete_display_name": "B Wing", "team_id": "6",
         "team_display_name": "Away Team", "team_abbreviation": "AWY",
         "opponent_team_id": "5", "opponent_team_display_name": "Home Team",
         "opponent_team_abbreviation": "HOM", "home_away": "away",
         "minutes": "28", "points": "18", "rebounds": "6", "assists": "2",
         "starter": "true", "did_not_play": "false"},
        {"game_id": "1", "season": "2026", "season_type": "2",
         "game_date": "2025-11-01", "athlete_id": "",
         "athlete_display_name": "", "team_id": "5", "points": "0"},
    ]
    teams = [
        {"game_id": "1", "season_type": "2", "game_date": "2025-11-01",
         "team_id": "5", "team_display_name": "Home Team",
         "team_abbreviation": "HOM", "team_home_away": "home",
         "team_score": "20", "opponent_team_id": "6",
         "opponent_team_display_name": "Away Team",
         "opponent_team_abbreviation": "AWY", "opponent_team_score": "18"},
        {"game_id": "1", "season_type": "2", "game_date": "2025-11-01",
         "team_id": "6", "team_display_name": "Away Team",
         "team_abbreviation": "AWY", "team_home_away": "away",
         "team_score": "18", "opponent_team_id": "5",
         "opponent_team_display_name": "Home Team",
         "opponent_team_abbreviation": "HOM", "opponent_team_score": "20"},
    ]
    return players, teams


def test_basketball_parse_and_reconcile():
    players, teams = _bball_rows()
    games, rows, notes = hw.parse_basketball("NBA", players, teams, 2026)
    assert len(games) == 1 and games[0]["home_score"] == 20
    assert len(rows) == 2 and notes["blank_player_id_rows"] == 1
    assert rows[0]["stats"]["points"] == 20 and rows[0]["played"]
    report = hw.validate_season("NBA", 2026, games, rows, notes)
    assert report["recon_exceptions"] == 0
    assert report["join_rate"] == 1.0
    # One game is not a season: the gate must say so, not pass it.
    assert not report["training_grade"]
    assert any("outside expected" in r
               for r in report["not_training_grade_reasons"])


def test_validate_flags_duplicates_and_bad_recon():
    players, teams = _bball_rows()
    games, rows, notes = hw.parse_basketball("NBA", players, teams, 2026)
    rows = rows + [dict(rows[0])]
    games[0]["home_score"] = 99
    report = hw.validate_season("NBA", 2026, games, rows, notes)
    assert report["duplicate_player_keys"] == 1
    assert report["recon_exceptions"] == 1
    assert not report["training_grade"]


def test_nhl_shootout_goal_is_known_exception():
    skaters = [{"game_id": "2025020001", "team_id": "1", "team_abbrev": "HOM",
                "home_away": "home", "player_id": "100",
                "player_name": "Sniper", "position": "C", "goals": "2",
                "assists": "1", "points": "3", "toi": "20:30",
                "game_date": "2025-10-10"},
               {"game_id": "2025020001", "team_id": "2", "team_abbrev": "AWY",
                "home_away": "away", "player_id": "101",
                "player_name": "Winger", "position": "L", "goals": "2",
                "assists": "0", "points": "2", "toi": "18:00",
                "game_date": "2025-10-10"}]
    teams = [{"game_id": "2025020001", "team_id": "1", "team_abbrev": "HOM",
              "team_name": "Home", "home_away": "home", "goals": "3",
              "game_date": "2025-10-10"},
             {"game_id": "2025020001", "team_id": "2", "team_abbrev": "AWY",
              "team_name": "Away", "home_away": "away", "goals": "2",
              "game_date": "2025-10-10"}]
    sched = [{"game_id": "2025020001", "game_type": "R",
              "game_date": "2025-10-10", "home_team_name": "Home",
              "away_team_name": "Away", "venue": "Arena"}]
    games, rows, notes = hw.parse_nhl(skaters, [], teams, sched, 2026)
    assert games[0]["espn_event_id"] == "nhl:2025020001"
    report = hw.validate_season("NHL", 2026, games, rows, notes)
    assert report["recon_exceptions"] == 0
    assert report["recon_known_exceptions"] == 1


def test_nfl_parse_uses_espn_id_and_skips_unplayed():
    games_in = [
        {"season": "2025", "game_type": "REG", "week": "1",
         "gameday": "2025-09-07", "away_team": "AWY", "away_score": "17",
         "home_team": "HOM", "home_score": "24", "game_id": "2025_01_AWY_HOM",
         "espn": "401000001", "location": "Home", "stadium": "Dome"},
        {"season": "2025", "game_type": "REG", "week": "2",
         "gameday": "2025-09-14", "away_team": "AWY", "away_score": "",
         "home_team": "HOM", "home_score": "", "game_id": "2025_02_AWY_HOM",
         "espn": "401000002"},
    ]
    players_in = [{"player_id": "00-001", "player_display_name": "Q Back",
                   "position": "QB", "game_id": "2025_01_AWY_HOM",
                   "team": "HOM", "opponent_team": "AWY",
                   "passing_yards": "300", "passing_tds": "2",
                   "rushing_yards": "-2", "rushing_tds": "1"}]
    games, rows, _ = hw.parse_nfl(players_in, games_in, 2025)
    assert len(games) == 1 and games[0]["espn_event_id"] == "401000001"
    assert rows[0]["stats"]["touchdowns"] == 1
    report = hw.validate_season("NFL", 2025, games, rows, {})
    assert report["sanity_violations"] == {}


def test_ncaaf_categories_merge_to_one_row():
    sched = [{"game_id": "401", "season_type": "2", "game_date": "2025-09-06",
              "home_id": "1", "away_id": "2", "home_team": "Home U",
              "away_team": "Away U", "home_abbreviation": "HOM",
              "away_abbreviation": "AWY", "home_score": "31",
              "away_score": "21", "venue": "Field"}]
    teams = [{"game_id": "401", "team_id": "1", "team_name": "Home U",
              "team_abbreviation": "HOM", "home_away": "home",
              "totalYards": "450"}]
    players = [
        {"game_id": "401", "athlete_id": "9", "athlete_name": "Dual Threat",
         "team_id": "1", "category": "passing",
         "completions/passingAttempts": "20/30", "passingYards": "280",
         "passingTouchdowns": "2"},
        {"game_id": "401", "athlete_id": "9", "athlete_name": "Dual Threat",
         "team_id": "1", "category": "rushing", "rushingAttempts": "10",
         "rushingYards": "60", "rushingTouchdowns": "1"},
    ]
    games, rows, _ = hw.parse_ncaaf(players, teams, sched, 2025)
    assert len(rows) == 1
    assert rows[0]["stats"]["passingYards"] == 280
    assert rows[0]["stats"]["rushingYards"] == 60
    assert rows[0]["stats"]["touchdowns"] == 1
    assert games[0]["team_stats"]["home"]["totalYards"] == 450


def test_mlb_schedule_drops_postponed_and_boxscore_parses():
    payload = {"dates": [{"games": [
        {"gamePk": 1, "gameType": "R", "officialDate": "2026-04-03",
         "gameDate": "2026-04-03T17:00:00Z",
         "status": {"abstractGameState": "Final",
                    "detailedState": "Postponed"},
         "teams": {"home": {"team": {"id": 1, "name": "Home"}},
                   "away": {"team": {"id": 2, "name": "Away"}}}},
        {"gamePk": 1, "gameType": "R", "officialDate": "2026-04-03",
         "gameDate": "2026-04-03T17:00:00Z",
         "status": {"abstractGameState": "Final", "detailedState": "Final"},
         "teams": {"home": {"team": {"id": 1, "name": "Home"}, "score": 5},
                   "away": {"team": {"id": 2, "name": "Away"}, "score": 4}},
         "venue": {"name": "Park"}},
    ]}]}
    sched = hw.parse_mlb_schedule(payload, 2026, 4)
    assert len(sched) == 1
    box = {"teams": {
        "home": {"team": {"id": 1, "name": "Home", "abbreviation": "HOM"},
                 "teamStats": {"batting": {"hits": 9, "runs": 5},
                               "pitching": {"strikeOuts": 8}},
                 "battingOrder": [100],
                 "players": {"ID100": {
                     "person": {"id": 100, "fullName": "Slugger"},
                     "position": {"abbreviation": "1B"},
                     "stats": {"batting": {"plateAppearances": 4, "atBats": 4,
                                           "hits": 2, "runs": 5,
                                           "homeRuns": 1},
                               "pitching": {}}}}},
        "away": {"team": {"id": 2, "name": "Away", "abbreviation": "AWY"},
                 "teamStats": {"batting": {"hits": 7, "runs": 4},
                               "pitching": {"strikeOuts": 6}},
                 "battingOrder": [200],
                 "players": {"ID200": {
                     "person": {"id": 200, "fullName": "Ace"},
                     "position": {"abbreviation": "P"},
                     "stats": {"batting": {"plateAppearances": 3, "atBats": 3,
                                           "hits": 1, "runs": 4},
                               "pitching": {"battersFaced": 25,
                                            "strikeOuts": 6,
                                            "earnedRuns": 5,
                                            "inningsPitched": "6.0"}}}}}}}
    game, rows, _ = hw.parse_mlb_game(sched[0], box, 2026)
    assert game["espn_event_id"] == "mlb:1" and game["home_score"] == 5
    assert {r["player_id"] for r in rows} == {"mlbam:100", "mlbam:200"}
    report = hw.validate_season("MLB", 2026, [game], rows, {})
    assert report["recon_exceptions"] == 0


class _FakeDB:
    """Upsert sink keyed by natural key: proves idempotency."""

    def __init__(self):
        self.tables = {}

    def upsert(self, table, rows, conflict):
        store = self.tables.setdefault(table, {})
        for r in rows:
            key = tuple(r[c] for c in conflict.split(","))
            store[key] = dict(r)
        return len(rows)


def test_chunked_run_resumes_and_is_idempotent():
    players, teams = _bball_rows()
    # Pad to >1 batch of player rows in one game.
    for i in range(1200):
        players.append({**players[0], "athlete_id": str(1000 + i),
                        "athlete_display_name": f"Player {i}"})
    csv_text = {}

    def fake_fetch(url):
        return csv_text[url]

    import csv as _csv
    import io as _io
    for name, rows in (("player_box_2026.csv", players),
                       ("team_box_2026.csv", teams)):
        buf = _io.StringIO()
        fields = sorted({k for r in rows for k in r})
        w = _csv.DictWriter(buf, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
        csv_text[name] = buf.getvalue()

    def fetch(url):
        for name, text in csv_text.items():
            if url.endswith(name):
                return text
        raise AssertionError(url)

    db = _FakeDB()
    clock = [0.0]

    def ticking_clock():
        clock[0] += 100.0
        return clock[0]

    # Tiny budget: first run stops mid-unit, second resumes and finishes.
    done, progress, report = hw.run_unit(
        "NBA:2026", db.upsert, {}, deadline=250.0, clock=ticking_clock,
        fetch_text_fn=fetch, log=lambda *a: None)
    assert not done and progress["offset"] > 0
    done, progress, report = hw.run_unit(
        "NBA:2026", db.upsert, progress, deadline=10 ** 9,
        clock=lambda: 0.0, fetch_text_fn=fetch, log=lambda *a: None)
    assert done
    counts = {t: len(r) for t, r in db.tables.items()}
    # Re-running the finished unit changes nothing.
    done, _p, _r = hw.run_unit(
        "NBA:2026", db.upsert, {"offset": 0}, deadline=10 ** 9,
        clock=lambda: 0.0, fetch_text_fn=fetch, log=lambda *a: None)
    assert done
    assert {t: len(r) for t, r in db.tables.items()} == counts


def test_maybe_run_saves_status_and_never_raises():
    settings = {}
    db = _FakeDB()

    def boom(url):
        raise RuntimeError("network down")

    completed = hw.maybe_run(
        lambda k: settings.get(k),
        lambda k, v: settings.__setitem__(k, v),
        db.upsert, budget_s=1, fetch_text_fn=boom,
        fetch_json_fn=lambda url: (_ for _ in ()).throw(RuntimeError("down")),
        log=lambda *a: None)
    assert completed == []
    import json
    status = json.loads(settings[hw.STATUS_KEY])
    assert status["units_done"] == 0
    assert status["per_league"]["NBA"]["seasons_total"] == 8
    assert status["failures"]


def test_work_units_cover_all_leagues_recent_first():
    units = hw.work_units()
    assert units[0].startswith("NBA:")
    for league in hw.LEAGUES:
        assert any(u.startswith(league + ":") for u in units)
    assert sum(1 for u in units if u.startswith("MLB:")) == 8 * 9
