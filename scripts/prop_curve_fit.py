"""Score the stats model's probability curve on graded player props.

Inputs: graded board props (props_outcomes: player, market, line, side, actual,
commence_time, market_prob) and the season's player game logs
(props_player_game_logs). For every prop the player's games BEFORE that game
feed model.model_prob exactly as the live app does (recency weights by date,
the market's fitted dispersion), and the chance is scored against the result.
Variants of the recency half-life and the dispersion width are compared on
Brier / log loss by market, next to the no-vig market and a 20/80 blend.

    python scripts/prop_curve_fit.py outcomes.json logs.json [--sport NBA]

Writes nothing; prints the table. Nothing here changes live numbers.
"""
import argparse
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model  # noqa: E402
import names  # noqa: E402

MARKETS = {"NBA": ("Points", "Rebounds", "Assists", "3PM", "Pts+Reb+Ast"),
           "NHL": ("Shots on Goal", "Points", "Assists", "Goals")}
MIN_GAMES = 5


def _dt(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00").replace(" ", "T"))


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def build(outcomes, logs, sport):
    by_player = defaultdict(list)
    for l in logs:
        if l.get("league") != sport or not l.get("played", True):
            continue
        by_player[l["player_key"]].append((_dt(l["game_date"]), l.get("stats") or {}))
    for k in by_player:
        by_player[k].sort(key=lambda x: x[0], reverse=True)   # newest first, like the app
    rows = []
    seen = set()
    for o in outcomes:
        if o.get("sport") != sport or o.get("market") not in MARKETS[sport] or o.get("side") != "Over":
            continue
        key = (o["event_id"], o["selection"], o["market"], o["point"])
        if key in seen:
            continue
        seen.add(key)
        pk = names.player_key(o["selection"])
        games = by_player.get(pk)
        if not games:
            continue
        start = _dt(o["commence_time"])
        prior = [(d, st) for d, st in games if d < start - __import__("datetime").timedelta(hours=1)]
        vals, dates = [], []
        for d, st in prior:
            v = model.value(o["market"], st)
            if v is not None:
                vals.append(v)
                dates.append(d.isoformat())
        if len(vals) < MIN_GAMES:
            continue
        actual, line = _num(o.get("actual")), _num(o.get("point"))
        if actual is None or line is None:
            continue
        if line.is_integer() and actual == line:
            continue   # push: not a hit either way
        y = 1.0 if actual > line else 0.0
        m = _num(o.get("market_prob"))
        if m is not None and m > 1:
            m /= 100
        rows.append({"market": o["market"], "vals": vals, "dates": dates, "line": line, "y": y,
                     "m": m, "start": start, "n": len(vals)})
    return rows


def score(rows, sport, half_life, disp_scale, prior_games=None):
    out = defaultdict(lambda: [0.0, 0.0, 0, 0.0, 0.0])
    saved_shape = dict(model.NB_SHAPE)
    saved_sport = {k: dict(v) for k, v in model.NB_SHAPE_SPORT.items()}
    saved_sub = model.SUB_PRIOR
    try:
        if disp_scale != 1.0:
            for k in model.NB_SHAPE:
                model.NB_SHAPE[k] = saved_shape[k] / disp_scale        # phi = 1/shape: bigger scale = wider
            for sp in model.NB_SHAPE_SPORT:
                for k in model.NB_SHAPE_SPORT[sp]:
                    model.NB_SHAPE_SPORT[sp][k] = saved_sport[sp][k] / disp_scale
        for r in rows:
            w = model.date_weights(r["dates"], half_life, as_of=r["start"])
            p, _mu = model.model_prob(r["vals"], r["line"], "Over", r["market"], sport=sport, weights=w)
            if model.is_continuous(r["market"], sport) and disp_scale != 1.0:
                # widen/narrow a smooth stat by moving the chance's z-score
                z = _inv(p) / disp_scale
                p = _cdf(z)
            p = min(0.99, max(0.01, p))
            acc = out[r["market"]]
            acc[0] += (p - r["y"]) ** 2
            acc[1] += -(r["y"] * math.log(p) + (1 - r["y"]) * math.log(1 - p))
            acc[2] += 1
            if r["m"] is not None:
                b = 0.2 * p + 0.8 * r["m"]
                acc[3] += (b - r["y"]) ** 2
                acc[4] += (r["m"] - r["y"]) ** 2
    finally:
        model.NB_SHAPE.update(saved_shape)
        for sp in model.NB_SHAPE_SPORT:
            model.NB_SHAPE_SPORT[sp].update(saved_sport[sp])
        model.SUB_PRIOR = saved_sub
    return {k: {"n": v[2], "brier": v[0] / v[2], "logloss": v[1] / v[2],
                "blend": v[3] / v[2], "market": v[4] / v[2]} for k, v in out.items() if v[2]}


def _cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _inv(p):
    from statistics import NormalDist
    return NormalDist().inv_cdf(min(max(p, 1e-6), 1 - 1e-6))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("outcomes")
    ap.add_argument("logs")
    ap.add_argument("--sport", default="NBA")
    a = ap.parse_args(argv)
    outcomes, logs = json.load(open(a.outcomes)), json.load(open(a.logs))
    rows = build(outcomes, logs, a.sport)
    print(f"{a.sport}: {len(rows)} Over props with {MIN_GAMES}+ prior games")
    base_hl = model.RECENCY_HALF_LIFE.get(model.KIND.get(a.sport, "nba"), 45)
    for hl in (15, 30, base_hl, 90, 1000):
        for ds in (0.8, 1.0, 1.25):
            res = score(rows, a.sport, hl, ds)
            tot_n = sum(v["n"] for v in res.values())
            brier = sum(v["brier"] * v["n"] for v in res.values()) / tot_n
            ll = sum(v["logloss"] * v["n"] for v in res.values()) / tot_n
            blend = sum(v["blend"] * v["n"] for v in res.values()) / tot_n
            mkt = sum(v["market"] * v["n"] for v in res.values()) / tot_n
            per = " ".join(f"{k[:5]}={v['brier']:.4f}" for k, v in sorted(res.items()))
            print(f"half={hl:>4} disp={ds:<4} brier={brier:.4f} logloss={ll:.4f} blend20={blend:.4f} market={mkt:.4f} | {per}")


if __name__ == "__main__":
    main()
