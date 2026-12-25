import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
sys.path.insert(0, os.path.dirname(__file__))
from datetime import datetime, timedelta, timezone
import core
import live_scores as ls
import live as job
import test_live_scores as T


def _games(state):
    board = {"events": [{"id": "3", "date": "2026-12-20T00:00Z", "competitions": [T._comp(state, "Q3 6:00")]}]}
    return ls.parse_games(board)


def test_find_game_by_nicknames():
    g = _games("in")
    assert job.find_game(g, "BOS Team @ NYK Team")["id"] == "3"
    assert job.find_game(g, "Boston Celtics @ Miami Heat") is None
    assert job.find_game(g, "no matchup") is None


def test_watch_bets_pushes_once_and_handles_void():
    now = datetime(2026, 12, 20, 1, 30, tzinfo=timezone.utc)
    bets = [
        {"id": 1, "sport": "NBA", "game": "BOS Team @ NYK Team", "market": "Rebounds",
         "selection": "Jayson Tatum", "side": "Over", "point": 6.5},   # 8 reb: locked
        {"id": 2, "sport": "NBA", "game": "BOS Team @ NYK Team", "market": "Assists",
         "selection": "Jayson Tatum", "side": "Under", "point": 3.5},  # 4 ast: busted
        {"id": 3, "sport": "NBA", "game": "BOS Team @ NYK Team", "market": "Points",
         "selection": "Jayson Tatum", "side": "Over", "point": 26.5},  # 22 pts: still open
        {"id": 4, "sport": "NBA", "game": "BOS Team @ NYK Team", "market": "Points",
         "selection": "Hurt Guy", "side": "Over", "point": 12.5},      # ruled out: void
    ]
    pushes = []
    orig = (job.open_bets, ls.summary)
    job.open_bets = lambda now: bets
    ls.summary = lambda path, gid: T._summary()
    try:
        ledger = {}
        n = job.watch_bets({"NBA": _games("in")}, now, ledger,
                           notify=lambda t, b, tags="": pushes.append((t, b, tags)) or True)
        assert n == 3, pushes
        titles = [p[0] for p in pushes]
        assert any(t.startswith("✅ Bet locked: Jayson Tatum O 6.5 Rebounds") for t in titles)
        assert any(t.startswith("❌ Bet busted: Jayson Tatum U 3.5 Assists") for t in titles)
        assert any(t.startswith("⚪ Bet void: Hurt Guy is out") for t in titles)
        assert "He has 8" in [p[1] for p in pushes if "Rebounds" in p[0]][0]
        assert set(ledger) == {"1", "2", "4"}
        # next run: nothing new
        assert job.watch_bets({"NBA": _games("in")}, now, ledger,
                              notify=lambda *a, **k: pushes.append(a) or True) == 0
        # failed push is not recorded, so it retries
        led2 = {}
        assert job.watch_bets({"NBA": _games("in")}, now, led2, notify=lambda *a, **k: False) == 0
        assert led2 == {}
        # pre-game: nothing
        assert job.watch_bets({"NBA": _games("pre")}, now, {}, notify=lambda *a, **k: True) == 0
    finally:
        job.open_bets, ls.summary = orig


