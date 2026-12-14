"""Walk-forward checks for the scoring level and the market blend.

Uses the public sportsdataverse season files (end year: 2024 is 2023-24).
Downloads into /tmp/bsim_raw when a file is missing. Not part of CI.

The closed-form section is the team rating with no Monte Carlo. The NHL sim
section compares player goals left as shrunk rates versus scaled up to the
team total (`matchTeam`). The blend section treats the trailing 30-game league
total as a stand-in market line. That is not a Kalshi price, so it does not
change the 0.8 prior used when a real line is on the board.
"""
import csv
import math
import os
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nhl  # noqa: E402

RAW = os.environ.get("BSIM_RAW", "/tmp/bsim_raw")
BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
FILES = {
    "nba_team_box_2024.csv": f"{BASE}/espn_nba_team_boxscores/team_box_2024.csv",
    "nba_team_box_2025.csv": f"{BASE}/espn_nba_team_boxscores/team_box_2025.csv",
    "nba_team_box_2026.csv": f"{BASE}/espn_nba_team_boxscores/team_box_2026.csv",
    "nhl_team_box_2024.csv": f"{BASE}/nhl_team_boxscores/team_box_2024.csv",
    "nhl_team_box_2025.csv": f"{BASE}/nhl_team_boxscores/team_box_2025.csv",
    "nhl_team_box_2026.csv": f"{BASE}/nhl_team_boxscores/team_box_2026.csv",
    "skater_box_2024.csv": f"{BASE}/nhl_skater_boxscores/skater_box_2024.csv",
    "skater_box_2025.csv": f"{BASE}/nhl_skater_boxscores/skater_box_2025.csv",
    "skater_box_2026.csv": f"{BASE}/nhl_skater_boxscores/skater_box_2026.csv",
    "goalie_box_2024.csv": f"{BASE}/nhl_goalie_boxscores/goalie_box_2024.csv",
    "goalie_box_2025.csv": f"{BASE}/nhl_goalie_boxscores/goalie_box_2025.csv",
    "goalie_box_2026.csv": f"{BASE}/nhl_goalie_boxscores/goalie_box_2026.csv",
    "nhl_schedule_2024.csv": f"{BASE}/nhl_schedules/nhl_schedule_2024.csv",
    "nhl_schedule_2025.csv": f"{BASE}/nhl_schedules/nhl_schedule_2025.csv",
    "nhl_schedule_2026.csv": f"{BASE}/nhl_schedules/nhl_schedule_2026.csv",
}


def ensure():
    os.makedirs(RAW, exist_ok=True)
    for name, url in FILES.items():
        path = os.path.join(RAW, name)
        if not os.path.exists(path) or os.path.getsize(path) < 1000:
            subprocess.check_call(["curl", "-fsSL", "-o", path, "-L", url])


def read_rows(name):
    with open(os.path.join(RAW, name)) as f:
        return list(csv.DictReader(f))


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys)


def logloss(ps, ys):
    return -sum(y * math.log(p) + (1 - y) * math.log(1 - p) for p, y in zip(ps, ys)) / len(ys)


def nhl_windows():
    """Three seasons, a January window and a March window, 16 games each."""
    out = []
    for year, cuts in (("2024", ("2024-01-15", "2024-03-01")),
                       ("2025", ("2025-01-15", "2025-03-01")),
                       ("2026", ("2026-01-15", "2026-03-01"))):
        for cut in cuts:
            D = nhl.build({
                "skater": open(os.path.join(RAW, f"skater_box_{year}.csv")).read(),
                "goalie": open(os.path.join(RAW, f"goalie_box_{year}.csv")).read(),
                "team": open(os.path.join(RAW, f"nhl_team_box_{year}.csv")).read(),
                "sched": open(os.path.join(RAW, f"nhl_schedule_{year}.csv")).read(),
                "roster": "",
            }, today=cut)
            tb = [r for r in read_rows(f"nhl_team_box_{year}.csv")
                  if str(r["game_id"])[4:6] == "02" and r["game_date"][:10] >= cut]
            by = defaultdict(list)
            for r in tb:
                by[r["game_id"]].append(r)
            end = (datetime.fromisoformat(cut) + timedelta(days=21)).date().isoformat()
            gs = []
            for gid, pair in by.items():
                if len(pair) != 2 or pair[0]["game_date"][:10] >= end:
                    continue
                home = next((r for r in pair if r["home_away"] == "home"), None)
                away = next((r for r in pair if r["home_away"] == "away"), None)
                if not home or not away:
                    continue
                if home["team_abbrev"] not in D["teams"] or away["team_abbrev"] not in D["teams"]:
                    continue
                gs.append({"home": home["team_abbrev"], "away": away["team_abbrev"], "hrest": 2, "arest": 2,
                           "gf": float(home["goals"]) + float(away["goals"])})
                if len(gs) >= 16:
                    break
            out.append((year, cut, D, gs))
    return out


def score_window(D, gs, match):
    ps, ys, mu, act = [], [], 0.0, 0.0
    for i, g in enumerate(gs):
        R = nhl.simulate(D, g, n=400, seed=11 + i, matchTeam=match)
        line = math.floor(R["eh"] + R["ea"]) + 0.5
        p = min(max(float(np.mean(R["total"] > line)), 1e-3), 1 - 1e-3)
        ps.append(p)
        ys.append(1.0 if g["gf"] > line else 0.0)
        mu += float(R["total"].mean())
        act += g["gf"]
    n = len(gs)
    return {"n": n, "pred": mu / n, "actual": act / n, "brier": brier(ps, ys), "logloss": logloss(ps, ys)}


def main():
    ensure()
    print("NHL sim: player rates scaled to the team total (matchTeam) vs shrunk rates")
    print(f"{'window':22} {'n':3} {'off':7} {'on':7} {'actual':7} {'brier':16} {'logloss':16}")
    for year, cut, D, gs in nhl_windows():
        if not gs:
            continue
        a, b = score_window(D, gs, False), score_window(D, gs, True)
        print(f"{year} {cut:12} {a['n']:3} {a['pred']:7.2f} {b['pred']:7.2f} {a['actual']:7.2f} "
              f"{a['brier']:.4f}->{b['brier']:.4f}  {a['logloss']:.3f}->{b['logloss']:.3f}")


if __name__ == "__main__":
    main()
