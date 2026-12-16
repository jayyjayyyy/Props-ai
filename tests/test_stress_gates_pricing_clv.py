"""Stress round 6: gates/verdict boundaries, PLAY/HIGH thresholds,
edge/EV/Kalshi fee math, steam/stale, CLV closing capture, slippage.

The theme is fail-closed: a corrupted threshold, fee rate, fair_prob or
timestamp must never silently become a PLAY, a fake edge, or fake CLV.
"""
import copy
import math
from datetime import datetime, timedelta, timezone

import core
import experience
import gates
import learn
import pricing
import profiles
import signals

NAN = float("nan")
INF = float("inf")


def _row(**kw):
    r = {"sport": "NBA", "market": "Points", "side": "Over", "point": 24.5,
         "price": -110, "p_cal": 0.75,
         "_l5": (0.8, 4, 5), "_l10": (0.7, 7, 10),
         "_season": (0.6, 12, 20), "_h2h": (0.6, 3, 5),
         "kalshi": {"ask": 0.60, "ask_cents": 60, "action": "YES",
                    "depth": 500,
                    "fetched_at": datetime.now(timezone.utc).isoformat()}}
    r.update(kw)
    return r


def _status(checks, key):
    return next(c["status"] for c in checks if c["key"] == key)


def test_verdict_fail_outranks_pending_and_empty_is_no():
    r = {"gates": {"Lineup": ("pass", "")},
         "profile_checks": [{"status": "pending", "blocks": True},
                            {"status": "fail", "blocks": True}]}
    gates.justin_verdict(r)
    assert r["verdict"] == "NO" == signals.effective_verdict(r)
    r = {"gates": {}, "profile_checks": []}
    gates.justin_verdict(r)
    assert r["verdict"] == "NO"  # never a default PLAY
    r = {"gates": {"Lineup": ("pending", "")},
         "profile_checks": [{"status": "pass", "blocks": True}]}
    gates.justin_verdict(r)
    assert r["verdict"] == "PENDING"
    r = {"gates": {"Lineup": ("pass", "")},
         "profile_checks": [{"status": "pass", "blocks": True},
                            {"status": "na", "blocks": False}]}
    gates.justin_verdict(r)
    assert r["verdict"] == "PLAY"


def test_corrupt_profile_thresholds_fail_closed():
    prof = profiles.get("justin")
    prof["player_min_prob"] = NAN
    r = _row(p_cal=0.51, kalshi={"ask": 0.40, "ask_cents": 40,
                                 "action": "YES", "depth": 500,
                                 "fetched_at":
                                 datetime.now(timezone.utc).isoformat()})
    checks = gates.evaluate(r, prof)
    assert _status(checks, "floor") == "fail"
    gates.justin_verdict(r)
    assert r["verdict"] == "NO"

    prof = profiles.get("justin")
    prof["max_board_age_min"] = NAN
    r = _row(_board_pulled_at=99999)
    assert _status(gates.evaluate(r, prof), "staleness") == "fail"

    prof = profiles.get("justin")
    prof["ev_margin"] = NAN
    r = _row()
    assert _status(gates.evaluate(r, prof), "kalshi") == "fail"

    prof = profiles.get("justin")
    prof["l5_min"] = INF
    assert _status(gates.evaluate(_row(), prof), "l5") == "fail"


def test_gate_boundaries_exact():
    # 70% floor, L5/L10/season/H2H bars pass exactly at the threshold.
    r = _row(p_cal=0.70, _l5=(0.60, 3, 5), _l10=(0.55, 11, 20),
             _season=(0.55, 11, 20), _h2h=(0.55, 11, 20))
    # breakeven from the book is 52.4%, below every bar above
    r["kalshi"] = {"ask": 0.60, "ask_cents": 60, "action": "YES",
                   "depth": 500, "implied": 0.52,
                   "fetched_at": datetime.now(timezone.utc).isoformat()}
    checks = gates.evaluate(r, profiles.get("justin"))
    for key in ("floor", "l5", "l10", "season", "h2h"):
        assert _status(checks, key) == "pass", key
    # defense thirds: rank 10/30 fails an over, 20/30 fails an under
    r = _row(_def_rank=10, _def_rank_of=30)
    assert _status(gates.evaluate(r, profiles.get("justin")),
                   "defense") == "fail"
    r = _row(side="Under", _def_rank=20, _def_rank_of=30)
    assert _status(gates.evaluate(r, profiles.get("justin")),
                   "defense") == "fail"
    r = _row(_def_rank=11, _def_rank_of=30)
    assert _status(gates.evaluate(r, profiles.get("justin")),
                   "defense") == "pass"


