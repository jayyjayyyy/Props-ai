"""Does the NBA sim still under-price teammates when a regular is out? (Dec 19 2026)

Walk-forward like sim_walkforward.py (sim rebuilt from games before each date, real
outs given to the sim). For every rotation player who played, records the sim's mean
and the actual line for pts/reb/ast/fg3m, plus his team's lost-production share
(s["lost"]). Then fits a per-stat usage bump u (rate x (1 + u * lost/(1-lost))) on
the first season's dates and judges it on the second season's by CRPS and by Brier
at the player's own average line, via nba.simulate(..., vacU={...}).

    BSIM_RAW=/tmp/bsim_raw python scripts/sim_vacancy_check.py 2026 d1,d2,... 2027 d1,d2,...
"""
import os
import sys
import json

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nba  # noqa: E402
from bsim.common import num, parse_csv  # noqa: E402
from scripts.sim_walkforward import load, _games, NBA_COL  # noqa: E402


def collect(season, dates, vac, n=1500):
    csvd = load("nba", season)
    box = {}
    for r in parse_csv(csvd["player"]):
        if r.get("season_type") == "2":
            box.setdefault(r["game_id"], {})[r["athlete_id"]] = r
    tb = [r for r in parse_csv(csvd["team"]) if r.get("season_type") == "2"]
    out = {name: [] for name in vac}
    for d in dates:
        D = nba.build(csvd, today=d)
        for gi, g in enumerate(_games(tb, d, "game_date", "team_abbreviation", "team_home_away", D["teams"])):
            bx = box.get(g["id"])
            if not bx:
                continue
            outs = {}
            for t in (g["home"], g["away"]):
                for p in D["players"].get(t, []):
                    r = bx.get(p["id"])
                    outs[p["id"]] = r is None or (r.get("did_not_play") == "true"
                                                  and "COACH" not in (r.get("reason") or "").upper())
            for name, vu in vac.items():
                R = nba.simulate(D, g, n=n, out=outs, seed=11 + gi, vacU=vu)
                for s in R["sides"]:
                    for p, st in zip(s["act"], s["stats"]):
                        r = bx.get(p["id"])
                        if not r or r.get("did_not_play") == "true" or not num(r["minutes"]) > 0:
                            continue
                        if p["min"] < 18 or p["gp"] < 8:
                            continue
                        rec = {"g": g["id"], "lost": float(s["lost"])}
                        for k, col in NBA_COL.items():
                            arr = st[k].astype(float)
                            a = num(r[col])
                            line = np.floor(p["avg"][k]) + 0.5
                            sub = arr[:500]
                            rec[k] = (float(arr.mean()), a,
                                      float(np.abs(arr - a).mean() - 0.5 * np.abs(sub[:, None] - sub[None, :]).mean()),
                                      float((arr > line).mean()), float(a > line))
                        out[name].append(rec)
    return out


def summary(recs, label):
    print(f"\n{label}: {len(recs)} player-games")
    for k in NBA_COL:
        lo = [r for r in recs if r["lost"] < 0.05]
        hi = [r for r in recs if r["lost"] >= 0.12]
        def stat(rs):
            if not rs:
                return "n/a"
            bias = np.mean([r[k][1] - r[k][0] for r in rs])
            crps = np.mean([r[k][2] for r in rs])
            brier = np.mean([(r[k][3] - r[k][4]) ** 2 for r in rs])
            return f"bias {bias:+.3f} crps {crps:.4f} brier {brier:.4f} (n={len(rs)})"
        print(f"  {k:5s} nobody big out: {stat(lo)} | lost>=12%: {stat(hi)} | all: {stat(recs)}")


if __name__ == "__main__":
    s1, d1, s2, d2 = int(sys.argv[1]), sys.argv[2].split(","), int(sys.argv[3]), sys.argv[4].split(",")
    grid = json.loads(os.environ.get("VAC_GRID", '{"off": {}}'))
    fit = collect(s1, d1, grid)
    for name in grid:
        summary(fit[name], f"FIT {s1} {name}")
    hold = collect(s2, d2, grid)
    for name in grid:
        summary(hold[name], f"HOLDOUT {s2} {name}")
