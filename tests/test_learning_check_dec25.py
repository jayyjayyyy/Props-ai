"""A slow page never cuts a learning read short, and corrected stats fix old grades."""
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def _err(code):
    e = requests.HTTPError(f"HTTP {code}", response=type("R", (), {"status_code": code})())
    return e


def _read(fail, n=3500, **kw):
    """_paged over n rows; fail(offset, limit, try number) names an HTTP error or None."""
    calls = []

    def sb(method, table, params=None, **k):
        at, size = int(params["offset"]), int(params["limit"])
        calls.append((at, size))
        code = fail(at, size, len([c for c in calls if c[0] == at]))
        if code:
            raise _err(code)
        return [{"id": i} for i in range(at, min(n, at + size))]
    old = core.sb, core.PAGE_RETRY_S
    core.sb, core.PAGE_RETRY_S = sb, 0
    try:
        return core._paged("props_outcomes", {"select": "id"}, cap=50000, **kw), calls
    finally:
        core.sb, core.PAGE_RETRY_S = old


def test_timed_out_page_is_retried_and_no_row_is_lost():
    rows, calls = _read(lambda at, size, k: 500 if at == 2000 and k == 1 else None)
    assert [r["id"] for r in rows] == list(range(3500))
    assert (2000, 500) in calls


def test_page_too_heavy_for_1000_rows_still_reads_everything():
    rows, _ = _read(lambda at, size, k: 500 if at >= 1000 and size > 250 else None)
    assert [r["id"] for r in rows] == list(range(3500))


def test_bad_request_is_not_retried():
    rows, calls = _read(lambda at, size, k: 400, quiet_400=True)
    assert rows == [] and len(calls) == 1


def test_strict_read_still_raises_when_the_database_stays_down():
    try:
        _read(lambda at, size, k: 503, strict=True)
    except requests.HTTPError:
        return
    raise AssertionError("strict read should raise")


def _recheck(box, rows):
    patches = []

    def sb(method, table, params=None, json=None, **k):
        if method == "PATCH":
            patches.append((table, params["pick_key"], json))
        elif table == "props_board":
            return [{"event_id": "e1", "sport": "NBA", "home_team": "H", "away_team": "A",
                     "commence_time": (NOW - timedelta(days=1)).isoformat()}]
        elif table == "props_outcomes":
            return [dict(r) for r in rows]
        return None
    comp = {"status": {"type": {"completed": True}}, "competitors": []}
    old = core.sb, core.SB_ON, core.espn_match, core.box_stats
    core.sb, core.SB_ON = sb, True
    core.espn_match, core.box_stats = lambda *a: ({"id": "9"}, comp), box
    try:
        return core.recheck_grades(NOW), patches
    finally:
        core.sb, core.SB_ON, core.espn_match, core.box_stats = old


def _row(side, result, name="Ryan Rollins"):
    return {"pick_key": f"{name}|{side}", "market": "Assists", "selection": name,
            "side": side, "point": 4.5, "result": result, "actual": 4}


def _box(assists):
    return lambda *a: {core.pkey("Ryan Rollins"): {"assists": assists, "minutes": "30", "__played": "1"}}


def test_corrected_stat_flips_both_sides_in_both_tables():
    got, patches = _recheck(_box("5"), [_row("Over", "loss"), _row("Under", "win")])
    assert got == (1, 2)
    assert {(t, k, j["result"], j["actual"]) for t, k, j in patches} == {
        (t, f"eq.Ryan Rollins|{s}", r, 5.0) for t in ("props_picks", "props_outcomes")
        for s, r in (("Over", "win"), ("Under", "loss"))}


def test_unchanged_or_missing_stats_write_nothing():
    assert _recheck(_box("4"), [_row("Over", "loss")]) == ((1, 0), [])
    assert _recheck(_box("5"), [_row("Over", "loss", "Someone Else")]) == ((1, 0), [])


def test_failed_box_score_changes_nothing():
    def down(*a):
        core._ESPN_FAILS[0] += 1
        return {}
    assert _recheck(down, [_row("Over", "loss")]) == ((0, 0), [])
