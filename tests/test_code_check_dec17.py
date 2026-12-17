"""Dec 17 2026 code check: Odds API vs ESPN team spellings, and the
full-database guard."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core
import feeds
import logutil
from names import team_name_key as key


SAME = [
    ("Montréal Canadiens", "Montreal Canadiens"),
    ("Morehead St Eagles", "Morehead State Eagles"),
    ("Norfolk St Spartans", "Norfolk State Spartans"),
    ("Central Connecticut St Blue Devils", "Central Connecticut Blue Devils"),
    ("Tenn-Martin Skyhawks", "UT Martin Skyhawks"),
    ("UT-Arlington Mavericks", "UT Arlington Mavericks"),
    ("Loyola (MD) Greyhounds", "Loyola Maryland Greyhounds"),
    ("Florida Int'l Golden Panthers", "Florida International Panthers"),
    ("Albany Great Danes", "UAlbany Great Danes"),
    ("St Louis Blues", "St. Louis Blues"),
    ("Los Angeles Clippers", "LA Clippers"),
    ("Hawaiʻi Hilo Vulcans", "Hawai'i Hilo Vulcans"),
]

DIFFERENT = [
    ("Georgia Bulldogs", "Mississippi State Bulldogs"),
    ("Albany State Golden Rams", "UAlbany Great Danes"),
    ("Saint Mary's Gaels", "St. Mary's (MD) Seahawks"),
    ("Florida State Seminoles", "Florida Gators"),
    ("Plattsburgh St Cardinals", "Ball State Cardinals"),
]


def test_odds_and_espn_spellings_share_a_key():
    for a, b in SAME:
        assert key(a) == key(b), (a, b)
        assert core.team_full(a) == core.team_full(b)
        assert feeds._team_full(a) == feeds._team_full(b)


def test_different_schools_stay_apart():
    for a, b in DIFFERENT:
        assert key(a) != key(b), (a, b)


def _event(eid, home, away, date="2026-12-17T00:00Z"):
    return {"id": eid, "date": date, "competitions": [{"competitors": [
        {"homeAway": "home", "team": {"displayName": home}},
        {"homeAway": "away", "team": {"displayName": away}}]}]}


def test_espn_match_grades_st_and_accent_games():
    start = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    games = [_event("1", "Morehead State Eagles", "Norfolk State Spartans"),
             _event("2", "Montreal Canadiens", "Boston Bruins")]
    old = core.espn_day
    core.espn_day = lambda path, day: games
    try:
        e, _ = core.espn_match("x", start, "Morehead St Eagles", "Norfolk St Spartans")
        assert e and e["id"] == "1"
        e, _ = core.espn_match("x", start, "Montréal Canadiens", "Boston Bruins")
        assert e and e["id"] == "2"
        # A different school with the same nickname still does not match.
        e, _ = core.espn_match("x", start, "Georgia Bulldogs", "Norfolk St Spartans")
        assert e is None
    finally:
        core.espn_day = old


def test_bet_side_found_for_st_team():
    sc = [("Morehead State Eagles", "home", 70), ("Norfolk State Spartans", "away", 60)]
    assert core._team_index(sc, "Norfolk St Spartans", {}) == 1


def test_db_space_check_pauses_only_when_known_and_high():
    assert core.db_space_check(size_mb=450, pause_mb=440, save=False)["paused"] is True
    assert core.db_space_check(size_mb=323, pause_mb=440, save=False)["paused"] is False
    # Unknown size (function not created yet) never pauses the pull.
    old = core.db_size_mb
    core.db_size_mb = lambda: None
    try:
        assert core.db_space_check(save=False)["paused"] is False
    finally:
        core.db_size_mb = old


def test_db_space_check_bad_pause_value_falls_back():
    out = core.db_space_check(size_mb=100, pause_mb="oops", save=False)
    assert out["pause_mb"] == core.DB_PAUSE_MB and out["paused"] is False


def test_db_size_mb_reads_rpc_shapes():
    old_on, old_sb = core.SB_ON, core.sb
    core.SB_ON = True
    try:
        for value in (323.4, [323.4], [{"props_db_size_mb": 323.4}], "323.4"):
            core.sb = lambda *a, _v=value, **k: _v
            assert core.db_size_mb() == 323.4
        def boom(*a, **k):
            raise RuntimeError("function missing")
        core.sb = boom
        assert core.db_size_mb() is None
    finally:
        core.SB_ON, core.sb = old_on, old_sb


def test_db_size_status_lines():
    assert logutil.db_size_lines(None) == ([], [])
    info, warns = logutil.db_size_lines({"mb": 323.4, "limit_mb": 500, "paused": False})
    assert info == ["Database: 323 of 500 MB used"] and warns == []
    info, warns = logutil.db_size_lines({"mb": 452, "limit_mb": 500, "paused": True})
    assert warns and "paused" in warns[0]
