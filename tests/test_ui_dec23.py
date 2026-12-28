"""Dec 23 dashboard UX pass: Tonight-first navigation and responsive hierarchy."""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def test_games_opens_on_tonight_board_by_default():
    app = _src("app.py")
    start = app.index("PAGES = {")
    end = app.index("\nSECTIONS = ", start)
    pages = app[start:end]
    assert '"🏟️ Games": ["🏟️ Tonight", "🧭 Explore", "🔥 Streaks", "📺 Live", "🎯 Close shots"]' in pages
    assert "_last_section = SECTIONS[0]" in app
    assert "def tonight_tab(" in app


def test_topbar_explains_current_page_and_league():
    app = _src("app.py")
    assert "_page_context = PAGE_LABEL.get(page, \"Games\").upper()" in app
    assert "SPORT_LABEL.get(sport, sport).upper()" in app
    assert 'class="bb-context"' in app and 'class="bb-where"' in app
    assert "class=\"bb-menu-icon\"" in app


def test_dashboard_navigation_has_distinct_levels_and_phone_layout():
    css = _src("app_style.py")
    block = css[css.rindex("/* 2026 dashboard pass"):]
    for token in (".bb-location", ".bb-context", ".st-key-sport_nav",
                  ".st-key-nav_pages", ".st-key-nav_views",
                  "overflow-x:auto", "@media (min-width:1100px)",
                  "@media (max-width:640px)", "prefers-reduced-motion"):
        assert token in block, token
    assert "flex:0 0 auto" in block
    assert "min-height:43px" in block


def test_readme_matches_tonight_first_navigation():
    readme = _src("README.md")
    assert "Tonight (default landing view and nightly prop board)" in readme
