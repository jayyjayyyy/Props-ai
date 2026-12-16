"""Round 3: board grading in small reads, one-book PLAY guard, the
schedule SQL, ticket counting in tendencies, and the tier record line."""
import os
import re
from datetime import datetime, timedelta, timezone

import core
import experience

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_grade_boards_lists_without_rows_then_reads_one_board():
    """The list query skips the big rows column (it timed out on Dec 15);
    each board's rows come in their own small read."""
    start = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    rows = [{"market": "Points", "selection": "Jalen Brunson", "side": "Over", "point": 25.5,
             "prob": 52.0, "price": -110}]
    head = {"event_id": "ev1", "sport": "NBA", "home_team": "New York Knicks",
            "away_team": "Boston Celtics", "commence_time": start, "pulled_at": start}
    comp = {"status": {"type": {"completed": True}}, "competitors": [
        {"team": {"displayName": "New York Knicks"}, "score": "112"},
        {"team": {"displayName": "Boston Celtics"}, "score": "105"}]}
    gets, saved = [], []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            gets.append(dict(params or {}))
            if (params or {}).get("select") == "rows":
                return [{"rows": rows}]
            return [dict(head)]
        if method == "POST" and table == "props_outcomes":
            saved.extend(json)
        return None

    old = core.sb, core.espn_match, core.box_stats, core.SB_ON
    core.sb, core.espn_match, core.SB_ON = fake_sb, lambda *a: ({"id": "e1"}, comp), True
    core.box_stats = lambda espn, eid: {core.pkey("Jalen Brunson"): {"points": "31"}}
    try:
        games, n = core.grade_boards()
    finally:
        core.sb, core.espn_match, core.box_stats, core.SB_ON = old
    assert "rows" not in gets[0]["select"].split(",")
    assert gets[1]["select"] == "rows" and gets[1]["event_id"] == "eq.ev1"
    assert games == 1 and n == 1 and saved[0]["result"] == "win"


def test_grade_boards_skips_a_board_whose_rows_fail():
    start = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    head = {"event_id": "ev1", "sport": "NBA", "home_team": "A", "away_team": "B",
            "commence_time": start, "pulled_at": start}
    comp = {"status": {"type": {"completed": True}}, "competitors": []}
    patched = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            if (params or {}).get("select") == "rows":
                raise RuntimeError("statement timeout")
            return [dict(head)]
        if method == "PATCH":
            patched.append(params)
        return None

    old = core.sb, core.espn_match, core.box_stats, core.SB_ON
    core.sb, core.espn_match, core.SB_ON = fake_sb, lambda *a: ({"id": "e1"}, comp), True
    core.box_stats = lambda espn, eid: {}
    try:
        games, n = core.grade_boards()
    finally:
        core.sb, core.espn_match, core.box_stats, core.SB_ON = old
    assert (games, n) == (0, 0) and patched == []  # left ungraded, tried again later


def test_one_book_edge():
    r = {"market": "Points", "point": 24.5, "sport": "NBA", "book": "Bovada",
         "second_price": -125, "second_book": "FanDuel"}
    msg = core.one_book_edge(r, 0.56, 2.5)  # 0.56 at -125 is about +0.8% EV
    assert msg and "Only Bovada pays this" in msg and "FanDuel" in msg and "-125" in msg
    assert core.one_book_edge({**r, "second_price": 110}, 0.56, 2.5) is None  # +17.6% at FanDuel too
    assert core.one_book_edge({**r, "second_price": None}, 0.56, 2.5) is None  # one book only
    # No usable chance: the corroboration cannot be checked, so it
    # fails closed instead of silently passing as corroborated.
    assert "cannot be checked" in core.one_book_edge(r, None, 2.5)


