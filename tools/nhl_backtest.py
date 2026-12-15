"""Check the hockey sim against real games it hadn't seen.

For each two-week window of a season, the sim is built from the games before the window and run
on every game in it; its win chances and totals are scored against the real results.

    python3 tools/nhl_backtest.py 2026 2025           # seasons by end year
    python3 tools/nhl_backtest.py 2026 --set decay=0.95 --set ppW=0.5

--set changes one setting for the run: decay, sh_prior (build) or any simulate() option (hfa, ppW...).
Box scores come from the same public files the app uses, saved in ~/.cache/nhl_backtest.
Lower Brier / log loss is better; "const" is a coin flip at the real home win rate.
"""
import argparse
import csv as C
import io
import math
import os
import sys
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nhl  # noqa: E402
from bsim.data import SDV  # noqa: E402

CACHE = os.path.expanduser("~/.cache/nhl_backtest")
FILES = {"skater": "nhl_skater_boxscores/skater_box_{y}.csv", "goalie": "nhl_goalie_boxscores/goalie_box_{y}.csv",
         "team": "nhl_team_boxscores/team_box_{y}.csv", "sched": "nhl_schedules/nhl_schedule_{y}.csv"}
BUILD_KEYS = {"decay", "sh_prior"}


def season_csv(year):
    os.makedirs(CACHE, exist_ok=True)
    out = {}
    for k, path in FILES.items():
        p = os.path.join(CACHE, os.path.basename(path.format(y=year)))
        if not os.path.exists(p):
            with urllib.request.urlopen(f"{SDV}/{path.format(y=year)}", timeout=120) as r, open(p, "wb") as f:
                f.write(r.read())
        out[k] = open(p, encoding="utf-8").read()
    return out


def windows(csv, days=14, start_after=30):
    """(build date, [games]) per window, starting once teams have about 15 games."""
    games = {}
    for r in C.DictReader(io.StringIO(csv["team"])):
        if r["game_id"][4:6] == "02":
            games.setdefault(r["game_id"], {})[r["home_away"]] = r
    games = [v for v in games.values() if len(v) == 2]
    dates = sorted(v["home"]["game_date"] for v in games)
    d = date.fromisoformat(dates[0]) + timedelta(days=start_after)
    last = date.fromisoformat(dates[-1])
    while d <= last:
        e = d + timedelta(days=days)
        yield d.isoformat(), [v for v in games if d.isoformat() <= v["home"]["game_date"] < e.isoformat()]
        d = e


def _run(args):
    year, today, games, build_kw, sim_kw, n = args
    csv = season_csv(year)
    D = nhl.build(csv, today=today, **build_kw)
    out = []
    for v in games:
        g = {"id": "x", "home": v["home"]["team_abbrev"], "away": v["away"]["team_abbrev"], "hrest": 2, "arest": 2}
        if g["home"] not in D["teams"] or g["away"] not in D["teams"]:
            continue
        R = nhl.simulate(D, g, n=n, **{"mw": 0, **sim_kw})
        hg, ag = int(v["home"]["goals"]), int(v["away"]["goals"])
        out.append((float(np.mean(R["margin"] > 0)), hg > ag, float(R["total"].mean()), hg + ag,
                    float(np.mean(R["total"] > 5.5)), float(np.mean(R["total"] > 6.5))))
    return out


def score(rows):
    a = np.array(rows, dtype=float)
    p, y = np.clip(a[:, 0], 0.01, 0.99), a[:, 1]
    res = {"games": len(a), "home_win_real": y.mean(), "home_win_sim": p.mean(),
           "brier": np.mean((p - y) ** 2), "const": np.mean((y.mean() - y) ** 2),
           "logloss": -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)),
           "total_real": a[:, 3].mean(), "total_sim": a[:, 2].mean(),
           "total_corr": np.corrcoef(a[:, 2], a[:, 3])[0, 1],
           "over5.5_real": np.mean(a[:, 3] > 5.5), "over5.5_sim": a[:, 4].mean(),
           "over6.5_real": np.mean(a[:, 3] > 6.5), "over6.5_sim": a[:, 5].mean()}
    fav = np.maximum(p, 1 - p)
    won = np.where(p >= 0.5, y, 1 - y)
    for lo, hi in ((0.5, 0.55), (0.55, 0.6), (0.6, 1)):
        m = (fav >= lo) & (fav < hi)
        if m.any():
            res[f"fav{lo:.2f}-{hi:.2f}"] = f"{int(m.sum())} games, sim {fav[m].mean():.3f}, won {won[m].mean():.3f}"
    return res


def backtest(years, build_kw=None, sim_kw=None, n=1500, workers=4):
    jobs = [(y, d, g, build_kw or {}, sim_kw or {}, n) for y in years for d, g in windows(season_csv(y)) if g]
    rows = []
    with ProcessPoolExecutor(workers) as ex:
        for r in ex.map(_run, jobs):
            rows.extend(r)
    return score(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("years", nargs="+", type=int)
    ap.add_argument("--set", action="append", default=[], help="name=value")
    ap.add_argument("--sims", type=int, default=1500)
    a = ap.parse_args()
    build_kw, sim_kw = {}, {}
    for kv in a.set:
        k, v = kv.split("=", 1)
        (build_kw if k in BUILD_KEYS else sim_kw)[k] = float(v)
    for k, v in backtest(a.years, build_kw, sim_kw, n=a.sims).items():
        print(f"{k:16s} {v:.4f}" if isinstance(v, float) and not math.isnan(v) else f"{k:16s} {v}")


if __name__ == "__main__":
    main()
