"""Phone layout fixes, Dec 18 2026 (source-level, like the other UI tests: no browser in CI)."""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def test_a_market_with_one_side_priced_uses_the_whole_row():
    app, css = _src("app.py"), _src("app_style.py")
    # No empty "—" box beside the only price: that cell spans both columns.
    assert "side_cell(a or b, solo=True) if bool(a) != bool(b) else side_cell(a) + side_cell(b)" in app
    assert 'cls += " solo"' in app
    assert ".sd.solo {grid-column: span 2;" in css
    # Both sides priced, or neither: the two-column row is unchanged.
    assert "def side_cell(r, solo=False):" in app


def test_parlay_legs_wrap_on_phones_instead_of_cutting_the_pick():
    css = _src("app_style.py")
    block = css[css.index("@media screen and (max-width: 640px)"):]
    block = block[:block.index("}\n  }") + 5]
    assert ".nl-w {white-space: normal;" in block and ".nl-w b {display: block;" in block
    # The pinned phone-density block must stay the last plain 640px media query.
    last = css[css.rindex("@media (max-width: 640px)"):]
    assert ".tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring" in last


def test_filter_chips_say_what_they_show():
    app = _src("app.py")
    assert 'VIEW_OPTS = ["All", "🔥 + ✅", "✅ only"]' in app          # stored values unchanged
    assert 'BOARD_VIEW_LABEL = {"All": "All bets", "🔥 + ✅": "🔥 60%+ and ✅", "✅ only": "✅ Plays"}' in app
    assert "BOARD_VIEW_LABEL.get" in app
    assert "format_func=VIEW_LABEL.get" in app  # nav chips keep their own labels


def test_runner_up_parlays_fold_under_the_best_one():
    app = _src("app.py")
    sec = app[app.index("def best_parlay_section("):app.index("def parlay_tab(")]
    assert "more = st.expander(" in sec and "box = st if more is None else more" in sec
    assert "box.button(" in sec and "Two more 5-leg options below." not in sec


# ---------- over/under lean panel ----------

def _lean_row(sport, market, side, p_side, won, i, v=None):
    bp = {"_meta_raw_sim_prob": p_side}
    if v is not None:
        bp["_meta_sim_v"] = v
    return {"sport": sport, "market": market, "side": side, "result": "win" if won else "loss",
            "event_id": f"g{i}", "selection": f"P{i}", "prob_db": p_side, "market_prob": 0.5, "book_probs": bp}


def test_over_lean_reads_both_sides_in_over_space_and_counts_a_prop_once():
    import sys
    sys.path.insert(0, ROOT)
    import experience
    rows = []
    for i in range(40):
        over_hit = i < 20                                   # Overs hit half the time
        rows.append(_lean_row("NBA", "Points", "Over", 0.45, over_hit, i))
        rows.append(_lean_row("NBA", "Points", "Under", 0.55, not over_hit, i))   # the same prop's Under
        rows.append(_lean_row("NBA", "Points", "Under", 0.55, not over_hit, i))   # ...and an alternate line
    out = experience.over_lean(rows)
    (line,) = out["all"]
    assert line["props"] == 40                              # 120 rows, 40 props
    assert abs(line["sim"] - 0.45) < 1e-9 and abs(line["went"] - 0.5) < 1e-9    # leaning Under by 5
    assert abs(line["sim_went"] - 0.5) < 1e-9 and abs(line["books"] - 0.5) < 1e-9
    assert out["new"] == []                                 # nothing priced by the fixed sim yet
    # Rows stamped by the current sim are also shown on their own.
    new = [_lean_row("NBA", "Points", "Over", 0.49, i < 20, 100 + i, v=3) for i in range(30)]
    out = experience.over_lean(rows + new)
    assert out["new"][0]["props"] == 30 and abs(out["new"][0]["sim"] - 0.49) < 1e-9
    assert out["all"][0]["props"] == 70
    # Too few props, sides that are not over/under, and junk rows are left out.
    few = [_lean_row("NHL", "Goals", "Over", 0.3, False, 500 + i) for i in range(5)]
    ml = [_lean_row("NBA", "Moneyline", "Home", 0.6, True, 600 + i) for i in range(40)]
    assert experience.over_lean(few + ml + [None, "x"]) == {"all": [], "new": []}


def test_lean_bars_say_which_way_and_by_how_much():
    import sys
    sys.path.insert(0, ROOT)
    import ui_panels
    html = ui_panels.lean_bars([
        {"sport": "NBA", "market": "Points", "props": 80, "sim": 0.45, "sim_went": 0.49},
        {"sport": "NFL", "market": "Receptions", "props": 40, "sim": 0.48, "sim_went": 0.38},
        {"sport": "NHL", "market": "Goals", "props": 40, "sim": 0.30, "sim_went": 0.302},
        {"sport": "MLB", "market": "Hits", "props": 40, "sim": None, "sim_went": None}])
    assert "4 pts under" in html and "10 pts over" in html and ">even<" in html
    assert "said 45%, went 49%" in html and "80 props" in html and "MLB" not in html
    assert html.count("right:50%") == 2 and html.count("left:50%") == 1      # under goes left
    assert ui_panels.lean_bars([]) == "" and ui_panels.lean_bars(None) == ""
    app = _src("app.py")
    assert "over_lean_panel()" in app and "def over_lean_panel(rows=None):" in app


