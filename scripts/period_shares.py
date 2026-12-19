"""How much of a game's scoring, margin and spread sits in the first half / first quarter.

Reproduces the numbers in bsim/periods.py from public period scores:
  NBA and NCAAB  sportsdataverse ESPN schedules (season named by its end year)
  NFL            nflverse play-by-play (season named by its start year)

    python scripts/period_shares.py nba 2024 2025 2026 2027
    python scripts/period_shares.py ncaab 2024 2025 2026 2027
    python scripts/period_shares.py nfl 2023 2024 2025 2026

For each period it prints the share of the full-game total, and against each team's strength
in the rest of that season: the share of the full-game margin, and how wide the period's
total and margin misses are next to the full game's. Files are cached in ./_period_cache.
"""
import os
import re
import sys
import urllib.request

import numpy as np
import pandas as pd

SDV = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
URL = {"nba": SDV + "/espn_nba_schedules/nba_schedule_{y}.csv",
       "ncaab": SDV + "/espn_mens_college_basketball_schedules/mbb_schedule_{y}.csv",
       "nfl": "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{y}.csv.gz"}
PERIODS = {"nba": {"1H": 2, "1Q": 1}, "ncaab": {"1H": 1}, "nfl": {"1H": 2, "1Q": 1}}
REG = {"nba": 4, "ncaab": 2, "nfl": 4}
CACHE = "_period_cache"


def fetch(league, y):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{league}_{y}" + (".csv.gz" if league == "nfl" else ".csv"))
    if not os.path.exists(path):
        urllib.request.urlretrieve(URL[league].format(y=y), path)
    return path


def espn_games(league, years):
    out = []
    for y in years:
        d = pd.read_csv(fetch(league, y), low_memory=False)
        d = d[(d.season_type == 2) & d.home_linescores.notna() & d.away_linescores.notna()]
        for r in d.itertuples():
            h = [float(v) for v in re.findall(r"'value': ([\d.]+)", r.home_linescores)]
            a = [float(v) for v in re.findall(r"'value': ([\d.]+)", r.away_linescores)]
            if len(h) < REG[league] or len(h) != len(a) or sum(h) + sum(a) <= 0:
                continue
            out.append({"s": y, "home": str(r.home_id), "away": str(r.away_id),
                        "neutral": bool(getattr(r, "neutral_site", False)), "h": h, "a": a})
    return out


def nfl_games(years):
    cols = ["game_id", "season_type", "qtr", "total_home_score", "total_away_score", "home_team", "away_team", "play_id"]
    out = []
    for y in years:
        d = pd.read_csv(fetch("nfl", y), usecols=cols, low_memory=False)
        d = d[d.season_type == "REG"].sort_values(["game_id", "play_id"])
        for _, g in d.groupby("game_id"):
            e = g.groupby("qtr")[["total_home_score", "total_away_score"]].max()
            if not all(q in e.index for q in (1, 2, 3, 4)):
                continue
            h = list(np.diff([0] + [e.total_home_score[q] for q in sorted(e.index)]))
            a = list(np.diff([0] + [e.total_away_score[q] for q in sorted(e.index)]))
            out.append({"s": y, "home": g.home_team.iloc[0], "away": g.away_team.iloc[0], "neutral": False, "h": h, "a": a})
    return out


def study(league, rows):
    g = pd.DataFrame(rows)
    g["hf"], g["af"] = g.h.apply(sum), g.a.apply(sum)
    g["tot"], g["mar"] = g.hf + g.af, g.hf - g.af
    for p, n in PERIODS[league].items():
        g["t" + p] = g.h.apply(lambda v: sum(v[:n])) + g.a.apply(lambda v: sum(v[:n]))
        g["m" + p] = g.h.apply(lambda v: sum(v[:n])) - g.a.apply(lambda v: sum(v[:n]))
    # Each team's scoring for and against in its other games that season: what the game "should" be.
    g["pt"], g["pm"] = np.nan, np.nan
    for _, x in g.groupby("s"):
        tm = {}
        for r in x.itertuples():
            for t, pf, pa in ((r.home, r.hf, r.af), (r.away, r.af, r.hf)):
                v = tm.setdefault(t, [0, 0.0, 0.0])
                v[0] += 1; v[1] += pf; v[2] += pa
        lg = x.tot.mean() / 2
        for r in x.itertuples():
            H, A = tm[r.home], tm[r.away]
            if H[0] < 8 or A[0] < 8:
                continue
            eh = (H[1] - r.hf) / (H[0] - 1) + (A[2] - r.hf) / (A[0] - 1) - lg
            ea = (A[1] - r.af) / (A[0] - 1) + (H[2] - r.af) / (H[0] - 1) - lg
            g.loc[r.Index, ["pt", "pm"]] = eh + ea, eh - ea
    k = g[g.pt.notna() & ~g.neutral]

    def fit(y, x):
        b, a = np.polyfit(x, y, 1)
        return b, y - (a + b * x)
    bt, rt = fit(k.tot.values, k.pt.values)
    bm, rm = fit(k.mar.values, k.pm.values)
    print(f"{league.upper()}: {len(g)} games ({len(k)} with both teams rated)")
    for p in PERIODS[league]:
        by = {int(s): round(float(x["t" + p].sum() / x.tot.sum()), 4) for s, x in g.groupby("s")}
        b2, r2 = fit(k["m" + p].values, k.pm.values)
        _, r1 = fit(k["t" + p].values, k.pt.values)
        print(f"  {p}: f {g['t' + p].sum() / g.tot.sum():.4f} {by}   fm {b2 / bm:.3f}   "
              f"k {r1.std() / rt.std():.3f}   km {r2.std() / rm.std():.3f}   "
              f"rt {np.corrcoef(r1, rt)[0, 1]:.2f}   rm {np.corrcoef(r2, rm)[0, 1]:.2f}")


if __name__ == "__main__":
    league, years = sys.argv[1].lower(), [int(y) for y in sys.argv[2:]]
    study(league, nfl_games(years) if league == "nfl" else espn_games(league, years))
