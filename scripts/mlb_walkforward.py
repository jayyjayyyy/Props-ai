"""Walk-forward check of the MLB sim (bsim/mlb.py) on Retrosheet seasons.

    python scripts/mlb_walkforward.py DATA_DIR 2026 2026-05-01,2026-09-20 7 [--tables T.json] [--kw '{...}']

DATA_DIR holds Chadwick exports per season (daily_YYYY.csv from `cwdaily -y YYYY -n`,
game_YYYY.csv from `cwgame -y YYYY -n -f 0-83`) and the Retrosheet roster files
(rs/seasons/YYYY/*.ROS). For each test date players are built from games before it only;
each game that day is played with its real lineups and starters. Not part of CI.
"""
import argparse
import csv
import glob
import json
import os
import sys
from collections import defaultdict
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import mlb  # noqa: E402

BAT = {"PA": "B_PA", "AB": "B_AB", "H": "B_H", "2B": "B_2B", "3B": "B_3B", "HR": "B_HR", "BB": "B_BB",
       "SO": "B_SO", "HBP": "B_HP", "R": "B_R", "RBI": "B_RBI"}
PIT = {"TBF": "P_TBF", "H": "P_H", "2B": "P_2B", "3B": "P_3B", "HR": "P_HR", "BB": "P_BB", "SO": "P_SO",
       "HBP": "P_HP", "OUT": "P_OUT", "R": "P_R", "GS": "P_GS"}


def _d(s):
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def load(data_dir, seasons):
    bat, pit, box = defaultdict(list), defaultdict(list), {}
    hands = {}
    for y in seasons:
        for f in glob.glob(os.path.join(data_dir, "rs", "seasons", str(y), "*.ROS")):
            for r in csv.reader(open(f)):
                if len(r) >= 5:
                    hands[r[0]] = (r[3], r[4])
        for r in csv.DictReader(open(os.path.join(data_dir, f"daily_{y}.csv"))):
            d, t, pid = _d(r["GAME_DT"]), r["TEAM_ID"], r["PLAYER_ID"]
            num = lambda c: int(r[c] or 0)
            if num("B_PA") > 0:
                bat[pid].append((d, t, {k: num(c) for k, c in BAT.items()}))
            if num("P_TBF") > 0:
                pit[pid].append((d, t, {k: num(c) for k, c in PIT.items()}))
            box[(r["GAME_ID"], pid)] = r
    games = []
    for y in seasons:
        for r in csv.DictReader(open(os.path.join(data_dir, f"game_{y}.csv"))):
            g = {"id": r["GAME_ID"], "day": _d(r["GAME_ID"][3:11]), "away": r["AWAY_TEAM_ID"], "home": r["HOME_TEAM_ID"],
                 "park": r["HOME_TEAM_ID"], "parkId": r["PARK_ID"],
                 "sp": {r["AWAY_TEAM_ID"]: r["AWAY_START_PIT_ID"], r["HOME_TEAM_ID"]: r["HOME_START_PIT_ID"]},
                 "lineups": {r["AWAY_TEAM_ID"]: [r[f"AWAY_LINEUP{i}_BAT_ID"] for i in range(1, 10)],
                             r["HOME_TEAM_ID"]: [r[f"HOME_LINEUP{i}_BAT_ID"] for i in range(1, 10)]},
                 "score": (int(r["AWAY_SCORE_CT"]), int(r["HOME_SCORE_CT"])),
                 "temp": int(r["TEMP_PARK_CT"] or 0) or None}
            games.append(g)
    return bat, pit, hands, box, games


def crps(x, y):
    x = np.sort(np.asarray(x, float))
    n = len(x)
    i = np.arange(1, n + 1)
    return float(np.abs(x - y).mean() - np.sum((2 * i - n - 1) * x) / n ** 2)


BLINES = [("H", 0.5), ("H", 1.5), ("TB", 1.5), ("HR", 0.5), ("R", 0.5), ("RBI", 0.5), ("HRR", 1.5), ("K", 0.5), ("BB", 0.5)]
BCOL = {"H": "B_H", "TB": "B_TB", "HR": "B_HR", "R": "B_R", "RBI": "B_RBI", "K": "B_SO", "BB": "B_BB"}
PCOL = {"K": "P_SO", "OUTS": "P_OUT", "H": "P_H", "BB": "P_BB", "R": "P_R", "TBF": "P_TBF"}


