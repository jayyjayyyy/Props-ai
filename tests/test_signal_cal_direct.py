"""Direct over-space sim CAL refit + steam/stale validation slices.

Synthetic known truth: raw_over drawn, outcome from a known CAL curve.
Display-only signal slices must report, never gate.
Run: python tests/test_signal_cal_direct.py
"""
import os
import random
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import backtest  # noqa: E402
import signals  # noqa: E402
import sim_cal  # noqa: E402
import validation  # noqa: E402

BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)
TRUE_CAL = [0.10, 0.35, 0.30]  # much flatter than shipped pts CAL


def _raw_rows(n=4000, true_cal=TRUE_CAL, seed=11, side_mix=True):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        raw_over = 0.08 + 0.84 * rng.random()
        q_over = sim_cal._sigmoid(sim_cal._cal_z(true_cal, sim_cal._logit(raw_over)))
        over_hit = rng.random() < q_over
        side = "Over" if (not side_mix or i % 2 == 0) else "Under"
        win = over_hit if side == "Over" else not over_hit
        start = BASE + timedelta(hours=i)
        rows.append({
            "sport": "NBA", "market": "Points", "side": side,
            "result": "win" if win else "loss", "event_id": f"e{i}",
            "pick_key": f"e{i}|Points|x|{side}|1", "selection": "x", "point": 1,
            "commence_time": start.isoformat(),
            "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
            "prob": 0.5, "price": -110,
            "book_probs": {"_meta_cal_bucket": "pts",
                           "_meta_sim_raw_over": round(raw_over, 4),
                           "_meta_sim_raw_true": round(
                               raw_over if side == "Over" else 1 - raw_over, 4),
                           "_meta_p_canonical": 0.5},
        })
    return rows


def test_over_samples_reconstruct_and_leakage():
    rows = _raw_rows(n=100)
    assert len(sim_cal.over_samples(rows)) == 100
    # Rows with only the side raw reconstruct over-space exactly.
    for r in rows:
        del r["book_probs"]["_meta_sim_raw_over"]
    xs = sim_cal.over_samples(rows)
    assert len(xs) == 100
    leaked = dict(rows[0])
    leaked["board_pulled_at"] = (BASE + timedelta(hours=1)).isoformat()
    assert len(sim_cal.over_samples(rows + [leaked])) == 100
    # No bucket -> unusable (light sim must not train bsim CAL).
    nobucket = [dict(r, book_probs={k: v for k, v in r["book_probs"].items()
                                    if k != "_meta_cal_bucket"}) for r in rows]
    assert sim_cal.over_samples(nobucket) == []


def test_direct_refit_adopts_when_raw_miscalibrated():
    adopted, report = sim_cal.refit(_raw_rows())
    assert report["raw_samples"] == 4000
    assert "pts" in adopted, report["buckets"]["pts"]
    info = report["buckets"]["pts"]
    assert info["source"] == "direct" and info["direct"]["adopted"]
    was, now = sim_cal.DEFAULT_CAL["pts"], adopted["pts"]
    # Fitted curve moves toward the true flatter slopes, shrunk.
    assert TRUE_CAL[1] < now[1] < was[1]
    assert TRUE_CAL[2] < now[2] < was[2]
    assert "pts" in report["direct_ready_buckets"]


def test_direct_refit_thin_sample_stays_closed():
    adopted, report = sim_cal.refit(_raw_rows(n=150))
    assert adopted == {}
    dinfo = report["buckets"]["pts"]["direct"]
    assert not dinfo["ready"] and "direct refit needs" in dinfo["reason"]
    lines = sim_cal.report_lines(report)
    assert any("150 with true pre-CAL raw" in ln for ln in lines)


def test_direct_refit_keeps_current_when_calibrated():
    adopted, report = sim_cal.refit(
        _raw_rows(true_cal=sim_cal.DEFAULT_CAL["pts"], seed=13))
    assert "pts" not in adopted, report["buckets"]["pts"]


