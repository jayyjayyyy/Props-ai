"""Fit the stats model's curve on the archived seasons (history-archive release).

Reads players_<LEAGUE>.jsonl.gz (scripts/history_archive.py export) and, for
every player-game with enough earlier games that season, prices a line at the
player's recency-weighted average (rounded to a half), two below and two or
three above, with model.model_prob fed exactly what the app feeds it (values
newest first, calendar recency weights). Scores Brier / log loss by market for
a grid of half-lives and dispersion widths, season by season, so a change is
adopted only when every season agrees. Also fits the negative-binomial shape
per market from each player's season (method of moments, median over players
with 25+ games), the way bsim/nba.py's shapes were fitted.

    python scripts/archive_fit.py players_NBA.jsonl.gz --sport NBA [--max-rows N]
"""
import argparse
import gzip
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model  # noqa: E402

MARKETS = {"NBA": ("Points", "Rebounds", "Assists", "3PM", "Pts+Reb+Ast"),
           "NCAAB": ("Points", "Rebounds", "Assists", "3PM"),
           "NHL": ("Shots on Goal", "Points", "Assists", "Goals"),
           "NFL": ("Rec Yds", "Receptions", "Rush Yds", "Pass Yds")}
MIN_PRIOR = 10
MIN_PRIOR_SPORT = {"NFL": 5}
MIN_USAGE = {"NBA": ("minutes", 12.0), "NCAAB": ("minutes", 12.0), "NHL": ("timeOnIce", 8.0)}
MIN_MU = {"Rec Yds": 20.0, "Rush Yds": 20.0, "Pass Yds": 120.0, "Receptions": 2.0, "Shots on Goal": 1.5,
          "Goals": 0.15, "Assists": 0.25, "Points": 0.4, "3PM": 0.8, "Rebounds": 2.0}
OFFSETS = {"Points": (-3, -1.5, 0, 1.5, 3), "Rebounds": (-2, -1, 0, 1, 2), "Assists": (-2, -1, 0, 1, 2),
           "3PM": (-1, 0, 1, 2), "Pts+Reb+Ast": (-4, -2, 0, 2, 4), "Shots on Goal": (-1, 0, 1, 2),
           "Goals": (0, 1), "Rec Yds": (-15, 0, 15), "Receptions": (-1, 0, 1), "Rush Yds": (-15, 0, 15),
           "Pass Yds": (-30, 0, 30)}


def season_of(league, iso):
    y, m = int(iso[:4]), int(iso[5:7])
    if league in ("NBA", "NHL", "NCAAB"):
        return y + 1 if m >= 9 else y
    return y


def _usage_ok(sport, stats):
    key, floor = MIN_USAGE.get(sport, (None, 0))
    if not key:
        return True
    v = model.to_num(stats.get(key))
    if v is None:
        return True
    if sport == "NHL" and v > 200:   # seconds
        v = v / 60.0
    return v >= floor


def load(path, sport, max_rows=None):
    """{(season, player_key): [(date, stats)] oldest first}."""
    by = defaultdict(list)
    n = 0
    with gzip.open(path, "rt") as fh:
        for line in fh:
            r = json.loads(line)
            if not r.get("played") or r.get("did_not_play"):
                continue
            st = r.get("stats") or {}
            if not st or not _usage_ok(sport, st):
                continue
            d = str(r["game_date"])
            by[(season_of(sport, d), r["player_key"])].append((d, st))
            n += 1
            if max_rows and n >= max_rows:
                break
    for k in by:
        by[k].sort(key=lambda x: x[0])
    return by


def samples(by, sport):
    """(season, market, vals newest-first, dates newest-first, line, y, as_of) rows."""
    out = []
    min_prior = MIN_PRIOR_SPORT.get(sport, MIN_PRIOR)
    for (season, _pk), games in by.items():
        for i in range(min_prior, len(games)):
            prior = games[:i][::-1]
            date, st = games[i]
            for mk in MARKETS[sport]:
                actual = model.value(mk, st)
                if actual is None:
                    continue
                vals, dates = [], []
                for d, s in prior:
                    v = model.value(mk, s)
                    if v is not None:
                        vals.append(v)
                        dates.append(d)
                if len(vals) < min_prior:
                    continue
                w = model.date_weights(dates, 45, as_of=date)
                mu = sum(a * b for a, b in zip(w, vals)) / sum(w)
                if mu < MIN_MU.get(mk, 0.0) or (sport in ("NBA", "NCAAB") and mk == "Points" and mu < 6):
                    continue
                base = math.floor(mu) + 0.5
                for off in OFFSETS[mk]:
                    line = base + off
                    if line < 0.5:
                        continue
                    out.append((season, mk, vals, dates, line, 1.0 if actual > line else 0.0, date))
    return out


