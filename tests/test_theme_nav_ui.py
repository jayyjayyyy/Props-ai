"""Midnight Pop shell: wordmark, view pills, legacy controls, and phone jumps.

Source-level, like the other UI tests. The shell CSS is the last block in
app_style.py; earlier skins stay in the file so older assertions still see them.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")

# Views whose only league control is the top sport chips.
_SPORT_NAV = {
    "🏟️ Tonight",
    "📺 Live",
    "🎯 Close shots",
    "📡 Role-Shift Radar",
    "📊 Engine Health",
    "🎰 Parlay",
    "🔍 Scan",
    "💎 Diamond Finder",
    "🧮 Check a prop",
    "🧾 Analyze a bet",
    "🎲 Sim",
    "⚙️ Settings",
}
# Own league filter, or they read every league.
_NO_SPORT_NAV = {
    "🧭 Explore",
    "⭐ Favorites",
    "📊 Tracker",
    "📡 Live bets",
    "🏁 Recap",
    "📈 Record",
    "🧪 Systems",
}


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def _shell_css():
    css = _src("app_style.py")
    start = css.index("Midnight Pop shell")
    return css[start:css.index("</style>", start)]


def _nav_ns():
    app = _src("app.py")
    start = app.index("def show_sport_nav(")
    end = app.index("\n# Three pages", start)
    ns = {}
    exec(app[start:end], ns)
    pages_start = app.index("PAGES = {")
    pages_end = app.index("\nSECTIONS = ", pages_start)
    exec(app[pages_start:pages_end], ns)
    return ns


def test_streamlit_theme_is_midnight_pop():
    cfg = _src(".streamlit/config.toml")
    assert 'primaryColor = "#10E8A0"' in cfg
    assert 'backgroundColor = "#070B14"' in cfg
    assert 'secondaryBackgroundColor = "#0C1425"' in cfg
    assert 'textColor = "#F4F8FF"' in cfg
    assert "#D2FF3C" not in cfg


def test_shell_drops_acid_lime_for_emerald_and_gold():
    shell = _shell_css()
    assert "#D2FF3C" not in shell
    assert "rgba(210,255,60" not in shell
    assert "--brand: #10E8A0" in shell
    assert "--gold: #FFB830" in shell
    assert "--night: #070B14" in shell and "--rink: #0C1425" in shell
    # The wordmark's "AI" is emerald into gold, stated again after the
    # chalk fill on the rest of the name so it wins.
    mark = shell[shell.rindex(".mast .wm i"):]
    assert "#10E8A0" in mark and "#FFD166" in mark
    assert "-webkit-text-fill-color: transparent" in mark


def test_active_view_pill_matches_the_bottom_nav_emerald():
    shell = _shell_css()
    views = shell[shell.index(".st-key-nav_views button[aria-checked"):]
    views = views[:views.index("/* sport chips")]
    assert "linear-gradient(90deg, #10E8A0, #00D4B8)" in views
    assert "color: #031A12" in views
    tick = shell[shell.index(".st-key-nav_pages button[aria-checked=\"true\"]::before"):]
    tick = tick[:tick.index("}")]
    assert "background: #10E8A0" in tick
    # Picked page stays a tick on a clear bar, not a filled emerald button.
    # This restatement is the last word, after the shared filled-pill rule.
    bar = shell[shell.index("picked page stays a light label"):]
    assert "background: transparent !important" in bar
    assert "color: var(--chalk) !important" in bar


def test_legacy_pills_buttons_and_cards_use_the_same_palette():
    shell = _shell_css()
    assert "linear-gradient(90deg, #10E8A0, #00D4B8)" in shell
    assert ".stButton button[kind=\"primary\"]" in shell
    assert "background: linear-gradient(180deg, var(--rink2), var(--rink))" in shell
    assert "rgba(16, 232, 160, .55)" in shell  # play card, not a lime outline
    sport = shell[shell.index("/* sport chips"):shell.index("/* phone-only")]
    assert "#10E8A0" in sport and "#D2FF3C" not in sport


def test_sport_chips_hide_only_where_they_are_not_the_filter():
    ns = _nav_ns()
    show = ns["show_sport_nav"]
    sections = [v for vs in ns["PAGES"].values() for v in vs]
    assert set(sections) == _SPORT_NAV | _NO_SPORT_NAV
    for section in _SPORT_NAV:
        assert show(section) is True, section
    for section in _NO_SPORT_NAV:
        assert show(section) is False, section
    app = _src("app.py")
    # Hidden with a marker after the chips render, so the saved sport survives.
    assert 'if not show_sport_nav(section):' in app
    assert 'class="bb-hide-sports"' in app
    assert ".bb-hide-sports) .st-key-sport_nav" in _shell_css()


def test_phone_jumps_reach_favorites_and_tracker_in_one_tap():
    app = _src("app.py")
    jumps = app[app.index('key="phone_jumps"'):app.index("# Menu button (filters")]
    assert 'button("Favorites"' in jumps and 'key="jump_favorites"' in jumps
    assert 'button("Tracker"' in jumps and 'key="jump_tracker"' in jumps
    assert '_go_section' in jumps and '("⭐ Favorites",)' in jumps
    assert '("📊 Tracker",)' in jumps
    # Not a fifth bottom-bar item, and not repeated on the page that
    # already leads with those two pills.
    assert 'page != "🎟️ My bets"' in app
    pages = app[app.index("PAGES = {"):app.index("\nSECTIONS = ")]
    assert '"🎟️ My bets"' in pages and '"Favorites"' not in pages.split("My bets", 1)[0]
    shell = _shell_css()
    hidden = shell[shell.index(".st-key-phone_jumps"):shell.index("@media (max-width: 639.98px)", shell.index(".st-key-phone_jumps"))]
    assert "display: none" in hidden
    shown = shell[shell.index("@media (max-width: 639.98px)", shell.index(".st-key-phone_jumps")):]
    shown = shown[:shown.index("}")]
    assert "display: block" in shown
    assert "Favorites" not in shown  # the labels are in the buttons, not clipped by CSS


def test_wordmark_still_marks_the_ai():
    app = _src("app.py")
    assert app.count("Better Bets <i>AI</i>") >= 1


def test_desktop_dashboard_uses_wide_canvas_without_widening_phones():
    shell = _shell_css()
    assert "@media (min-width: 1100px)" in shell
    assert "max-width: 1180px !important" in shell
    assert "@media (min-width: 1500px)" in shell
    assert "max-width: 1260px !important" in shell
    # The existing narrow-screen rules remain in place and independently
    # control phone gutters; desktop width must not leak into mobile.
    assert "@media (max-width: 640px)" in shell
    assert ".block-container {padding-left: .72rem !important; padding-right: .72rem !important;}" in shell




def test_command_center_header_has_brand_sport_and_active_view():
    app = _src("app.py")
    assert 'class="bb-brand"' in app
    assert 'class="bb-context-sport"' in app
    assert 'SPORT_LABEL.get(sport, sport)' in app
    assert 'VIEW_LABEL.get(section, section)' in app
    css = _src("app_style.py")
    start = css.index("Command-center header")
    shell = css[start:css.index("</style>", start)]
    assert "grid-template-columns" in shell
    assert "@media (max-width:639.98px)" in shell
    assert ".bb-brand-mark" in shell and ".bb-menu-open" in shell



def test_tonight_board_pulse_explains_saved_board_counts_and_line_adjustment():
    app = _src("app.py")
    digest = app[app.index("def tonight_digest("):app.index("def tonight_tab(")]
    assert "bb-board-pulse" in digest and "SLATE PULSE" in digest
    assert "rejudged saved odds" in digest.lower()
    best = app[app.index("def best_tonight("):app.index("def toggle_leg(")]
    assert "Adjust a card's line" in best
    assert "full evidence" in best
    css = _src("app_style.py")
    assert ".bb-pulse-head" in css and ".bb-board-pulse .status-strip" in css



def test_tonight_matchup_search_does_not_filter_best_prop_pool():
    app = _src("app.py")
    tonight = app[app.index("def tonight_tab("):app.index("def toggle_leg(")]
    assert 'key=f"tonight_game_search_{sport}"' in tonight
    assert 'away_team' in tonight and 'home_team' in tonight
    assert "best bets above still scan the full slate" in tonight
    best = app[app.index("def best_tonight("):app.index("def toggle_leg(")]
    assert "pool, pool_games = rows, games" in best



def test_phone_secondary_navigation_scrolls_instead_of_compressing_labels():
    css = _src("app_style.py")
    start = css.index("Long secondary nav rows")
    mobile = css[start:css.index("/* Slate pulse", start)]
    assert "overflow-x:auto !important" in mobile
    assert "flex:0 0 auto !important" in mobile
    assert "min-width:max-content !important" in mobile
    assert "scrollbar-width:none" in mobile



def test_best_prop_filters_are_display_only_and_do_not_change_parlay_pool():
    app = _src("app.py")
    best = app[app.index("def best_tonight("):app.index("def toggle_leg(")]
    assert 'key=f"best_prop_search_{sport}"' in best
    assert 'key=f"best_prop_tier_{sport}"' in best
    assert "visible_best = best" in best
    assert "show(visible_best" in best
    assert 'auto_parlay(pool' in best
    assert "filters affect this list only" in best


def test_matchup_search_has_a_clear_no_results_state():
    app = _src("app.py")
    tonight = app[app.index("def tonight_tab("):app.index("def toggle_leg(")]
    assert 'if matchup_query.strip() and not shown_games:' in tonight
    assert "No matchups found" in tonight
