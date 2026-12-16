"""Saved boards are read a few at a time, so a big NBA night can't run
past the database's 8-second limit in one request."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402

START = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat()


def _board(eid):
    return {"event_id": eid, "sport": "NBA", "home_team": "New York Knicks", "away_team": "Boston Celtics",
            "commence_time": START, "pulled_at": START, "rows": [{"selection": eid}],
            "ctx": {"ctx": {}, "inj": [], "markets": ["Points"]}}


def _run(n, bad=(), heavy_chunks=False, strict=False):
    ids = [f"e{i}" for i in range(n)]
    reads = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        assert method == "GET" and table == "props_board"
        if params["select"] == "event_id":
            return [{"event_id": e} for e in ids]
        want = params["event_id"][len("in.("):-1].split(",")
        reads.append(want)
        if (heavy_chunks and len(want) > 1) or any(e in bad for e in want):
            raise RuntimeError("Supabase GET props_board HTTP 500")
        return [_board(e) for e in want]

    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        return core.load_boards("NBA", ids, strict=strict), reads
    finally:
        core.sb, core.SB_ON = old


def test_eleven_boards_load_in_small_reads():
    out, reads = _run(11)
    assert sorted(out) == sorted(f"e{i}" for i in range(11))
    assert max(len(r) for r in reads) <= core.BOARD_LOAD_CHUNK
    assert out["e3"]["rows"] == [{"selection": "e3"}]
    assert out["e3"]["markets"] == ("Points",)


def test_a_failed_chunk_is_retried_one_board_at_a_time():
    out, reads = _run(5, heavy_chunks=True)
    assert sorted(out) == ["e0", "e1", "e2", "e3", "e4"]
    assert ["e0"] in reads and ["e4"] in reads


def test_one_unreadable_board_doesnt_sink_the_others():
    out, _ = _run(6, bad={"e2"})
    assert "e2" not in out and len(out) == 5


def test_strict_raises_if_any_board_cant_be_read():
    try:
        _run(6, bad={"e2"}, strict=True)
    except RuntimeError:
        return
    raise AssertionError("strict load should raise so the pull doesn't re-buy saved boards")


def test_listing_failure_still_raises_when_strict():
    def boom(*a, **k):
        raise RuntimeError("down")
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = boom, True
    try:
        assert core.load_boards("NBA") == {}
        try:
            core.load_boards("NBA", strict=True)
        except RuntimeError:
            return
        raise AssertionError("expected a raise")
    finally:
        core.sb, core.SB_ON = old
