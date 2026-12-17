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


if __name__ == "__main__":
    test_alt_lines_of_a_highlighted_ladder_grade_as_no()
    print("graded record headline ok")