def run(data, season, span, step, n=4000, T=None, kw=None):
    bat, pit, hands, box, games = data
    a, b = (date.fromisoformat(x) for x in span.split(","))
    ss = date(int(season), 3, 20)
    recs = {"bat": [], "pit": [], "game": []}
    d = a
    while d <= b:
        todays = [g for g in games if g["day"] == d]
        if todays:
            D = mlb.build(bat, pit, hands, d, ss, T=T, **(kw or {}))
            for g in todays:
                R = mlb.simulate(D, g, n=n, seed=abs(hash(g["id"])) % (2 ** 31), **(kw or {}))
                ya, yh = g["score"]
                tot, mar = R["total"].astype(float), R["margin"].astype(float)
                recs["game"].append({"id": g["id"], "d": d, "home": g["home"], "away": g["away"], "sp": g["sp"], "mu": tot.mean(), "sd": tot.std(), "y": ya + yh, "crps": crps(tot, ya + yh),
                                     "pm": (mar > 0).mean(), "ym": float(yh > ya), "o85": (tot > 8.5).mean(), "y85": float(ya + yh > 8.5),
                                     "mmu": mar.mean(), "msd": mar.std(), "my": yh - ya,
                                     "nrfi": ((R["i1"][0] == 0) & (R["i1"][1] == 0)).mean()})
                for s in R["sides"]:
                    for p, stt in zip(s["act"], s["stats"]):
                        r = box.get((g["id"], p["id"]))
                        if r is None:
                            continue
                        rec = {"pa": float(stt["PA"].mean()), "apa": int(r["B_PA"] or 0), "id": p["id"], "d": d}
                        for k, line in BLINES:
                            act = int(r[BCOL[k]] or 0) if k != "HRR" else sum(int(r[c] or 0) for c in ("B_H", "B_R", "B_RBI"))
                            arr = stt[k].astype(float)
                            rec[f"{k}{line}"] = ((arr > line).mean(), float(act > line), arr.mean(), act)
                        recs["bat"].append(rec)
                    gp = s["goalie"]
                    r = box.get((g["id"], gp.get("id")))
                    if r is None:
                        continue
                    rec = {"id": gp.get("id"), "d": d}
                    for k, col in PCOL.items():
                        arr = s["gStats"][k].astype(float)
                        act = int(r[col] or 0)
                        line = np.floor(arr.mean()) + 0.5
                        rec[k] = ((arr > line).mean(), float(act > line), arr.mean(), act, crps(arr, act))
                    recs["pit"].append(rec)
        d += timedelta(days=step)
    return recs


def stats_model(recs, data):
    """The app's stats model (model.model_prob) on each player's own earlier games, for comparison."""
    import model
    bat, pit = data[0], data[1]

    def vals(logs, pid, d, f):
        g = sorted([x for x in logs.get(pid, []) if x[0] < d], key=lambda x: x[0], reverse=True)
        g = [x for x in g if x[0] >= d - timedelta(days=400)]
        return [f(x[2]) for x in g], [x[0].isoformat() for x in g]
    out = {}
    tb = lambda x: x["H"] + x["2B"] + 2 * x["3B"] + 3 * x["HR"]
    for key, line, mk, f in (("H0.5", 0.5, "Hits", lambda x: x["H"]), ("H1.5", 1.5, "Hits", lambda x: x["H"]),
                             ("TB1.5", 1.5, "Total Bases", tb)):
        ys, ps, ss = [], [], []
        for b in recs["bat"]:
            v, ds = vals(bat, b["id"], b["d"], f)
            if len(v) < 10:
                continue
            w = model.date_weights(ds, model.RECENCY_HALF_LIFE["mlb"], as_of=b["d"].isoformat() + "T23:00:00+00:00")
            pm, _ = model.model_prob(v, line, "Over", mk, sport="MLB", weights=w)
            ps.append(pm); ss.append(b[key][0]); ys.append(b[key][1])
        ys, ps, ss = map(np.array, (ys, ps, ss))
        out[key] = (len(ys), np.mean((ps - ys) ** 2), np.mean((ss - ys) ** 2), ps.mean(), ss.mean(), ys.mean())
    ys, ps, ss = [], [], []
    for p in recs["pit"]:
        v, ds = vals(pit, p["id"], p["d"], lambda x: x["SO"])
        v = [x for x, g in zip(v, sorted([x for x in pit.get(p["id"], []) if x[0] < p["d"]], key=lambda x: x[0], reverse=True)) if g[2].get("GS")]
        if len(v) < 4:
            continue
        line = np.floor(p["K"][2]) + 0.5
        pm, _ = model.model_prob(v, line, "Over", "Strikeouts", sport="MLB")
        ps.append(pm); ss.append(p["K"][0]); ys.append(p["K"][1])
    ys, ps, ss = map(np.array, (ys, ps, ss))
    out["SP K"] = (len(ys), np.mean((ps - ys) ** 2), np.mean((ss - ys) ** 2), ps.mean(), ss.mean(), ys.mean())
    print("stats model vs sim, same players and lines (Brier; said over: model / sim / went)")
    for k, v in out.items():
        print(f"  {k:6} n={v[0]:5} model {v[1]:.4f} sim {v[2]:.4f} | {v[3]:.3f} / {v[4]:.3f} / {v[5]:.3f}")


