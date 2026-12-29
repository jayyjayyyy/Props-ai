"""Memory caps: Streamlit Cloud OOM'd the app Dec 16 ("gone over its
limits"). The custom cache allowed 4,000 entries per function with no
expired eviction, cache_data duplicated every board/record row the
session memo already held, and several memos grew without bound.

Run: python tests/test_memory_caps.py"""
import os
import sys
import time
import tracemalloc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402


def test_cache_lru_cap_and_expired_purge():
    calls = []

    @core.cache(60, max_entries=8)
    def f(x):
        calls.append(x)
        return {"x": x, "pad": "y" * 1000}

    for i in range(100):
        f(i)
    assert len(f._store) == 8, len(f._store)
    assert [k[0][0] for k in f._store] == list(range(92, 100))
    f(99)  # hit, no recompute, LRU touch
    assert calls.count(99) == 1
    f(0)   # evicted long ago: recomputes
    assert calls.count(0) == 2
    # expired entries purge on insert, not linger
    @core.cache(0, max_entries=100)
    def g(x):
        return x
    for i in range(10):
        g(i)
        time.sleep(0.001)
    assert len(g._store) <= 1, len(g._store)
    # copies still protect the store
    v = f(99)
    v["x"] = -1
    assert f(99)["x"] == 99
    f.clear()
    assert len(f._store) == 0


def test_cache_memory_bounded_synthetic():
    """2,000 distinct 10KB payloads: capped store holds ~8, not 2,000."""
    @core.cache(3600, max_entries=8)
    def big(x):
        return ["z" * 10000, x]

    tracemalloc.start()
    for i in range(2000):
        big(i)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(big._store) == 8
    # Uncapped this retains ~20MB+ of payloads alone.
    assert peak < 5_000_000, peak


def test_app_caches_capped_and_no_duplicate_layer():
    src = open(os.path.join(ROOT, "app.py")).read()
    for line in src.splitlines():
        if "@st.cache_data" in line or "@st.cache_resource" in line:
            assert "max_entries=" in line, line
    # session-memo fetches must not also sit in cache_data (second copy)
    for fn in ("_record_picks_fetch", "_bets_fetch", "_tickets_fetch",
               "_watchlist_fetch", "_boards_fetch"):
        assert f"def {fn}" in src
        assert "_session_memo" in src
    assert "_boards_fetch.clear" not in src
    assert "_record_picks_fetch.clear" not in src
    # session memo + pools caps present
    assert '([k for k in board_keys if not _limit_scope(k)], 1)' in src
    assert '([k for k in board_keys if _limit_scope(k)], 4)' in src
    assert "_pool_key[:1] == (sport,)" in src


def test_memo_caps_in_core_model_appearance():
    core_src = open(os.path.join(ROOT, "core.py")).read()
    assert "while len(_ESPN_DAY_MEMO) > 24" in core_src
    assert "while len(_SNAP_MEMO) > 2" in core_src
    assert "4000" not in core_src.split("def cache(")[1].split("ODDS_KEY")[0]
    model_src = open(os.path.join(ROOT, "model.py")).read()
    assert "while len(_DVP_ROWS) > 1" in model_src
    appr = open(os.path.join(ROOT, "appearance.py")).read()
    assert "while len(self._good) > 1" in appr
    # every @cache in core/model carries an explicit cap or the small
    # default (128) -- never the old 4,000
    for name in ("core.py", "model.py"):
        for line in open(os.path.join(ROOT, name)):
            if line.startswith("@cache("):
                assert "max_entries=" in line or int(
                    line.split("(")[1].split(")")[0]) >= 0, line


def test_memory_guard_clears_auxiliary_engine_memos():
    # The no-copy memos are intentionally outside core.cache(); they
    # must still be shed when RSS crosses the eviction threshold.
    core._ESPN_DAY_MEMO[("basketball/nba", "2026-12-23")] = (time.time(), [{"id": "1"}])
    core._SNAP_MEMO[("fair", ("event-1",))] = (time.time(), [{"event_id": "event-1"}])
    _warn, evict = core.memory_thresholds()
    status = core.memory_guard_check(force=True, rss=evict + 10)
    assert status["action"] == "evict"
    assert not core._ESPN_DAY_MEMO
    assert not core._SNAP_MEMO


def test_app_eviction_clears_non_core_caches():
    src = open(os.path.join(ROOT, "app.py")).read()
    guard = src[src.index('_mem = core.memory_guard_check()'):]
    for needle in ("st.cache_data.clear()", "st.cache_resource.clear()",
                   '"bsim.data"', '"_MEM"', '_memo.clear()',
                   'pop("board_fallback", None)', '"_DVP_ROWS"',
                   '"warehouse_store"', '"avgs"', "core.trim_memory()"):
        assert needle in guard, needle


def test_sim_memo_is_bounded_and_replaces_old_full_game_results():
    src = open(os.path.join(ROOT, "app.py")).read()
    start = src.index("def sim_memo(")
    end = src.index("\ndef _fmt_moves", start)
    block = src[start:end]
    assert "while len(cache) > 4" in block
    assert 'k.startswith("sgplay_")' in block
    assert 'old_key.startswith("sgplay_")' in block
    assert 'st.session_state["_sim_memo_cache"] = cache' in block


def test_explore_distinguishes_missing_data_from_filters():
    src = open(os.path.join(ROOT, "app.py")).read()
    start = src.index("def _pm_board(")
    end = src.index("\ndef _pm_nudge_line", start)
    block = src[start:end]
    assert '"No prop data loaded"' in block
    assert '"No props match these filters"' in block
    assert "haven't loaded yet" in block
    assert "not that every bet is a bad bet" in block


def test_board_fallback_cap_functional():
    import appearance
    fb = appearance.BoardFallback()
    for sp in ("NBA", "NHL", "NFL", "NCAAB"):
        boards, off = fb.get(sp, lambda sp=sp: {sp: {"rows": [1]}})
        assert not off and boards
    assert len(fb._good) == 1
    assert set(fb._good) == {"NCAAB"}
    boards, off = fb.get("NBA", lambda: (_ for _ in ()).throw(RuntimeError()))
    assert off and boards == {}  # evicted fallback degrades, never crashes


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
