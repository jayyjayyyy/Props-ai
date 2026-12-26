"""The ESPN prop archive never loses a game it already has."""
import gzip
import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import espn_props as ep


def _g(gid, days, props=2, box=True, error=None):
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%MZ")
    return {"id": gid, "start": start, "home": "H", "away": "A", "props": [["1", "Total Points", 1.5, 1.5, "-110", "-110", start]] * props,
            "box": {"1": ["P", {"points": "2"}]} if box else {}, "error": error}


def test_a_worse_copy_never_replaces_a_saved_game():
    old = _g("a", 1)
    assert ep.merge(None, old) == old
    assert ep.merge(old, _g("a", 1, props=0, box=False, error="Timeout")) == old
    kept = ep.merge(old, _g("a", 1, props=0, box=False))
    assert kept["props"] == old["props"] and kept["box"] == old["box"]
    assert len(ep.merge(old, _g("a", 1, props=4))["props"]) == 4


def test_a_run_keeps_old_games_fills_holes_and_adds_new_ones():
    listed, asked = [_g("old", 30), _g("hole", 5), _g("new", 1)], []
    real = ep.finished_games, ep.one
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "props_NBA.jsonl.gz")
        with gzip.open(path, "wt") as fh:
            for g in (listed[0], _g("hole", 5, props=0, box=False, error="Timeout"), _g("ok", 4)):
                fh.write(json.dumps(g) + "\n")
        ep.finished_games = lambda league, start: [g for g in listed if g["start"][:10] >= start.isoformat()]
        ep.one = lambda league, g: asked.append(g["id"]) or g
        try:
            ep.update(d, "NBA", date(2026, 9, 1))
        finally:
            ep.finished_games, ep.one = real
        got = ep.load(path)
    assert sorted(got) == ["hole", "new", "ok", "old"] and all(g["props"] for g in got.values())
    assert sorted(asked) == ["hole", "new"]      # games already saved are not read again


def test_a_missing_page_is_empty_not_an_error():
    real = ep.get
    ep.get = lambda url, **k: None
    try:
        assert ep.props("NBA", "1") == [] and ep.box("NFL", "1") == {}
    finally:
        ep.get = real
