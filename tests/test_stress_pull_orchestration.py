"""Stress round 9: pull orchestration partial failure, heartbeat, alerts
digest, opening/closing snapshot dedupe, grading batch partial,
settings race."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import core  # noqa: E402
import pull  # noqa: E402

NOW = datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc)


def test_ledger_prune_future_invalid_and_cap_newest():
    led = {
        "a|PLAY|2999-01-01T00:00:00+00:00": {"state": "pending", "row": {}},
        "b|PLAY|junk": {"state": "pending", "row": {}},
        "c|PLAY|2026-12-16T19:00:00+00:00": {"state": "sent"},
        "d|PLAY|2026-12-10T19:00:00+00:00": {"state": "sent"},
    }
    assert set(pull._prune_ledger(led, now=NOW)) == {"c|PLAY|2026-12-16T19:00:00+00:00"}
    big = {f"k{i}|PLAY|{(NOW - timedelta(minutes=i)).isoformat()}": {"state": "sent"}
           for i in range(pull.ALERT_LEDGER_MAX + 50)}
    kept = pull._prune_ledger(big, now=NOW)
    assert len(kept) == pull.ALERT_LEDGER_MAX
    assert any(k.startswith("k0|") for k in kept)  # newest kept, not insertion tail


def test_send_alerts_each_malformed_rows():
    sent = []
    rows = [None, "junk",
            {"verdict": "PLAY", "prob": float("nan"), "pick": "Over 20.5",
             "player/team": "P", "market": "Points", "ev": 5, "book": "FD",
             "best odds": -110, "game": "A @ H"},
            {"verdict": "HIGH", "prob": "x"}]
    prefs = {"mode": "each", "level": "high", "min_prob": 0}
    n, marked = pull.send_alerts(rows, [( {"x": 1}, rows[2])], prefs,
                                 lambda *a, **k: sent.append(a) or True,
                                 sent_rows=[])
    assert n >= 1 and marked  # no crash on NaN prob / missing fields


def test_heartbeat_corrupt_future_not_healthy():
    orig = core.setting
    try:
        for raw in ("junk", "2999-01-01T00:00:00+00:00"):
            core.setting = lambda k, raw=raw: raw
            assert pull._heartbeat_gap() == float("inf")
        core.setting = lambda k: (datetime.now(timezone.utc)
                                  - timedelta(minutes=10)).isoformat()
        assert 9 < pull._heartbeat_gap() < 11
    finally:
        core.setting = orig


def test_snapshot_dedupe_kalshi_and_hist_failure():
    orig_sb, orig_on = core.sb, core.SB_ON
    core.SB_ON = True
    posts = []
    hist = [{"event_id": "e1", "market": "Points", "selection": "Kalshi|P",
             "side": "Over", "point": 20.5, "fair_prob": 0.55,
             "taken_at": datetime.now(timezone.utc).isoformat()}]
    def fake(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return hist
        posts.append(json)
        return []
    core.sb = fake
    row = {"event_id": "e1", "sport": "NBA", "market": "Points",
           "selection": "P", "side": "Over", "point": 20.5, "prob": 55,
           "price": -110, "book": "FD", "books": 3,
           "kalshi": {"ask": 0.55, "ask_cents": 55, "depth": 10}}
    try:
        out = core.line_moves([dict(row), {**row, "price": -105}])
        saved = [r for batch in posts for r in batch]
        # Main row once (price variant deduped); unchanged Kalshi ask skipped.
        assert len(saved) == 1 and saved[0]["selection"] == "P", saved
        assert out["error"] is None
        # History read failure: no blind duplicate save, error surfaced.
        posts.clear()
        def boom(method, table, params=None, json=None, prefer=None):
            if method == "GET":
                raise RuntimeError("db down")
            posts.append(json)
            return []
        core.sb = boom
        out = core.line_moves([dict(row)])
        assert posts == [] and out["error"] and out["saved"] == 0
    finally:
        core.sb, core.SB_ON = orig_sb, orig_on


def test_grading_batch_malformed_partial():
    orig_sb, orig_on = core.sb, core.SB_ON
    core.SB_ON = True
    patches = []
    def fake(method, table, params=None, json=None, prefer=None):
        if table == "props_bets" and method == "GET":
            return [None, {"id": 1, "pick_key": "k"}, {"id": 1, "pick_key": "k"},
                    {"pick_key": "x"}, {"id": 2, "pick_key": "j"}]
        if table == "props_picks" and method == "GET":
            return [{"pick_key": "k", "result": "win"},
                    {"pick_key": "j", "result": "banana"}, None]
        if method == "PATCH":
            patches.append((table, params, json))
            return []
        return []
    core.sb = fake
    try:
        assert core.grade_bets() == 1  # dup id once, junk result not copied
        assert len(patches) == 1
    finally:
        core.sb, core.SB_ON = orig_sb, orig_on


def test_grade_boards_malformed_rows_no_batch_crash():
    orig_sb, orig_on, orig_match = core.sb, core.SB_ON, core.espn_match
    core.SB_ON = True
    comp = {"status": {"type": {"completed": True}},
            "competitors": [
                {"team": {"displayName": "A"}, "homeAway": "away", "score": "100"},
                {"team": {"displayName": "H"}, "homeAway": "home", "score": "90"}]}
    core.espn_match = lambda *a: ({"id": "x"}, comp)
    boards = [None, {"sport": "NBA"},  # malformed: skipped
              {"event_id": "e1", "sport": "NBA", "home_team": "H",
               "away_team": "A", "commence_time": "2026-12-15T00:00:00+00:00",
               "pulled_at": "2026-12-14T00:00:00+00:00",
               "rows": [None, {"market": "Game Total", "selection": "A @ H",
                               "side": "Over", "point": 180.5, "prob": 55,
                               "price": "junk", "model": "junk", "sim": []}]}]
    saved = []
    def fake(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return boards
        saved.append((table, json))
        return []
    core.sb = fake
    try:
        games, n = core.grade_boards()
        assert games == 1 and n == 1
        out = [j for t, j in saved if t == "props_outcomes"][0]
        assert out[0]["result"] == "win" and out[0]["price"] is None
    finally:
        core.sb, core.SB_ON, core.espn_match = orig_sb, orig_on, orig_match


def test_settings_race_local_save_survives_bulk_read():
    orig_sb, orig_on = core.sb, core.SB_ON
    core.SB_ON = True
    core._SETTINGS.update({"t": 0.0, "v": {}, "local": {}})
    def fake(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            # Save lands while bulk read in flight; read returns stale.
            core._SETTINGS["local"]["ui_prefs"] = "new"
            core._SETTINGS["gen"] += 1
            return [{"key": "ui_prefs", "value": "old"}]
        return []
    core.sb = fake
    try:
        assert core.setting("ui_prefs") == "new"
        # Failed bulk read does not stamp the cache fresh.
        core._SETTINGS["t"] = 0.0
        def boom(*a, **k):
            raise RuntimeError("down")
        core.sb = boom
        core.setting("ui_prefs")
        assert core._SETTINGS["t"] == 0.0
    finally:
        core.sb, core.SB_ON = orig_sb, orig_on


def test_pull_env_sanitized():
    assert pull._env_int("NOPE_X", 240, 30, 1440) == 240
    os.environ["NOPE_X"] = "-5"
    try:
        assert pull._env_int("NOPE_X", 240, 30, 1440) == 30
        os.environ["NOPE_X"] = "1e99"
        assert pull._env_int("NOPE_X", 240, 30, 1440) == 1440  # clamped
    finally:
        del os.environ["NOPE_X"]


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