def test_gate_corrupt_inputs_do_not_crash_or_pass():
    prof = profiles.get("justin")
    for mod in ({"point": "24.5"}, {"market": 123}, {"model": "x"},
                {"_l5": ("0.8", 4, 5)}, {"_h2h": (0.6, 3)},
                {"kalshi": {"ask": 0.6, "action": "YES"}},
                {"kalshi": {"ask": 0.6, "ask_cents": 60, "action": "YES",
                            "depth": "many",
                            "fetched_at":
                            datetime.now(timezone.utc).isoformat()}}):
        r = _row(**mod)
        gates.evaluate(r, prof)  # must not raise
    # NaN/negative/future ages are unknown, not fresh
    for bad in (NAN, -500, "2999-01-01T00:00:00Z"):
        r = _row(_board_pulled_at=bad)
        assert _status(gates.evaluate(r, prof), "staleness") == "fail", bad
    # NaN defense rank / mate split do not pass
    r = _row(_def_rank=NAN, _def_rank_of=30)
    assert _status(gates.evaluate(r, prof), "defense") == "na"
    r = _row(_mates=[{"name": "X", "star": True, "rate": NAN}])
    assert _status(gates.evaluate(r, prof), "mates") == "fail"
    # corrupted Kalshi implied does not set the hit-rate bar
    r = _row(_l5=(0.1, 0, 5))
    r["kalshi"]["implied"] = 55
    detail = next(c["detail"] for c in gates.evaluate(r, prof)
                  if c["key"] == "l5")
    assert "needs 60%" in detail


def test_kalshi_fee_and_ev_fail_closed():
    assert math.isnan(pricing.kalshi_fee(0.5, 10, rate=NAN))
    assert math.isnan(pricing.kalshi_fee(0.5, 10, rate=-0.07))
    assert math.isnan(pricing.kalshi_fee(0.5, 10, rate=7))
    assert pricing.kalshi_fee(0.5, 1) == 0.02  # documented example
    assert math.isnan(pricing.cost_per_contract(0.5, -5))
    assert math.isnan(pricing.cost_per_contract(0.5, 0))
    assert pricing.beats_ask(1.5, 0.5) is False
    assert pricing.beats_ask(0.6, 0.5, margin=NAN) is False
    assert pricing.beats_ask(0.6, 0.5, margin=-0.2) is False
    assert pricing.ev_pct(1.5, 0.5) is None
    # fee rounding shrinks per contract at stake size
    assert pricing.cost_per_contract(0.5, 40) < pricing.cost_per_contract(0.5, 1)
    assert pricing.devig([-110])[0] != pricing.devig([-110])[0]  # NaN
    fair = pricing.devig([-110, -110])
    assert abs(sum(fair) - 1) < 1e-9 and abs(fair[0] - 0.5) < 1e-9
    assert core.kalshi_max_cents(70) is None
    assert core.kalshi_max_cents(NAN) is None
    assert core.kalshi_max_cents(0.75, ev_min=NAN) is None
    assert core.american(1.0) == "" and core.american(NAN) == ""


