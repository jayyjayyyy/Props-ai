"""Dec 17 2026 training round: big-gap fade, whole-board test-model
grading, closing-line stand-ins and the Record tab training report."""
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core
import history_backtest as hb
import learn
import shadow_trainer


def _gap_rows(n=900, big_gaps_lose=True, seed=3):
    """Graded rows, oldest first. When big_gaps_lose, the stats model's big
    disagreements with the books are noise and the books are right."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        m = 0.35 + 0.3 * rng.random()
        if i % 3 == 0:
            raw = min(0.95, max(0.05, m + rng.choice((-1, 1)) * (0.14 + 0.1 * rng.random())))
            truth = m if big_gaps_lose else raw
        else:
            raw = min(0.95, max(0.05, m + rng.gauss(0, 0.02)))
            truth = m
        shipped = m + 0.8 * (raw - m)
        y = rng.random() < truth
        rows.append({"sport": "NBA", "market": "Points", "event_id": f"g{i // 4}",
                     "selection": f"P{i}", "side": "Over",
                     "commence_time": f"2026-12-{1 + i * 15 // n:02d}T23:00:00Z",
                     "result": "win" if y else "loss", "prob": round(shipped, 4),
                     "market_prob": round(m, 4), "model_prob": round(raw, 4)})
    return rows


def test_prop_kind():
    assert learn.prop_kind("Moneyline") == "team"
    assert learn.prop_kind("1H Spread") == "team"
    assert learn.prop_kind("Game Total") == "team"
    assert learn.prop_kind("Points") == "player"
    assert learn.prop_kind(None) == "player"


def test_fade_adopts_when_big_gaps_lose():
    saved = dict(learn.STATE.get("fade") or {})
    try:
        out, rep = learn.fit_fade(_gap_rows(big_gaps_lose=True))
        assert "player" in out and not out["player"].get("off"), rep
        gap, keep, src = learn.fade_spec("NBA", "Points")
        assert gap is not None and keep < 1
    finally:
        learn.STATE["fade"] = saved


def test_fade_stays_off_when_big_gaps_are_right():
    saved = dict(learn.STATE.get("fade") or {})
    try:
        out, rep = learn.fit_fade(_gap_rows(big_gaps_lose=False))
        assert not out.get("player") or out["player"].get("off"), rep
        assert learn.fade_spec("NBA", "Points")[0] is None
    finally:
        learn.STATE["fade"] = saved


def test_fade_spec_off_beats_pooled():
    saved = dict(learn.STATE.get("fade") or {})
    try:
        learn.STATE["fade"] = {"player": {"gap": 0.1, "keep": 0.0}, "NHL|player": {"off": True}}
        assert learn.fade_spec("NHL", "Points")[0] is None
        assert learn.fade_spec("NBA", "Points")[:2] == (0.1, 0.0)
        assert learn.fade_spec("NBA", "Moneyline")[0] is None
    finally:
        learn.STATE["fade"] = saved


def test_fade_never_moves_away_from_books():
    rng = random.Random(1)
    for _ in range(2000):
        m, raw, p = (0.02 + 0.96 * rng.random() for _ in range(3))
        gap, keep = rng.choice(learn.FADE_GAPS), rng.choice(learn.FADE_KEEPS)
        q = learn._fade_raw(p, m, raw, gap, keep)
        assert abs(q - m) <= abs(p - m) + 1e-9
        assert (q - m) * (p - m) >= -1e-12  # never crosses the books


def test_fade_small_gap_untouched():
    saved = dict(learn.STATE.get("fade") or {})
    try:
        learn.STATE["fade"] = {"player": {"gap": 0.1, "keep": 0.0}}
        assert learn.fade(0.56, 0.52, 0.57, "NBA", "Points") == 0.56
        assert learn.fade(0.62, 0.50, 0.66, "NBA", "Points") == 0.5
        assert learn.fade(None, 0.5, 0.7, "NBA", "Points") is None
    finally:
        learn.STATE["fade"] = saved


def test_kind_scores():
    rows = [{"market": "Points", "result": "win", "prob": 0.6, "market_prob": 0.5, "model_prob": 0.7},
            {"market": "Moneyline", "result": "loss", "prob": 0.4, "market_prob": 0.3, "model_prob": 0.5},
            {"market": "Points", "result": "push", "prob": 0.6, "market_prob": 0.5, "model_prob": 0.7},
            {"market": "Points", "result": "win", "prob": 0.6, "market_prob": None, "model_prob": 0.7}]
    k = learn.kind_scores(rows)
    assert k["player"]["n"] == 1 and k["team"]["n"] == 1
    assert abs(k["player"]["final"] - 0.16) < 1e-9
    assert abs(k["team"]["market"] - 0.09) < 1e-9


def _snap(t, v):
    return (t, v)


def test_close_other_side_stands_in():
    p = {"event_id": "e1", "market": "Points", "selection": "A", "side": "Over", "point": 20.5}
    hist = {("e1", "Points", "A", "Under", 20.5): [_snap("2026-12-16T23:30:00Z", 0.58)]}
    v, age, src = core._close_from_neighbors(p, hist, "2026-12-17T00:00:00Z")
    assert src == "other side" and abs(v - 0.42) < 1e-9 and age == 30


def test_close_moved_line_stands_in():
    p = {"event_id": "e1", "market": "Points", "selection": "A", "side": "Over", "point": 20.5}
    hist = {
        ("e1", "Points", "A", "Over", 20.5): [_snap("2026-12-16T18:00:00Z", 0.50)],
        ("e1", "Points", "A", "Over", 21.5): [_snap("2026-12-16T18:10:00Z", 0.45),
                                               _snap("2026-12-16T23:40:00Z", 0.48)],
    }
    v, age, src = core._close_from_neighbors(p, hist, "2026-12-17T00:00:00Z")
    assert src == "moved line" and abs(v - 0.53) < 1e-9


def test_close_moved_line_needs_same_moment_pair():
    p = {"event_id": "e1", "market": "Points", "selection": "A", "side": "Over", "point": 20.5}
    hist = {
        ("e1", "Points", "A", "Over", 20.5): [_snap("2026-12-16T12:00:00Z", 0.50)],
        ("e1", "Points", "A", "Over", 21.5): [_snap("2026-12-16T23:40:00Z", 0.48)],
    }
    assert core._close_from_neighbors(p, hist, "2026-12-17T00:00:00Z")[0] is None


def test_close_team_side_not_flipped():
    p = {"event_id": "e1", "market": "Moneyline", "selection": "Celtics", "side": "home", "point": None}
    hist = {("e1", "Moneyline", "Celtics", "away", None): [_snap("2026-12-16T23:30:00Z", 0.4)]}
    assert core._close_from_neighbors(p, hist, "2026-12-17T00:00:00Z")[0] is None


def test_history_gate_counts_games_not_rows():
    rows = []
    rng = random.Random(5)
    for i in range(900):  # 900 rows but only 30 games
        y = rng.random() < 0.5
        rows.append({"league": "NBA", "market": "Points", "event_id": f"g{i // 30}",
                     "commence_time": f"2026-12-{1 + i // 30 % 28:02d}T{i % 24:02d}:00:00Z",
                     "outcome": int(y), "current_prob": 0.5, "market_prob": 0.5,
                     "challenger_prob": 0.45 if not y else 0.55})
    rows.sort(key=lambda r: r["commence_time"])
    rep = hb.walk_forward(rows)
    gate = rep["promotion_gate"]
    assert not gate["passed"]
    assert any("need 200+" in r for r in gate["reasons"]), gate


def test_build_status_counts_board_games():
    board = [{"league": "NBA", "market": "Points", "event_id": f"g{i // 5}",
              "commence_time": f"2026-12-10T0{i % 9}:00:00Z", "outcome": i % 2,
              "current_prob": 0.5, "market_prob": 0.5, "challenger_prob": 0.5 + 0.001 * i}
             for i in range(50)]
    st = shadow_trainer.build_status({}, {}, board_rows=board)
    nba = st["per_league"]["NBA"]
    assert nba["graded_shadow_games"] == 10


def test_board_shadow_prob_without_params_is_none():
    assert shadow_trainer.board_shadow_prob("NBA", {"market": "Points"}, lambda k: None) is None


def test_training_report_lines():
    saved = dict(core.LEARN_REPORT)
    try:
        core.LEARN_REPORT["kinds"] = {"player": {"n": 5000, "final": 0.2452, "market": 0.2418, "model": 0.2601}}
        lines = dict(core.training_report(lambda k: None))
        assert "books are still sharper" in lines["Player props"]
        assert "No graded" in lines["Team props"]
        assert "Big-gap pull back" in lines and "Test model" in lines
    finally:
        core.LEARN_REPORT.clear()
        core.LEARN_REPORT.update(saved)
