"""The app must fit its server: one download per league, and a smaller learning window than the jobs."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402
import model  # noqa: E402


def test_many_threads_download_a_league_once():
    calls, old = [], (core._paged, core.SB_ON, dict(model._DVP_ROWS))

    def slow(table, params, **k):
        calls.append(params["league"])
        time.sleep(0.05)
        return [{"player_key": "a"}]
    core._paged, core.SB_ON = slow, True
    model._DVP_ROWS.clear()
    try:
        got = []
        ts = [threading.Thread(target=lambda: got.append(model._dvp_rows("NBA"))) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert calls == ["eq.NBA"] and len(got) == 8 and all(g is got[0] for g in got)
    finally:
        core._paged, core.SB_ON = old[0], old[1]
        model._DVP_ROWS.clear()
        model._DVP_ROWS.update(old[2])


def test_a_failed_download_is_tried_again_and_never_blocks():
    old = (core._paged, core.SB_ON, dict(model._DVP_ROWS))
    n = [0]

    def flaky(*a, **k):
        n[0] += 1
        if n[0] == 1:
            raise RuntimeError("down")
        return [1]
    core._paged, core.SB_ON = flaky, True
    model._DVP_ROWS.clear()
    try:
        assert model._dvp_rows("NHL") is None and model._dvp_rows("NHL") == [1]
    finally:
        core._paged, core.SB_ON = old[0], old[1]
        model._DVP_ROWS.clear()
        model._DVP_ROWS.update(old[2])


def test_the_app_learns_from_fewer_rows_than_the_jobs():
    assert core.GRADED_WINDOW_APP + core.GRADED_OLDER_APP <= 36000 < core.GRADED_WINDOW
