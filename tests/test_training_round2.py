"""Dec 17 2026 training round 2: Sim calibration reads older full-roster
rows, the PLAY results check, and the day-by-day training report."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core
import learn
import sim_cal


def _row(pulled, raw=0.55, bucket=None, market="Points", sport="NBA"):
    bp = {"_meta_raw_sim_prob": raw} if raw is not None else {}
    if bucket:
        bp["_meta_cal_bucket"] = bucket
    return {"sport": sport, "market": market, "side": "Over", "result": "win",
            "book_probs": bp, "board_pulled_at": pulled,
            "commence_time": "2026-12-15T00:00:00Z", "event_id": "e1"}


def test_bucket_saved_wins():
    assert sim_cal.bucket_of(_row("2026-12-10T00:00:00Z", bucket="pts")) == "pts"


def test_bucket_inferred_for_full_roster_rows():
    assert sim_cal.bucket_of(_row("2026-12-14T18:00:00Z")) == "pts"
    assert sim_cal.bucket_of(_row("2026-12-14T18:00:00Z", market="Shots on Goal", sport="NHL")) == "hsog"


def test_bucket_not_inferred_before_cutoff_or_without_raw():
    assert sim_cal.bucket_of(_row("2026-12-13T18:00:00Z")) is None
    assert sim_cal.bucket_of(_row("2026-12-14T18:00:00Z", raw=None)) is None
    r = _row(None)
    assert sim_cal.bucket_of(r) is None
    assert sim_cal.bucket_of(_row("2026-12-14T18:00:00Z", market="Moneyline")) is None


def test_samples_use_inferred_rows():
    rows = [_row("2026-12-14T18:00:00Z"), _row("2026-12-13T18:00:00Z")]
    s = sim_cal.samples(rows)
    assert len(s) == 1 and s[0][0] == "pts"


def _plays(n, wins, m=0.56, sport="NBA", day=15):
    return [{"sport": sport, "verdict": "PLAY", "market_prob": m,
             "result": "win" if i < wins else "loss", "event_id": f"g{i % 10}",
             "commence_time": f"2026-12-{day:02d}T23:00:00Z"} for i in range(n)]


NOW = datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)


def test_play_check_raises_bar_when_plays_fall_short():
    out, rep = learn.fit_play_check(_plays(27, 8), now=NOW)
    assert out.get("NBA") == 2.0, rep
    assert rep["NBA"]["wins"] == 8 and rep["NBA"]["n"] == 27


def test_play_check_bigger_bump_when_far_short():
    out, _ = learn.fit_play_check(_plays(40, 8), now=NOW)
    assert out.get("NBA") == 4.0


def test_play_check_quiet_when_plays_hold_up():
    out, rep = learn.fit_play_check(_plays(30, 17), now=NOW)
    assert not out and rep["NBA"]["bump"] == 0


def test_play_check_needs_enough_plays():
    out, rep = learn.fit_play_check(_plays(10, 0), now=NOW)
    assert not out and "need" in rep["NBA"]["reason"]


def test_play_check_old_plays_age_out():
    out, rep = learn.fit_play_check(_plays(27, 8, day=1), now=NOW)
    assert not out and "NBA" not in rep


def test_play_check_ignores_other_verdicts():
    rows = _plays(27, 8)
    for r in rows:
        r["verdict"] = "HIGH"
    assert learn.fit_play_check(rows, now=NOW)[0] == {}


def test_ev_bar_adds_play_bump():
    saved_pb, saved_eb = dict(core.PLAY_BUMP), dict(core.EV_BUMP)
    saved_state = learn.STATE.get("play_check")
    try:
        core.PLAY_BUMP.clear(); core.EV_BUMP.clear()
        core.PLAY_BUMP["NBA"] = 2.0
        core.EV_BUMP[("NBA", "Points")] = 1.5
        learn.STATE["play_check"] = {"NBA": {"wins": 8, "n": 27, "expected": 15.1}}
        bump, bar = core._ev_bar({"sport": "NBA", "market": "Points"})
        assert bump == 3.5 and "won 8 of 27" in bar
        assert core._ev_bar({"sport": "NHL", "market": "Points"}) == (0.0, "")
        core.PLAY_BUMP["NHL"] = -3
        assert core._ev_bar({"sport": "NHL", "market": "Points"})[0] == 0.0
    finally:
        core.PLAY_BUMP.clear(); core.PLAY_BUMP.update(saved_pb)
        core.EV_BUMP.clear(); core.EV_BUMP.update(saved_eb)
        learn.STATE["play_check"] = saved_state


def test_kind_scores_by_day():
    rows = [{"market": "Points", "result": "win", "prob": 0.6, "market_prob": 0.5,
             "commence_time": "2026-12-16T00:30:00Z"},   # Dec 15 evening Eastern
            {"market": "Points", "result": "loss", "prob": 0.6, "market_prob": 0.5,
             "commence_time": "2026-12-16T23:30:00Z"},
            {"market": "Moneyline", "result": "win", "prob": 0.5, "market_prob": 0.5,
             "commence_time": "2026-12-16T23:30:00Z"}]
    d = learn.kind_scores_by_day(rows)
    assert [x[0] for x in d["player"]] == ["2026-12-15", "2026-12-16"]
    assert d["player"][0][2] < d["player"][0][3]  # app closer on the win
    assert d["team"][0][1] == 1


def test_training_report_has_day_and_play_lines():
    saved = dict(core.LEARN_REPORT)
    saved_state = learn.STATE.get("play_check")
    try:
        core.LEARN_REPORT["kinds"] = {}
        core.LEARN_REPORT["kinds_daily"] = {"player": [("2026-12-15", 900, 0.2460, 0.2420),
                                                       ("2026-12-16", 800, 0.2400, 0.2420)]}
        learn.STATE["play_check"] = {"NBA": {"wins": 8, "n": 27, "expected": 15.1, "bump": 2.0}}
        lines = dict(core.training_report(lambda k: None))
        assert "Dec 15 books ahead" in lines["Player props by day"]
        assert "Dec 16 app ahead" in lines["Player props by day"]
        assert "NBA +2 EV pts" in lines["PLAY check"]
    finally:
        core.LEARN_REPORT.clear(); core.LEARN_REPORT.update(saved)
        learn.STATE["play_check"] = saved_state
