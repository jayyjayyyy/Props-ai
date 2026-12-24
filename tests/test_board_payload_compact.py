"""Board payload compaction: stored rows v2 round-trips exactly, old
boards still load/grade, and the packed form is materially smaller."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402

BOOKS = [("Pinnacle", "pinnacle"), ("DraftKings", "draftkings"),
         ("FanDuel", "fanduel"), ("BetMGM", "betmgm"),
         ("Caesars", "williamhill_us"), ("Kalshi", "kalshi")]


def _row(i=0, **extra):
    bl, bp, prices = [], {}, {}
    for j, (title, code) in enumerate(BOOKS):
        fair = round(51.0 + j * 0.3, 1)
        bl.append({"book": title, "line": 27.5, "price": -105 - j,
                   "fair": fair, "converted": j == 5, "sharp": j == 0})
        bp[code] = round(fair / 100 + 0.0003, 4)
        if code != "kalshi":
            prices[title] = -105 - j
    r = {"game": "Boston Celtics @ New York Knicks", "time": "Wed 7:30 PM",
         "sport": "NBA", "event_id": "abc123", "home": "New York Knicks",
         "away": "Boston Celtics", "commence": "2026-12-17T00:30:00Z",
         "market": "Points", "player/team": f"Player {i}",
         "pick": "Over 27.5", "prob": 55.2, "prob_market": 52.1,
         "market_prob": 52.1, "best odds": "-105", "book": "Pinnacle",
         "ev": 3.4, "books": 6, "agreement": "High",
         "selection": f"Player {i}", "side": "Over", "point": 27.5,
         "price": -105, "proj": 28.4, "alt": False, "alt_only": False,
         "book_probs": bp, "prices": prices, "spread_pp": 1.2,
         "move_pp": 0.0, "one_sided": 0, "book_lines": bl,
         "_board_pulled_at": "2026-12-16T23:05:00+00:00",
         "_injury_at": "2026-12-16T23:05:00+00:00", "verdict": "PLAY",
         "gates": {"Lineup": ["pass", "Active."],
                   "Price": ["pass", "EV clears."]},
         "model": {"prob": 56.0, "n": 24, "checks": [
             {"key": "l10", "label": "Last 10 games", "prob": 0.6,
              "n": 10, "detail": "6 of 10 over"}]},
         "sim": {"prob": 55.8, "median": 28.0, "runs": 10000},
         "profile_checks": [{"status": "pass", "label": "Last 5",
                             "detail": "4 of 5"}],
         "true_prob": 55.2, "prob_canonical": 55.2,
         "p_canonical": 0.552, "p_cal": 0.552,
         "kalshi": {"ticker": "KXNBAPTS-X", "ask_cents": 54, "ev": 1.2}}
    r.update(extra)
    return r


def _roundtrip(rows):
    packed = core.pack_board_rows(json.loads(json.dumps(rows)))
    return packed, core.unpack_board_rows(json.loads(json.dumps(packed)))


def test_roundtrip_is_exact_and_smaller():
    rows = [_row(i % 20) for i in range(200)]
    packed, back = _roundtrip(rows)
    assert back == rows
    before = len(json.dumps(rows))
    after = len(json.dumps(packed))
    assert after < before * 0.7, (before, after)


def test_non_derivable_fields_survive():
    # prices/book_probs that book_lines cannot re-derive, a player/team
    # that differs from selection, mirrors that differ from prob: all
    # must ride along, never be dropped on a guess.
    r = _row(1, prices={"Pinnacle": -999, "YourBook": -101},
             book_probs={"pinnacle": 0.9}, **{"player/team": "P. One",
             "best odds": "even", "true_prob": 61.0,
             "prob_canonical": 61.0, "prob_market": 50.0})
    packed, back = _roundtrip([r])
    assert back == [r]


def test_varying_constants_are_not_hoisted():
    a, b = _row(1), _row(2, time="Wed 8:00 PM", event_id="other")
    packed, back = _roundtrip([a, b])
    assert back == [a, b]
    assert "time" not in packed["c"] and "event_id" not in packed["c"]
    assert packed["c"]["sport"] == "NBA"


def test_malformed_and_empty_payloads_degrade():
    assert core.unpack_board_rows(None) == []
    assert core.unpack_board_rows({"v": 9, "r": []}) == []
    assert core.unpack_board_rows({"v": 2, "r": "junk"}) == []
    assert core.unpack_board_rows({"v": 2, "c": {}, "r": [42, {"a": 1}]}) \
        == [{"a": 1}]
    packed, back = _roundtrip([])
    assert back == []
    # Non-dict rows are stored untouched rather than mangled.
    assert core.pack_board_rows([1, 2]) == [1, 2]


def test_old_format_boards_pass_through():
    rows = [_row(3)]
    assert core.unpack_board_rows(rows) is rows


def _fake_board_db(stored_rows):
    start = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat()
    board = {"event_id": "abc123", "sport": "NBA",
             "home_team": "New York Knicks",
             "away_team": "Boston Celtics", "commence_time": start,
             "pulled_at": start, "rows": stored_rows,
             "ctx": {"ctx": {}, "inj": [], "markets": ["Points"]}}
    saved = {}

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board" \
                and params.get("select") == "event_id,pulled_at":
            return [{"event_id": "abc123", "pulled_at": start}]
        if method == "GET" and table == "props_board" \
                and "rows" in (params.get("select") or ""):
            return [board]
        if method == "GET" and table == "props_board":
            return []  # save_board's existing-board check
        if method == "POST" and table == "props_board":
            saved.update(json[0])
            return None
        raise AssertionError((method, table, params))

    return fake_sb, saved, start


def test_save_then_load_roundtrip_and_old_board_loads():
    rows = [_row(i) for i in range(5)]
    fake_sb, saved, start = _fake_board_db(None)
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        gv = {"id": "abc123", "sport": "NBA",
              "game": {"away_team": "Boston Celtics",
                       "home_team": "New York Knicks",
                       "commence_time": start},
              "rows": rows, "ctx": {}, "inj": [], "markets": ("Points",),
              "pulled": start, "raw": None}
        assert core.save_board(gv) is True
        # The live rows were not mutated by packing.
        assert gv["rows"] == rows and "_d" not in gv["rows"][0]
        assert saved["rows"]["v"] == 3 and isinstance(saved["rows"]["z"], str)
        assert len(json.dumps(saved["rows"])) < len(json.dumps(rows))
        # The v2 board saved before compression still loads.
        fake_v2, _, _ = _fake_board_db(core.pack_board_rows(json.loads(json.dumps(rows))))
        core.sb = fake_v2
        assert core.load_boards("NBA", ["abc123"])["abc123"]["rows"] == rows
        # Load the packed board back through load_boards.
        fake2, _, _ = _fake_board_db(saved["rows"])
        core.sb = fake2
        out = core.load_boards("NBA", ["abc123"])
        assert out["abc123"]["rows"] == rows
        # And an old-format (plain list) board loads identically.
        fake3, _, _ = _fake_board_db(rows)
        core.sb = fake3
        out = core.load_boards("NBA", ["abc123"])
        assert out["abc123"]["rows"] == rows
    finally:
        core.sb, core.SB_ON = old


def test_grade_boards_grades_packed_and_old_boards():
    # Grading reads rows straight from props_board; both formats must
    # produce identical props_outcomes (prob mirrors, book_probs meta,
    # model checks, sim fields all rehydrated).
    rows = [_row(1)]
    packed = core.pack_board_rows(json.loads(json.dumps(rows)))
    results = []
    for stored in (rows, packed):
        start = (datetime.now(timezone.utc) - timedelta(hours=6))
        outcomes = []

        def fake_sb(method, table, params=None, json=None, prefer=None):
            if method == "GET" and table == "props_board" \
                    and params.get("select") == "rows":
                return [{"rows": stored}]
            if method == "GET" and table == "props_board":
                return [{"event_id": "abc123", "sport": "NBA",
                         "home_team": "New York Knicks",
                         "away_team": "Boston Celtics",
                         "commence_time": start.isoformat(),
                         "pulled_at": start.isoformat()}]
            if method == "POST" and table == "props_outcomes":
                outcomes.extend(json)
                return None
            if method == "PATCH":
                return None
            raise AssertionError((method, table, params))

        old = core.sb, core.SB_ON, core.espn_match, core.grade_one
        core.sb, core.SB_ON = fake_sb, True
        core.espn_match = lambda *a, **k: (
            {}, {"status": {"type": {"completed": True}}})
        core.grade_one = lambda *a, **k: ("win", 31)
        try:
            games, saved_n = core.grade_boards()
        finally:
            core.sb, core.SB_ON, core.espn_match, core.grade_one = old
        assert (games, saved_n) == (1, 1)
        results.append(outcomes)
    a, b = results
    for out in (a, b):
        [out[0].pop(k) for k in ("graded_at","board_pulled_at","commence_time")]
    assert a == b
    assert a[0]["prob"] == 0.552 and a[0]["result"] == "win"
    assert a[0]["book_probs"]["williamhill_us"] > 0
