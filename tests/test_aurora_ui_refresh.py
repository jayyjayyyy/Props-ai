"""Regression checks for the Aurora visual refresh (presentation only)."""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _css():
    with open(os.path.join(ROOT, "app_style.py"), encoding="utf-8") as fh:
        source = fh.read()
    start = source.index("Aurora product refresh")
    return source[start:source.index("</style>", start)]


def test_aurora_refresh_keeps_existing_brand_and_adds_refined_surface_tokens():
    css = _css()
    assert "--bb-bg: #080D17" in css
    assert "--bb-mint: #45E5AC" in css
    assert "--bb-blue: #79A9FF" in css
    assert "radial-gradient(54rem 28rem" in css
    assert "linear-gradient(145deg,rgba(255,255,255,.035),transparent 46%)" in css


def test_navigation_has_distinct_page_view_and_sport_hierarchy():
    css = _css()
    assert ".st-key-nav_views" in css
    assert ".st-key-sport_nav" in css
    assert ".st-key-nav_pages" in css
    assert "overflow-x: auto !important" in css
    assert "rgba(69,229,172,.17)" in css
    assert "min-height: 47px !important" in css


def test_prop_cards_and_research_cards_get_consistent_surfaces():
    css = _css()
    assert "details.pl[open]" in css
    assert "div[data-testid=\"stVerticalBlockBorderWrapper\"]:has(.tk)" in css
    assert ".tiles .tile" in css
    assert "[data-testid=\"stMetric\"]" in css
    assert "[data-testid=\"stDataFrame\"]" in css


def test_responsive_refresh_respects_reduced_motion_and_touch():
    css = _css()
    assert "@media (min-width:1100px)" in css
    assert "@media (max-width:639.98px)" in css
    assert "@media (prefers-reduced-motion:reduce)" in css
    assert "@media (hover:hover) and (pointer:fine)" in css


def test_refresh_is_css_only_and_does_not_change_engine_or_navigation_state():
    app = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert 'st.markdown("<style>" + FONTS + app_style.BASE_CSS' in app
    assert 'key="nav_page"' in app
    assert 'key="section"' in app
    assert "role_shift_shadow_panel(sport)" in app
