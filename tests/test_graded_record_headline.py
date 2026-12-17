"""grade_boards stores one PLAY/HIGH per ladder: the board headline. Alt
lines of the same player/market/side (correlated, win or lose together)
used to be graded as separate PLAY rows, so one prop counted two or three
times in the hit rate and in every learner that filters on verdict."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import core  # noqa: E402
from test_board_payload_compact import _row  # noqa: E402


def test_alt_lines_of_a_highlighted_ladder_grade_as_no():
    main = _row(1)                                   # Over 27.5, PLAY, main line
    alt = {**json.loads(json.dumps(main)), "point": 28.5, "pick": "Over 28.5",
           "prob": 50.1, "price": 120, "best odds": "+120", "alt": True, "alt_only": True,
           "verdict": "HIGH"}
    alt["book_lines"] = [{**b, "line": 28.5} for b in alt["book_lines"]]
    other = {**json.loads(json.dumps(_row(2))), "verdict": "HIGH"}  # a different player
    stored = [main, alt, other]
    start = datetime.now(timezone.utc) - timedelta(hours=6)
    outcomes = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board" and params.get("select") == "rows":
            return [{"rows": stored}]
        if method == "GET" and table == "props_board":
            return [{"event_id": "abc123", "sport": "NBA", "home_team": "New York Knicks",
                     "away_team": "Boston Celtics", "commence_time": start.isoformat(),
                     "pulled_at": start.isoformat()}]
        if method == "POST" and table == "props_outcomes":
            outcomes.extend(json)
            return None
        if method == "PATCH":
            return None
        raise AssertionError((method, table, params))

    old = core.sb, core.SB_ON, core.espn_match, core.grade_one
    core.sb, core.SB_ON = fake_sb, True
    core.espn_match = lambda *a, **k: ({}, {"status": {"type": {"completed": True}}})
    core.grade_one = lambda *a, **k: ("win", 31)
    try:
        core.grade_boards()
    finally:
        core.sb, core.SB_ON, core.espn_match, core.grade_one = old
    by = {(o["selection"], o["point"]): o["verdict"] for o in outcomes}
    assert by[("Player 1", 27.5)] == "PLAY"      # the headline keeps its verdict
    assert by[("Player 1", 28.5)] == "NO"        # the alt line is an option, not a second play
    assert by[("Player 2", 27.5)] == "HIGH"      # other ladders untouched
    assert sum(v in ("PLAY", "HIGH") for v in by.values()) == 2




def test_consensus_from_books_rebuilds_a_missing_anchor():
    import learn
    bp = {"betmgm": 0.6392, "bovada": 0.6603, "fanduel": 0.675, "pinnacle": 0.6899,
          "draftkings": 0.6872, "_meta_ev": 5.9, "_meta_p_canonical": 0.728,
          "kalshi_ask_cents": 70, "underdog": 0.5}
    c = learn.consensus_from_books(bp)
    assert c is not None and abs(c - 0.6642) < 0.001  # Pinnacle x3, underdog x0.5, meta keys skipped
    assert learn.consensus_from_books({"bovada": 0.6, "fanduel": 0.62}) is None  # < 3 books
    assert learn.consensus_from_books({"underdog": 0.6, "bovada": 0.6, "fanduel": 0.62}) is None
    assert learn.consensus_from_books(None) is None


def test_graded_rows_fills_market_prob_from_books():
    rows = [{"pick_key": "a", "market_prob": None, "commence_time": "2026-12-12T00:00:00Z",
             "book_probs": {"betmgm": 0.64, "fanduel": 0.67, "draftkings": 0.69}, "result": "win"},
            {"pick_key": "b", "market_prob": 0.55, "commence_time": "2026-12-12T00:00:00Z",
             "book_probs": {"betmgm": 0.64, "fanduel": 0.67, "draftkings": 0.69}, "result": "win"}]
    old = core._paged, core.SB_ON
    core._paged = lambda table, params, **k: [dict(r) for r in rows] if table == "props_outcomes" else []
    core.SB_ON = True
    try:
        out = core.graded_rows("market_prob,book_probs,result,commence_time")
    finally:
        core._paged, core.SB_ON = old
    by = {r["pick_key"]: r for r in out}
    assert abs(by["a"]["market_prob"] - 0.6667) < 0.001 and by["a"].get("market_prob_rebuilt")
    assert by["b"]["market_prob"] == 0.55 and not by["b"].get("market_prob_rebuilt")


def test_graded_rows_drops_scale_corrupted_longshots():
    rows = [{"pick_key": "dog", "prob": 0.70, "market_prob": 0.70, "commence_time": "2026-12-16T00:00:00Z",
             "book_probs": {"betmgm": 0.0123, "onexbet": 0.0014, "everygame": 0.0147}, "result": "loss"},
            {"pick_key": "ok", "prob": 0.012, "market_prob": 0.011, "commence_time": "2026-12-16T00:00:00Z",
             "book_probs": {"betmgm": 0.0123, "onexbet": 0.0014, "everygame": 0.0147}, "result": "loss"}]
    old = core._paged, core.SB_ON
    core._paged = lambda table, params, **k: [dict(r) for r in rows] if table == "props_outcomes" else []
    core.SB_ON = True
    try:
        out = core.graded_rows("prob,market_prob,book_probs,result,commence_time")
    finally:
        core._paged, core.SB_ON = old
    assert [r["pick_key"] for r in out] == ["ok"]


if __name__ == "__main__":
    test_alt_lines_of_a_highlighted_ladder_grade_as_no()
    test_consensus_from_books_rebuilds_a_missing_anchor()
    test_graded_rows_fills_market_prob_from_books()
    test_graded_rows_drops_scale_corrupted_longshots()
    print("graded record headline ok")
