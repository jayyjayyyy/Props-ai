"""UI rendering stress: corrupt session/widget/prefs/board shapes.

Pure tests only: ui_guard plus ui_panels HTML helpers. No Streamlit
runtime, network, Supabase, or live board is touched.
"""
import math
import os
import sys
import types
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import ui_guard

try:
    import signals  # noqa: F401
except Exception:
    _stub = types.ModuleType("signals")
    _stub.effective_verdict = lambda r: r.get("verdict") if isinstance(r, dict) else None
    sys.modules["signals"] = _stub
    import ui_panels
    # Do not leave the stub behind for later test files in run_all.
    del sys.modules["signals"]
else:
    import ui_panels


def test_slider_defaults_repair_range_grid_and_junk():
    assert ui_guard.slider_value(float("nan"), 0.40, 0.70, 0.55, 0.05) == 0.55
    assert ui_guard.slider_value("junk", 0.40, 0.70, 0.55, 0.05) == 0.55
    assert ui_guard.slider_value(99, 0.40, 0.70, 0.55, 0.05) == 0.70
    assert ui_guard.slider_value(-99, 0.40, 0.70, 0.55, 0.05) == 0.40
    assert ui_guard.slider_value(0.573, 0.40, 0.70, 0.55, 0.05) == 0.55
    assert ui_guard.int_slider("95", 0, 90, 0, 5) == 90
    assert ui_guard.int_slider(float("inf"), 50, 85, 60) == 60
    state = {"h2h": "0.99", "mins": None, "role": 63}
    assert ui_guard.repair_slider_state(state, "h2h", 0.40, 0.70, 0.55, 0.05) == 0.70
    assert ui_guard.repair_slider_state(state, "mins", 5, 120, 30, 1, integer=True) == 30
    assert ui_guard.repair_slider_state(state, "role", -60, 60, 0, 5, integer=True) == 60
    assert state == {"h2h": 0.70, "mins": 30, "role": 60}


def test_choice_multi_index_bool_text_number_state_repair():
    state = {"sport": "XXX", "markets": "player_points", "idx": 99,
             "toggle": "yes", "name": ["bad"], "stake": "nan"}
    assert ui_guard.repair_choice_state(state, "sport", ["NBA", "NHL"], "NBA") == "NBA"
    assert ui_guard.repair_choices_state(
        state, "markets", ["player_points", "player_rebounds"]) == ["player_points"]
    assert ui_guard.repair_index_state(state, "idx", 3) == 2
    assert ui_guard.repair_bool_state(state, "toggle", False) is True
    assert ui_guard.repair_text_state(state, "name", "fallback", 20) == "fallback"
    assert ui_guard.repair_number_state(state, "stake", 0, 1000, 25) == 25
    # Empty option sets clear stale widget state instead of raising.
    assert ui_guard.repair_choice_state(state, "sport", [], "NBA") is None
    assert "sport" not in state
    assert ui_guard.repair_index_state(state, "idx", 0) is None
    # Multi-select default only applies when the key is absent/stale.
    fresh = {}
    assert ui_guard.repair_choices_state(
        fresh, "mk", ["a", "b"], default=["b", "gone"]) == ["b"]
    assert ui_guard.choices([{"bad": 1}, "a", "a"], ["a", "b"]) == ["a"]


def test_sanitize_ui_prefs_widget_safe_and_preserves_unknown():
    prefs = ui_guard.sanitize_ui_prefs({
        "sport": "XXX", "profile": "bogus", "h2h_min": "0.99",
        "min_prob": 500, "stale_min": -4, "parlay_legs": 99,
        "density": "wide", "alts": "yes", "sharp": 0,
        "markets": {"NBA:justin": ["player_points", 7, "player_rebounds"],
                    "bad": "not-a-list"},
        "your_book": "  FanDuel  ", "theme": "dark", "text_size": "large",
    }, sports=["NBA", "NHL"])
    assert "sport" not in prefs and "profile" not in prefs
    assert prefs["h2h_min"] == 0.70
    assert prefs["min_prob"] == 85 and prefs["stale_min"] == 5
    assert prefs["parlay_legs"] == 6 and "density" not in prefs
    assert prefs["alts"] is True and prefs["sharp"] is False
    assert prefs["markets"] == {"NBA:justin": ["player_points", "player_rebounds"]}
    assert prefs["your_book"] == "FanDuel"
    assert prefs["theme"] == "dark" and prefs["text_size"] == "large"
    assert ui_guard.sanitize_ui_prefs("junk", sports=["NBA"]) == {}
    assert "h2h_min" not in ui_guard.sanitize_ui_prefs({"h2h_min": None})


