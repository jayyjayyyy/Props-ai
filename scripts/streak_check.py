"""Do hot and cold streaks beat the closing price?

    python scripts/streak_check.py DIR      # DIR holds props_NBA.jsonl.gz and props_NHL.jsonl.gz

DIR is a checkout of the espn-props-data branch (scripts/espn_props.py). For every closing prop, his
games before that night are run against that night's line: the streak is how many in a row, newest
first, landed on the same side. "Beat the price" is how often the streak side won minus the no-vig
closing chance, with games as the unit. "At the price" is the return on one unit at the posted odds.
Results: SIM_REVIEW.md. Writes nothing.
"""
import gzip
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
from closing_line_test import TYPE, actual, implied  # noqa: E402


def streak(past, line):
    """(side, how many in a row) at this line, newest game first."""
    n, side = 0, None
    for v in reversed(past):
        if v == line:
            continue
        s = "Over" if v > line else "Under"
        if side is None:
            side = s
        if s != side:
            break
        n += 1
    return side, n


def rows(games, sport, min_past=10):
    """One row per closing prop: streak, last 10, and what each side paid and did."""
    log, out = {}, []
    for g in sorted(games, key=lambda x: x["start"]):
        sides = {}
        for who, kind, line, _o, price, _op, _t in g["props"]:
            if kind in TYPE[sport] and line is not None and float(line) % 1:
                sides.setdefault((who, TYPE[sport][kind], float(line)), []).append(price)
        for (who, market, line), prices in sides.items():
            past = log.get((who, market), [])
            if len(prices) != 2 or len(past) < min_past or who not in g["box"]:
                continue
            over, under, got = implied(prices[0]), implied(prices[1]), actual(g["box"][who][1], market)
            if over is None or under is None or got is None:
                continue
            side, n = streak(past, line)
            p = over if side == "Over" else under
            last = past[-10:]
            hits = sum((v > line) == (side == "Over") for v in last)
            out.append({"g": g["id"], "m": market, "side": side, "n": n, "l10": hits, "fair": p / (over + under),
                        "price": p, "won": int((got > line) == (side == "Over"))})
        for who, (_name, stats) in g["box"].items():
            for market in TYPE[sport].values():
                v = actual(stats, market)
                if v is not None:
                    log.setdefault((who, market), []).append(v)
    return out


def summary(rs):
    edge = np.array([r["won"] - r["fair"] for r in rs])
    _, gi = np.unique([r["g"] for r in rs], return_inverse=True)
    k = gi.max() + 1
    by = np.zeros(k)
    np.add.at(by, gi, edge - edge.mean())
    se = np.sqrt((by ** 2).sum() * k / max(k - 1, 1)) / len(rs)
    roi = np.mean([r["won"] / r["price"] - 1 for r in rs])
    return len(rs), np.mean([r["won"] for r in rs]), np.mean([r["fair"] for r in rs]), edge.mean(), 1.96 * se, roi


def main():
    for sport in ("NBA", "NHL"):
        with gzip.open(os.path.join(sys.argv[1], f"props_{sport}.jsonl.gz"), "rt", encoding="utf-8") as fh:
            rs = rows([json.loads(x) for x in fh], sport)
        print(f"{sport}: {len(rs)} props\n  {'':22}{'props':>7}{'won':>8}{'priced':>8}{'beat the price':>22}{'at the price':>14}")
        tests = [(f"{s} streak {a}{'+' if b > 90 else '-' + str(b)}", lambda r, s=s, a=a, b=b: r["side"] == s and a <= r["n"] <= b)
                 for s in ("Over", "Under") for a, b in ((1, 2), (3, 4), (5, 99), (8, 99))]
        tests += [(f"{s} 8+ of last 10", lambda r, s=s: r["side"] == s and r["l10"] >= 8) for s in ("Over", "Under")]
        for name, keep in tests:
            hit = [r for r in rs if keep(r)]
            if len(hit) >= 100:
                n, won, fair, e, ci, roi = summary(hit)
                print(f"  {name:22}{n:7}{won:8.1%}{fair:8.1%}{e:+10.1%} ({e - ci:+.1%} to {e + ci:+.1%}){roi:+10.1%}")


if __name__ == "__main__":
    main()
