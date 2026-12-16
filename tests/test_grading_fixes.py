"""Grading must survive ESPN outages, work through the backlog, and the
volume check must handle whole-number lines correctly."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import model  # noqa: E402

OLD = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat()


def _pick(**kw):
    p = {"id": 7, "sport": "NHL", "home_team": "BOS", "away_team": "TOR", "commence_time": OLD,
         "market": "Shots on Goal", "selection": "Auston Matthews", "side": "Over", "point": 3.5}
    p.update(kw)
    return p


def _run_grade(pend, espn_match, grade_one=None, **kw):
    """grade_pending against a fake database; returns (graded, patches, GET params)."""
    patches, gets = [], []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            gets.append(params)
            return pend
        if method == "PATCH":
            patches.append(json)
        return None

    old = core.sb, core.SB_ON, core.espn_match, core.grade_one
    core.sb, core.SB_ON, core.espn_match = fake_sb, True, espn_match
    if grade_one:
        core.grade_one = grade_one
    try:
        n = core.grade_pending(**kw)
    finally:
        core.sb, core.SB_ON, core.espn_match, core.grade_one = old
    return n, patches, gets


def test_espn_outage_never_voids_old_picks():
    # ESPN fails: espn_day logs, counts the failure and returns no games.
    def down(path, start, home, away):
        core._ESPN_FAILS[0] += 1
        return None, None
    n, patches, _ = _run_grade([_pick()], down)
    assert n == 0 and patches == [], patches   # left for a later run, not voided


def test_game_really_missing_is_still_voided_after_three_days():
    # ESPN answered and the game just isn't there (postponed): void as before.
    n, patches, _ = _run_grade([_pick()], lambda *a: (None, None))
    assert patches and patches[0]["result"] == "void", patches


def test_box_score_outage_skips_and_is_not_cached():
    comp = {"status": {"type": {"completed": True}}}
    calls = []
    old_box = core.box_stats

    def box_down(path, eid):
        calls.append(eid)
        core._ESPN_FAILS[0] += 1
        return {}
    core.box_stats = box_down
    try:
        pend = [_pick(id=1), _pick(id=2, selection="William Nylander")]
        n, patches, _ = _run_grade(pend, lambda *a: ({"id": "e1"}, comp))
    finally:
        core.box_stats = old_box
    assert n == 0 and patches == [], patches
    assert calls == ["e1", "e1"]   # the failed read was not reused for the second player


def test_oldest_first_orders_the_backlog():
    _, _, gets = _run_grade([], lambda *a: (None, None), limit=150, oldest_first=True)
    assert gets[0]["order"] == "commence_time.asc" and gets[0]["limit"] == "150"
    _, _, gets = _run_grade([], lambda *a: (None, None))
    assert gets[0]["order"] == "commence_time.desc"


def test_scoreboard_reused_for_old_days_fresh_for_today():
    fetched = []
    old_get = core.get

    def fake_get(url, **params):
        fetched.append(params["dates"])
        return {"events": [{"id": params["dates"]}]}, None
    core.get = fake_get
    core._ESPN_DAY_MEMO.clear()
    today = datetime.now(core.LOCAL_TZ).strftime("%Y%m%d")
    old_day = (datetime.now(core.LOCAL_TZ) - timedelta(days=5)).strftime("%Y%m%d")
    try:
        for _ in range(3):
            assert core.espn_day("hockey/nhl", old_day) == [{"id": old_day}]
        assert fetched == [old_day]   # one request for a finished day
        assert core._espn_day_ttl(today) == 30   # today's live scores stay fresh
        assert core._espn_day_ttl(old_day) >= 3600
        # A failed fetch counts and isn't cached.
        core.get = lambda url, **p: (_ for _ in ()).throw(RuntimeError("503"))
        before = core._ESPN_FAILS[0]
        assert core.espn_day("hockey/nhl", "20261101") == []
        assert core._ESPN_FAILS[0] == before + 1
        assert ("hockey/nhl", "20261101") not in core._ESPN_DAY_MEMO
    finally:
        core.get = old_get
        core._ESPN_DAY_MEMO.clear()


def test_grade_boards_waits_out_an_outage():
    start = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    board = {"event_id": "ev1", "sport": "NBA", "home_team": "Knicks", "away_team": "Celtics",
             "commence_time": start, "pulled_at": start,
             "rows": [{"market": "Points", "selection": "Jalen Brunson", "side": "Over", "point": 25.5,
                       "prob": 52.0, "price": -110, "book": "fanduel", "verdict": "NO"}]}
    writes = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            return [board]
        if method in ("POST", "PATCH"):
            writes.append((method, table))
        return []

    def down(*a):
        core._ESPN_FAILS[0] += 1
        return None, None
    old = core.sb, core.SB_ON, core.espn_match
    core.sb, core.SB_ON, core.espn_match = fake_sb, True, down
    try:
        core.grade_boards(5)
    finally:
        core.sb, core.SB_ON, core.espn_match = old
    assert writes == [], writes   # not marked graded, so a later run grades it


def _volume(line, side):
    games = [{"id": str(i), "date": f"2026-12-{20 - i:02d}T00:00Z", "home": True, "opp_id": "9",
              "opp": "NYK", "away": False,
              "stats": {"threePointFieldGoalsMade-threePointFieldGoalsAttempted": "3-8"},
              "nums": {"minutes": 32.0, "points": 20.0}} for i in range(15)]
    res = model.evaluate("NBA", "1", "Test Player", "F", "3PM", line, side, games=games)
    return next(c for c in res["checks"] if c["key"] == "volume")["prob"]


def test_volume_whole_line_pushes_on_the_line_itself():
    # 8 attempts at 3/8 for 15 games: regressed rate (45 + 0.36*120) / (120 + 120).
    lam = 8 * (45 + 0.36 * 120) / 240
    phi = model.nb_phi("3PM", "NBA")
    over = 1 - model.nb_cdf(3, lam, phi)      # 4 or more
    under = model.nb_cdf(2, lam, phi)         # 2 or fewer; exactly 3 is a push
    p_over, p_under = _volume(3.0, "Over"), _volume(3.0, "Under")
    assert abs(p_over - over / (over + under)) < 1e-9, p_over
    assert abs(p_under - under / (over + under)) < 1e-9, p_under
    assert abs(p_over + p_under - 1) < 1e-9
    # Half lines are unchanged: Over 2.5 is 3 or more.
    assert abs(_volume(2.5, "Over") - (1 - model.nb_cdf(2, lam, phi))) < 1e-9
