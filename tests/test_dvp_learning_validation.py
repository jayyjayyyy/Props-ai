"""DvP from stored logs, shipped-blend learning reconstruction, and
whole-board validation stratification."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import learn  # noqa: E402
import model  # noqa: E402
import validation  # noqa: E402

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


def _log_rows(soft_team="1", days=12, teams=12, position="PG", stale_days=0):
    rows = []
    for t in range(1, teams + 1):
        for d in range(days):
            gd = NOW - timedelta(days=d + stale_days)
            pts = 60 if str(t) == soft_team else 30  # guards score double vs soft team
            rows.append({
                "espn_event_id": f"e{t}-{d}", "game_date": gd.isoformat(),
                "position": position, "opponent_id": str(t), "played": True,
                "stats": {"points": str(pts // 2), "minutes": "120"}})
            rows.append({
                "espn_event_id": f"e{t}-{d}", "game_date": gd.isoformat(),
                "position": position, "opponent_id": str(t), "played": True,
                "stats": {"points": str(pts // 2), "minutes": "120"}})
    return rows


def test_dvp_from_logs_soft_defense_and_shrinkage():
    tbl = model.dvp_from_logs(_log_rows(), "nba", "G", "Points", now=NOW)
    assert tbl and tbl["source"] == "logs" and tbl["coverage"] == 1.0
    soft, avg = tbl["teams"]["1"], tbl["teams"]["2"]
    assert soft["factor"] > 1.2 and soft["rank"] == tbl["teams"]["1"]["of"]  # leakiest
    assert avg["factor"] < 1.0
    assert soft["factor"] < soft["raw_factor"]  # shrunk toward 1


def test_dvp_gates_coverage_and_staleness():
    # Blank positions must not be guessed into a group.
    assert model.dvp_from_logs(_log_rows(position=""), "nba", "G", "Points", now=NOW) is None
    # Stale logs fall back to the ESPN estimate (None here = gate closed).
    assert model.dvp_from_logs(_log_rows(stale_days=30), "nba", "G", "Points", now=NOW) is None
    # Too few teams.
    assert model.dvp_from_logs(_log_rows(teams=4), "nba", "G", "Points", now=NOW) is None


def test_dvp_nhl_position_coverage_gate():
    # NHL backfill rows may lack usable positions; gate must close, not guess.
    rows = _log_rows(position="")
    for r in rows:
        r["stats"] = {"shotsTotal": "5", "timeOnIcePerGame": "900"}
    assert model.dvp_from_logs(rows, "nhl", "F", "Shots on Goal", now=NOW) is None


BASE = {"proj": 0.30, "l5": 0.12, "defense": 0.18, "env": 0.25, "volume": 0.25}


def test_reconstruct_stack_not_double_counted():
    checks = {"proj": 0.5, "l5": 0.5, "defense": 0.9, "env": 0.9,
              "stack": 0.6, "sim": 0.6}
    p = learn.reconstruct_prob(checks, BASE)
    # defense/env individual 0.9s must not enter; stack enters once.
    core_p = (0.5 * 0.30 + 0.5 * 0.12 + 0.6 * (0.30 + 0.25)) / (0.30 + 0.12 + 0.55)
    expected = (1 - learn.SIM_W) * core_p + learn.SIM_W * 0.6
    assert abs(p - expected) < 1e-9
    # Learned defense multiplier changes nothing shipped (constrained).
    p2 = learn.reconstruct_prob(checks, BASE, multipliers={"defense": 2.0})
    assert abs(p2 - p) < 1e-9
    # Sim multiplier does move it.
    p3 = learn.reconstruct_prob(checks, BASE, multipliers={"sim": 2.0})
    assert p3 > p


def test_reconstruct_trial_share_and_trial_excluded():
    checks = {"proj": 0.5, "permin": 0.8, "oppadj_trial": 0.9, "bell": 0.9}
    p = learn.reconstruct_prob(checks, BASE)
    assert abs(p - (0.88 * 0.5 + 0.12 * 0.8)) < 1e-9


def test_walk_forward_adoption_constrained_to_effective_keys():
    rows = []
    for i in range(400):
        win = i % 2 == 0
        rows.append({"result": "win" if win else "loss",
                     "model_checks": {"proj": 0.8 if win else 0.2, "l5": 0.5,
                                      "defense": 0.8 if win else 0.2,
                                      "stack": 0.8 if win else 0.2,
                                      "sim": 0.8 if win else 0.2}})
    w, report = learn.walk_forward(rows, BASE, min_train=80)
    assert "defense" in report["constrained_keys"]
    assert "sim" in report["effective_keys"]
    if w is not None:
        assert "defense" not in w and "env" not in w


def _vrows(n=300, verdicts=("PLAY", "HIGH", None, "NO")):
    rows = []
    for i in range(n):
        p = 0.4 + (i % 10) * 0.04
        rows.append({"sport": "NBA", "market": "Points", "side": "Over",
                     "p_cal": p, "model_prob": p, "market_prob": p,
                     "verdict": verdicts[i % len(verdicts)],
                     "result": "win" if (i * 37) % 100 < p * 100 else "loss",
                     "commence_time": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}T18:00:00Z",
                     "pick_key": f"k{i}"})
    return rows


def test_validation_whole_board_by_verdict_and_ci():
    rep = validation.walk_forward(_vrows())
    assert rep["selection_only"] is False
    assert set(rep["by_verdict"]) >= {"PLAY", "HIGH", "BOARD", "NO"}
    m = rep["by_verdict"]["PLAY"]
    assert m["n"] > 0 and m["actual_ci95"] and m["gap_ci95"] and m["brier_ci95"]
    assert m["actual_ci95"][0] <= m["actual"] <= m["actual_ci95"][1]
    assert any("PLAY:" in line for line in validation.report_lines(rep))


def test_validation_flags_selection_only_input():
    rep = validation.walk_forward(_vrows(verdicts=("PLAY", "HIGH")))
    assert rep["selection_only"] is True
    assert "selection" in rep["selection_note"]


def test_metrics_ci_shrinks_with_n():
    small = validation.metrics([(0.6, 1), (0.6, 0)] * 5)
    big = validation.metrics([(0.6, 1), (0.6, 0)] * 500)
    w_small = small["actual_ci95"][1] - small["actual_ci95"][0]
    w_big = big["actual_ci95"][1] - big["actual_ci95"][0]
    assert w_big < w_small


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("dvp/learning/validation tests passed")
