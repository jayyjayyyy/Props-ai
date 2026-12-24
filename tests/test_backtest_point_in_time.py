"""Point-in-time backtests must prove every scored row was captured pregame."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import backtest


def _row(key, pulled, commence):
    return {
        "pick_key": key,
        "result": "win",
        "board_pulled_at": pulled,
        "commence_time": commence,
        "prob": 60.0,
        "price": -110,
    }


def test_point_in_time_excludes_missing_and_malformed_timestamps():
    start = datetime(2026, 12, 24, 19, tzinfo=timezone.utc)
    good = _row("good", (start - timedelta(hours=1)).isoformat(), start.isoformat())
    rows = [
        good,
        _row("missing-pull", None, start.isoformat()),
        _row("bad-pull", "not-a-timestamp", start.isoformat()),
        _row("missing-start", (start - timedelta(hours=1)).isoformat(), None),
        _row("bad-start", (start - timedelta(hours=1)).isoformat(), "not-a-timestamp"),
        _row("post-tip", (start + timedelta(seconds=1)).isoformat(), start.isoformat()),
        _row("at-tip", start.isoformat(), start.isoformat()),
    ]
    usable, stats = backtest.point_in_time(rows)
    assert [row["pick_key"] for row in usable] == ["good"]
    assert stats["rows"] == 1
    assert stats["leaked_excluded"] == 2
    assert stats["unstamped"] == stats["unverifiable_excluded"] == 4


def test_point_in_time_accepts_equivalent_timezone_offsets():
    start = datetime(2026, 12, 24, 19, tzinfo=timezone.utc)
    local = start.astimezone(timezone(timedelta(hours=-5)))
    row = _row("offset-pre-tip", (local - timedelta(minutes=30)).isoformat(),
               start.isoformat())
    usable, stats = backtest.point_in_time([row])
    assert [item["pick_key"] for item in usable] == ["offset-pre-tip"]
    assert stats["leaked_excluded"] == stats["unstamped"] == 0

def test_report_labels_missing_or_malformed_timing_as_unverifiable():
    lines = backtest.report_lines({
        "point_in_time": {
            "rows": 1,
            "leaked_excluded": 2,
            "unstamped": 4,
            "unverifiable_excluded": 4,
        },
        "pooled": {},
    })
    assert "4 unverifiable pregame timestamps" in lines[0]
    assert "without pull timestamp" not in lines[0]