# ---------- page weight: Every player and the gauges ----------

def _app_fn(name, end, extra=None):
    import html
    import sys
    sys.path.insert(0, ROOT)
    import ui_guard
    src = _src("app.py")
    ns = {"ui_guard": ui_guard, "_esc": html.escape, "GAUGE_N": [0], "H": lambda x: x,
          "level_color": lambda p: "#2BD47D", **(extra or {})}
    exec(src[src.index(f"def {name}("):src.index(f"def {end}(")], ns)
    return ns


def test_every_player_uses_the_compact_model_breakdown():
    ns = _app_fn("model_table", "accuracy_check_panel")
    checks = [{"key": f"k{i}", "label": f"Check {i}", "prob": 0.4 + i / 50, "n": 10,
               "detail": f"Detail for check {i}"} for i in range(15)]
    checks.append({"key": "t", "label": "Trial check", "prob": 0.6, "n": 3, "detail": "not counted", "trial": True})
    m = {"prob": 63.0, "line": 24.5, "side": "Over", "checks": checks, "notes": ["Blowout risk"]}
    ns["ring"] = lambda pct, size=86, **k: "<svg>" + "x" * 1800 + "</svg>"
    ns["tap_gauge"] = lambda r, label, why: r
    ns["check_why"] = lambda c, m, who=None: ""
    full = ns["model_table"](m, ("P", "Points"))
    small = ns["model_table"](m, ("P", "Points"), compact=True)
    assert "Stats model breakdown (63%, 16 checks)" in small and "<svg" not in small
    assert small.count('class="mcr"') == 16 and small.count('class="mcp"') == 15    # trial row has no %
    assert "Detail for check 14" in small and "Blowout risk" in small
    assert len(small) * 5 < len(full)
    src = _src("app.py")
    side = src[src.index("def side_detail("):src.index("def market_rows(")]
    assert "compact=True" in side
    assert "model_table(r.get('model'), (r.get('selection', ''), r.get('market', '')))" in src   # cards keep the rings


def test_a_ring_gauge_is_small_and_still_lights_its_ticks():
    ns = _app_fn("ring", "gauge")
    svg = ns["ring"](64, size=86)
    assert len(svg) < 2200 and "<line " not in svg
    assert svg.count('stroke-dasharray="1.5 6.529"') == 2                # dim ticks, then the lit ones
    assert ns["ring"](0, size=86).count('stroke-dasharray="1.5 6.529"') == 2   # the first tick is always lit
    assert ">64%<" in svg


def test_lean_panel_reads_graded_rows_through_a_cache():
    app = _src("app.py")
    i = app.index("def _cached_over_lean(")
    assert "@st.cache_data(ttl=600" in app[i - 80:i]
    panel = app[app.index("def over_lean_panel("):app.index("def side_cell(")]
    assert "_cached_over_lean() if rows is None" in panel and "core.validation_rows()" not in panel


def test_a_failed_espn_day_is_not_asked_for_again_right_away():
    import sys
    sys.path.insert(0, ROOT)
    import core
    calls = []

    def boom(url, **params):
        calls.append(url)
        raise RuntimeError("ESPN down")
    was = core.get
    core.get = boom
    core._ESPN_DAY_MISS.clear()
    core._ESPN_DAY_MEMO.pop(("basketball/nba", "20991231"), None)
    try:
        for _ in range(50):
            assert core.espn_day("basketball/nba", "20991231") == []
        assert len(calls) == 1                        # one request, not fifty
        core._ESPN_DAY_MISS[("basketball/nba", "20991231")] -= core.ESPN_DAY_RETRY_S + 1
        core.espn_day("basketball/nba", "20991231")
        assert len(calls) == 2                        # tried again once the pause is over
        core.get = lambda url, **p: ([{"not": "a dict"}], None)
        core._ESPN_DAY_MISS.clear()
        assert core.espn_day("basketball/nba", "20991231") == []
    finally:
        core.get = was
        core._ESPN_DAY_MISS.clear()


def test_game_page_misses_point_to_every_player_instead_of_a_long_table():
    app = _src("app.py")
    assert 'def show(picks, highlight, tab, limit=8, compact=False, rest_note=None' in app
    gv = app[app.index("def game_view("):app.index("def _boards_fetch(")]
    assert 'rest_note="{n} more below, under each player in Every player."' in gv
    sh = app[app.index("def show(picks"):app.index("def _has_leg_links(")]
    assert sh.index("if len(picks) > limit and rest_note:") < sh.index("ui_board.more_html(")


