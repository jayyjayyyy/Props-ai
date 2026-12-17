"""Aggressive memory pass after PR #101 still OOM'd on Streamlit Cloud.

Entry-count caps did not bound bytes (320 season logs / 192 odds
payloads are hundreds of MB as live dicts), pandas cost ~77MB RSS at
startup for tabs Tonight never opens, and Tonight loaded every
upcoming board instead of tonight's games.

Run: python tests/test_memory_aggressive.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402


def _log(pid):
    return [{"id": str(pid * 1000 + g), "date": "2026-12-01",
             "stats": {f"stat{i}": str(i + g) for i in range(20)},
             "nums": {f"stat{i}": float(i + g) for i in range(20)}}
            for g in range(100)]


def test_cache_byte_budget_and_compressed_storage():
    calls = []

    @core.cache(3600, max_entries=160, max_bytes=2 * 1024 * 1024)
    def season_log(pid):
        calls.append(pid)
        return _log(pid)

    for pid in range(160):
        season_log(pid)
    stored = sum(v[2] for v in season_log._store.values())
    assert stored <= 2 * 1024 * 1024, stored
    # large payloads are stored compressed, not as live dicts
    assert all(v[1][0] == "z" for v in season_log._store.values())
    # hit still returns an independent copy, no recompute
    v = season_log(159)
    v[0]["id"] = "mutated"
    assert season_log(159)[0]["id"] != "mutated"
    assert calls.count(159) == 1


def test_cache_oversize_value_not_retained():
    @core.cache(3600, max_entries=10, max_bytes=65536)
    def big(x):
        return [os.urandom(200000).hex(), x]  # incompressible

    assert big(1)[1] == 1
    assert len(big._store) == 0


def test_lazy_heavy_imports_and_tonight_scope():
    src = open(os.path.join(ROOT, "app.py")).read()
    head = src.split("st.set_page_config")[0]
    assert "import pandas" not in head
    assert "import numpy" not in head
    assert "import bsim" not in src.split("def _load_bsim")[0]
    assert "def _load_bsim" in src and "def _pd" in src
    # Tonight loads only tonight's game ids, not every upcoming board
    assert 'boards_cached(sport, [g["id"] for g in games])' in src
    assert "limit=20" in src
    core_src = open(os.path.join(ROOT, "core.py")).read()
    assert "from bsim import engine" not in core_src
    assert "max_bytes=" in core_src
    assert "def load_boards(sport, event_ids=None, strict=False, limit=None)" in core_src


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
