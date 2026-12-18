"""Tonight-readiness isolation guards (Dec 16, 2026): the history
warehouse + shadow trainer must not distort live picks, bloat the
app's settings read, or overrun the scheduled pull."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402
import history_warehouse as hw  # noqa: E402
import model  # noqa: E402
import shadow_trainer as st  # noqa: E402


def test_big_blobs_excluded_from_bulk_settings_read():
    # Fitted shadow params are ~200KB+ per league; the once-a-minute
    # bulk settings read must never drag them (or the warehouse
    # marker) into every app session. The small status keys the
    # banner reads stay in bulk.
    assert "shadow_trainer_v1" in core.BIG_SETTING_KEYS
    assert "history_warehouse_v1" in core.BIG_SETTING_KEYS
    assert "shadow_trainer" not in core.BIG_SETTING_KEYS
    assert "history_warehouse" not in core.BIG_SETTING_KEYS


def test_stored_log_excludes_history_rows():
    seen = {}

    def fake_sb(method, table, params=None, **kw):
        seen.update(params or {})
        return []

    old_sb, old_on = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        assert model._stored_log("basketball/nba", "123") == []
    finally:
        core.sb, core.SB_ON = old_sb, old_on
    assert seen.get("source") == "not.like.history*"


def test_warehouse_stops_after_three_consecutive_failures():
    saves = []

    def fetch_boom(url):
        raise RuntimeError("cdn down")

    done = hw.maybe_run(lambda k: None, lambda k, v: saves.append(k),
                        lambda *a: None, budget_s=60,
                        log=lambda *a: None,
                        fetch_text_fn=fetch_boom,
                        fetch_json_fn=fetch_boom)
    assert done == []
    # 3 failed units x 2 saves (marker + status), not one per unit.
    assert len(saves) == 6, saves


def test_shadow_refit_defers_when_load_eats_budget():
    marker = {"done": ["NBA:2026"],
              "reports": {"NBA:2026": {"training_grade": True}}}

    def get_setting(key):
        return json.dumps(marker) if key == hw.MARKER_KEY else None

    def sb(method, table, params=None, **kw):
        return []  # load returns nothing; clock below is past deadline

    ticks = iter([0.0, 0.0, 0.0, 9999.0, 9999.0, 9999.0, 9999.0])
    summary = st.maybe_run(get_setting, lambda k, v: None, sb,
                           budget_s=10, clock=lambda: next(ticks, 9999.0),
                           log=lambda *a: None)
    assert summary["retrained"] == []
    assert summary["skipped"] is None


def test_pull_elapsed_guard_present():
    src = open(os.path.join(os.path.dirname(__file__), "..",
                            "jobs", "pull.py")).read()
    assert "_pull_started = time.monotonic()" in src
    assert "time.monotonic() - _pull_started > 600" in src
    assert "time.monotonic() - _pull_started > 840" in src
    # Warehouse/shadow still run after boards/alerts/grading/CLV.
    assert src.index("# 4. Grading.") < src.index("# 7. Historical")
    assert src.index("# 7. Historical") < src.index("# 8. Shadow")