def test_schedule_sql_is_safe_and_complete():
    sql = open(os.path.join(ROOT, "docs", "schema-chunks", "14-schedule.sql")).read()
    assert "props_github_token" in sql and "vault.decrypted_secrets" in sql
    assert "props-pull-odds" in sql and "props-grade-bets" in sql
    assert "pull-odds.yml" in sql and "grade-bets.yml" in sql
    assert re.search(r"revoke\s+all\s+on\s+function\s+public\.props_run_workflow", sql, re.I)
    assert "ghp_" not in sql and "github_pat_" not in sql  # no token in the file
    code = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    assert code.count("(") == code.count(")")


def test_tendencies_counts_a_ticket_once_by_sport():
    t = {"sport": "NBA", "result": "loss", "stake": 10, "price": 600, "legs": [
        {"market": "Points", "result": "win"}, {"market": "Points", "result": "win"},
        {"market": "Rebounds", "result": "loss"}]}
    out = experience.tendencies([], [t])
    nba = [g for g in out["by_sport"] if g["name"] == "NBA"][0]
    assert (nba["n"], nba["w"]) == (1, 0)
    pts = [g for g in out["by_market"] if g["name"] == "Points"][0]
    assert (pts["n"], pts["w"]) == (2, 2) and out["n"] == 1 and out["n_legs"] == 3


def test_tendencies_small_lopsided_sample_reads_too_few():
    bets = [{"sport": "NBA", "market": "Points", "result": "win", "stake": 10, "price": -110}
            for _ in range(5)]
    out = experience.tendencies(bets)
    assert "too few" in out["by_sport"][0]["read"]


def test_tier_record_and_line():
    rows = ([{"verdict": "PLAY", "result": "win", "prob": 0.55}] * 4
            + [{"verdict": "PLAY", "result": "loss", "prob": 0.55}] * 8
            + [{"verdict": "HIGH", "result": "win", "prob": 0.64}] * 3
            + [{"verdict": "NO", "result": "win", "prob": 0.5}])
    rec = experience.tier_record(rows)
    assert rec["PLAY"]["w"] == 4 and rec["PLAY"]["l"] == 8 and abs(rec["PLAY"]["said"] - 0.55) < 1e-9
    assert "NO" not in rec
    line = experience.tier_line(rec)
    assert line == "So far: ✅ PLAY 4-8 (33%, the app said 55%)"  # HIGH has too few
    assert experience.tier_line({}) == ""


def test_grade_boards_grades_half_lines():
    """grade_boards passes the sport to grade_one, so 1H lines grade
    (they raised KeyError 'sport' on the first real run, Dec 16)."""
    start = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    rows = [{"market": "1H Total", "selection": "Over", "side": "Over", "point": 110.5,
             "prob": 50.0, "price": -110}]
    head = {"event_id": "ev1", "sport": "NBA", "home_team": "New York Knicks",
            "away_team": "Boston Celtics", "commence_time": start, "pulled_at": start}
    comp = {"status": {"type": {"completed": True}}, "competitors": [
        {"team": {"displayName": "New York Knicks"}, "homeAway": "home", "score": "112",
         "linescores": [{"value": 30}, {"value": 28}, {"value": 27}, {"value": 27}]},
        {"team": {"displayName": "Boston Celtics"}, "homeAway": "away", "score": "105",
         "linescores": [{"value": 26}, {"value": 25}, {"value": 27}, {"value": 27}]}]}
    saved = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            return [{"rows": rows}] if (params or {}).get("select") == "rows" else [dict(head)]
        if method == "POST" and table == "props_outcomes":
            saved.extend(json)
        return None

    old = core.sb, core.espn_match, core.box_stats, core.SB_ON
    core.sb, core.espn_match, core.SB_ON = fake_sb, lambda *a: ({"id": "e1"}, comp), True
    core.box_stats = lambda espn, eid: {}
    try:
        games, n = core.grade_boards()
    finally:
        core.sb, core.espn_match, core.box_stats, core.SB_ON = old
    assert (games, n) == (1, 1)
    assert saved[0]["actual"] == 109.0 and saved[0]["result"] == "loss"  # 58 + 51 under 110.5
