"""Sim CAL refit gates + point-in-time backtest, synthetic known truth."""
import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import backtest  # noqa: E402
import sim_cal  # noqa: E402

BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _rows(n=4000, true_alpha=0.0, true_beta=1.0, seed=7, market="Points",
          sport="NBA", leaked=0):
    """Sim prob p; outcome drawn from sigmoid(alpha+beta*logit(p)).
    alpha=beta-1=0 means current CAL is already right."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        p = 0.15 + 0.7 * rng.random()
        q = sim_cal._sigmoid(true_alpha + true_beta * sim_cal._logit(p))
        y = rng.random() < q
        start = BASE + timedelta(hours=i)
        rows.append({
            "sport": sport, "market": market, "side": "Over",
            "result": "win" if y else "loss", "event_id": f"e{i}",
            "pick_key": f"e{i}|{market}|x|Over|1", "selection": "x", "point": 1,
            "commence_time": start.isoformat(),
            "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
            "prob": p, "model_prob": p, "market_prob": 0.5, "price": -110,
            "book_probs": {"_meta_raw_sim_prob": round(p, 4),
                           "_meta_cal_bucket": "pts",
                           "_meta_p_canonical": round(p, 4)},
            "model_checks": {"proj": p, "sim": p},
        })
    for i in range(leaked):
        r = dict(rows[i])
        r["board_pulled_at"] = (BASE + timedelta(hours=i + 1)).isoformat()
        rows.append(r)
    return rows


def test_refit_adopts_when_sim_miscalibrated():
    # True curve is much flatter than shipped: residual beta ~0.5.
    adopted, report = sim_cal.refit(_rows(true_beta=0.5))
    assert "pts" in adopted, report["buckets"]
    was, now = sim_cal.DEFAULT_CAL["pts"], adopted["pts"]
    assert now[1] < was[1] and now[2] < was[2]  # slopes pulled down
    assert report["buckets"]["pts"]["adopted"]


def test_refit_keeps_current_when_calibrated():
    adopted, report = sim_cal.refit(_rows(true_beta=1.0))
    assert "pts" not in adopted, report["buckets"]


def test_refit_thin_sample_gate_closed():
    adopted, report = sim_cal.refit(_rows(n=120, true_beta=0.4))
    assert adopted == {}
    assert "need" in report["buckets"]["pts"]["reason"]


def test_samples_exclude_post_tip_leakage():
    rows = _rows(n=50, leaked=10)
    assert len(sim_cal.samples(rows)) == 50
    usable, stats = backtest.point_in_time(rows)
    assert stats["leaked_excluded"] == 10 and len(usable) == 50


def test_compose_shrinks_and_clamps():
    cur = [0.0, 0.55, 0.53]
    small = sim_cal.compose(cur, 0.4, 0.5, n_eff=10)
    big = sim_cal.compose(cur, 0.4, 0.5, n_eff=100000)
    assert cur[1] > small[1] > big[1] >= 0.2
    assert abs(big[0]) <= 1.0


def test_backtest_scores_candidates_walk_forward():
    rows = _rows(n=2000, true_beta=0.5)
    for r in rows:  # market is useless 50%, baseline/sim are the miscalibrated p
        r["close_prob"] = 0.55
    rep = backtest.run(rows, base_weights={"proj": 0.3}, gate_ev=None)
    pooled = rep["pooled"]
    assert pooled["baseline"]["n"] > 1000
    assert pooled["market"]["log_loss"] > pooled["baseline"]["log_loss"]
    assert pooled["baseline"]["clv_n"] == pooled["baseline"]["n"]
    assert len(rep["folds"]) == 4
    # Folds are chronological and expanding.
    assert rep["folds"][0]["train"] < rep["folds"][-1]["train"]
    lines = backtest.report_lines(rep)
    assert any("baseline" in ln for ln in lines)


def test_backtest_thin_sample_reason():
    rep = backtest.run(_rows(n=20))
    assert "need 40" in rep["reason"]


def test_dfs_override_applies():
    try:
        from bsim import dfs
    except Exception:
        return
    before = dfs.calibrate(0.8, "pts")
    sim_cal.apply_to_dfs({"pts": [0.0, 0.3, 0.3]})
    try:
        after = dfs.calibrate(0.8, "pts")
        assert after < before  # flatter slope pulls 80% toward 50%
    finally:
        sim_cal.apply_to_dfs({})
    assert math.isclose(dfs.calibrate(0.8, "pts"), before)


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all sim_cal/backtest tests pass")


def test_sim_cal_group_weights_ignore_ineligible_rows():
    rows = _rows(n=1)
    valid = dict(rows[0])
    valid_bp = dict(valid["book_probs"])
    valid_bp["_meta_sim_raw_over"] = valid_bp["_meta_raw_sim_prob"]
    valid["book_probs"] = valid_bp
    # Same game/market/player, but no usable raw sim estimate. It must not
    # halve the effective weight of the valid row in either calibration path.
    invalid = dict(valid)
    invalid["book_probs"] = {"_meta_cal_bucket": "pts"}
    samples = sim_cal.samples([valid, invalid])
    over = sim_cal.over_samples([valid, invalid])
    assert len(samples) == len(over) == 1
    assert samples[0][5] == 1.0
    assert over[0][5] == 1.0



def test_calibration_samples_require_parseable_pregame_timestamps():
    valid = _rows(n=1)[0]
    valid["book_probs"]["_meta_sim_raw_over"] = valid["book_probs"]["_meta_raw_sim_prob"]
    bad_rows = []
    for field, value in (
        ("board_pulled_at", None),
        ("board_pulled_at", "not-a-timestamp"),
        ("commence_time", None),
        ("commence_time", "not-a-timestamp"),
        ("board_pulled_at", "2026-11-01T03:00:00+00:00"),
    ):
        bad = dict(valid)
        bad["book_probs"] = dict(valid["book_probs"])
        bad[field] = value
        bad_rows.append(bad)
    # Unknown timestamps are not evidence of a pregame pull. A valid row
    # remains trainable, while missing, malformed, and post-tip rows do not
    # enter either the residual or direct calibration path.
    rows = [valid] + bad_rows
    assert len(sim_cal.samples(rows)) == 1
    assert len(sim_cal.over_samples(rows)) == 1
