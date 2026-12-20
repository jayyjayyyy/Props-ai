"""Is bsim.dfs.CAL still right for the current NBA sim? (Dec 19 2026)

Walk-forward like sim_walkforward.py (sim rebuilt before each date, real outs given).
For every rotation player who played, the sim's raw chance of going over several
lines around his own average is saved with what happened. Then, per CAL bucket:
raw vs the shipped CAL vs a refit (logit, separate slopes above/below 50%) fitted on
the first season and judged on the second, Brier with a game-blocked bootstrap CI.

    BSIM_RAW=/tmp/bsim_raw python scripts/cal_refit_check.py 2026 d1,d2 2027 d1,d2 [out.json]
"""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import dfs, nba  # noqa: E402
from bsim.common import num, parse_csv  # noqa: E402
from scripts.sim_walkforward import load, _games  # noqa: E402

COL = {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "three_point_field_goals_made",
       "stl": "steals", "blk": "blocks", "tov": "turnovers"}
COMBO = {"pts+reb+ast": ("pts", "reb", "ast"), "pts+reb": ("pts", "reb"), "pts+ast": ("pts", "ast"),
         "reb+ast": ("reb", "ast")}
FRAC = (0.75, 0.9, 1.0, 1.1, 1.25)


def collect(season, dates, n=2500):
    csvd = load("nba", season)
    box = {}
    for r in parse_csv(csvd["player"]):
        if r.get("season_type") == "2":
            box.setdefault(r["game_id"], {})[r["athlete_id"]] = r
    tb = [r for r in parse_csv(csvd["team"]) if r.get("season_type") == "2"]
    recs = {k: [] for k in list(COL) + list(COMBO)}
    for d in dates:
        D = nba.build(csvd, today=d)
        for g in _games(tb, d, "game_date", "team_abbreviation", "team_home_away", D["teams"]):
            bx = box.get(g["id"])
            if not bx:
                continue
            outs = {}
            for t in (g["home"], g["away"]):
                for p in D["players"].get(t, []):
                    r = bx.get(p["id"])
                    outs[p["id"]] = r is None or (r.get("did_not_play") == "true"
                                                  and "COACH" not in (r.get("reason") or "").upper())
            R = nba.simulate(D, g, n=n, out=outs)
            for s in R["sides"]:
                for p, st in zip(s["act"], s["stats"]):
                    r = bx.get(p["id"])
                    if not r or r.get("did_not_play") == "true" or not num(r["minutes"]) > 0:
                        continue
                    if p["min"] < 18 or p["gp"] < 8:
                        continue
                    for k in recs:
                        parts = COMBO.get(k, (k,))
                        if any(q not in st for q in parts):
                            continue
                        arr = sum(st[q].astype(float) for q in parts)
                        act = sum(num(r[COL[q]]) for q in parts)
                        avg = sum(p["avg"].get(q, 0) for q in parts)
                        if avg < 0.6:
                            continue
                        for line in sorted({max(0.5, math.floor(avg * f) + 0.5) for f in FRAC}):
                            po = float((arr > line).mean())
                            if 0.03 < po < 0.97:
                                recs[k].append((g["id"], po, 1.0 if act > line else 0.0))
    return recs


def lgt(p):
    p = min(0.9995, max(0.0005, p))
    return math.log(p / (1 - p))


def fit(rows, prior=50.0):
    """[a, b_over, b_under] by penalised IRLS (prior toward a=0, slopes=1)."""
    x = np.array([lgt(p) for _, p, _ in rows])
    y = np.array([t for _, _, t in rows])
    X = np.column_stack([np.ones_like(x), np.maximum(x, 0), np.minimum(x, 0)])
    w0 = np.array([0.0, 1.0, 1.0])
    w = w0.copy()
    for _ in range(40):
        z = X @ w
        mu = 1 / (1 + np.exp(-z))
        W = mu * (1 - mu)
        H = X.T @ (X * W[:, None]) + prior * np.eye(3)
        gr = X.T @ (y - mu) - prior * (w - w0)
        step = np.linalg.solve(H, gr)
        w = w + step
        if np.abs(step).max() < 1e-7:
            break
    return [round(float(v), 3) for v in w]


def apply(c, p):
    x = lgt(p)
    return 1 / (1 + math.exp(-(c[0] + (c[1] if x >= 0 else c[2]) * x)))


def brier_gain(rows, fa, fb, n_boot=400):
    """Mean Brier(fa) - Brier(fb) (positive: fb better), game-blocked 95% CI."""
    d = np.array([(fa(p) - t) ** 2 - (fb(p) - t) ** 2 for _, p, t in rows])
    g = np.array([r[0] for r in rows])
    u, gi = np.unique(g, return_inverse=True)
    sums, cnt = np.bincount(gi, weights=d), np.bincount(gi)
    rng = np.random.default_rng(1)
    bs = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(u), len(u))
        bs.append(sums[pick].sum() / cnt[pick].sum())
    return float(d.mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


if __name__ == "__main__":
    s1, d1, s2, d2 = int(sys.argv[1]), sys.argv[2].split(","), int(sys.argv[3]), sys.argv[4].split(",")
    tr, ho = collect(s1, d1), collect(s2, d2)
    out = {}
    print(f"{'bucket':12}{'n fit':>7}{'n hold':>7}  shipped CAL -> refit        hold Brier raw / shipped / refit   refit vs shipped (95% CI)")
    for k in tr:
        if len(tr[k]) < 500 or len(ho[k]) < 300:
            continue
        cur = dfs.CAL.get(k) or [0, 0.6, 0.6]
        new = fit(tr[k])
        b = lambda f: float(np.mean([(f(p) - t) ** 2 for _, p, t in ho[k]]))
        raw, shp, ref = b(lambda p: p), b(lambda p: dfs.calibrate(p, k)), b(lambda p: apply(new, p))
        m, lo, hi = brier_gain(ho[k], lambda p: dfs.calibrate(p, k), lambda p: apply(new, p))
        out[k] = {"cur": cur, "new": new, "raw": raw, "shipped": shp, "refit": ref, "gain": m, "lo": lo, "hi": hi,
                  "n_fit": len(tr[k]), "n_hold": len(ho[k])}
        print(f"{k:12}{len(tr[k]):7d}{len(ho[k]):7d}  {cur} -> {new}   {raw:.4f} / {shp:.4f} / {ref:.4f}   {m:+.5f} [{lo:+.5f}, {hi:+.5f}]")
    if len(sys.argv) > 5:
        json.dump(out, open(sys.argv[5], "w"), indent=1)