def test_render_rows_drop_unrenderable_and_normalize_old_shapes():
    rows = ui_guard.render_rows([
        None, "junk", {"prob": "nan"}, {"p_cal": 0.62},
        {"prob": 140, "ev": "inf", "books": "7", "player/team": 12,
         "pick": None, "market": None, "alerts": ["x"],
         "gates": {"Form": ("pass", "ok"), "Bad": "pass"},
         "profile_checks": [{"label": "L5"}, "junk"],
         "l10_marks": [1, 0, "yes"]},
    ])
    assert len(rows) == 2
    assert rows[0]["prob"] == 62.0
    assert rows[1]["prob"] == 100.0 and rows[1]["ev"] == 0.0
    assert rows[1]["books"] == 7 and rows[1]["market"] == "Bet"
    assert rows[1]["alerts"] == ""
    assert rows[1]["gates"] == {"Form": ("pass", "ok")}
    assert rows[1]["profile_checks"] == [{"label": "L5"}]
    assert rows[1]["l10_marks"] == [True, False, True]
    assert ui_guard.render_rows({"prob": 60}) == []


def test_session_containers_caps_dates_and_grouping():
    parlay = {str(i): {"prob": 60, "selection": f"P{i}"} for i in range(30)}
    parlay["bad"] = {"prob": "nan"}
    assert len(ui_guard.parlay_legs(parlay)) == ui_guard.MAX_PARLAY_LEGS
    assert ui_guard.parlay_legs([{"prob": 60}]) == {}
    assert ui_guard.key_set(["a", "", 7, None]) == {"a", "7"}
    chat = ui_guard.chat_history([("user", "hi"), ("bogus", 7), "junk"] * 30)
    assert len(chat) == ui_guard.MAX_CHAT
    assert chat[-1][0] in ("user", "model")
    today = date(2026, 12, 16)
    assert ui_guard.safe_date(today + timedelta(days=1), today) == today
    assert ui_guard.safe_date("2026-12-15", today) == date(2026, 12, 15)
    assert ui_guard.safe_date("junk", today) == today
    grouped = ui_guard.group_players([
        {"selection": "A", "market": "Points"},
        {"selection": "A", "market": "Rebounds"},
        {"selection": "Team", "market": "Moneyline"},
        {"selection": "", "market": "Points"}, "junk",
    ], ("Moneyline",))
    assert list(grouped) == ["A"] and len(grouped["A"]) == 2
    shown, total = ui_guard.cap_rows(range(500), ui_guard.MAX_GAMES)
    assert len(shown) == ui_guard.MAX_GAMES and total == 500


def test_clean_leg_and_parsed_cap_money_and_odds():
    leg = ui_guard.clean_leg({"player": "A" * 500, "market": None,
                              "line": "25.5", "odds": "-110.4",
                              "side": "Over", "sport": "NBA"})
    assert len(leg["player"]) == 120 and leg["market"] == "Bet"
    assert leg["line"] == 25.5 and leg["odds"] == -110
    assert ui_guard.clean_leg({"odds": -50})["odds"] is None
    parsed = ui_guard.clean_parsed({
        "legs": [{"player": f"P{i}", "odds": 150} for i in range(30)] + ["junk"],
        "parlay_odds": "650", "stake": "inf",
        "unparsed": ["x", "", 7],
    })
    assert len(parsed["legs"]) == ui_guard.MAX_PARLAY_LEGS
    assert parsed["parlay_odds"] == 650 and parsed["stake"] is None
    assert parsed["unparsed"] == ["x", "7"]
    assert ui_guard.clean_parsed("junk")["legs"] == []