def test_edge_and_one_book_and_price_risk():
    assert core.edge_of({"price": -110}) is None
    assert core.edge_of({"p_cal": 0.7,
                         "kalshi": {"ask": 0.6, "implied": 55}}) is None
    assert abs(core.edge_of({"p_cal": 0.7, "price": -110})
               - (70 - 52.38)) < 0.01
    assert "uncorroborated" in core.one_book_edge(
        {"second_price": -50, "book": "A"}, 0.7, 2.5)
    assert core.one_book_edge({"second_price": -110, "book": "A"}, 0.7,
                              2.5) is None
    r = {"gates": {"Price": ("pass", "")}, "p_cal": 0.7, "price": -50,
         "ev": 5, "best odds": -50, "book": "A", "market": "Points",
         "point": 24.5, "risks": []}
    core._refresh_price_risk(r)
    assert r["gates"]["Price"][0] == "fail" and r["units"] == 0
    r = {"gates": {"Price": ("pass", "")}, "p_cal": 0.7, "price": -110,
         "ev": NAN, "best odds": -110, "book": "A", "market": "Points",
         "point": 24.5, "risks": []}
    core._refresh_price_risk(r)
    assert r["gates"]["Price"][0] == "fail"
    assert "nan" not in r["gates"]["Price"][1]


def test_set_verdict_missing_gates_and_high_rules():
    r = {"gates": {"Lineup": ("pass", "")}, "prob": 80, "price": -110}
    core.set_verdict(r, 70)
    assert r["verdict"] == "NO"
    gates5 = {k: ("pass", "") for k in core.GATES}
    r = {"gates": dict(gates5), "prob": 80, "price": -110, "risks": []}
    core.set_verdict(r, 70)
    assert r["verdict"] == "PLAY"
    r["gates"]["Price"] = ("fail", "no value")
    core.set_verdict(r, 70)
    assert r["verdict"] == "HIGH"  # high chance, price is why not PLAY
    r["prob"] = NAN
    core.set_verdict(r, 70)
    assert r["verdict"] == "NO"


def test_steam_stale_boundaries_and_validation_prices():
    assert signals.steam_flag({"move_pp": 3, "agreement": "High"})
    assert signals.steam_flag({"move_pp": 3, "agreement": "high"})
    assert not signals.steam_flag({"move_pp": 2.9, "agreement": "High"})
    assert not signals.steam_flag(
        {"move_pp": 5, "agreement": "High",
         "move_velocity_pp_hr": -2, "recent_move_pp": -0.1})
    assert signals.stale_flag({"ev": 8, "agreement": "Low"})
    assert not signals.stale_flag({"ev": 7.9, "agreement": "Low"})
    assert signals.quote_lag_min(
        {"best_quote_at": "2026-12-16T10:00:00",
         "_quote_at": "2026-12-16T11:00:00Z"}) == 60
    # a glitch -50 price books no ROI into validation slices
    rep = signals.signal_slices(
        [{"result": "win", "price": -50, "p_cal": 0.6, "event_id": "e1",
          "commence_time": "2026-12-16T00:00:00Z",
          "book_probs": {"_meta_steam": True}}, "junk"])
    assert rep["groups"]["steam"].get("roi") is None


def _lm(hist, row):
    core.SB_ON = True
    orig_paged, orig_sb = core._paged_snapshots, core.sb
    core._paged_snapshots = lambda params, cap=50000, strict=False: hist
    saved = []
    core.sb = lambda *a, **k: saved.append(k.get("json"))
    try:
        out = core.line_moves([row])
    finally:
        core._paged_snapshots, core.sb = orig_paged, orig_sb
    return out, row, saved


def test_line_moves_corrupt_history():
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    row = {"event_id": "e1", "market": "Points", "selection": "X",
           "side": "Over", "point": 24.5, "prob": 55.0, "ev": 3,
           "price": -110, "book": "A", "books": 3, "sport": "NBA"}
    hist = [{"event_id": "e1", "market": "Points", "selection": "X",
             "side": "Over", "point": 24.5, "fair_prob": 55,
             "taken_at": old},
            {"event_id": "e1"},
            {"event_id": "e1", "market": "Points", "selection": "X",
             "side": "Over", "point": 24.5, "fair_prob": NAN,
             "taken_at": old}]
    out, r, saved = _lm(hist, dict(row))
    assert out["error"] is None and r.get("move_pp") is None
    # naive taken_at + a real move still measures
    hist = [{"event_id": "e1", "market": "Points", "selection": "X",
             "side": "Over", "point": 24.5, "fair_prob": 0.50,
             "taken_at": (datetime.now(timezone.utc)
                          - timedelta(hours=2)).replace(tzinfo=None)
             .isoformat()}]
    out, r, saved = _lm(hist, dict(row))
    assert r["move_pp"] == 5.0
    # Kalshi quote without ask_cents still saves both rows
    out, r, saved = _lm([], dict(row, kalshi={"ask": 0.6}))
    assert out["saved"] == 2 and saved[0][1]["best_price"] == 60