def test_headshots_fall_back_to_initials():
    import html
    import re
    src = _src("app.py")
    ns = {"re": re, "_esc": html.escape}
    exec(src[src.index("def initials(name)"):src.index("def local_time(")], ns)
    assert ns["initials"]("Shai Gilgeous-Alexander") == "SG" and ns["initials"]("Jaren Jackson Jr.") == "JJ"
    with_pic = ns["img"]("https://x/y.png", "hs", "Jayson Tatum")
    assert "<b>JT</b>" in with_pic and 'class="pic"' in with_pic and with_pic.index("<b>JT</b>") < with_pic.index("pic")
    assert ns["img"]("", "hs sm", "Jayson Tatum") == '<span class="im hs sm ini"><b>JT</b></span>'
    assert ns["img"]("", "hs") == "" and 'class="im lg"' in ns["img"]("https://x/l.png", "lg", "Team")


def test_odd_espn_replies_are_treated_as_failed_requests():
    import sys
    sys.path.insert(0, ROOT)
    import core
    import model
    import teams
    was = (core.get, teams.get, model.get)
    try:
        core.get = teams.get = model.get = lambda url, **p: ([{"odd": "reply"}], None)
        assert core.news("basketball/nba", ("Celtics",)) == []           # Scan used to crash here
        assert core.roster_info("basketball/nba", "2") == {}
        assert core.team_games("basketball/nba", "2") == []
        assert core.gamelog("basketball/nba", "1") == []
        assert teams.season("basketball/nba", "2") == []
        core.get = lambda url, **p: ({"articles": [{"headline": "Celtics star out", "description": ""}]}, None)
        assert core.get_obj("https://x/news")[0]["articles"]
    finally:
        core.get, teams.get, model.get = was


def test_player_search_survives_an_odd_reply():
    import sys
    sys.path.insert(0, ROOT)
    import model
    was = model.get
    try:
        model.get = lambda url, **p: (["odd"], None)
        assert model.search_players("NBA", "zz odd reply") == []
    finally:
        model.get = was


def test_espn_day_fetches_once_when_many_threads_ask():
    import sys
    import threading
    import time
    sys.path.insert(0, ROOT)
    import core
    calls = []
    was = core.get

    def slow(url, **p):
        calls.append(url)
        time.sleep(0.2)
        return (["odd"], None)
    try:
        core.get = slow
        core._ESPN_DAY_MISS.clear()
        ts = [threading.Thread(target=core.espn_day, args=("basketball/zz", "20261218")) for _ in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(calls) == 1, len(calls)
    finally:
        core.get = was
        core._ESPN_DAY_MISS.clear()


def test_a_lines_model_breakdown_shows_once_not_on_both_sides():
    ns = _app_fn("_pair_detail", "best_verdict")
    calls = []
    ns["side_detail"] = lambda r, breakdown=True, other=None: calls.append((r["side"], breakdown, other and other["side"])) or ""
    m = {"prob": 60, "checks": [{"label": "x", "prob": 0.6}]}
    ns["_pair_detail"]({"side": "Over", "model": m}, {"side": "Under", "model": m})
    assert calls == [("Over", True, None), ("Under", False, "Over")]
    calls.clear()
    ns["_pair_detail"]({"side": "Over", "model": None}, {"side": "Under", "model": m})
    assert calls == [("Over", True, None), ("Under", True, None)]     # no breakdown above: keep it
    note = _app_fn("_mirror_note", "market_rows", {"side_label": lambda r: "Over 24.5"})["_mirror_note"]
    out = note({"model": {"prob": 41.6}}, {"side": "Over"})
    assert "Stats model 42%" in out and "Over 24.5" in out
    assert note({"model": None}, None) == ""


def test_board_filters_have_a_one_tap_reset_and_visible_result_count():
    app = _src("app.py")
    assert "def _clear_board_filters(pills_key, search_key):" in app
    reset = app[app.index("def _clear_board_filters("):app.index("def openers_button(")]
    assert 'st.session_state["view"] = "All"' in reset
    assert 'st.session_state[pills_key] = []' in reset
    assert 'st.session_state[search_key] = ""' in reset
    assert 'on_click=_clear_board_filters, args=(pills_key, search_key)' in app
    assert 'key=search_key' in app
    assert 'props match the current filters.' in app


def test_prop_line_slider_explains_hypothetical_threshold_and_book_comparison():
    app = _src("app.py")
    slider = app[app.index("def _prop_line_slider("):app.index("def _pm_research(")]
    assert "does not change the sportsbook's posted line" in slider
    assert "Testing {spec['label']} at {prop_slider.fmt_num(chosen)}" in slider
    assert "prop_slider.versus(chosen, book)" in slider
    assert "No posted line is available for comparison." in slider
    assert "Lower the selected threshold by one step." in slider
    assert "Raise the selected threshold by one step." in slider
