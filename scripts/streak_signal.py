"""Is there any version of a streak worth betting?

    python scripts/streak_signal.py DIR      # DIR holds props_NBA.jsonl.gz and props_NHL.jsonl.gz

The ideas below were listed before looking. The first 60% of game nights is for finding, the last 40% for confirming;
an idea counts only if its low end is above 0 in both. "Edge" is how often the pick won minus the no-vig chance, with
games as the unit. "Return" is per unit bet at the posted DraftKings odds. Each idea is asked twice: at the close, and
at the opener using only what was known then (his form against the opening line). Ideas flip to the other side where the
name says fade. "Everything" is a ridge fit on all of it, refit weekly on earlier nights only, betting its strongest
tenth. Results: SIM_REVIEW.md. Writes nothing.
"""
import csv
import gzip
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
from closing_line_test import TYPE, actual, implied  # noqa: E402
from streak_check import streak  # noqa: E402

RAW = os.environ.get("BSIM_RAW", "/tmp/bsim_raw")


def minutes(stats):
    v = stats.get("minutes") or stats.get("timeOnIce")
    try:
        if v and ":" in str(v):
            m, s = str(v).split(":")
            return int(m) + int(s) / 60
        return float(v)
    except (TypeError, ValueError):
        return None


def opponents():
    """{(game, player): opponent} for the NBA, whose public box scores share ESPN's ids."""
    path = os.path.join(RAW, "nba_player_box_2027.csv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return {(r["game_id"], r["athlete_id"]): r["opponent_team_id"] for r in csv.DictReader(fh)}


def form(past, line):
    side, n = streak(past, line)
    return {"run": n if side == "Over" else -n, "o5": np.mean([v > line for v in past[-5:]]),
            "o10": np.mean([v > line for v in past[-10:]]), "oall": np.mean([v > line for v in past]),
            "cush": (np.mean(past[-10:]) - line) / max(line, 1), "avg": (np.mean(past) - line) / max(line, 1)}


def build(games, sport):
    """(rows at the closing line, the same props at the opening line)"""
    opp_of = opponents() if sport == "NBA" else {}
    log, mins, allowed, close, early = {}, {}, {}, [], []
    for g in sorted(games, key=lambda x: x["start"]):
        sides = {}
        for who, kind, line, open_line, price, open_price, _t in g["props"]:
            if kind in TYPE[sport] and line is not None and open_line is not None and float(line) % 1 and float(open_line) % 1:
                sides.setdefault((who, TYPE[sport][kind], float(line), float(open_line)), []).append((price, open_price))
        for (who, market, line, open_line), px in sides.items():
            past, mp = log.get((who, market), []), mins.get(who, [])
            if len(px) != 2 or len(past) < 10 or len(mp) < 10 or who not in g["box"]:
                continue
            co, cu, oo, ou = implied(px[0][0]), implied(px[1][0]), implied(px[0][1]), implied(px[1][1])
            got = actual(g["box"][who][1], market)
            if None in (co, cu, oo, ou, got):
                continue
            foe = opp_of.get((g["id"], who))
            gives = {t: np.mean(v) for (t, m), v in allowed.items() if m == market and len(v) >= 40}
            soft = None if foe not in gives or len(gives) < 20 else np.mean([gives[foe] > v for v in gives.values()])
            mt = np.mean(mp[-5:]) / max(np.mean(mp[:-5]), 1) - 1
            base = {"g": g["id"], "d": g["start"], "m": market, "soft": soft, "mt": mt,
                    "heat": (np.mean(past[-5:]) - np.mean(past[:-5])) / max(np.mean(past[:-5]), .5)}
            # "move" is only known by the close, so the opener's copy says 0.
            close.append({**base, **form(past, line), "over": got > line, "fair": co / (co + cu), "po": co, "pu": cu,
                          "move": line - open_line})
            early.append({**base, **form(past, open_line), "over": got > open_line, "fair": oo / (oo + ou), "po": oo,
                          "pu": ou, "move": 0})
        for who, (_n, stats) in g["box"].items():
            m = minutes(stats)
            if m:
                mins.setdefault(who, []).append(m)
            for market in TYPE[sport].values():
                v = actual(stats, market)
                if v is not None:
                    log.setdefault((who, market), []).append(v)
                    foe = opp_of.get((g["id"], who))
                    if foe:
                        allowed.setdefault((foe, market), []).append(v)
    return close, early


# idea -> which side to bet: 1 Over, -1 Under, 0 pass
IDEAS = {
    "Run of 4+": lambda r: np.sign(r["run"]) if abs(r["run"]) >= 4 else 0,
    "Run 4+, minutes agree (10%)": lambda r: np.sign(r["run"]) if abs(r["run"]) >= 4 and np.sign(r["run"]) * r["mt"] >= .10 else 0,
    "Fade run 4+, minutes flat": lambda r: -np.sign(r["run"]) if abs(r["run"]) >= 4 and abs(r["mt"]) < .05 else 0,
    "Run 3+, all windows agree": lambda r: (1 if r["run"] >= 3 and r["o5"] >= .8 and r["o10"] >= .7 and r["oall"] >= .6 else
                                            -1 if r["run"] <= -3 and r["o5"] <= .2 and r["o10"] <= .3 and r["oall"] <= .4 else 0),
    "Run 3+, big cushion": lambda r: np.sign(r["run"]) if abs(r["run"]) >= 3 and np.sign(r["run"]) * r["cush"] >= .25 else 0,
    "Run 3+, line moved with it": lambda r: np.sign(r["run"]) if abs(r["run"]) >= 3 and np.sign(r["run"]) * r["move"] > 0 else 0,
    "Run 3+, line moved against": lambda r: np.sign(r["run"]) if abs(r["run"]) >= 3 and np.sign(r["run"]) * r["move"] < 0 else 0,
    "Run 3+, matchup agrees": lambda r: 0 if r["soft"] is None or abs(r["run"]) < 3 else
        (1 if r["run"] > 0 and r["soft"] >= .67 else -1 if r["run"] < 0 and r["soft"] <= .33 else 0),
    "Hot last 5, fade (30%)": lambda r: -1 if r["heat"] >= .30 else 0,
    "Cold last 5, buy back (30%)": lambda r: 1 if r["heat"] <= -.30 else 0,
}


def stats(rs, pick):
    """(props, edge, its 95% half-width, return), or None with too few."""
    e, roi, g = [], [], []
    for r in rs:
        s = pick(r)
        if s:
            won = bool(r["over"]) == (s > 0)
            e.append(won - (r["fair"] if s > 0 else 1 - r["fair"]))
            roi.append(won / (r["po"] if s > 0 else r["pu"]) - 1)
            g.append(r["g"])
    if len(e) < 60:
        return None
    x = np.array(e, float)
    _, gi = np.unique(g, return_inverse=True)
    k = gi.max() + 1
    by = np.zeros(k)
    np.add.at(by, gi, x - x.mean())
    return len(x), x.mean(), 1.96 * np.sqrt((by ** 2).sum() * k / max(k - 1, 1)) / len(x), np.mean(roi)


FEATURES = ("run", "mt", "o5", "o10", "oall", "cush", "avg", "heat")


def blend(rs, nights, start, ridge=200, top=.10):
    """Refit every 7 nights on everything before them, then bet the strongest `top` of what's coming."""
    X = lambda q: np.array([[np.clip(r[k], -10, 10) for k in FEATURES] for r in q])
    side = {}
    for i in range(start, len(nights), 7):
        week = set(nights[i:i + 7])
        train, test = [r for r in rs if r["d"][:10] < nights[i]], [r for r in rs if r["d"][:10] in week]
        if not test:
            continue
        A, y = X(train), np.array([r["over"] - r["fair"] for r in train])
        mu, sd = A.mean(0), A.std(0) + 1e-9
        Z = (A - mu) / sd
        w = np.linalg.solve(Z.T @ Z + ridge * np.eye(Z.shape[1]), Z.T @ (y - y.mean()))
        cut = np.quantile(np.abs(Z @ w + y.mean()), 1 - top)
        for r, p in zip(test, (X(test) - mu) / sd @ w + y.mean()):
            side[id(r)] = int(np.sign(p)) if abs(p) >= cut else 0
    return stats(rs, lambda r: side.get(id(r), 0))


def cell(s):
    return " " * 30 if s is None else f"{s[0]:6}{s[1]:+7.1%} ±{s[2]:4.1%}{s[3]:+8.1%}  "


def main():
    for sport in ("NBA", "NHL"):
        with gzip.open(os.path.join(sys.argv[1], f"props_{sport}.jsonl.gz"), "rt", encoding="utf-8") as fh:
            both = build([json.loads(x) for x in fh], sport)
        nights = sorted({r["d"][:10] for r in both[0]})
        at = int(.6 * len(nights))
        for when, rs in zip(("CLOSE", "OPENER"), both):
            a, b = [r for r in rs if r["d"][:10] < nights[at]], [r for r in rs if r["d"][:10] >= nights[at]]
            print(f"\n{sport} at the {when}: {len(a)} props before {nights[at]}, {len(b)} after"
                  f"\n  {'':29}{' props   edge         return':30}|{' later: props, edge, return'}")
            for name, idea in IDEAS.items():
                x, y = stats(a, idea), stats(b, idea)
                print(f"  {name:29}{cell(x)}|{cell(y)}{'<-- held up' if x and y and x[1] > x[2] and y[1] > y[2] else ''}")
            for ridge, top in ((200, .10), (1000, .10), (200, .05), (200, .20)):
                print(f"  {f'Everything, top {top:.0%} ({ridge})':29}{'':30}|{cell(blend(rs, nights, at, ridge, top))}")


if __name__ == "__main__":
    main()
