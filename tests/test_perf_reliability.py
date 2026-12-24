"""Performance + reliability: settings payload split, save-in-place
cache, CLV snapshot memo, session-memo wiring, streamlit-free imports.
Run: python tests/test_perf_reliability.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402


def _fake_sb(store, calls):
    def sb(method, table, params=None, json=None, prefer=None):
        calls.append((method, table, dict(params or {})))
        params = params or {}
        if method == "GET":
            key = params.get("key", "")
            if key.startswith("eq."):
                name = key[3:]
                return [{"value": store[name]}] if name in store else []
            if key.startswith("not.in.("):
                excluded = set(key[len("not.in.("):-1].split(","))
                return [{"key": k, "value": v} for k, v in store.items()
                        if k not in excluded]
            return [{"key": k, "value": v} for k, v in store.items()]
        if method == "POST":
            for row in json or []:
                store[row["key"]] = row["value"]
            return None
        if method == "DELETE":
            store.pop(params.get("key", "")[3:], None)
            return None
        raise AssertionError(method)
    return sb


def _with_fake_sb(store):
    calls = []
    old_sb, old_on = core.sb, core.SB_ON
    core.sb, core.SB_ON = _fake_sb(store, calls), True
    core._SETTINGS.update({"t": 0.0, "v": {}})
    core._BIG_SETTINGS.clear()
    return calls, (old_sb, old_on)


def _restore(old):
    core.sb, core.SB_ON = old
    core._SETTINGS.update({"t": 0.0, "v": {}})
    core._BIG_SETTINGS.clear()


def test_bulk_settings_read_excludes_big_snapshots():
    store = {"ui_prefs": "{}", "moneypuck_lines_2026": "x" * 5000,
             "nfl_usage_snapshot_v1": "y" * 5000, "sim_cal_v1": "{}"}
    calls, old = _with_fake_sb(store)
    try:
        assert core.setting("ui_prefs") == "{}"
        bulk = [c for c in calls if c[0] == "GET"]
        assert len(bulk) == 1 and "not.in.(" in bulk[0][2]["key"]
        for big in core.BIG_SETTING_KEYS:
            assert big in bulk[0][2]["key"], big
        assert "moneypuck_lines_2026" not in core._SETTINGS["v"]
        # Big key fetched per key, then cached (no second read).
        assert core.setting("moneypuck_lines_2026") == "x" * 5000
        n = len(calls)
        assert core.setting("moneypuck_lines_2026") == "x" * 5000
        assert len(calls) == n
        # setting_fresh bypasses the big-key cache.
        store["moneypuck_lines_2026"] = "new"
        assert core.setting_fresh("moneypuck_lines_2026") == "new"
    finally:
        _restore(old)


def test_save_setting_updates_cache_without_full_reread():
    store = {"ui_prefs": "{}"}
    calls, old = _with_fake_sb(store)
    try:
        assert core.setting("ui_prefs") == "{}"
        core.save_setting("ui_prefs", '{"sport":"NHL"}')
        n_gets = len([c for c in calls if c[0] == "GET"])
        assert core.setting("ui_prefs") == '{"sport":"NHL"}'
        assert len([c for c in calls if c[0] == "GET"]) == n_gets, \
            "save forced a full settings re-read"
        core.clear_setting("ui_prefs")
        assert core.setting("ui_prefs") is None
        assert len([c for c in calls if c[0] == "GET"]) == n_gets
    finally:
        _restore(old)


def test_save_setting_writes_even_when_local_cache_matches():
    # A different app instance may have changed the remote value after
    # this process loaded it. The local cache must never veto an explicit
    # save based on stale data.
    store = {"ui_prefs": '{"sport":"NBA"}'}
    calls, old = _with_fake_sb(store)
    try:
        assert core.setting("ui_prefs") == '{"sport":"NBA"}'
        store["ui_prefs"] = '{"sport":"NFL"}'  # simulate another worker/device
        core.save_setting("ui_prefs", '{"sport":"NBA"}')
        posts = [c for c in calls if c[0] == "POST" and c[1] == "props_settings"]
        assert len(posts) == 1
        assert store["ui_prefs"] == '{"sport":"NBA"}'
        assert core.setting("ui_prefs") == '{"sport":"NBA"}'
    finally:
        _restore(old)


def test_clv_snapshots_memoized_and_failure_not_cached():
    calls = []
    old_paged = core._paged_snapshots
    core._SNAP_MEMO.clear()
    try:
        def ok(params, cap=20000, strict=False):
            calls.append(params)
            return [{"event_id": "e1", "market": "Points",
                     "selection": "A", "side": "Over", "point": 1.5,
                     "fair_prob": 0.6, "taken_at": "2026-12-15T00:00:00Z"}]
        core._paged_snapshots = ok
        a = core._clv_snapshots(["e1"], "fair")
        b = core._clv_snapshots(["e1"], "fair")
        assert a is b and len(calls) == 1
        core._clv_snapshots(["e1"], "kalshi")
        assert len(calls) == 2
        assert calls[1].get("best_book") == "eq.Kalshi"

        def boom(params, cap=20000, strict=False):
            calls.append(params)
            raise RuntimeError("db down")
        core._paged_snapshots = boom
        for _ in range(2):
            try:
                core._clv_snapshots(["e2"], "fair")
                raise AssertionError("should raise")
            except RuntimeError:
                pass
        assert len(calls) == 4, "failed fetch was cached"
    finally:
        core._paged_snapshots = old_paged
        core._SNAP_MEMO.clear()


def test_clv_uses_memoized_snapshots():
    done = [{"event_id": "e1", "market": "Points", "selection": "A",
             "side": "Over", "point": 1.5, "price": -110,
             "commence_time": "2026-12-15T01:00:00Z"}]
    calls = []
    old_paged = core._paged_snapshots
    core._SNAP_MEMO.clear()
    try:
        def ok(params, cap=20000, strict=False):
            calls.append(params)
            return [{"event_id": "e1", "market": "Points",
                     "selection": "A", "side": "Over", "point": 1.5,
                     "fair_prob": 0.6, "taken_at": "2026-12-15T00:30:00Z",
                     "best_price": 55, "best_book": "Kalshi"}]
        core._paged_snapshots = ok
        r1 = core.closing_line_value(done)
        r2 = core.closing_line_value(done)
        assert r1 == r2 and r1["n"] == 1
        assert len(calls) == 1, "second CLV read re-downloaded snapshots"
    finally:
        core._paged_snapshots = old_paged
        core._SNAP_MEMO.clear()


def test_app_session_memo_wiring():
    src = open(os.path.join(ROOT, "app.py")).read()
    for needle in ("def _session_memo(", "def _memo_clear(",
                   '_session_memo(("boards", sport, scope), 90, fetch)',
                   '_session_memo("record_picks", 120',
                   '_session_memo("cached_bets", 120',
                   '_session_memo("cached_tickets", 120',
                   '_session_memo("cached_watchlist", 60',
                   '"ticket_leg_results"',
                   "boards_cached.clear = _boards_clear",
                   # full cache reset must drop the session memo too
                   "st.cache_data.clear()\n    _memo_clear()",
                   # engine helpers freshened before core reloads
                   '"signals", "usage_feeds"'):
        assert needle in src, needle


def test_ui_helpers_import_without_streamlit():
    # In CI streamlit is installed; locally it may not be. Either way
    # the pure helpers must work.
    import ui_auth
    import ui_panels
    assert ui_panels.effective_verdict(
        {"verdict": "PLAY",
         "profile_checks": [{"status": "fail", "blocks": True}]}) == "NO"
    tok = ui_auth.make_token(b"k" * 32, 1_800_000_000)
    assert ui_auth.token_ok(tok, b"k" * 32, 1_800_000_100)


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("perf/reliability tests passed")