def _clv(snaps, done, kind="fair"):
    orig = core._clv_snapshots
    core._clv_snapshots = lambda ids, k: snaps
    try:
        return (core.closing_line_value(done) if kind == "fair"
                else core.kalshi_clv(done))
    finally:
        core._clv_snapshots = orig


_PICK = {"event_id": "e1", "market": "Points", "selection": "X",
         "side": "Over", "point": 24.5, "price": -110,
         "commence_time": "2026-12-17T00:00:00Z"}


def _snap(fair, taken, **kw):
    return {"event_id": "e1", "market": "Points", "selection": "X",
            "side": "Over", "point": 24.5, "fair_prob": fair,
            "taken_at": taken, **kw}


def test_clv_closing_capture():
    # percent-scale fair_prob is corrupt, not +5448pp
    out = _clv([_snap(55, "2026-12-16T23:30:00Z")], [dict(_PICK)])
    assert out["n"] == 0
    # unordered snapshots: the close is the last look by instant
    out = _clv([_snap(0.60, "2026-12-16T23:50:00Z"),
                _snap(0.50, "2026-12-16T20:00:00Z")], [dict(_PICK)])
    assert out["n"] == 1 and abs(out["avg"] - (60 - 52.38)) < 0.01
    # exactly 90m qualifies, 91m does not; naive commence reads as UTC
    out = _clv([_snap(0.60, "2026-12-16T22:30:00Z")],
               [dict(_PICK, commence_time="2026-12-17T00:00:00")])
    assert out["n"] == 1
    out = _clv([_snap(0.60, "2026-12-16T22:29:00Z")], [dict(_PICK)])
    assert out["n"] == 0
    # missing taken_at / corrupt rows skip, never crash
    out = _clv([_snap(0.60, None), "junk"], [dict(_PICK), "junk"])
    assert out["n"] == 0
    assert core._close_info([("2026-12-16T23:30:00Z", NAN)],
                            "2026-12-17T00:00:00Z") == (None, None)


def test_kalshi_clv_corrupt_cents():
    snap = {"event_id": "e1", "market": "Points",
            "selection": "Kalshi|X", "side": "Over", "point": 24.5,
            "best_price": "55.5", "taken_at": "2026-12-16T23:30:00Z"}
    pick = dict(_PICK, book_probs={"kalshi_ask_cents": 50})
    out = _clv([snap], [pick], kind="kalshi")
    assert out["n"] == 0
    snap["best_price"] = 55
    out = _clv([snap], [pick], kind="kalshi")
    assert out["n"] == 1 and out["avg"] == 5
    assert learn.clv_cents(0, 55) is None
    assert learn.clv_cents(50, 150) is None
    assert learn.clv_summary([(50, 55), "junk", (1, 2, 3)],
                             eligible=1)["coverage"] <= 1


def test_slippage_execution():
    assert experience.valid_price(-110.9) is None
    assert experience.slippage_pp(-110.9, -105) is None
    assert experience.slippage_pp(-110, -105) > 0
    out = experience.summary(
        [{"seen_price": -110, "price": -105, "stake": -10,
          "result": "win"}])
    assert out["staked"] == 0 and out["exec_roi"] is None
    # push stake is refunded: ROI denominator is win/loss stake only
    out = experience.summary(
        [{"seen_price": -110, "price": -110, "stake": 10,
          "result": "push"},
         {"seen_price": -110, "price": -110, "stake": 10,
          "result": "win"}])
    assert abs(out["exec_roi"] - 0.909) < 0.01
    assert "same price" in experience.label(-110, -110)
