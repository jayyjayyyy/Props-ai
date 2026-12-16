"""🔄 Refresh tonight's board: due-game thresholds + Tonight wiring.

Offline, script-style like the other tests. Pins the Dec 15 screenshot
bug: the stale-board warning said "Refresh below" but Tonight had no
slate-level refresh button, and a failed auto-pull games check armed
its 15-minute throttle while saying nothing.
"""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402

NOW = datetime(2026, 12, 15, 23, 40, tzinfo=timezone.utc)  # 6:40pm ET


def _game(gid, starts_in_min):
    return {"id": gid,
            "commence_time": (NOW + timedelta(minutes=starts_in_min)).isoformat()}


def _board(age_min):
    return {"pulled": (NOW - timedelta(minutes=age_min)).isoformat()}


def test_refresh_due_thresholds():
    games = [
        _game("near_stale", 30),     # screenshot: 30m out, 11h14 old
        _game("near_fresh", 30),
        _game("near_edge", 90),
        _game("mid_stale", 150),
        _game("mid_fresh", 150),
        _game("late_stale", 300),    # later tonight, manual tier
        _game("late_fresh", 300),
        _game("tomorrow", 900),      # beyond 12h: leave for scheduled pull
        _game("started", -5),
        _game("no_board", 30),
    ]
    boards = {
        "near_stale": _board(674), "near_fresh": _board(10),
        "near_edge": _board(20), "mid_stale": _board(46),
        "mid_fresh": _board(45), "late_stale": _board(61),
        "late_fresh": _board(60), "tomorrow": _board(674),
        "started": _board(674),
    }
    due = [g["id"] for g in core.refresh_due_games(games, boards, now=NOW)]
    assert due == ["near_stale", "near_edge", "mid_stale", "late_stale"], due
    assert core.refresh_due_games([], {}, now=NOW) == []
    assert core.refresh_due_games(games, {}, now=NOW) == []


def test_refresh_button_wiring():
    app = open(os.path.join(ROOT, "app.py")).read()
    # Button sits in best_tonight under the board-age caption/warning and
    # reuses the existing refresh path + credit floor, no parallel pull.
    assert "🔄 Refresh tonight's board" in app
    assert "core.refresh_due_games(games, have)" in app
    assert "refresh_tonight_board(" in app
    assert "core.refresh_game(sport, g, markets, sharp, exchanges, stale_min" in app
    assert "AUTO_FLOOR" in app.split("def refresh_tonight_board")[1].split("def best_tonight")[0]
    assert "boards_cached.clear()" in app.split("def refresh_tonight_board")[1].split("def best_tonight")[0]
    # Warning points at the button that now exists; the old dead-end
    # "Refresh below or tap 🔄 in a game" text is gone.
    assert "Tap 🔄 Refresh tonight's board below." in app
    assert "Refresh below or tap" not in app
    # Auto-pull games-check failure: visible message, throttle unarmed
    # (stamp only after the fetch succeeds).
    auto = app.split("def auto_pull(sport")[1].split("# ---------- 🎲 Sim")[0]
    assert auto.index("tonight_games(list_events(sport))") < auto.index("last[sport] = now_")
    assert "Automatic pull couldn't check" in auto



def test_every_clear_target_is_clearable():
    # Dec 16 screenshot: Refresh failed 0/9 with "'function' object has
    # no attribute 'clear'" and spent no credits. PR #93's redaction
    # helper took core.get's @cache(300) decorator, leaving get a plain
    # function; refresh_tonight_board calls core.get.clear() before
    # each game, so every game died before the API call. Pin every
    # function the app/engine calls .clear() on.
    import model
    for fn in (core.get, core.list_events, core._graded_picks,
               core._espn_scoreboard, model.season_log):
        assert callable(getattr(fn, "clear", None)), fn
    # And get() really caches until cleared (refresh relies on both).
    calls = []

    class Resp:
        headers = {"x-requests-remaining": "4144"}

        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True}

    real_get = core.requests.get
    core.requests.get = lambda url, params=None, timeout=None: (
        calls.append(url), Resp())[1]
    try:
        core.get.clear()
        assert core.get("https://example.test/x", apiKey="k") == (
            {"ok": True}, "4144")
        assert core.get("https://example.test/x", apiKey="k") == (
            {"ok": True}, "4144")
        assert len(calls) == 1, calls          # second hit was cached
        core.get.clear()                        # the screenshot crash
        core.get("https://example.test/x", apiKey="k")
        assert len(calls) == 2, calls          # clear forced a re-pull
    finally:
        core.requests.get = real_get
        core.get.clear()

if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("refresh board tests passed")