def report(recs, label=""):
    G = recs["game"]
    y = np.array([g["y"] for g in G]); mu = np.array([g["mu"] for g in G])
    print(f"== {label} {len(G)} games")
    print(f"team runs: total sim {mu.mean():.2f} actual {y.mean():.2f} | sim sd {np.mean([g['sd'] for g in G]):.2f} "
          f"miss rmse {np.sqrt(np.mean((y - mu) ** 2)):.2f} | CRPS {np.mean([g['crps'] for g in G]):.3f} | "
          f"Over 8.5 said {np.mean([g['o85'] for g in G]):.3f} went {np.mean([g['y85'] for g in G]):.3f} "
          f"brier {np.mean([(g['o85'] - g['y85']) ** 2 for g in G]):.4f} | home win said {np.mean([g['pm'] for g in G]):.3f} "
          f"went {np.mean([g['ym'] for g in G]):.3f} brier {np.mean([(g['pm'] - g['ym']) ** 2 for g in G]):.4f} | "
          f"margin sd {np.mean([g['msd'] for g in G]):.2f} rmse {np.sqrt(np.mean([(g['my'] - g['mmu']) ** 2 for g in G])):.2f}")
    B = recs["bat"]
    print(f"batters: {len(B)}  PA sim {np.mean([b['pa'] for b in B]):.2f} actual {np.mean([b['apa'] for b in B]):.2f}")
    print(f"{'stat':8}{'sim avg':>9}{'actual':>8}{'said over':>11}{'went over':>11}{'brier':>8}{'base':>8}")
    for k, line in BLINES:
        X = np.array([b[f"{k}{line}"] for b in B], float)
        base = np.mean((X[:, 1].mean() - X[:, 1]) ** 2)
        print(f"{k + ' ' + str(line):8}{X[:, 2].mean():9.3f}{X[:, 3].mean():8.3f}{X[:, 0].mean():11.3f}{X[:, 1].mean():11.3f}"
              f"{np.mean((X[:, 0] - X[:, 1]) ** 2):8.4f}{base:8.4f}")
    P = recs["pit"]
    print(f"starters: {len(P)}")
    for k in PCOL:
        X = np.array([p[k] for p in P], float)
        print(f"{k:8}{X[:, 2].mean():9.2f}{X[:, 3].mean():8.2f}{X[:, 0].mean():11.3f}{X[:, 1].mean():11.3f}"
              f"{np.mean((X[:, 0] - X[:, 1]) ** 2):8.4f}  crps {X[:, 4].mean():.3f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir")
    ap.add_argument("season")
    ap.add_argument("span")
    ap.add_argument("step", type=int)
    ap.add_argument("--tables")
    ap.add_argument("--kw", default="{}")
    ap.add_argument("--n", type=int, default=4000)
    x = ap.parse_args()
    seasons = [y for y in (int(x.season) - 2, int(x.season) - 1, int(x.season))
               if os.path.exists(os.path.join(x.data_dir, f"daily_{y}.csv"))]
    data = load(x.data_dir, seasons)
    T = mlb.tables(x.tables) if x.tables else None
    recs = run(data, x.season, x.span, x.step, n=x.n, T=T, kw=json.loads(x.kw))
    report(recs, x.kw)
    if os.environ.get("BASELINE"):
        stats_model(recs, data)
