"""A frozen trial of the one streak idea worth a second look: NHL, all of a player's form at once.

    python scripts/streak_trial.py DIR            # DIR holds props_NHL.jsonl.gz; writes DIR/streak_trial.json
    python scripts/streak_trial.py DIR --freeze   # how streak_trial_model.json was made, once, Dec 28 2026

On the last 40% of nights before Dec 28 2026 this made +3.5% at DraftKings' closing odds; refit from an earlier start it
lost 2.8% (SIM_REVIEW.md). So it is on trial, and no page shows its picks.

THE RULE, fixed Dec 28 2026: the saved weights never change. Picks are counted on games starting Dec 28 2026 or later.
One look, on the first 1,000 picks: it passes only if the low end of its edge over the no-vig close is above 0 AND the
return at the posted odds is above 0. Until then only the count is reported.
"""
import gzip
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import streak_signal as ss  # noqa: E402

MODEL = os.path.join(HERE, "streak_trial_model.json")
START, NEED = "2026-12-28", 1000


def table(rows):
    return np.array([[np.clip(r[k], -10, 10) for k in ss.FEATURES] for r in rows], float).reshape(-1, len(ss.FEATURES))


def fit(rows, ridge=200, top=.10):
    A, y = table(rows), np.array([r["over"] - r["fair"] for r in rows], float)
    mu, sd = A.mean(0), A.std(0) + 1e-9
    Z = (A - mu) / sd
    w = np.linalg.solve(Z.T @ Z + ridge * np.eye(Z.shape[1]), Z.T @ (y - y.mean()))
    return {"features": list(ss.FEATURES), "mean": mu.tolist(), "sd": sd.tolist(), "weights": w.tolist(),
            "tilt": float(y.mean()), "cut": float(np.quantile(np.abs(Z @ w + y.mean()), 1 - top)), "trained_on": len(rows)}


def side(model, rows):
    """1 Over, -1 Under, 0 no pick, for each row."""
    p = (table(rows) - np.array(model["mean"])) / np.array(model["sd"]) @ np.array(model["weights"]) + model["tilt"]
    return np.where(np.abs(p) >= model["cut"], np.sign(p), 0).astype(int)


def judge(model, rows):
    """{picks, need, status} and, once there are enough, the one verdict."""
    rows = sorted((r for r in rows if r["d"] >= START), key=lambda r: (r["d"], r["g"], r["m"]))
    picked = [(r, s) for r, s in zip(rows, side(model, rows)) if s]
    out = {"sport": "NHL", "since": START, "picks": len(picked), "need": NEED, "status": "running"}
    if len(picked) >= NEED:
        first = picked[:NEED]
        by = {id(r): s for r, s in first}
        _, edge, half, back = ss.stats([r for r, _ in first], lambda r: by[id(r)])
        out.update(status="passed" if edge > half and back > 0 else "failed", edge=round(float(edge), 4),
                   low=round(float(edge - half), 4), high=round(float(edge + half), 4), return_at_close=round(float(back), 4))
    return out


def main():
    folder = sys.argv[1]
    with gzip.open(os.path.join(folder, "props_NHL.jsonl.gz"), "rt", encoding="utf-8") as fh:
        rows, _ = ss.build([json.loads(x) for x in fh], "NHL")
    if "--freeze" in sys.argv:
        with open(MODEL, "w", encoding="utf-8") as fh:
            json.dump(fit([r for r in rows if r["d"] < START]), fh, indent=1)
        return
    with open(MODEL, encoding="utf-8") as fh:
        got = judge(json.load(fh), rows)
    with open(os.path.join(folder, "streak_trial.json"), "w", encoding="utf-8") as fh:
        json.dump(got, fh)
    print("streak trial", got)


if __name__ == "__main__":
    main()
