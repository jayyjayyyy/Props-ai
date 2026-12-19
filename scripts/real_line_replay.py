"""Price graded real NBA and NHL prop lines again with the current full-roster sim.

For each game date, the sim is rebuilt from games before that date only (nba.build
today=d), every game is simulated, and each graded Over prop from props_outcomes is
priced at its own line, run through dfs.calibrate as the live app does, and scored
next to the books' no-vig chance and the result.

    python scripts/real_line_replay.py graded.json 2026-12-13,2026-12-17 [--n 4000] [--sport NHL] [--kw '{"ptsLean": 0.1}']

graded.json: a list of {m: market, n: player, pt: line, b: book chance, y: 1 if Over won,
dt: game date in New York time}. Who is out comes from the box score (a player missing
or listed did-not-play for anything but a coach's decision), as in sim_walkforward.
Writes nothing; prints the table. Not part of CI.
"""
import argparse
import json
import math
import zlib
import os
import sys
from collections import defaultdict
from datetime import date, timedelta

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from bsim import dfs, nba, nhl  # noqa: E402
from bsim.common import norm, parse_csv  # noqa: E402
import sim_walkforward as wf  # noqa: E402

KEY = {"NBA": {"Points": "pts", "Rebounds": "reb", "Assists": "ast", "3PM": "fg3m", "Pts+Reb+Ast": "pts+reb+ast"},
       "NHL": {"Shots on Goal": "hsog", "Points": "hpts", "Goals": "hg", "Assists": "ha"}}


def _dates(span):
    a, b = (date.fromisoformat(x) for x in span.split(","))
    while a <= b:
        yield a.isoformat()
        a += timedelta(days=1)


def _nba_ctx(csvd):
    box = {}
    for r in parse_csv(csvd["player"]):
        if r.get("season_type") == "2":
            box.setdefault(r["game_id"], {})[r["athlete_id"]] = r
    return box, [r for r in parse_csv(csvd["team"]) if r.get("season_type") == "2"]


def _nhl_ctx(c):
    box = {}
    for r in parse_csv(c["skater"]):
        if nhl._reg(r):
            box.setdefault(r["game_id"], {})[r["player_id"]] = r
    return box, [r for r in parse_csv(c["team"]) if nhl._reg(r)]


def sim_day(sport, csvd, box, tb, d, n, kw):
    """{normalized player name: sim stats} for every game on date d."""
    by = {}
    if sport == "NBA":
        D = nba.build(csvd, today=d)
        games = wf._games(tb, d, "game_date", "team_abbreviation", "team_home_away", D["teams"])
    else:
        D = nhl.build(csvd, today=d)
        games = wf._games(tb, d, "game_date", "team_abbrev", "home_away", D["teams"])
    for g in games:
        bx = box.get(g["id"])
        if not bx:
            continue
        outs = {}
        for t in (g["home"], g["away"]):
            for p in D["players"].get(t, []):
                r = bx.get(p["id"])
                if sport == "NBA":
                    outs[p["id"]] = r is None or (r.get("did_not_play") == "true"
                                                  and "COACH" not in (r.get("reason") or "").upper())
                else:
                    outs[p["id"]] = not (r is not None and r["team_abbrev"] == t) and p["missed"] >= 1
        sim = nba.simulate if sport == "NBA" else nhl.simulate
        R = sim(D, g, n=n, out=outs, seed=zlib.crc32(f"{g['id']}{d}".encode()) & 0xFFFF, **kw)
        for s in R["sides"]:
            for p, st in zip(s["act"], s["stats"]):
                by.setdefault(norm(p["n"]), st)
    return by


def run(rows, span, n=4000, kw=None, csvd=None, sport="NBA", season="2027"):
    csvd = csvd or wf.load(sport.lower(), season)
    box, tb = (_nba_ctx if sport == "NBA" else _nhl_ctx)(csvd)
    keys = KEY[sport]
    out = []
    for d in _dates(span):
        todo = [r for r in rows if r["dt"] == d and r["m"] in keys]
        if not todo:
            continue
        by = sim_day(sport, csvd, box, tb, d, n, kw or {})
        for r in todo:
            st = by.get(norm(r["n"]))
            k = keys[r["m"]]
            arr = dfs.arr_for(st, k) if st else None
            if arr is None or not len(arr):
                continue
            raw = float((np.asarray(arr) > float(r["pt"])).mean())
            out.append({**r, "raw": raw, "cal": dfs.calibrate(raw, k)})
    return out


def report(out):
    by = defaultdict(list)
    for r in out:
        by[r["m"]].append(r)
    print(f"{'market':12}{'n':>6}{'went over':>10}{'books':>8}{'sim':>8}{'brier book':>11}{'brier sim':>10}{'brier 20/80':>12}")
    lg = lambda p: math.log(p / (1 - p))
    for m, rs in sorted(by.items(), key=lambda x: -len(x[1])):
        y = np.array([r["y"] for r in rs], float)
        b = np.array([float(r["b"]) for r in rs])
        c = np.clip(np.array([r["cal"] for r in rs]), 0.01, 0.99)
        bl = 1 / (1 + np.exp(-(0.8 * np.log(b / (1 - b)) + 0.2 * np.log(c / (1 - c)))))
        print(f"{m:12}{len(rs):6}{y.mean():10.3f}{b.mean():8.3f}{c.mean():8.3f}"
              f"{np.mean((b - y) ** 2):11.4f}{np.mean((c - y) ** 2):10.4f}{np.mean((bl - y) ** 2):12.4f}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("graded")
    ap.add_argument("span")
    ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--kw", default="{}")
    ap.add_argument("--sport", default="NBA", choices=("NBA", "NHL"))
    a = ap.parse_args(argv)
    rows = json.load(open(a.graded))
    report(run(rows, a.span, a.n, json.loads(a.kw), sport=a.sport))


if __name__ == "__main__":
    main()
