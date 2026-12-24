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

def test_best_prop_filters_are_display_only_and_keep_full_parlay_pool():
    app = _src("app.py")
    best = app[app.index("def best_tonight("):app.index("def toggle_leg(")]
    assert 'key=f"best_prop_search_{sport}"' in best
    assert 'key=f"best_prop_tier_{sport}"' in best
    assert "visible_best = best" in best
    assert "show(visible_best" in best
    assert "auto_parlay(pool" in best
    assert "filters affect this list only" in best


def test_matchup_search_filters_only_visible_games_and_has_empty_state():
    app = _src("app.py")
    tonight = app[app.index("def tonight_tab("):app.index("def toggle_leg(")]
    assert 'key=f"tonight_game_search_{sport}"' in tonight
    assert "away_team" in tonight and "home_team" in tonight
    assert "best bets above still scan the full slate" in tonight
    assert "No matchups found" in tonight


def test_aurora_visual_refresh_is_responsive_and_accessible():
    css = _src("app_style.py")
    block = css[css.index("Aurora product refresh"):css.index(
        "</style>", css.index("Aurora product refresh"))]
    for token in ("--bb-bg: #080D17", "--bb-mint: #45E5AC",
                  ".st-key-nav_pages", ".st-key-nav_views",
                  ".st-key-sport_nav", "prefers-reduced-motion:reduce",
                  "@media (min-width:1100px)", "@media (max-width:639.98px)",
                  "details.pl[open]"):
        assert token in block, token
    assert ".bb-slate-hero" in css

def test_shadow_trainer_displays_event_weighted_promotion_confidence():
    app = _src("app.py")
    tab = app[app.index("def shadow_trainer_tab"):app.index("def role_shift_shadow_panel")]
    panel = app[app.index("def role_shift_shadow_panel"):app.index("def role_shift_radar_tab")]
    for section in (tab, panel):
        assert "Base 95% LCB" in section
        assert "Current 95% LCB" in section
        assert "Market 95% LCB" in section
        assert "event-weighted 95% lower confidence" in section
