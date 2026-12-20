"""Dec 18 2026: the base stylesheet moved from app.py to app_style.py and the
board payload compaction moved from core.py to board_pack.py. Nothing else
changed: core still exposes the same names and app.py injects the same CSS."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app_style
import board_pack
import core

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def test_core_keeps_the_board_pack_names():
    for name in ("pack_board_rows", "unpack_board_rows", "_derived_prices",
                 "_derived_book_probs", "_BOARD_CONST_KEYS", "_BOOK_LINE_KEYS",
                 "_PROFILE_CHECK_KEYS", "_MODEL_CHECK_KEYS"):
        assert getattr(core, name) is getattr(board_pack, name), name
    assert "def pack_board_rows" not in _src("core.py")


def test_pack_round_trip_still_exact():
    rows = [{"game": "A @ B", "time": "7:00", "sport": "NBA", "event_id": "e1", "home": "B",
             "away": "A", "commence": "2026-12-18T00:00:00Z", "selection": "P", "player": "P",
             "side": "Over", "point": 20.5, "price": -110, "prob": 55.0,
             "book_lines": [{"book": "FanDuel", "line": 20.5, "price": -110, "fair": 52.0,
                             "converted": False, "sharp": False}]}]
    stored = core.pack_board_rows([dict(r) for r in rows])
    assert core.unpack_board_rows(stored) == rows


def test_exchange_books_still_skipped_in_derived_prices():
    lines = [{"book": "Kalshi", "line": 1.5, "price": 120}, {"book": "FanDuel", "line": 1.5, "price": -105}]
    assert board_pack._derived_prices(lines, 1.5) == {"FanDuel": -105}


def test_app_injects_the_moved_stylesheet_once():
    app = _src("app.py")
    assert app.count('st.markdown("<style>" + FONTS + app_style.BASE_CSS, unsafe_allow_html=True)') == 1
    assert app_style.BASE_CSS.rstrip().endswith("</style>")
    assert "--night: #0B0D11" in app_style.BASE_CSS and "--night: #0B0D11" not in app
    assert "@font-face" in app_style.FONTS
    # Both new modules are reloaded when they change on disk, like the others.
    assert '"board_pack"' in app and '"app_style"' in app


def test_changed_helper_reloads_core_so_moved_names_rebind():
    # core imports pack_board_rows etc. out of board_pack; a board_pack-only update must
    # make app.py reload core, or core keeps the old function bodies in a warm process.
    app = _src("app.py")
    start = app.index('freshen.freshen(("logutil"')
    line = app[start:app.index("from logutil import redact", start)]
    assert '"board_pack"' in line and "changed_only=True" in line and "core.LOADED_AT = 0" in line


def test_freshen_changed_only_ignores_first_sighting():
    import importlib
    import shutil
    import tempfile
    import time
    import freshen
    tmp = tempfile.mkdtemp()
    mod_file = os.path.join(tmp, "fresh_probe_mod.py")
    with open(mod_file, "w") as fh:
        fh.write("X = 1\n")
    sys.path.insert(0, tmp)
    try:
        importlib.import_module("fresh_probe_mod")
        assert freshen.freshen(("fresh_probe_mod",), changed_only=True) is False  # first sighting
        assert freshen.freshen(("fresh_probe_mod",), changed_only=True) is False  # unchanged
        with open(mod_file, "w") as fh:
            fh.write("X = 2\n")
        later = time.time() + 5
        os.utime(mod_file, (later, later))
        importlib.invalidate_caches()
        assert freshen.freshen(("fresh_probe_mod",), changed_only=True) is True
        assert sys.modules["fresh_probe_mod"].X == 2
    finally:
        sys.modules.pop("fresh_probe_mod", None)
        sys.path.remove(tmp)
        shutil.rmtree(tmp, ignore_errors=True)