def test_engine_stamps_raw_and_bucket():
    # prop_checks needs roster data; instead verify the stamp contract via
    # core.prob_meta on a full-roster sim dict shaped like engine output.
    import core
    r = {"sport": "NBA", "market": "Points", "side": "Over", "price": -110,
         "p_cal": 0.55, "prob": 55.0,
         "sim": {"prob": 58.0, "raw_prob": 71.0, "raw_over_prob": 0.71,
                 "cal_bucket": "pts", "src": "full rosters", "runs": 100000}}
    meta = core.prob_meta(r)
    assert meta["_meta_cal_bucket"] == "pts"
    assert abs(meta["_meta_sim_raw_over"] - 0.71) < 1e-9
    assert abs(meta["_meta_sim_raw_true"] - 0.71) < 1e-9
    assert abs(meta["_meta_raw_sim_prob"] - 0.58) < 1e-9  # post-CAL side
    # Light sim must not stamp a bucket.
    r["sim"] = {"prob": 58.0, "src": "light"}
    meta = core.prob_meta(r)
    assert "_meta_cal_bucket" not in meta and "_meta_sim_raw_over" not in meta


def _signal_rows(n=600, seed=5):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        group = ("steam", "stale", "neither")[i % 3]
        # Steam rows truly hit 62% at a 55% prediction + positive CLV;
        # stale rows hit 48% with negative CLV; neither calibrated.
        p, true_p, close = 0.55, {"steam": 0.62, "stale": 0.48,
                                  "neither": 0.55}[group], \
            {"steam": 0.58, "stale": 0.50, "neither": 0.525}[group]
        start = BASE + timedelta(hours=i)
        meta = {"_meta_move_pp": 4.0 if group == "steam" else 0.0,
                "_meta_agreement": "High"}
        if group == "steam":
            meta["_meta_steam"] = True
        if group == "stale":
            meta["_meta_stale"] = True
        rows.append({
            "sport": "NBA", "market": "Points", "side": "Over",
            "result": "win" if rng.random() < true_p else "loss",
            "event_id": f"s{i}", "pick_key": f"s{i}|Points|x|Over|1",
            "commence_time": start.isoformat(),
            "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
            "prob": p, "price": -110, "close_prob": close,
            "book_probs": {**meta, "_meta_p_canonical": p},
        })
    return rows


def test_signal_slices_report_results_and_clv():
    rep = signals.signal_slices(_signal_rows())
    steam, stale = rep["groups"]["steam"], rep["groups"]["stale"]
    assert steam["gap_pp"] > 0 and steam["clv_pp"] > 0
    assert stale["gap_pp"] < 0 and stale["clv_pp"] < 0
    assert rep["holdout"]["steam"]["n"] > 0
    assert "move >=+3pp" in rep["move_buckets"]
    # 200 eff rows/group but holdout ~60: verdict stays display-only.
    assert "display only" in rep["verdicts"]["steam"]
    lines = signals.signal_report_lines(rep)
    assert any("never gates" in ln for ln in lines)
    assert any(ln.strip().startswith("steam:") for ln in lines)


def test_signal_slices_unknown_and_thin():
    rows = _signal_rows(n=30)
    for r in rows:
        r["book_probs"] = {"_meta_p_canonical": 0.55}
    rep = signals.signal_slices(rows)
    assert rep["groups"]["unknown"]["n"] == 30
    assert "insufficient sample" in rep["verdicts"]["steam"]
    assert signals.signal_slices([])["n"] == 0


def test_validation_and_backtest_carry_signals():
    rows = _signal_rows()
    vrep = validation.walk_forward(rows)
    assert vrep["signals"]["groups"]["steam"]["n"] == 200
    assert any("Steam/stale validation" in ln
               for ln in validation.report_lines(vrep))
    brep = backtest.run(rows)
    assert brep["signals"]["groups"]["stale"]["clv_pp"] < 0
    assert any("Steam/stale validation" in ln
               for ln in backtest.report_lines(brep))


def test_backtest_direct_candidate_scores():
    rep = backtest.run(_raw_rows(n=3000))
    direct = rep["pooled"].get("sim_cal_direct")
    assert direct and direct["n"] > 500, rep["pooled"].keys()
    # Direct fit on train beats scoring the raw sim at face value would;
    # at minimum it must be a sane probability score.
    assert 0.5 < direct["log_loss"] < 0.75


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all signal/direct-cal tests pass")
