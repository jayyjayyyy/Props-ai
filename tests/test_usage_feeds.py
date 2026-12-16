"""Accuracy-data feeds: officials, NFL red-zone/pressure, NBA rotation.

Context/display only — these tests pin that nothing here returns a scale
or probability, stale snapshots are suppressed, and garbage input is safe.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import usage_feeds as uf


def test_officials_parse_and_text():
    summary = {"gameInfo": {"officials": [
        {"displayName": "Scott Foster", "position": {"displayName": "Referee"}},
        {"displayName": "Tony Brothers", "position": {"displayName": "Crew Chief"}},
        {"displayName": "Scott Foster"},  # duplicate dropped
        {"position": {"displayName": "Umpire"}},  # nameless dropped
        "garbage",
    ]}}
    crew = uf.parse_officials(summary)
    assert [o["name"] for o in crew] == ["Scott Foster", "Tony Brothers"]
    assert "Scott Foster + 1 more" in uf.officials_text(crew, "NBA")
    assert uf.parse_officials({}) == [] and uf.parse_officials(None) == []
    assert uf.officials_text([]) == "" and uf.officials_text(None) == ""


def test_rotation_context():
    assert uf.rotation_context([30, 32]) is None
    assert uf.rotation_context(None) is None
    locked = uf.rotation_context([34, 35, 33, 36, 34, 35, 33, 34])
    assert locked["label"] == "locked-in starter minutes" and not locked["volatile"]
    shaky = uf.rotation_context([12, 14, 18, 38, 36, 40, 35, 34])
    assert shaky["volatile"] and shaky["dipping"]
    assert "unstable" in shaky["detail"]


def _play(**kw):
    base = {"season_type": "REG", "week": 10, "posteam": "KC", "defteam": "BUF",
            "yardline_100": 50, "play_type": "pass", "pass_attempt": 0,
            "rush_attempt": 0, "receiver_player_id": "", "rusher_player_id": "",
            "qb_dropback": 0, "sack": 0, "qb_hit": 0, "two_point_attempt": 0}
    base.update(kw)
    return base


def test_aggregate_pbp_redzone_and_pressure():
    rows = []
    # KC red-zone: Kelce 3 targets, Pacheco 1 carry; one 2pt try ignored.
    for wk in (8, 9, 10):
        rows.append(_play(week=wk, yardline_100=12, pass_attempt=1,
                          receiver_player_id="id-kelce"))
    rows.append(_play(week=10, yardline_100=5, play_type="run", rush_attempt=1,
                      rusher_player_id="id-pacheco"))
    rows.append(_play(week=10, yardline_100=2, pass_attempt=1, two_point_attempt=1,
                      receiver_player_id="id-kelce"))
    rows.append(_play(week=10, yardline_100=40, pass_attempt=1,
                      receiver_player_id="id-kelce"))  # outside RZ
    # Pressure: 4 KC dropbacks, 1 sack + 1 hit vs BUF.
    for i in range(4):
        rows.append(_play(week=10, qb_dropback=1, sack=1 if i == 0 else 0,
                          qb_hit=1 if i == 1 else 0))
    snap = uf.aggregate_pbp(rows, {"id-kelce": "Travis Kelce",
                                   "id-pacheco": "Isiah Pacheco"})
    kelce = snap["players"]["travis kelce"]
    assert kelce["rz_tgt"] == 3 and kelce["share"] == 0.75
    assert "75% of KC red-zone looks" in uf.redzone_detail(snap, "Travis Kelce")
    assert uf.redzone_detail(snap, "Nobody Here") == ""
    assert snap["teams"]["BUF"]["pressure_generated"] == 0.5
    assert snap["teams"]["KC"]["pressure_allowed"] == 0.5
    detail = uf.pressure_detail(snap, "KC", "BUF")
    assert "50%" in detail and "proxy" in detail
    assert uf.pressure_detail(snap, "KC", "ZZZ") != ""  # own side still shows
    assert uf.pressure_detail({}, "KC", "BUF") == ""


def test_snapshot_freshness_suppresses_stale():
    now = time.time()
    snap = {"players": {"x": {}}, "at_ts": now - 3600}
    assert uf.snapshot_fresh(snap, now)
    snap["at_ts"] = now - 48 * 3600
    assert not uf.snapshot_fresh(snap, now)
    assert not uf.snapshot_fresh({}, now)
    assert not uf.snapshot_fresh(None, now)
    assert not uf.snapshot_fresh({"players": {"x": {}}}, now)  # no stamp


def test_wiring_is_context_only():
    root = os.path.join(os.path.dirname(__file__), "..")
    model_src = open(os.path.join(root, "model.py")).read()
    for key in ('"key": "rotation"', '"key": "redzone"', '"key": "pressure"'):
        i = model_src.index(key)
        assert '"prob": None' in model_src[i:i + 200], key
    core_src = open(os.path.join(root, "core.py")).read()
    assert "_meta_officials" in core_src and "summary_context" in core_src
    pull_src = open(os.path.join(root, "jobs", "pull.py")).read()
    assert "refresh_snapshot" in pull_src


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all usage_feeds tests passed")
