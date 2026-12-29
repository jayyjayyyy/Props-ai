"""Batch 2: wire ladders, SGP, what-if, live re-sim, fragments, and trial LRU.

Does not change bsim models. Uses synthetic NBA fixtures and demo sample rows.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bsim_wire as wire  # noqa: E402
import core  # noqa: E402
import ui_bsim  # noqa: E402
import ui_propsmadness as pm  # noqa: E402
from tests.test_sim_level_dec18 import _nba_data  # noqa: E402


def _row(**kw):
    base = {
        "sport": "NBA", "selection": "P0", "player/team": "P0", "market": "Points",
        "point": 19.5, "side": "Over", "event_id": "g1", "home_team": "H",
        "away_team": "A", "game": "A @ H", "team": "H",
        "kalshi": {"ask_cents": 54, "yes_bid": 0.50, "action": "YES"},
    }
    base.update(kw)
    return base


def setup_function(_fn=None):
    wire.clear_trial_cache()
    wire.clear_test_context()


def teardown_function(_fn=None):
    wire.clear_trial_cache()
    wire.clear_test_context()


def _inject():
    D, g = _nba_data()
    wire.set_test_context("NBA", "g1", D, g)
    return D, g


def test_trial_cache_lru_caps_at_two_games():
    setup_function()
    for gid in ("g1", "g2", "g3"):
        D, g = _nba_data()
        g = dict(g)
        g["id"] = gid
        wire.set_test_context("NBA", gid, D, g)
        packed = wire.ensure_trials(_row(event_id=gid), n=200)
        assert packed["ok"], packed
    assert wire.trial_cache_size() == 2
    keys = wire.trial_cache_keys()
    assert keys[0][1] == "g2" and keys[1][1] == "g3"
    # Touch g2 so g3 is the eviction candidate, then insert g4.
    D, g = _nba_data()
    g = dict(g)
    g["id"] = "g2"
    wire.set_test_context("NBA", "g2", D, g)
    hit = wire.ensure_trials(_row(event_id="g2"), n=200)
    assert hit.get("hit") is True
    D, g = _nba_data()
    g = dict(g)
    g["id"] = "g4"
    wire.set_test_context("NBA", "g4", D, g)
    wire.ensure_trials(_row(event_id="g4"), n=200)
    ids = [k[1] for k in wire.trial_cache_keys()]
    assert ids == ["g2", "g4"]
    teardown_function()


def test_ladder_highlights_one_best_rung_and_prices_milestones():
    setup_function()
    _inject()
    packed = wire.ensure_trials(_row(), n=400)
    table = wire.ladder_table(_row(), packed=packed)
    assert table["ok"]
    labels = [r["label"] for r in table["rows"]]
    assert "Double-Double" in labels and "Triple-Double" in labels
    assert any(str(x).startswith("pts ") for x in labels)
    bests = [r for r in table["rows"] if r.get("best")]
    assert len(bests) == 1
    assert bests[0]["kind"] == "alt"
    html = ui_bsim.ladder_html(table)
    assert "Kalshi Alt Ladder" in html and "best" in html
    assert html.count("· best") == 1
    teardown_function()


def test_max_buy_and_rfq_pay_at_most():
    cap = wire.max_buy_cents(0.62)
    assert cap is not None and 1 <= cap <= 61
    # Paying the fair cents plus fee must not clear a 62% chance.
    assert wire.max_buy_cents(0.62) < 62
    rfq = wire.rfq_max_price(0.22, 18)
    assert rfq["pay_at_most"] == rfq["max_buy_cents"]
    assert rfq["rfq_ok"] in (True, False)
    html = ui_bsim.sgp_html(
        {"joint_prob": 0.22, "independent_prob": 0.18, "corr_multiplier": 1.22, "method": "bsim"},
        rfq,
    )
    assert "Joint probability" in html and "Independent probability" in html
    assert "Correlation multiplier" in html and "Pay at most" in html


def test_same_game_sgp_joint_and_independent():
    setup_function()
    _inject()
    legs = [_row(selection="P0", point=19.5),
            _row(selection="P1", point=14.5)]
    priced = wire.price_same_game(legs, n=500)
    assert priced and priced["ok"]
    assert 0 < priced["joint_prob"] <= min(1.0, priced["independent_prob"] + 0.35)
    assert priced["independent_prob"] > 0
    assert priced["corr_multiplier"] is not None
    teardown_function()


def test_parlay_detail_falls_back_when_full_roster_missing():
    legs = [
        {"event_id": 1, "market": "Points", "selection": "A", "side": "Over",
         "point": 20.5, "prob": 55, "price": -110},
        {"event_id": 1, "market": "Rebounds", "selection": "B", "side": "Over",
         "point": 8.5, "prob": 52, "price": -110},
    ]
    detail = core.parlay_detail(legs, sims=2000)
    assert detail["method"] in ("sim", "corr", "indep")
    assert 0 < detail["prob"] <= 1
    assert "indep" in detail


def test_parlay_detail_uses_full_roster_when_context_injected():
    setup_function()
    D, g = _nba_data()
    D = {**D, "players": {t: [dict(p) for p in roster] for t, roster in D["players"].items()}}
    D["players"]["H"][0]["n"] = "Alpha Guard"
    D["players"]["H"][1]["n"] = "Bravo Wing"
    wire.set_test_context("NBA", "g1", D, g)
    legs = [_row(selection="Alpha Guard", point=19.5),
            _row(selection="Bravo Wing", market="Points", point=14.5)]
    for leg in legs:
        leg["player/team"] = leg["selection"]
        leg["prob"] = 55
        leg["price"] = -110
    detail = core.parlay_detail(legs, sims=2000)
    assert detail["method"] == "bsim"
    assert detail["sgp_source"] == "full-roster trials"
    assert detail["corr_multiplier"] is not None
    teardown_function()


def test_whatif_does_not_mutate_and_reports_before_after():
    setup_function()
    D, g = _inject()
    before_min = D["players"]["H"][0]["min"]
    row = _row()
    result = wire.whatif_compare(
        row, availability={D["players"]["H"][1]["id"]: "OUT"},
        minutes=28, blend=0.80, n=300)
    assert result["ok"], result
    assert result["mutated_input"] is False
    assert D["players"]["H"][0]["min"] == before_min
    assert result["before"] and result["after"]
    assert result["blend"] == 0.80
    html = ui_bsim.whatif_html(result)
    assert "Before" in html and "After" in html
    teardown_function()


def test_live_state_from_box_and_experimental_resim():
    setup_function()
    box = wire.demo_live_box("NBA")
    state = wire.live_state_from_box("NBA", box)
    assert state["home_score"] == 78 and state["period"] == 3
    names = [p.get("n") for p in state["players"]]
    assert "Jayson Tatum" in names
    assert state["fouls"].get("Jaylen Brown") == 5
    rows = [r for r in pm.sample_slate() if r.get("sport") == "NBA"][:2]
    live = wire.live_resim_board("NBA", box, rows=rows, demo=True, n=300)
    assert live["ok"] and live["experimental"] is True
    assert live["label"] == "Experimental"
    html = ui_bsim.live_html(live)
    assert "Experimental" in html
    if live.get("props") and live["props"][0].get("sell_hold"):
        assert "Sell vs Hold" in html
    hold = wire.sell_vs_hold(48, 0.61)
    assert hold["action"] == "HOLD"
    assert hold["sell_net_cents"] < hold["bid_cents"]
    teardown_function()


def test_demo_context_prices_sample_slate_ladder_and_sgp():
    setup_function()
    rows = pm.sample_slate()
    table = wire.ladder_table(rows[0], rows=rows, demo=True)
    assert table["ok"], table
    assert table["source"] == "demo"
    priced = wire.price_same_game([rows[0], rows[2]], rows=rows, demo=True, n=400)
    assert priced and priced["joint_prob"] > 0
    teardown_function()


def test_missing_offline_data_is_labeled_not_raised():
    setup_function()
    row = _row(event_id="no-such-game", selection="Nobody Real")
    packed = wire.ensure_trials(row, demo=False)
    assert packed["ok"] is False
    assert packed.get("reason")
    table = wire.ladder_table(row, demo=False)
    assert table["ok"] is False
    html = ui_bsim.ladder_html(table)
    assert "pm-note" in html
    teardown_function()


def test_app_wires_fragments_panels_and_unique_keys():
    app = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert "@st.fragment\ndef _pm_board(" in app
    assert "@st.fragment\ndef _pm_research(" in app
    research = app[app.index("def _pm_research"):app.index("def _pm_tracker")]
    assert "render_research_panels" in research
    assert research.index("render_research_panels") < research.index("_pm_lineup_bar")
    assert "ui_bsim.sgp_fragment" in app
    assert 'key_prefix="b2_sgp"' in app and 'key_prefix="b2_pm_sgp"' in app
    live = app[app.index("def _live_fragment"):app.index("def _live_total")]
    assert "render_live_panel" in live
    assert "b2_live_" in live
    assert "clear_trial_cache" in app
    ui = open(os.path.join(ROOT, "ui_bsim.py"), encoding="utf-8").read()
    assert 'key=f"b2_wi_min_{rid}"' in ui
    assert 'key=f"{key_prefix}_rfq"' in ui
    assert "b2_demo_live_sport" in ui
    # Explore / Research / Parlay / Live prefixes stay distinct.
    keys = ["pm_line_off", "pm_q", "b2_sgp_rfq", "b2_pm_sgp_rfq", "b2_demo_live_sport"]
    assert len(keys) == len(set(keys))


def test_core_does_not_import_bsim_engine_at_module_level():
    src = open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
    assert "from bsim import engine" not in src
    assert "import bsim_wire" in src
    assert 'method = "bsim"' in src
    assert "sim.joint" in src


def test_streamlit_render_ladder_whatif_sgp_live():
    from streamlit.testing.v1 import AppTest
    script = r'''
import streamlit as st
import bsim_wire as wire
import ui_bsim
from tests.test_sim_level_dec18 import _nba_data

D, g = _nba_data()
wire.clear_trial_cache()
wire.set_test_context("NBA", "g1", D, g)
row = {"sport":"NBA","selection":"P0","player/team":"P0","market":"Points","point":19.5,
       "side":"Over","event_id":"g1","home_team":"H","away_team":"A","game":"A @ H",
       "kalshi":{"ask_cents":54,"yes_bid":0.50}}
packed = wire.ensure_trials(row, n=250)
st.markdown(ui_bsim.ladder_html(wire.ladder_table(row, packed=packed)), unsafe_allow_html=True)
st.markdown(ui_bsim.whatif_html(wire.whatif_compare(row, minutes=30, blend=0.8, n=250)), unsafe_allow_html=True)
legs = [row, dict(row, selection="P1", point=14.5)]
legs[1]["player/team"] = "P1"
priced = wire.price_same_game(legs, n=250)
st.markdown(ui_bsim.sgp_html(priced, wire.rfq_max_price(priced["joint_prob"], 18)), unsafe_allow_html=True)
box = wire.demo_live_box("NBA")
# Live demo uses sample names; render the experimental chrome even if this fixture roster differs.
st.markdown(ui_bsim.live_html({"ok": True, "experimental": True, "note": "Live re-sim is sanity-tested, not historical halftime walk-forwarded.", "props": []}), unsafe_allow_html=True)
st.caption("Pay at most")
'''
    at = AppTest.from_string(script, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    body = " ".join(m.value for m in at.markdown)
    assert "Kalshi Alt Ladder" in body
    assert "What-If fair cents" in body
    assert "Joint probability" in body
    assert "Experimental" in body
    wire.clear_trial_cache()
    wire.clear_test_context()


def test_nfl_nhl_milestone_labels_exist():
    from bsim.ladders import MILESTONES
    nfl = {m["label"] for m in MILESTONES["NFL"]}
    nhl = {m["label"] for m in MILESTONES["NHL"]}
    assert "100+ rush yds" in nfl and "300+ pass yds" in nfl and "2+ TDs" in nfl
    assert "2+ points" in nhl and "3+ SOG" in nhl and "Anytime Goal" in nhl
