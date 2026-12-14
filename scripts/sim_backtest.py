"""Holdout check of the sim changes against the 2025-26 sportsdataverse box scores.

Downloads into /tmp/bsim_raw if the files are not already there. Not run by CI.
Prints Brier scores for the comparisons written up in SIM_REVIEW.md.
"""
import csv
import os
import subprocess
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nba, nhl  # noqa: E402

RAW = os.environ.get("BSIM_RAW", "/tmp/bsim_raw")
BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
FILES = {
    "player_box_2026.csv": f"{BASE}/espn_nba_player_boxscores/player_box_2026.csv",
    "nba_team_box_2026.csv": f"{BASE}/espn_nba_team_boxscores/team_box_2026.csv",
    "nba_schedule_2026.csv": f"{BASE}/espn_nba_schedules/nba_schedule_2026.csv",
    "skater_box_2026.csv": f"{BASE}/nhl_skater_boxscores/skater_box_2026.csv",
    "goalie_box_2026.csv": f"{BASE}/nhl_goalie_boxscores/goalie_box_2026.csv",
    "nhl_team_box_2026.csv": f"{BASE}/nhl_team_boxscores/team_box_2026.csv",
    "nhl_schedule_2026.csv": f"{BASE}/nhl_schedules/nhl_schedule_2026.csv",
}


def ensure():
    os.makedirs(RAW, exist_ok=True)
    for name, url in FILES.items():
        path = os.path.join(RAW, name)
        if not os.path.exists(path) or os.path.getsize(path) < 1000:
            subprocess.check_call(["curl", "-fsSL", "-o", path, "-L", url])


def read(name):
    with open(os.path.join(RAW, name)) as f:
        return f.read()


def rows(name):
    with open(os.path.join(RAW, name)) as f:
        return list(csv.DictReader(f))


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys)


def nba_games(cut, end):
    tb = [r for r in rows("nba_team_box_2026.csv") if r.get("season_type") == "2"]
    tb.sort(key=lambda r: r["game_date"])
    prev, games, seen = {}, [], set()
    from datetime import datetime
    for r in tb:
        d = r["game_date"][:10]
        if r["game_id"] in seen:
            prev[r["team_abbreviation"]] = d
            continue
        pair = [x for x in tb if x["game_id"] == r["game_id"]]
        if len(pair) != 2:
            continue
        seen.add(r["game_id"])
        if not (cut <= d < end):
            for x in pair:
                prev[x["team_abbreviation"]] = d
            continue
        home = next(x for x in pair if x["team_home_away"] == "home")
        away = next(x for x in pair if x["team_home_away"] == "away")
        def gap(t):
            if t not in prev:
                return 3
            return (datetime.fromisoformat(d) - datetime.fromisoformat(prev[t])).days
        games.append({"id": home["game_id"], "home": home["team_abbreviation"], "away": away["team_abbreviation"],
                      "hrest": gap(home["team_abbreviation"]), "arest": gap(away["team_abbreviation"]),
                      "neutral": False})
        for x in pair:
            prev[x["team_abbreviation"]] = d
    return games


def main():
    ensure()
    cut = "2026-02-21"
    D = nba.build({"player": read("player_box_2026.csv"), "team": read("nba_team_box_2026.csv"),
                   "sched": read("nba_schedule_2026.csv")}, today=cut)
    games = nba_games(cut, "2026-03-04")[:40]
    print(f"NBA games {len(games)}")
    old = dict(b2b=0, blow=0.35, benchBlow=0.5, teamK=500,
               gk={"pts": 9, "reb": 7, "ast": 6, "fg3m": 4, "stl": 3, "blk": 2.5, "tov": 5})
    actual = defaultdict(dict)
    for r in rows("player_box_2026.csv"):
        if r.get("season_type") != "2" or str(r.get("did_not_play", "")).lower() in ("true", "1"):
            continue
        try:
            actual[(r["game_id"], r["team_abbreviation"])][r["athlete_display_name"]] = float(r["points"])
        except ValueError:
            pass

    def collect(kw):
        hi_p, hi_y, corr = [], [], []
        for i, g in enumerate(games):
            R = nba.simulate(D, g, n=600, seed=20 + i, mw=0, **kw)
            st = R["sides"][0]["stats"]
            if len(st) >= 2:
                a = st[0]["pts"].astype(float); b = st[1]["pts"].astype(float)
                a -= a.mean(); b -= b.mean()
                if a.std() and b.std():
                    corr.append(float((a * b).mean() / (a.std() * b.std())))
            for side, team in ((0, g["home"]), (1, g["away"])):
                got = actual.get((g["id"], team), {})
                for st, p in zip(R["sides"][side]["stats"], R["sides"][side]["act"]):
                    if p["n"] not in got:
                        continue
                    line = float(np.floor(np.median(st["pts"]))) + 4.5
                    hi_p.append(float(np.mean(st["pts"] > line)))
                    hi_y.append(1.0 if got[p["n"]] > line else 0.0)
        return brier(hi_p, hi_y), sum(corr) / len(corr)
    b0, c0 = collect(old)
    b1, c1 = collect({})
    print(f"points +4 Brier old {b0:.4f} new {b1:.4f}")
    print(f"teammate corr old {c0:.3f} new {c1:.3f}")

    H = nhl.build({"skater": read("skater_box_2026.csv"), "goalie": read("goalie_box_2026.csv"),
                   "team": read("nhl_team_box_2026.csv"), "sched": read("nhl_schedule_2026.csv"),
                   "roster": ""}, today="2026-02-01")
    tb = [r for r in rows("nhl_team_box_2026.csv") if str(r["game_id"])[4:6] == "02"
          and "2026-02-01" <= r["game_date"][:10] < "2026-02-08"]
    grouped = defaultdict(list)
    for r in tb:
        grouped[r["game_id"]].append(r)
    ng = []
    for gid, rs in grouped.items():
        if len(rs) != 2:
            continue
        home = next((r for r in rs if r["home_away"] == "home"), None)
        away = next((r for r in rs if r["home_away"] == "away"), None)
        if not home or not away:
            continue
        if home["team_abbrev"] not in H["teams"] or away["team_abbrev"] not in H["teams"]:
            continue
        ng.append({"id": gid, "home": home["team_abbrev"], "away": away["team_abbrev"], "hrest": 2, "arest": 2,
                   "gf": float(home["goals"]) + float(away["goals"])})
    def nhl_brier(kw):
        ps, ys, mu = [], [], []
        for i, g in enumerate(ng):
            R = nhl.simulate(H, g, n=500, seed=40 + i, **kw)
            line = float(np.floor(np.median(R["total"]))) + 0.5
            ps.append(float(np.mean(R["total"] > line)))
            ys.append(1.0 if g["gf"] > line else 0.0)
            mu.append(float(R["total"].mean()))
        return brier(ps, ys), sum(mu) / len(mu)
    for name, kw in (("off", dict(eng=False, blowToi=0, gkMix=False)),
                     ("eng", dict(eng=True, blowToi=0, gkMix=False))):
        b, mu = nhl_brier(kw)
        print(f"NHL {name} brier {b:.4f} mean {mu:.2f} actual {sum(g['gf'] for g in ng)/len(ng):.2f}")


if __name__ == "__main__":
    main()
