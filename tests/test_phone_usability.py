"""Phone usability: first card sooner, even 44px controls, thumb line slider,
and sample props that cannot be mistaken for live picks."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ui_guard  # noqa: E402


def _src(name):
    with open(os.path.join(os.path.dirname(__file__), "..", name), encoding="utf-8") as f:
        return f.read()


def test_line_bounds_leave_room_for_a_thumb():
    lo, hi, default = ui_guard.line_bounds(27.5, [22, 31, 29, 28, 24])
    assert lo == 0.5 and default == 27.5
    assert hi >= 50  # past the recent games, not a hairline window
    assert abs((hi - lo) / 0.5 - round((hi - lo) / 0.5)) < 1e-6
    lo, hi, default = ui_guard.line_bounds(0.5, [])
    assert default == 0.5 and hi - lo >= 8
    # Off-grid book line snaps onto the slider step.
    _, _, snapped = ui_guard.line_bounds(27.3, [])
    assert snapped in (27.0, 27.5)


def test_each_player_card_has_its_own_sim_slider_anchored_to_main_lines():
    app = _src("app.py")
    game = app[app.index("def game_view("):app.index("def _boards_fetch(")]
    assert 'for i, (n, rs) in enumerate(shown):' in game
    assert "st.popover(f\"🎚️ Adjust {n}'s lines\", width=\"stretch\")" in game
    assert 'key=f"gvprop_action_{_tag}"' in game
    assert 'f"{gv.get(\'id\')}|{n}"' in game
    assert 'if _r.get("alt"):' in game
    assert 'continue' in game[game.index('if _r.get("alt"):'):game.index('_sid = prop_slider.stat_id_for_market')]
    assert "_dist_for_stat(rows, _host, _stat_id, None, None, True)" in game
    assert "_prop_line_slider(" in game and 'sport=gv.get("sport"), who=n' in game


def test_nightly_best_bet_cards_can_adjust_player_prop_lines():
    app = _src("app.py")
    show = app[app.index("def show("):app.index("\ndef _has_leg_links(")]
    assert "adjust_lines=False, adjust_rows=None" in show
    assert 'prop_slider.stat_id_for_market(r.get("market")) if adjust_lines else None' in show
    assert 'st.popover(f"🎚️ Adjust {r.get(\'market\') or \'prop\'}", width="stretch")' in show
    assert "_dist_for_stat(_rows, _row, _stat_id, None, None, True)" in show
    assert 'adjust_lines=True, adjust_rows=pool' in app
    assert 'default_label=prop_slider.label_for(_sid) or "Points"' in show
    assert 'st.caption(f"Adjust {r.get(\'selection\') or \'this player\'}' in show
    game = app[app.index("def game_view("):app.index("def _boards_fetch(")]
    assert 'default_label=prop_slider.label_for(next(iter(player_props))) or "Points"' in game



def test_open_game_warns_when_saved_odds_are_old():
    app = _src("app.py")
    game = app[app.index("def tonight_tab("):app.index("\ndef live_tab(")]
    assert "age = board_age_min(gv)" in game
    assert "if age is not None and age > 60:" in game
    assert "Treat prices and" in game
    assert "pull fresh odds before acting" in game


def test_positive_ev_filter_is_separate_from_five_gate_verdict():
    import ui_propsmadness as pm
    rows = [dict(r) for r in pm.sample_slate()[:6]]
    for i, row in enumerate(rows):
        row["ev"] = 2.5 if i % 2 == 0 else -1.0
    picked = pm.filter_board(rows, positive_ev=True)
    assert picked
    assert all(p["row"]["ev"] > 0 for p in picked)
    assert len(picked) < len(rows)
    assert ("positive_ev", "Positive EV") in pm.QUICK_FILTERS


def test_same_game_peer_comparisons_only_include_matching_market_and_side():
    import ui_propsmadness as pm
    base = dict(pm.sample_slate()[0])
    base.update({"event_id": "peer-test-game", "selection": "Current Player",
                 "player/team": "Current Player", "market": "Points", "side": "Over"})
    peer = dict(base)
    peer.update({"selection": "Comparable Player", "player/team": "Comparable Player",
                 "point": (pm._num(base.get("point")) or 10) + 2})
    wrong_market = dict(peer, market="Rebounds")
    wrong_side = dict(peer, side="Under")
    peers = pm.same_game_peers(
        [base, peer, wrong_market, wrong_side], base, window="L10", limit=4)
    assert [p["name"] for p in peers] == ["Comparable Player"]
    item = peers[0]["prepared"]
    assert item["row"]["event_id"] == base["event_id"]
    assert item["row"]["market"] == base["market"]
    assert item["row"]["side"] == base["side"]
    html = pm.peer_compare_html(peers)
    assert "Other players" in html and "Comparable Player" in html
    assert "<script" not in html


def test_sample_rows_stay_marked_and_live_mode_stays_off():
    import core
    import demo_board
    rows = demo_board.sample_rows()
    assert rows and all(r.get("sample") is True for r in rows)
    cards = core.combine_cards(rows)
    assert cards and all(c.get("sample") is True for c in cards)
    rendered = ui_guard.render_rows(cards)
    assert rendered and all(r.get("sample") is True for r in rendered)
    assert demo_board.game().get("sample") is True
    assert demo_board.night_rows()[0].get("sample") is True
    assert demo_board.board_mode({}, {}) == ""
    assert demo_board.enabled({}, {}) is False


def test_live_board_does_not_show_samples_until_opt_in():
    app = _src("app.py")
    fn = app[app.index("def best_tonight"):app.index("def record_strip")]
    # No pulled board: preview is a button, and sample rows are not returned
    # into the live parlay pool.
    assert 'st.button("Preview sample props"' in fn
    assert "return []" in fn[fn.index("preview_samples"):fn.index('st.subheader("Tonight\'s best bets")')]
    assert fn.index('show(visible_best, "gate", "b"') < fn.index('key="your_book_pick"')
    # The first card is rendered before the parlay builder row.
    assert fn.index('show(visible_best, "gate", "b"') < fn.index('button_row("best_parlay"')
    game = app[app.index("def game_view"):app.index("def _boards_fetch")]
    assert 'st.expander("Filters — markets and player", expanded=False)' in game
    assert game.index('key="board_show"') < game.index("Filters — markets and player")
    assert game.index("Filters — markets and player") < game.index('st.subheader("Highlighted bets")')


def test_sample_banner_and_card_badge():
    app = _src("app.py")
    css = _src("app_style.py")
    assert "def sample_banner" in app
    assert "Sample data — not live picks" in app
    assert 'class="sample-badge">SAMPLE' in app
    assert "tk-sample" in app
    assert ".sample-banner" in css and ".sample-badge" in css
    demo = app[app.index("def render_demo"):app.index("if DEMO:", app.index("def render_demo"))]
    assert "sample_banner()" in demo and "_pm_demo()" in demo
    assert "These picks are samples, not live odds" not in demo
    assert "<<<<<<<" not in app


def test_gate_explain_uses_stored_reasons_only():
    import ui_panels
    row = {
        "gates": {
            "Lineup": ("pending", "Questionable: Jayson Tatum (Celtics)"),
            "Price": ("pass", "+8.4% EV at -115 (Kalshi)"),
            "Matchup": ("fail", "L10 4/10 · model 48% (needs 54%)"),
            "Situation": ("pass", "Rested, no weather issues"),
            "Risk": ("caution", "1.5u (¼ Kelly, max 2u)"),
        },
        "move_pp": -4,
        "edge_pp": 3.1,
        "edge_kind": "model",
        "form": {"defense": "Knicks allow extra points to forwards"},
        "model": {"proj": 24.2},
        "point": 27.5,
        "rest_days": 2,
        "risks": ["Small sample: only 4 games", "Heavy juice (-200) — one loss erases two wins"],
        "profile_checks": [
            {"status": "fail", "label": "Defense", "detail": "Knicks rank top 10 vs this side"},
            {"status": "pass", "label": "Model", "detail": "should not be repeated as a miss"},
        ],
    }
    status, lines = ui_panels.gate_explain(row, "Lineup")
    assert status == "pending"
    assert lines == ["Questionable: Jayson Tatum (Celtics)"]
    assert "minutes" not in " ".join(lines).lower()
    status, lines = ui_panels.gate_explain(row, "Price")
    assert status == "pass" and lines[0].startswith("+8.4% EV")
    assert any("Line move is -4 pts" in x for x in lines)
    assert any("3 pts or more against" in x for x in lines)
    assert any("vs the books" in x and "+3.1" in x for x in lines)
    status, lines = ui_panels.gate_explain(row, "Matchup")
    assert status == "fail"
    assert any("Knicks allow extra points" in x for x in lines)
    assert any("projects 24.2" in x for x in lines)
    # The passing Model check is not listed as a miss. Defense matches Matchup.
    assert any(x.startswith("Defense:") for x in lines)
    assert not any(x.startswith("Model:") for x in lines)
    status, lines = ui_panels.gate_explain(row, "Situation")
    assert status == "pass" and any("Rest days before this game: 2" in x for x in lines)
    status, lines = ui_panels.gate_explain(row, "Risk")
    assert status == "caution"
    assert any("Small sample" in x for x in lines)
    assert any("Heavy juice" in x for x in lines)
    # A gate the row never stored, and a row with no extra fields.
    status, lines = ui_panels.gate_explain({"gates": {}}, "Lineup")
    assert status == "na" and lines == ["No detail was saved for this gate."]
    bare = {"gates": {"Price": ("fail", "-1.2% EV — needs -105 or better")}}
    status, lines = ui_panels.gate_explain(bare, "Price")
    assert lines == ["-1.2% EV — needs -105 or better"]


def test_gate_board_is_tappable_and_nav_clears_the_system_bar():
    app = _src("app.py")
    css = _src("app_style.py")
    assert "def gate_board_html" in app
    assert "gate_board_html(r)" in app
    assert 'class="g5-tile' in app and "5-GATE VERDICT" in app
    assert "Tap a gate to see why" in app
    assert "_GATE_JS" in app and "label.g5-tile" in app
    assert ".g5-pick-price:checked ~ .g5-panel-price" in css
    assert ".g5-pick-risk:checked ~ .g5-panel-risk {display: block;}" in css
    assert "min-height: 64px" in css
    assert "safe-area-inset-bottom" in css and "--bb-vv-bottom" in css
    assert "padding-bottom: calc(32px + max(env(safe-area-inset-bottom, 0px), var(--bb-vv-bottom, 0px)))" in css


def test_explore_gates_open_the_stored_reason():
    import ui_propsmadness as pm
    row = next(r for r in pm.sample_slate()
               if r.get("selection") == "Jayson Tatum" and r.get("market") == "Points")
    html = pm.gates_html(row)
    assert 'type="radio"' in html and "g5-tile" in html
    assert "5-gate verdict" in html and "Tap a gate to see why" in html
    reason = row["gates"]["Matchup"][1]
    assert reason in html
    assert "The engine still decides PLAY" in html


def test_touch_targets_and_line_slider_are_full_width():
    css = _src("app_style.py")
    app = _src("app.py")
    assert ".st-key-nav_views button" in css
    assert "min-height: 44px !important" in css
    assert "flex: 1 1 0 !important" in css
    # Card actions stay one even row, at least a 44px touch target.
    assert 'min-height: 44px' in css[css.index("st-key-btnrow"):]
    assert ".st-key-line_slider" in css and "line-now" in css
    check = app[app.index("def check_tab"):app.index("def _team_hit")]
    assert "prop_line_control(" in check
    assert 'st.columns([1, 1, 1])' not in check
    assert 'key="line_slider"' in app
    assert 'button_row("line_step")' in app


def test_research_cards_keep_deep_analysis_readable_on_mobile():
    css = _src("ui_propsmadness.py")
    assert "Better Bets research-card refinement" in css
    assert ".pm-card:focus-within, .pm-card:hover" in css
    assert ".pm-kpis .kpi" in css and "font-variant-numeric: tabular-nums" in css
    assert ".pm-metrics small, .pm-prices small" in css
    assert ".pm-card :focus-visible" in css
    assert "@media (max-width: 560px)" in css
    assert ".pm-metrics, .pm-prices {grid-template-columns: repeat(2, minmax(0, 1fr));" in css


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("phone usability tests passed")