def test_panels_checks_kalshi_books_and_options_survive_junk():
    html = ui_panels.checks_html({"profile_checks": [
        {"status": "pass", "label": "L5", "detail": "ok"}, "junk", None]})
    assert "Last 5" in html
    assert ui_panels.checks_html("junk") == ""
    assert ui_panels.kalshi_quote({"kalshi": {"ask_cents": 0}}) is None
    assert ui_panels.kalshi_quote({"kalshi": {"ask_cents": 100}}) is None
    assert ui_panels.kalshi_quote({"kalshi": {"ask_cents": "42.6"}})["ask_cents"] == 43
    assert ui_panels.books_pct({"prob_market": 0.55}) == 0.55  # percent, a long shot
    assert ui_panels.books_pct({"prob_market": float("nan")}) is None
    assert ui_panels.books_pct({"prob_market": 140}) is None
    out = ui_panels.options_html({
        "market": "Points",
        "options": [
            {"pick": "Over 20.5", "market": "Points", "hit_pct": "nan",
             "push_pct": "inf", "price": -50, "book": "Book",
             "books": [{"book": "A", "price": -110}, "junk"],
             "kalshi": {"ask_cents": 0, "depth": "inf"}},
            {"pick": "Over 21.5", "market": "Points", "hit_pct": 55,
             "price": 120, "book": "Book"},
        ],
        "best_value": {"pick": "Over 21.5", "market": "Points",
                       "hit_pct": "bad", "ev_best": "nan", "price": 120,
                       "book": "Book"},
    })
    assert "Most likely to hit" in out and "Best value" in out
    assert "nan" not in out.lower() and "inf" not in out.lower()


def test_panels_slate_hero_roi_calibration_empty_and_huge():
    assert "0 games" in ui_panels.slate_html("junk")
    assert "15 games" in ui_panels.slate_html(
        {"NBA": (10, None), "NHL": ("5", None), "bad": ("nan", None)})
    hero = ui_panels.hero_html([
        {"verdict": "PLAY", "ev": "nan"}, {"verdict": "PLAY", "ev": 4.2},
        {"verdict": "PENDING"}, "junk",
    ])
    assert "<b>2</b>" in hero and "+4.2%" in hero
    assert ui_panels.roi_bars([{"sport": "NBA", "roi": "nan"}]) == ""
    roi = ui_panels.roi_bars(
        [{"sport": f"S{i}", "market": "M", "roi": 0.1} for i in range(50)])
    assert roi.count("roi-row") == 12
    assert ui_panels.calibration_svg([], [], []) == ""
    svg = ui_panels.calibration_svg(
        ["a", "b"], [0.5, "nan", 2], [0.6, 0.7])
    assert "<svg" in svg and "nan" not in svg.lower()
    assert ui_panels.spark_html("junk") == ""
    assert ui_panels.spark_html([True] * 100).count("<i ") == 30
    assert ui_panels.edge_html({"edge_pp": float("nan"), "ev": "inf"}) == ""


def test_app_source_wires_guards_and_visible_caps():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as f:
        src = f.read()
    # Integration points that cannot run here without Streamlit/core:
    # stale widget state is repaired before creation, prefs are
    # sanitized on load/save, and huge renders cap with a caption.
    for needle in (
        "ui_guard.sanitize_ui_prefs",
        "repair_slider_state(st.session_state, \"f_h2h\"",
        "repair_slider_state(st.session_state, \"f_min_prob\"",
        "repair_choices_state(\n        st.session_state, f\"mk_{sport}_{profile_name}\"",
        "MAX_GAMES",
        "Showing the first {len(shown_games)} of {total_games}",
        "MAX_NEWS",
        "clean_parsed",
        "repair_choice_state(st.session_state, \"section\"",
        "parlay_legs(st.session_state.get(\"parlay\"))",
    ):
        assert needle in src, needle
    assert "float(_prefs.get(\"h2h_min\")" not in src
    assert "int(_prefs.get(\"min_prob\")" not in src
    assert "int(_prefs.get(\"stale_min\")" not in src
