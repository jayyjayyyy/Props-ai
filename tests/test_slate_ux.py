"""Focused regression guards for the Tonight slate overview and responsive polish."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def test_tonight_slate_overview_uses_real_slate_and_cached_board_counts():
    app = _src("app.py")
    header = app[app.index("def tonight_slate_header"):app.index("def tonight_tab")]
    assert "len(games)" in header
    assert "boards.get(g.get(\"id\"))" in header
    assert "pulled" in header
    assert "_esc(date_label.upper())" in header
    assert "_esc(sport_label)" in header
    assert "every priced prop" in header


def test_tonight_overview_is_rendered_after_rejudge_before_ranked_picks():
    app = _src("app.py")
    tonight = app[app.index("def tonight_tab"):app.index("\ndef toggle_leg")]
    assert tonight.index("boards[g[\"id\"]] = rejudge") < tonight.index(
        "tonight_slate_header(sport, day, games, boards)")
    assert tonight.index("tonight_slate_header(sport, day, games, boards)") < tonight.index(
        "tonight_digest(boards")
    assert "best_tonight(sport, games, boards" in tonight


def test_live_center_status_filters_have_compact_touch_layout():
    css = _src("app_style.py")
    assert '[class*="st-key-live_status_"]' in css
    assert "flex-wrap:nowrap" in css
    assert "min-height:40px" in css
    assert "@media (max-width:639.98px)" in css


def test_slate_redesign_has_phone_layout_accessibility_and_reduced_motion():
    css = _src("app_style.py")
    shell = css[css.index("Slate UX v2"):css.index("</style>", css.index("Slate UX v2"))]
    assert ".bb-slate-hero" in shell
    assert "@media (max-width: 639.98px)" in shell
    assert "prefers-reduced-motion: reduce" in shell
    assert "font-variant-numeric:tabular-nums" in shell
    assert "min-width:0" in shell
