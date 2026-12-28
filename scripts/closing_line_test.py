"""Does the full-roster sim know anything the closing price doesn't?

    python scripts/closing_line_test.py DIR NBA 2026-11-05,2026-12-01      # DIR holds props_NBA.jsonl.gz
    python scripts/closing_line_test.py DIR NBA 2026-12-02,2026-12-27 --out rows.json

DIR is a checkout of the espn-props-data branch (scripts/espn_props.py). Each Over is priced by the
sim built from earlier games only, told who sat out (real_line_replay.run), and set against the
no-vig closing price.

"Share real" is b in: (Over won) - close = a + b * (sim - close). 0 means the sim's disagreements
with the close are noise, 1 means they are fully right. The range is 95%, with games as the unit.

THE RULE, fixed Dec 28 2026 before the held-back games (NBA from Dec 2, NHL from Nov 28) were scored:
pool the league's markets, 4,000 draws, live settings. The sim has shown it adds to the closing price
only if the low end of the range is above 0. Otherwise nothing about its weight changes. Per-market
rows are printed for interest only and decide nothing. One look, not repeated with other settings.
"""
import argparse
import gzip
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import real_line_replay as rr  # noqa: E402

TYPE = {"NBA": {"Total Points": "Points", "Total Rebounds": "Rebounds", "Total Assists": "Assists",
                "Total 3-Point Field Goals": "3PM", "Total Points, Rebounds, and Assists": "Pts+Reb+Ast"},
        "NHL": {"Total Shots on Goal": "Shots on Goal", "Total Points": "Points", "Total Assists": "Assists"}}
ET = ZoneInfo("America/New_York")


def implied(american):
    try:
        a = float(str(american).replace("EVEN", "100").replace("−", "-"))
    except ValueError:
        return None
    if abs(a) < 100:
        return None
    return 100 / (a + 100) if a > 0 else -a / (-a + 100)


def actual(stats, market):
    """What he finished with, or None when he didn't play or the box score doesn't say."""
    try:
        if stats.get("didNotPlay"):
            return None
        if "shotsTotal" in stats:
            g, a = int(stats["goals"]), int(stats["assists"])
            return {"Shots on Goal": int(stats["shotsTotal"]), "Points": g + a, "Assists": a}[market]
        p, r, a = (int(stats[k]) for k in ("points", "rebounds", "assists"))
        three = int(stats["threePointFieldGoalsMade-threePointFieldGoalsAttempted"].split("-")[0])
        return {"Points": p, "Rebounds": r, "Assists": a, "3PM": three, "Pts+Reb+Ast": p + r + a}[market]
    except (KeyError, ValueError):
        return None


def graded(games, sport, span):
    """One row per closing Over/Under with both sides priced (a line's first entry is the Over)."""
    lo, hi = span.split(",")
    out = []
    for g in games:
        day = datetime.fromisoformat(g["start"].replace("Z", "+00:00")).astimezone(ET).date().isoformat()
        if not lo <= day <= hi:
            continue
        sides = {}
        for who, kind, line, _open, price, _oprice, _t in g["props"]:
            if kind in TYPE[sport] and line is not None:
                sides.setdefault((who, TYPE[sport][kind], line), []).append(price)
        for (who, market, line), prices in sides.items():
            if len(prices) != 2 or who not in g["box"] or float(line) % 1 == 0:
                continue
            over, under = implied(prices[0]), implied(prices[1])
            y = actual(g["box"][who][1], market)
            if over is None or under is None or y is None:
                continue
            out.append({"m": market, "n": g["box"][who][0], "pt": line, "b": over / (over + under),
                        "y": int(y > float(line)), "dt": day, "g": g["id"]})
    return out


def share(rows):
    """(b, low, high) with games as the unit."""
    x = np.array([r["cal"] - r["b"] for r in rows])
    y = np.array([r["y"] - r["b"] for r in rows], float)
    X = np.column_stack([np.ones_like(x), x])
    inv = np.linalg.inv(X.T @ X)
    beta = inv @ X.T @ y
    score = X * (y - X @ beta)[:, None]
    _, gi = np.unique([r["g"] for r in rows], return_inverse=True)
    n = gi.max() + 1
    by = np.zeros((n, 2))
    np.add.at(by, gi, score)
    se = float(np.sqrt((inv @ (by.T @ by) @ inv * n / (n - 1))[1, 1]))
    return float(beta[1]), float(beta[1]) - 1.96 * se, float(beta[1]) + 1.96 * se


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("sport", choices=("NBA", "NHL"))
    ap.add_argument("span")
    ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    with gzip.open(os.path.join(a.dir, f"props_{a.sport}.jsonl.gz"), "rt", encoding="utf-8") as fh:
        games = [json.loads(x) for x in fh]
    want = graded(games, a.sport, a.span)
    rows = rr.run(want, a.span, a.n, sport=a.sport)
    print(f"{a.sport} {a.span}: {len(want)} lines graded, {len(rows)} priced by the sim, {len({r['g'] for r in rows})} games")
    for m in ["ALL"] + sorted({r["m"] for r in rows}):
        rs = [r for r in rows if m in ("ALL", r["m"])]
        b, lo, hi = share(rs)
        brier = [np.mean([(r[k] - r["y"]) ** 2 for r in rs]) for k in ("b", "cal")]
        print(f"  {m:14}{len(rs):7} lines  share real {b:+.2f} ({lo:+.2f} to {hi:+.2f})  Brier close {brier[0]:.4f} sim {brier[1]:.4f}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(rows, fh)


if __name__ == "__main__":
    main()
