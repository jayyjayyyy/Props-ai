"""My bets > Add a bet: type a slip, check the legs, save it as a graded ticket."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import quickadd  # noqa: E402

START = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()


def _src():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as fh:
        return fh.read()


def _row(line=25.5):
    return {"event_id": "e1", "sport": "NBA", "home": "Boston Celtics", "away": "Los Angeles Lakers",
            "game": "Los Angeles Lakers @ Boston Celtics", "commence": START, "market": "Points",
            "selection": "LeBron James", "side": "Over", "point": line, "prob": 55.0, "price": -115,
            "book": "FanDuel", "ev": 1.0, "best odds": "-115", "pick": "LeBron James Over 25.5"}


def _screen():
    """The section alone, with a fake database and board."""
    def app():
        import streamlit as st
        import tests_add_bet_ns as ns
        ns.run(st)
    from streamlit.testing.v1 import AppTest
    import types
    import hashlib
    import experience as ex
    import ui_guard
    import slip
    from zoneinfo import ZoneInfo
    src = _src()
    saved = []
    ns = types.ModuleType("tests_add_bet_ns")
    ns.__dict__.update(core=core, quickadd=quickadd, slip=slip, ui_guard=ui_guard, hashlib=hashlib,
                       execution=ex, SB_ON=True, SPORTS=core.SPORTS, ts=core.ts,
                       LOCAL_TZ=ZoneInfo("America/New_York"), refresh_record=lambda: None,
                       tickets_section=lambda *a: None, scoreboard=__import__("scoreboard"), decimal=core.decimal, fmt_odds=core.fmt_odds, parse_odds=slip.to_odds,
                       read_leg=lambda leg, sports: _row() if "LeBron" in leg["player"] else None)

    def cut(a, b):
        exec(compile(src[src.index(a):src.index(b)], a, "exec"), ns.__dict__)

    from concurrent.futures import ThreadPoolExecutor
    ns.ThreadPoolExecutor = ThreadPoolExecutor

    def run(st):
        ns.st = st
        cut("def read_legs(legs, sports_for):", "def read_leg(leg, sports):")   # the real one, threads and all
        cut("def _ticket_rows(rows):", "def save_ticket_ui(")
        ns.upload_bet_tab("NBA")
    ns.run = run
    sys.modules["tests_add_bet_ns"] = ns
    core_save = core.save_ticket
    core.save_ticket = lambda rows, **k: saved.append((rows, k))
    return AppTest.from_function(app, default_timeout=30), saved, core_save


def _use(text, odds, uncheck=False):
    at, saved, old = _screen()
    try:
        at.run()
        assert not at.exception, at.exception
        at.text_area[0].set_value(text)
        at.button(key="ub_read").click().run()
        assert not at.exception, at.exception
        if uncheck:
            at.checkbox[0].uncheck()
        next(t for t in at.text_input if t.label == "Total odds").set_value(odds)
        next(b for b in at.button if "Save" in b.label).click().run()
        assert not at.exception, at.exception
        return at, saved
    finally:
        core.save_ticket = old


def test_typed_single_saves_with_its_game():
    at, saved = _use("LeBron James over 25.5 points -110", "-110")
    rows, k = saved[0]
    assert len(rows) == 1 and rows[0]["event_id"] == "e1" and k["price"] == -110
    assert "Saved" in at.success[0].value and at.text_area[0].value == ""


def test_leg_with_no_game_stays_on_the_ticket_ungraded():
    _, saved = _use("LeBron James over 25.5 points -110\nSomeone Unknown over 5.5 assists -120", "+250")
    rows, _ = saved[0]
    assert len(rows) == 2 and not rows[1].get("event_id")
    assert rows[1]["selection"] == "Someone Unknown" and rows[1]["side"] == "Over"


def test_unchecked_leg_is_kept_but_not_graded():
    _, saved = _use("LeBron James over 25.5 points -110", "-110", uncheck=True)
    assert len(saved[0][0]) == 1 and not saved[0][0][0].get("event_id")


def test_missing_odds_are_asked_for_not_guessed():
    at, saved = _use("LeBron James over 25.5 points", "")
    assert saved == [] and at.error


def test_your_line_is_saved_when_the_board_has_another():
    _, saved = _use("LeBron James over 27.5 points +120", "+120")
    r = saved[0][0][0]
    assert r["point"] == 27.5 and r["price"] == 120 and r["prob"] is None
    assert core._pick_payload(r, START)["prob"] is None


def test_analyze_keeps_legs_it_could_not_read():
    src = _src()
    assert "_ticket_rows(rows) + [_unread_leg_row(x) for x in unread]" in src


def test_section_is_in_my_bets_and_one_tap_from_tracker():
    src = _src()
    pages = src[src.index("PAGES = {"):src.index("\nSECTIONS = ")]
    assert "📸 Add a bet" in pages.split("My bets", 1)[1].split("]", 1)[0]
    assert 'section == "📸 Add a bet"' in src and 'key="tracker_add_bet"' in src


def test_learning_reads_a_saved_leg_without_a_chance():
    import learn
    rows = [{"pick_key": f"k{i}{m}", "sport": "NBA", "event_id": f"e{i}", "commence_time": START,
             "market": m, "selection": "A B", "side": "Over", "point": 9.5, "price": -110,
             "prob": None, "market_prob": None, "model_prob": 0.55, "model_checks": {"l5": 0.5},
             "sim_prob": None, "book_probs": {}, "result": "win" if i % 2 else "loss", "verdict": None,
             "board_pulled_at": None} for i in range(40) for m in ("Points", "Rebounds", "Assists")]
    old = core._graded_picks, core._line_history
    core._graded_picks = lambda: rows
    core._line_history = lambda ev: {}
    try:
        core._learn_impl()
    finally:
        core._graded_picks, core._line_history = old
        learn.fit([])


def test_training_skips_games_the_app_already_graded():
    asked = []

    def paged(table, params, **k):
        asked.append(table)
        return [{"event_id": "h1"}] if table == "props_picks" else [{"event_id": "b1"}]
    old = core._paged, core.SB_ON
    core._paged, core.SB_ON = paged, True
    try:
        assert core.backfilled_events("NBA") == {"h1", "b1"}
    finally:
        core._paged, core.SB_ON = old
    assert "props_board" in asked
