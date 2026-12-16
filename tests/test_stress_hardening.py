"""Stress hardening: timezone-correct leakage guards + NaN/missing guards.

String timestamp comparison misordered mixed UTC offsets, letting a
post-tip board (15:30-05:00 = 20:30Z) into learning against a 20:00Z
commence, and excluding a pre-tip 19:30Z pull against 15:00-05:00.
NaN model fields became saved sim_leg mu/sd (invalid JSON, NaN prices),
and NaN prices/depth poisoned ROI/Kelly aggregates.
"""
import copy
import math

import grading
import learn
import pricing
import validation

NAN = float("nan")
INF = float("inf")


def test_post_tip_mixed_offsets():
    assert pricing.post_tip("2026-12-16T15:30:00-05:00", "2026-12-16T20:00:00+00:00")
    assert not pricing.post_tip("2026-12-16T19:30:00+00:00", "2026-12-16T15:00:00-05:00")
    assert pricing.post_tip("2026-12-16T20:00:00Z", "2026-12-16T20:00:00+00:00")
    assert not pricing.post_tip(None, "2026-12-16T20:00:00Z")
    assert not pricing.post_tip("garbage", "2026-12-16T20:00:00Z")
    # naive stamps read as UTC, as the app writes them
    assert pricing.post_tip("2026-12-16T20:30:00", "2026-12-16T20:00:00Z")


def test_time_key_orders_by_instant():
    stamps = ["2026-12-16T15:00:00-05:00", "2026-12-16T19:30:00Z", None, "junk"]
    ordered = sorted(stamps, key=pricing.time_key)
    assert ordered[-2:] == ["2026-12-16T19:30:00Z", "2026-12-16T15:00:00-05:00"]


def test_validation_leakage_and_garbage_rows():
    rows = [None, {}, {"prob_db": 0.6, "result": "win",
                       "board_pulled_at": "2026-12-16T15:30:00-05:00",
                       "commence_time": "2026-12-16T20:00:00+00:00"},
            {"prob_db": 0.6, "result": "win",
             "board_pulled_at": "2026-12-16T19:30:00+00:00",
             "commence_time": "2026-12-16T15:00:00-05:00"}]
    usable = validation.usable(rows)
    assert len(usable) == 1
    assert validation.metrics([(0.5, 2), (0.6, -1), (0.6, 1)])["n"] == 1


def test_learn_nan_guards():
    assert learn.depth_units(NAN, NAN, NAN, NAN) is None
    assert learn.depth_units(50, 100, 0.25, 10) == 125.0
    assert learn.age_weights([1000], -5, now=2000) == [1.0]
    assert learn.age_weights([1000], NAN, now=2000) == [1.0]
    table = learn.roi_table([{"result": "win", "price": NAN},
                             {"result": "win", "price": 0},
                             {"result": "win", "price": -110,
                              "sport": "NBA", "market": "Points"}])
    assert table and all(math.isfinite(r["profit"]) for r in table)
    assert table[0]["bets"] == 1
    # negative weights / non-binary y never enter calibration fits
    a, b = learn.fit_platt([0.6] * 20, [2] * 20, weights=[-1] * 20)
    assert (a, b) == (0.0, 1.0)
    pred = learn.fit_isotonic([0.6] * 20, [1] * 20, weights=[-1] * 20)
    assert pred(0.6) == 0.6


def test_size_rows_nan_profile():
    rows = [{"verdict": "PLAY", "event_id": "E", "market": "Points",
             "selection": "A", "side": "Over", "point": 20.5,
             "p_cal": 0.65, "kalshi": {"ask": 50, "depth": NAN}}]
    learn.size_rows(rows, {"kelly_frac": NAN, "max_units": INF,
                           "depth_unknown_max_units": NAN})
    assert math.isfinite(rows[0]["units"])


def test_grading_nan():
    assert grading.regulation_score(NAN, [1, 2]) is None
    assert grading.regulation_score(4, [INF, 1]) == 4.0
    assert grading.player_played({}, {"minutes": "nan"}) is False
    assert grading.player_played({}, {"minutes": "12:00"}) is True


def test_sim_leg_params_rejects_nan_model():
    import sim
    base = {"market": "Points", "selection": "A Player", "side": "Over",
            "point": 20.5, "home": "Home Team", "away": "Away Team",
            "event_id": "E1",
            "model": {"dist": "normal", "prob": 55, "sd": 5, "phi": 0,
                      "dvp_scale": 1.0, "minutes_cv": 0.15, "starter": True,
                      "checks": []}}
    gp = {"sport": "NBA", "margin": 3, "total": 220, "sd": 12.5, "tsd": 19}
    ok = sim.leg_params(copy.deepcopy(base), gp, team_key="team")
    assert ok and math.isfinite(ok["mu"]) and math.isfinite(ok["sd"])
    for key, val in [("dvp_scale", NAN), ("sd", NAN), ("sd", INF),
                     ("minutes_cv", NAN), ("prob", 150), ("prob", 100)]:
        r = copy.deepcopy(base)
        r["model"][key] = val
        lp = sim.leg_params(r, gp, team_key="team")
        # dvp/minutes NaN fall back to neutral; sd/prob garbage rejects.
        if lp is not None:
            assert all(math.isfinite(lp[k]) for k in
                       ("mu", "sd", "phi", "dvp_scale", "minutes_cv")), (key, lp)
    assert sim.game_params("NBA", [{"market": "Game Total", "point": NAN,
                                    "home": "H", "away": "A"}]) is None
    assert sim.game_params("NBA", [{"point": 220}]) is None