def test_main_grades_only_when_games_finished():
    now = datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc)
    calls = []
    saved = (core.SB_ON, job.slate, core.grade_pending, core.grade_bets, core.grade_tickets,
             core.grade_boards, job.maybe_refit, job.watch_bets, job.load_ledger)
    core.SB_ON = True
    job.load_ledger = lambda now: {}
    job.watch_bets = lambda *a, **k: 0
    core.grade_pending = lambda *a, **k: calls.append(("picks", k.get("min_age_h"))) or 0
    core.grade_bets = lambda: 0
    core.grade_tickets = lambda: 0
    core.grade_boards = lambda *a, **k: calls.append(("boards", k.get("min_age_h"))) or (1, 30)
    job.maybe_refit = lambda now: calls.append(("refit",)) or True
    os.environ["PULL_SPORTS"] = "NBA"
    try:
        job.slate = lambda sport, now: []
        assert job.main(now)["live"] == 0 and calls == []
        job.slate = lambda sport, now: _games("in")
        assert job.main(now)["live"] == 1 and calls == []  # live only: no grading
        fin = _games("post")
        fin[0]["start"] = now - timedelta(hours=3)
        job.slate = lambda sport, now: fin
        out = job.main(now)
        assert out["boards"] == 1
        assert ("picks", job.GRADE_MIN_AGE_H) in calls and ("boards", job.GRADE_MIN_AGE_H) in calls
        assert ("refit",) in calls
    finally:
        (core.SB_ON, job.slate, core.grade_pending, core.grade_bets, core.grade_tickets,
         core.grade_boards, job.maybe_refit, job.watch_bets, job.load_ledger) = saved
        os.environ.pop("PULL_SPORTS", None)


def test_scratch_watch_pushes_once_for_new_outs():
    now = datetime(2026, 12, 19, 23, 0, tzinfo=timezone.utc)
    g = _games("pre")
    g[0]["start"] = now + timedelta(minutes=60)
    pushes = []
    saved = (job.board_for, job.open_bets_window, core.sb, core.player_index)
    job.board_for = lambda sport, gm: ("ev1", {"team_map": {"bos": "2"}}, {core.pkey("Old Injury")})
    job.open_bets_window = lambda lo, hi: [{"id": 7, "sport": "NBA", "game": "BOS Team @ NYK Team",
                                            "market": "Points", "selection": "Hurt Guy", "side": "Over", "point": 12.5}]
    core.sb = lambda method, table, params=None, **k: [
        {"selection": "Hurt Guy", "market": "Rebounds", "side": "Over", "point": 4.5, "verdict": "PLAY"},
        {"selection": "Jayson Tatum", "market": "Points", "side": "Over", "point": 26.5, "verdict": "HIGH"},
        {"selection": "Other Team Guy", "market": "Points", "side": "Under", "point": 10.5, "verdict": "PLAY"}] \
        if table == "props_picks" else []
    core.player_index = lambda path, ctx: {core.pkey("Hurt Guy"): (1, "bos", "F", ""),
                                           core.pkey("Jayson Tatum"): (2, "bos", "F", ""),
                                           core.pkey("Other Team Guy"): (3, "nyk", "G", "")}
    inj = lambda path, teams: [{"player": "Hurt Guy", "status": "Out", "team": "BOS Team"},
                               {"player": "Old Injury", "status": "Out", "team": "BOS Team"},
                               {"player": "Maybe Guy", "status": "Questionable", "team": "BOS Team"}]
    try:
        ledger = {}
        n = job.scratch_watch({"NBA": g}, now, ledger, notify=lambda t, b, tags="": pushes.append((t, b)) or True,
                              injuries=inj)
        assert n == 1, pushes
        title, body = pushes[0]
        assert title.startswith("🚑 Hurt Guy OUT")
        assert "Your bet on him should void: O 12.5 Points" in body
        assert "His picks are off: O 4.5 Rebounds" in body
        assert "Priced with him playing: Jayson Tatum" in body and "Other Team Guy" not in body
        assert job.scratch_watch({"NBA": g}, now, ledger, notify=lambda *a, **k: pushes.append(a) or True,
                                 injuries=inj) == 0  # once only
        g[0]["start"] = now + timedelta(hours=7)  # outside the 6h window: not watched
        assert job.scratch_watch({"NBA": g}, now, {}, notify=lambda *a, **k: True, injuries=inj) == 0
    finally:
        job.board_for, job.open_bets_window, core.sb, core.player_index = saved


if __name__ == "__main__":
    test_scratch_watch_pushes_once_for_new_outs()
    test_find_game_by_nicknames()
    test_watch_bets_pushes_once_and_handles_void()
    test_main_grades_only_when_games_finished()
    print("test_live_monitor ok")
