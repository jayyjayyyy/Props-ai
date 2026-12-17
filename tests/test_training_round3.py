"""Dec 17 2026 round 3: training timeline, board save retry, and the
board's shared table of repeated profile checks."""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core
import learn


def _bet(pulled, p, m, won):
    return {"result": "win" if won else "loss", "prob": p, "market_prob": m,
            "board_pulled_at": pulled, "commence_time": pulled, "market": "Points"}


def test_change_effects_splits_before_and_after():
    rows = [_bet("2026-12-16T20:00:00Z", 0.6, 0.5, False),   # before: app worse
            _bet("2026-12-17T05:00:00Z", 0.6, 0.5, True),    # after: app better
            _bet("2026-12-01T00:00:00Z", 0.9, 0.5, False)]   # older than the window
    out = learn.change_effects(rows, [("2026-12-17T03:20:58Z", "fade")])
    assert out[0]["before"][0] == 1 and out[0]["before"][1] > 0
    assert out[0]["after"][0] == 1 and out[0]["after"][1] < 0


def test_change_effects_uses_commence_when_no_pull_time():
    r = _bet("2026-12-17T05:00:00Z", 0.6, 0.5, True)
    r.pop("board_pulled_at")
    out = learn.change_effects([r], [("2026-12-17T03:20:58Z", "x")])
    assert out[0]["after"][0] == 1


def test_training_report_timeline_lines():
    saved = dict(core.LEARN_REPORT)
    try:
        core.LEARN_REPORT["timeline"] = {
            "2026-12-17T03:20:58Z": {"at": "2026-12-17T03:20:58Z", "label": "big-gap pull back",
                                     "before": (900, 0.004), "after": (0, None)}}
        lines = dict(core.training_report(lambda k: None))
        key = [k for k in lines if k.startswith("Since Dec 16")]
        assert key, lines
        assert "books ahead by 0.0040 (900 bets)" in lines[key[0]]
        assert "no graded bets yet" in lines[key[0]]
    finally:
        core.LEARN_REPORT.clear(); core.LEARN_REPORT.update(saved)


def test_training_changes_are_dated():
    for at, label in core.TRAINING_CHANGES:
        assert at.endswith("Z") and label


def _gv():
    return {"id": "e1", "sport": "NBA", "pulled": "2026-12-17T02:00:00+00:00",
            "game": {"away_team": "A", "home_team": "B",
                     "commence_time": "2026-12-17T03:00:00+00:00"},
            "rows": [], "ctx": {}, "inj": {}, "markets": [], "raw": {"x": 1}}


def test_save_board_retries_after_a_timeout(monkeypatch=None):
    calls = []
    orig = (core.sb, core.SB_ON, core.time.sleep)

    def fake_sb(method, table, **kw):
        if method == "GET":
            return []
        calls.append("raw" in kw["json"][0])
        if len(calls) == 1:
            raise RuntimeError("Supabase POST props_board HTTP 500")
        return None
    try:
        core.sb, core.SB_ON, core.time.sleep = fake_sb, True, (lambda s: None)
        assert core.save_board(_gv()) is True
        assert calls == [True, True]  # the second try kept the raw odds
    finally:
        core.sb, core.SB_ON, core.time.sleep = orig


def test_save_board_still_gives_up_after_all_tries():
    calls = []
    orig = (core.sb, core.SB_ON, core.time.sleep)

    def fake_sb(method, table, **kw):
        if method == "GET":
            return []
        calls.append(1)
        raise RuntimeError("HTTP 500")
    try:
        core.sb, core.SB_ON, core.time.sleep = fake_sb, True, (lambda s: None)
        assert core.save_board(_gv()) is False
        assert len(calls) == 2 * core.BOARD_SAVE_TRIES
    finally:
        core.sb, core.SB_ON, core.time.sleep = orig


CHECK_A = {"key": "kalshi", "label": "Kalshi ask", "blocks": True,
           "detail": "No Kalshi ask at this line", "status": "fail"}
CHECK_B = {"key": "staleness", "label": "Data freshness", "blocks": True,
           "detail": "Oldest checked input 1m old", "status": "pass"}


def _rows():
    return [{"selection": f"P{i}", "market": "Points", "side": "Over", "point": 20.5,
             "profile_checks": [dict(CHECK_A), dict(CHECK_B),
                                {"key": "l5", "label": "Last 5", "blocks": False,
                                 "detail": f"{i} of 5", "status": "pass"}]}
            for i in range(30)] + [{"selection": "no checks", "market": "Points"},
                                    {"selection": "empty", "profile_checks": []},
                                    {"selection": "old shape", "profile_checks": [
                                        {"status": "pass", "label": "x", "detail": "y"}]}]


def test_profile_checks_table_round_trips_exactly():
    rows = json.loads(json.dumps(_rows()))
    packed = core.pack_board_rows(copy.deepcopy(rows))
    assert core.unpack_board_rows(json.loads(json.dumps(packed))) == rows


def test_profile_checks_table_shrinks_the_board():
    rows = json.loads(json.dumps(_rows()))
    packed = core.pack_board_rows(copy.deepcopy(rows))
    assert len(packed["pc"]) == 2 + 30 + 1
    plain = rows  # what the board would hold without the table
    assert len(json.dumps(packed)) < 0.6 * len(json.dumps(plain))


def test_unpacked_checks_are_independent_copies():
    rows = json.loads(json.dumps(_rows()))
    out = core.unpack_board_rows(core.pack_board_rows(copy.deepcopy(rows)))
    out[0]["profile_checks"][0]["status"] = "changed"
    assert out[1]["profile_checks"][0]["status"] == "fail"


def test_bad_table_index_drops_checks_not_board():
    packed = core.pack_board_rows(json.loads(json.dumps(_rows())))
    packed["r"][0]["_pc"] = [999]
    out = core.unpack_board_rows(packed)
    assert len(out) == len(_rows()) and "profile_checks" not in out[0]