def score(rows, sport, half_life, disp):
    acc = defaultdict(lambda: [0.0, 0.0, 0])
    saved = dict(model.NB_SHAPE)
    saved_sp = {k: dict(v) for k, v in model.NB_SHAPE_SPORT.items()}
    try:
        if disp != 1.0:
            for k in model.NB_SHAPE:
                model.NB_SHAPE[k] = saved[k] / disp
            for sp in model.NB_SHAPE_SPORT:
                for k in model.NB_SHAPE_SPORT[sp]:
                    model.NB_SHAPE_SPORT[sp][k] = saved_sp[sp][k] / disp
        cache = {}
        for season, mk, vals, dates, line, y, date in rows:
            key = (id(vals), half_life)
            w = cache.get(key)
            if w is None:
                w = cache[key] = model.date_weights(dates, half_life, as_of=date)
            p, _ = model.model_prob(vals, line, "Over", mk, sport=sport, weights=w)
            if model.is_continuous(mk, sport) and disp != 1.0:
                p = _cdf(_inv(p) / disp)
            p = min(0.99, max(0.01, p))
            a = acc[(season, mk)]
            a[0] += (p - y) ** 2
            a[1] += -(y * math.log(p) + (1 - y) * math.log(1 - p))
            a[2] += 1
    finally:
        model.NB_SHAPE.update(saved)
        for sp in model.NB_SHAPE_SPORT:
            model.NB_SHAPE_SPORT[sp].update(saved_sp[sp])
    return {k: (v[0] / v[2], v[1] / v[2], v[2]) for k, v in acc.items()}


def _cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _inv(p):
    from statistics import NormalDist
    return NormalDist().inv_cdf(min(max(p, 1e-6), 1 - 1e-6))


def nb_shapes(by, sport, min_games=25):
    """Median method-of-moments shape per market (var = mu + mu^2 / k)."""
    ks = defaultdict(list)
    for (_s, _pk), games in by.items():
        if len(games) < min_games:
            continue
        for mk in MARKETS[sport]:
            if model.is_continuous(mk, sport):
                continue
            vals = [model.value(mk, st) for _d, st in games]
            vals = [v for v in vals if v is not None]
            if len(vals) < min_games:
                continue
            mu = sum(vals) / len(vals)
            var = sum((v - mu) ** 2 for v in vals) / (len(vals) - 1)
            if mu < 0.8:
                continue
            ks[mk].append(float("inf") if var <= mu else mu * mu / (var - mu))
    out = {}
    for mk, xs in ks.items():
        xs = sorted(xs)
        med = xs[len(xs) // 2]
        out[mk] = (round(med, 2) if math.isfinite(med) else None, len(xs),
                   round(sum(1 for x in xs if not math.isfinite(x)) / len(xs), 2))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--sport", default="NBA")
    ap.add_argument("--max-rows", type=int, default=None)
    ap.add_argument("--sample", type=int, default=400000, help="random subsample of priced lines")
    a = ap.parse_args(argv)
    by = load(a.path, a.sport, a.max_rows)
    print(f"{a.sport}: {sum(len(v) for v in by.values())} player-games, {len(by)} player-seasons", flush=True)
    print("NB shapes (median k, players, share under-dispersed):", nb_shapes(by, a.sport), flush=True)
    rows = samples(by, a.sport)
    if a.sample and len(rows) > a.sample:
        import random
        rows = random.Random(7).sample(rows, a.sample)
    print(f"{len(rows)} priced lines", flush=True)
    seasons = sorted({r[0] for r in rows})
    base_hl = model.RECENCY_HALF_LIFE.get(model.KIND.get(a.sport, "nba"), 45)
    for hl in sorted({20, base_hl, 120} if a.sport != "NFL" else {45, 120, 365}):
        for disp in (0.85, 1.0, 1.2):
            res = score(rows, a.sport, hl, disp)
            line = f"half={hl:>4} disp={disp:<4}"
            for s in seasons:
                n = sum(v[2] for (ss, _m), v in res.items() if ss == s)
                b = sum(v[0] * v[2] for (ss, _m), v in res.items() if ss == s) / n
                ll = sum(v[1] * v[2] for (ss, _m), v in res.items() if ss == s) / n
                line += f" | {s}: brier={b:.4f} ll={ll:.4f}"
            per = " ".join(f"{m[:5]}={sum(v[0] * v[2] for (ss, mm), v in res.items() if mm == m) / sum(v[2] for (ss, mm), v in res.items() if mm == m):.4f}"
                           for m in MARKETS[a.sport] if any(mm == m for (_s, mm) in res))
            print(line, "|", per, flush=True)


if __name__ == "__main__":
    main()
