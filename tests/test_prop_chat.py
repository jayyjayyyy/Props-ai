"""Ask AI: prop context, per-prop history, and the no-key / error fallback."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core  # noqa: E402
import prop_chat  # noqa: E402
import ui_propsmadness as pm  # noqa: E402


def _rows():
    rows = pm.sample_slate()
    tatum = next(r for r in rows if r["selection"] == "Jayson Tatum" and r["market"] == "Points")
    cold = next(r for r in rows if r["selection"] == "RJ Barrett")
    return tatum, cold


def _patch_gemini(fake, key="test-key"):
    old_key, old_fn = core.GEMINI_KEY, core.gemini
    core.GEMINI_KEY = key
    core.gemini = fake
    return old_key, old_fn


def _restore(saved):
    core.GEMINI_KEY, core.gemini = saved


def test_context_and_prompt_stay_inside_one_prop():
    tatum, cold = _rows()
    ctx = prop_chat.build_context(tatum)
    text = prop_chat.system_prompt(ctx)
    assert ctx["player"] == "Jayson Tatum"
    assert "New York Knicks" in ctx["opponent"]
    assert ctx["market"] == "Points"
    assert ctx["line"] == "27.5"
    assert ctx["verdict"] == "PLAY"
    assert "FanDuel" in ctx["odds"]
    assert ctx["ev"] and ctx["edge"]
    assert ctx["l10"] and ctx["home"] and ctx["away"] and ctx["h2h"]
    assert ctx["situation"]  # rest / home / away from the card
    assert ctx["sim"] and "median" in ctx["sim"]
    assert ctx["model_proj"] == ""  # sample card has no projection
    names = [g["name"] for g in ctx["gates"]]
    assert names[:5] == ["Lineup", "Price", "Matchup", "Situation", "Risk"]
    lineup = next(g for g in ctx["gates"] if g["name"] == "Lineup")
    assert lineup["status"] == "pass" and lineup["reason"] == "Active, usual minutes"
    assert "Never invent" in text
    assert "guarantee" in text
    assert "not in this prop's data" in text  # model projection is blank
    assert "Active, usual minutes" in text
    assert "Jayson Tatum" in text and "RJ Barrett" not in text
    assert "Questionable" not in text
    assert "trust the prop data" in text
    # A different prop builds a different prompt.
    other = prop_chat.system_prompt(prop_chat.build_context(cold))
    assert "RJ Barrett" in other and "Jayson Tatum" not in other
    assert "Cold vs this defense" in other


def test_starters_follow_the_verdict():
    tatum, cold = _rows()
    play = prop_chat.starter_questions(tatum)
    passed = prop_chat.starter_questions(cold)
    assert play[0] == "Why is this a PLAY?"
    assert passed[0] == "Why is this a PASS?"
    assert play[1] == "What's the biggest risk?"
    assert play[2] == "How does the line compare?"
    assert len(play) == 3 and len(passed) == 3


def test_adjusted_line_does_not_reuse_posted_hit_rates():
    tatum, _ = _rows()
    posted = prop_chat.build_context(tatum)
    moved = prop_chat.build_context(tatum, line=tatum["point"] - 5)
    assert moved["line_adjusted"] is True
    assert moved["posted_line"] == "27.5"
    assert moved["line"] == "22.5"
    assert "posted-line sim" in moved["sim"]
    # The on-screen line is easier, so the last-10 rate cannot be copied blindly
    # from the posted-line summary when both are present.
    assert moved["l10"] and moved["l10"] != posted["l10"]
    prompt = prop_chat.context_text(moved)
    assert "Posted line: 27.5" in prompt
    assert "Line: 22.5" in prompt


class _Session:
    """Minimal stand-in for Streamlit session_state, which is not a dict."""

    def __init__(self):
        self._d = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def __setitem__(self, key, value):
        self._d[key] = value


def test_session_state_object_keeps_open_flag_and_history():
    tatum, _cold = _rows()
    pid = prop_chat.prop_id(tatum)
    state = _Session()
    assert not prop_chat.is_open(state, pid)
    prop_chat.set_open(state, pid, True)
    assert prop_chat.is_open(state, pid)
    prop_chat.append_turn(state, pid, "Why is this a PLAY?", "Stored verdict: PLAY.")
    assert prop_chat.history(state, pid)[1][1] == "Stored verdict: PLAY."
    prop_chat.set_note(state, pid, prop_chat.KEY_NOTE)
    assert prop_chat.KEY_NOTE in prop_chat.note_for(state, pid)
    prop_chat.clear_history(state, pid)
    assert prop_chat.history(state, pid) == []
    assert prop_chat.note_for(state, pid) == ""
    assert prop_chat.is_open(state, pid)


def test_histories_stay_on_their_own_prop():
    tatum, cold = _rows()
    a, b = prop_chat.prop_id(tatum), prop_chat.prop_id(cold)
    assert a and a != b
    state = {}
    prop_chat.append_turn(state, a, "Why is this a PLAY?", "Because the gates passed.")
    prop_chat.append_turn(state, b, "What's the biggest risk?", "The ankle alert.")
    assert prop_chat.history(state, a) == [
        ("user", "Why is this a PLAY?"),
        ("model", "Because the gates passed."),
    ]
    assert prop_chat.history(state, b) == [
        ("user", "What's the biggest risk?"),
        ("model", "The ankle alert."),
    ]
    prop_chat.set_note(state, a, prop_chat.KEY_NOTE)
    prop_chat.clear_history(state, a)
    assert prop_chat.history(state, a) == []
    assert prop_chat.note_for(state, a) == ""
    assert prop_chat.history(state, b)[0][1] == "What's the biggest risk?"
    assert prop_chat.note_for(state, b) == ""
    # Opening one prop does not open the other.
    prop_chat.set_open(state, a, True)
    assert prop_chat.is_open(state, a) and not prop_chat.is_open(state, b)
    # A live call for Tatum receives only Tatum's thread and Tatum's data.
    captured = {}

    def fake(contents, system=None, search=True):
        captured["contents"] = contents
        captured["system"] = system
        captured["search"] = search
        return "The card's own numbers only."

    saved = _patch_gemini(fake)
    try:
        prop_chat.append_turn(state, a, "How does the line compare?", "Posted 27.5.")
        text, note = prop_chat.answer(
            tatum, "How does the line compare?",
            history=prop_chat.history(state, a), allow_live=True)
    finally:
        _restore(saved)
    assert text == "The card's own numbers only."
    assert note is None
    assert captured["search"] is False
    blob = str(captured["contents"])
    assert "Posted 27.5." in blob and "The ankle alert." not in blob
    assert "Jayson Tatum" in captured["system"] and "RJ Barrett" not in captured["system"]


def test_missing_key_and_demo_use_the_stored_card():
    tatum, cold = _rows()
    called = {"n": 0}

    def boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("gemini should not be called")

    saved = _patch_gemini(boom, key="")
    try:
        text, note = prop_chat.answer(tatum, "Why is this a PLAY?", allow_live=True)
        cold_text, cold_note = prop_chat.answer(cold, "What's the biggest risk?", allow_live=True)
        news, _news_note = prop_chat.answer(tatum, "Any beat-reporter news today?", allow_live=True)
        injury, _injury_note = prop_chat.answer(cold, "Any injury news?", allow_live=True)
        line, _line_note = prop_chat.answer(tatum, "How does the line compare?", allow_live=True)
    finally:
        _restore(saved)
    assert called["n"] == 0
    assert "GEMINI_API_KEY" in note and "GEMINI_API_KEY" in cold_note
    assert "Streamlit secrets" in note and "environment" in note
    assert "Active, usual minutes" in text
    assert "Stored verdict: PLAY" in text
    assert prop_chat.ESTIMATE in text
    assert "Cold vs this defense" in cold_text
    assert "Questionable" in cold_text
    assert "No Kelly size is stored" in cold_text
    assert "Recent news isn't in this prop's data." in news
    assert "Questionable" in injury
    assert "Recent news isn't" not in injury
    assert "27.5" in line and "median 29" in line
    assert "A model projection isn't in this prop's data." in line
    assert "Traceback" not in text

    saved = _patch_gemini(boom, key="present")
    try:
        demo, demo_note = prop_chat.answer(tatum, "Why is this a PLAY?", allow_live=False)
    finally:
        _restore(saved)
    assert called["n"] == 0
    assert "Active, usual minutes" in demo
    assert "Demo mode" in demo_note and "GEMINI_API_KEY" in demo_note


def test_api_error_falls_back_without_a_traceback():
    tatum, _ = _rows()
    row = dict(tatum)
    row["units"] = 1.5
    row["risks"] = ["Books disagree (8 pts apart)"]

    def boom(*_a, **_k):
        raise RuntimeError("Traceback (most recent call last): GEMINI_API_KEY=sk-live")

    saved = _patch_gemini(boom, key="live-key")
    try:
        text, note = prop_chat.answer(row, "What's the biggest risk?", allow_live=True)
        empty, empty_note = prop_chat.answer(row, "Why is this a PLAY?", allow_live=True)
    finally:
        _restore(saved)
    # Second call: gemini returns the stock failure string, still a fallback.
    core.gemini = lambda *_a, **_k: "I couldn't get an answer just now. Try asking again."
    core.GEMINI_KEY = "live-key"
    try:
        empty, empty_note = prop_chat.answer(row, "Why is this a PLAY?", allow_live=True)
    finally:
        core.GEMINI_KEY, core.gemini = saved
    assert "Books disagree (8 pts apart)" in text
    assert "1.5% of bankroll" in text
    assert "sk-live" not in text and "Traceback" not in text
    assert "GEMINI_API_KEY" in note
    assert "didn't respond" in note
    assert prop_chat.ESTIMATE in text
    assert "Active, usual minutes" in empty
    assert empty_note == prop_chat.ERROR_NOTE
    assert "sk-live" not in empty


def test_blank_question_and_broken_gates_do_not_raise():
    text, note = prop_chat.answer({"gates": {"Lineup": "pass", "Price": None, "Risk": ("fail",)}},
                                  "   ", allow_live=False)
    assert text == "" and note is None
    broken = {"selection": "A", "market": "Points", "gates": {"Lineup": "pass", "Price": None,
                                                              "Risk": ("fail",)},
              "risks": ["thin book"], "units": 0.5}
    ctx = prop_chat.build_context(broken)
    assert any(g["name"] == "Matchup" and g["status"] == "not stored" for g in ctx["gates"])
    risk_gate = next(g for g in ctx["gates"] if g["name"] == "Risk")
    assert risk_gate["status"] == "fail"
    answer, note = prop_chat.answer(broken, "What's the biggest risk?", allow_live=False)
    assert "thin book" in answer and "0.5% of bankroll" in answer
    assert "GEMINI_API_KEY" in note
    assert prop_chat.history({}, "missing") == []


def test_ask_ai_is_on_research_and_off_the_board_cards():
    app = open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8").read()
    card = app[app.index("def _pm_card_actions"):app.index("def _pm_board")]
    # The board shows compact rows; a row opens Research, where Ask AI lives.
    assert "prop_chat.render" not in card
    rows = app[app.index("def _pm_card_row"):app.index("def _pm_card_actions")]
    assert "prop_chat.render" not in rows and "_pm_open_row" in rows
    research = app[app.index("def _pm_research"):app.index("def _pm_tracker")]
    assert research.index("research_head") < research.index("prop_chat.render")
    assert research.index("prop_chat.render") < research.index("chart_html")
    css = pm.CSS
    assert "st-key-askai_" in css and "min-height: 44px" in css
    assert "GEMINI_API_KEY" in open(
        os.path.join(os.path.dirname(__file__), "..", "README.md"), encoding="utf-8").read()
