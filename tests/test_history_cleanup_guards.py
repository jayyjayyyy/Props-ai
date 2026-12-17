"""Dec 17 2026 cleanup guards: the history loader stays off unless
switched on, and the shadow trainer never swaps a trained model for an
empty fit once the raw history rows live outside the database."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import history_warehouse as hw
import shadow_trainer as st
from test_shadow_trainer import _FakeDB, _games, _marker, _players


def test_warehouse_off_by_default_and_only_on_when_asked():
    assert not hw.warehouse_enabled({})
    assert not hw.warehouse_enabled({"HISTORY_WAREHOUSE": "off"})
    assert not hw.warehouse_enabled({"HISTORY_WAREHOUSE": "0"})
    for v in ("on", "ON", "1", "true", "yes"):
        assert hw.warehouse_enabled({"HISTORY_WAREHOUSE": v})


def test_run_from_pull_skips_without_touching_supabase():
    old = os.environ.pop("HISTORY_WAREHOUSE", None)
    logs = []

    class _Core:
        def __getattr__(self, name):
            raise AssertionError("core touched while off: " + name)
    try:
        assert hw.run_from_pull(_Core(), log=logs.append) == []
    finally:
        if old is not None:
            os.environ["HISTORY_WAREHOUSE"] = old
    assert any("off" in line for line in logs)


def test_refit_on_empty_tables_keeps_trained_params():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc)
    db = _FakeDB(_marker(), _games(60, 2024) + _games(60, 2025),
                 _players(30, 2024) + _players(30, 2025), [])
    st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    trained = json.loads(db.settings[st.STATE_KEY])["params"]["NBA"]
    assert trained["team"] and trained["player"]
    # Rows archived and deleted; a new season lands in the marker, so
    # the fingerprint changes and a refit runs against empty tables.
    marker = _marker()
    marker["done"].append("NBA:2024")
    marker["reports"]["NBA:2024"] = {"training_grade": True}
    db.settings["history_warehouse_v1"] = json.dumps(marker)
    db.games, db.players = [], []
    out = st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    assert out["retrained"] == []
    after = json.loads(db.settings[st.STATE_KEY])["params"]["NBA"]
    assert after == trained


def test_refit_with_games_only_keeps_trained_player_model():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc)
    db = _FakeDB(_marker(), _games(60, 2024) + _games(60, 2025),
                 _players(30, 2024) + _players(30, 2025), [])
    st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    trained = json.loads(db.settings[st.STATE_KEY])["params"]["NBA"]
    marker = _marker()
    marker["done"].append("NBA:2024")
    marker["reports"]["NBA:2024"] = {"training_grade": True}
    db.settings["history_warehouse_v1"] = json.dumps(marker)
    db.games = _games(60, 2023) + _games(60, 2024) + _games(60, 2025)
    db.players = []   # player history archived, game results kept
    st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    after = json.loads(db.settings[st.STATE_KEY])["params"]["NBA"]
    assert after["player"] == trained["player"]
    assert after["team"]


def test_learned_seasons_never_shrink():
    state = {"seasons": {"NFL": [2025]},
             "history_metrics": {"NFL": {"seasons": [2023, 2024, 2025]}}}
    assert st.learned_seasons("NFL", {"NFL": [2025]}, state) == \
        [2023, 2024, 2025]
    assert st.learned_seasons("NBA", {"NBA": [2026]}, state) == [2026]
    assert st.learned_seasons("MLB", {}, state) == []


def test_marker_losing_seasons_does_not_refit_smaller():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc)
    db = _FakeDB(_marker(), _games(60, 2024) + _games(60, 2025),
                 _players(30, 2024) + _players(30, 2025), [])
    st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    before = json.loads(db.settings[st.STATE_KEY])
    marker = _marker()
    marker["done"] = ["NBA:2026"]          # marker now lists less
    db.settings["history_warehouse_v1"] = json.dumps(marker)
    out = st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    after = json.loads(db.settings[st.STATE_KEY])
    assert out["retrained"] == []
    assert after["params"] == before["params"]
    assert after["seasons"]["NBA"] == [2025, 2026]
