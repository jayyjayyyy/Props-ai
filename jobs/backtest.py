"""Point-in-time backtest CLI (manual; no odds credits).

  python jobs/backtest.py [--folds 4] [--gate-ev 2.5]

Reads graded whole-board rows from Supabase, replays them walk-forward
using only pre-tip saved data, prints candidate log-loss/Brier/ECE/CLV.
Needs SUPABASE_URL / SUPABASE_KEY like the other jobs.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import backtest  # noqa: E402
import core  # noqa: E402
import model  # noqa: E402
import sim_cal  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    folds = int(argv[argv.index("--folds") + 1]) if "--folds" in argv else 4
    gate_ev = float(argv[argv.index("--gate-ev") + 1]) if "--gate-ev" in argv else None
    if not core.SB_ON:
        print("Supabase isn't set up (SUPABASE_URL / SUPABASE_KEY), nothing to backtest.")
        return 1
    rows = core.validation_rows()
    # Attach qualifying closes for CLV where line history has them.
    try:
        starts = {}
        for r in rows:
            if r.get("event_id") and r.get("commence_time"):
                starts[r["event_id"]] = r["commence_time"]
        recent = sorted(starts.items(), key=lambda kv: kv[1])[-core.LINE_HIST_EVENTS:]
        close = core.closing_probs(rows, core._line_history(tuple(recent)))
        for r in rows:
            if r.get("pick_key") in close:
                r["close_prob"] = close[r["pick_key"]]
    except Exception as e:
        print("closing-line attach failed (CLV skipped):", e)
    for line in sim_cal.report_lines(sim_cal.load_from_setting(core.setting)):
        print(line)
    report = backtest.run(rows, base_weights=model.BASE_W, folds=folds, gate_ev=gate_ev)
    for line in backtest.report_lines(report):
        print(line)
    for fold in report.get("folds") or []:
        print(f"fold {fold['from']}..{fold['to']} train={fold['train']} test={fold['test']}")
        for name, m in sorted(fold["candidates"].items(), key=lambda kv: kv[1].get("log_loss", 9)):
            print(f"  {name}: n={m['n']} ll={m['log_loss']:.5f} brier={m['brier']:.5f} ece={m['ece']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
