"""Round 6: college games no longer jam the grading queue, week-old graded
boards are trimmed only once their bets are saved for learning, and the
Sim runs only the part that's open."""
import os
import re
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402


def test_college_scoreboards_ask_espn_for_every_game():
    seen = []
    old_get = core.get
    core.get = lambda url, **p: (seen.append((url, p)), ({"events": []}, None))[1]
    core._ESPN_DAY_MEMO.clear()
    try:
        core.espn_day("basketball/mens-college-basketball", "20261216")
        core.espn_day("football/college-football", "20261216")
        core.espn_day("basketball/nba", "20261216")
    finally:
        core.get = old_get
        core._ESPN_DAY_MEMO.clear()
    params = {url.split("/sports/")[1]: p for url, p in seen}
    assert params["basketball/mens-college-basketball/scoreboard"]["groups"] == "50"
    assert params["basketball/mens-college-basketball/scoreboard"]["limit"] == "1000"
    assert params["football/college-football/scoreboard"]["groups"] == "80"
    assert params["basketball/nba/scoreboard"] == {"dates": "20261216"}


def test_stuck_boards_no_longer_block_newer_games():
    """25 unmatched college boards listed ahead of one finished NBA game:
    the old query took only max_games (20) boards, so the NBA game never
    came up. Now the list is long and only finished games use a slot."""
    base = datetime.now(timezone.utc) - timedelta(days=1)
    stuck = [{"event_id": f"cb{i}", "sport": "NCAAB", "home_team": f"Home {i} Tigers",
              "away_team": f"Away {i} Bears", "commence_time": (base + timedelta(minutes=i)).isoformat(),
              "pulled_at": base.isoformat()} for i in range(25)]
    nba = {"event_id": "nba1", "sport": "NBA", "home_team": "New York Knicks", "away_team": "Boston Celtics",
           "commence_time": (base + timedelta(hours=2)).isoformat(), "pulled_at": base.isoformat()}
    limits, rows_read = [], []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            if params.get("select") == "rows":
                rows_read.append(params["event_id"])
                return [{"rows": []}]
            limits.append(int(params["limit"]))
            return (stuck + [nba])[:int(params["limit"])]
        return []

    def match(path, start, home, away):
        if "Knicks" in home:
            return {"id": "1"}, {"status": {"type": {"completed": True}}}
        return None, None   # ESPN answered, game not found

    old = core.sb, core.SB_ON, core.espn_match
    core.sb, core.SB_ON, core.espn_match = fake_sb, True, match
    try:
        core.grade_boards(20)
    finally:
        core.sb, core.SB_ON, core.espn_match = old
    assert limits and limits[0] > 26
    assert rows_read == ["eq.nba1"], rows_read


def test_grading_still_stops_after_max_games_finished_boards():
    base = datetime.now(timezone.utc) - timedelta(days=1)
    boards = [{"event_id": f"g{i}", "sport": "NBA", "home_team": "New York Knicks",
               "away_team": "Boston Celtics", "commence_time": (base + timedelta(minutes=i)).isoformat(),
               "pulled_at": base.isoformat()} for i in range(10)]
    rows_read = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            if params.get("select") == "rows":
                rows_read.append(params["event_id"])
                return [{"rows": []}]
            return boards
        return []

    old = core.sb, core.SB_ON, core.espn_match
    core.sb, core.SB_ON = fake_sb, True
    core.espn_match = lambda *a: ({"id": "1"}, {"status": {"type": {"completed": True}}})
    try:
        core.grade_boards(3)
    finally:
        core.sb, core.SB_ON, core.espn_match = old
    assert len(rows_read) == 3


def _trim(outcomes_for):
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    gets, patches = [], []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            gets.append(params)
            return [{"event_id": "learned"}, {"event_id": "never_graded"}]
        if method == "GET" and table == "props_outcomes":
            eid = params["event_id"].split(".", 1)[1]
            return [{"pick_key": "k", "market": "Points"}] if eid in outcomes_for else []
        if method == "PATCH":
            patches.append((table, params, json))
            return None
        raise AssertionError((method, table))

    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        n = core.trim_graded_boards(now=now)
    finally:
        core.sb, core.SB_ON = old
    return n, gets, patches, now


def test_trim_only_clears_rows_of_boards_already_saved_for_learning():
    n, gets, patches, now = _trim({"learned"})
    assert n == 1
    q = gets[0]
    assert q["graded_at"] == "not.is.null" and q["rows"] == "not.is.null"
    cutoff = datetime.fromisoformat(q["commence_time"][3:])
    assert cutoff == now - timedelta(days=core.TRIM_BOARDS_AFTER_DAYS) == now - timedelta(days=1)
    assert patches == [("props_board", {"event_id": "eq.learned", "graded_at": "not.is.null"},
                        {"rows": None})]


def test_trim_keeps_everything_when_nothing_was_learned():
    n, _, patches, _ = _trim(set())
    assert n == 0 and patches == []


def test_trim_never_raises():
    def boom(*a, **k):
        raise RuntimeError("db down")
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = boom, True
    try:
        assert core.trim_graded_boards() == 0
    finally:
        core.sb, core.SB_ON = old


def test_sim_runs_only_the_open_part():
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    body = src[src.index("def sim_tab("):src.index("# ---------- UI ----------")]
    assert "st.tabs(" not in body
    assert re.search(r"st\.segmented_control\(\"Sim part\"", body)
