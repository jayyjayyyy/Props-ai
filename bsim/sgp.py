"""Full-roster Same-Game Parlay pricer.

Joints are counted on the same trial arrays the sport simulators already
draw, so teammate shocks, pace, and usage competition are in the price.
`sim.joint` remains the light-sim path; this module is the full-roster one.
"""
import numpy as np

from . import engine, mlb, trials
from .common import FIRST_RUNS
from .trials import (
    blend_prob, book_edge, fair_odds, hit_mask, hit_mask_at, kalshi_edge, leg_values,
    n_runs, parse_leg, single_prob, sport_of,
)

DEFAULT_BLEND = 0.80


def run_trials(sport, D, g, L=None, n=None, seed=None, mkt=None, out=None,
               goalie=None, weather=None, starters=None, benched=None,
               start_lift=None, keep_full=True):
    """Play one game and keep aligned trial arrays (keep_full=True)."""
    sport = str(sport).upper()
    n = FIRST_RUNS if n is None else int(n)
    if sport == "MLB":
        R = mlb.simulate(D, g, n=n, seed=seed)
        R["sport"], R["g"] = "MLB", g
        R["runs"] = n
        return R
    if sport not in engine.SPORTS:
        raise ValueError(f"no full-roster simulator for {sport}")
    return engine.run(sport, D, g, L=L, n=n, mkt=mkt, out=out, goalie=goalie,
                      weather=weather, seed=seed, starters=starters,
                      benched=benched, start_lift=start_lift, keep_full=keep_full)


def _pairwise(hit_mat, value_mat):
    """Phi correlation of hits and Pearson correlation of the raw stats."""
    k = hit_mat.shape[0]
    hit_corr = np.eye(k)
    val_corr = np.eye(k)
    for i in range(k):
        for j in range(i + 1, k):
            hit_corr[i, j] = hit_corr[j, i] = _corr(hit_mat[i], hit_mat[j])
            val_corr[i, j] = val_corr[j, i] = _corr(value_mat[i], value_mat[j])
    return hit_corr, val_corr


def _corr(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 3:
        return 0.0
    sa, sb = float(a.std()), float(b.std())
    if sa < 1e-12 or sb < 1e-12:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def price_sgp(R, legs, sport=None, book_price=None, kalshi_ask=None,
              market_prob=None, market_blend_weight=None, leg_probs=None):
    """Price a multi-leg SGP off one game's trial arrays.

    leg_probs: each leg's shipped chance (0-1), or None to use the sim's own. The raw sim runs
    far more sure than results back up (SIM_REVIEW.md, Dec 29 2026), so callers that have a
    shipped chance pass it and the trials supply only how the legs move together.

    Returns joint_prob (all legs hit on the same run, conditioned on every
    involved player having played), independent_prob (product of the
    push-aware single-leg chances), corr_multiplier, pairwise correlation
    matrices, and fair American / decimal / Kalshi-cents odds.
    """
    if not legs:
        raise ValueError("SGP needs at least one leg")
    sport = sport_of(R, sport)
    parsed = [parse_leg(lg, sport) for lg in legs]
    N = n_runs(R)
    hits, values, eligibles, singles, labels = [], [], [], [], []
    eligible = np.ones(N, dtype=bool)
    targets = list(leg_probs) if leg_probs is not None else [None] * len(parsed)
    if len(targets) != len(parsed):
        raise ValueError("leg_probs needs one entry per leg")
    for lg, target in zip(parsed, targets):
        vals, elig, kind = leg_values(R, lg, sport)
        hit = hit_mask(vals, elig, lg["line"], lg["side"], kind) if target is None else \
            hit_mask_at(vals, elig, lg["line"], lg["side"], kind, target, lg["label"])
        hits.append(hit)
        values.append(np.asarray(vals, dtype=float))
        eligibles.append(elig)
        eligible &= elig
        singles.append(single_prob(vals, elig, lg["line"], lg["side"], kind)
                       if target is None else float(target))
        labels.append(lg["label"])
    n_ok = int(eligible.sum())
    if n_ok == 0:
        joint = 0.0
        hit_mat = np.zeros((len(legs), 1))
        val_mat = np.zeros((len(legs), 1))
    else:
        stacked = np.vstack([h[eligible] for h in hits])
        joint = float(np.all(stacked, axis=0).mean())
        hit_mat = stacked.astype(float)
        val_mat = np.vstack([v[eligible] for v in values])
    independent = float(np.prod(singles)) if singles else 1.0
    corr_mult = (joint / independent) if independent > 1e-15 else None
    hit_corr, val_corr = _pairwise(hit_mat, val_mat)
    odds = fair_odds(joint)
    out = {
        "sport": sport,
        "n_legs": len(parsed),
        "n_trials": N,
        "n_eligible": n_ok,
        "legs": parsed,
        "leg_probs": singles,
        "joint_prob": joint,
        "independent_prob": independent,
        "corr_multiplier": corr_mult,
        "hit_corr": hit_corr.tolist(),
        "stat_corr": val_corr.tolist(),
        "corr_labels": labels,
        "fair": odds,
        "fair_american": odds["american"],
        "fair_decimal": odds["decimal"],
        "fair_kalshi_cents": odds["kalshi_cents"],
        "source": "full-roster trials",
    }
    priced = joint
    if market_prob is not None or market_blend_weight is not None:
        w = DEFAULT_BLEND if market_blend_weight is None else market_blend_weight
        priced = blend_prob(joint, market_prob, w)
        out["blend_weight"] = float(w)
        out["market_prob"] = None if market_prob is None else float(market_prob)
        out["blended_prob"] = priced
        out["blended_fair"] = fair_odds(priced)
    if book_price is not None:
        out["book"] = book_edge(priced, book_price)
    if kalshi_ask is not None:
        out["kalshi"] = kalshi_edge(priced, kalshi_ask)
    return out


def price_game_sgp(sport, D, g, legs, L=None, n=None, seed=None, **kw):
    """Simulate (aligned trials) and price an SGP in one call."""
    blend = kw.pop("market_blend_weight", None)
    mkt = kw.pop("mkt", blend)
    book_price = kw.pop("book_price", None)
    kalshi_ask = kw.pop("kalshi_ask", None)
    market_prob = kw.pop("market_prob", None)
    R = run_trials(sport, D, g, L=L, n=n, seed=seed, mkt=mkt, **kw)
    priced = price_sgp(R, legs, sport=sport, market_blend_weight=blend,
                       book_price=book_price, kalshi_ask=kalshi_ask,
                       market_prob=market_prob)
    priced["runs"] = R.get("runs") or R.get("N")
    priced["seed"] = seed
    return priced


def split_trial_calibration(R, legs, sport=None):
    """Monte Carlo reliability: fit the joint on even trials, score odd trials.

    This is not a box-score walk-forward. It checks that the trial-level
    joint is a stable frequency, which is the most CI can do without the
    public season files. A real held-out box-score check lives in
    walk_forward_sgp when logs are present.
    """
    sport = sport_of(R, sport)
    parsed = [parse_leg(lg, sport) for lg in legs]
    N = n_runs(R)
    eligible = np.ones(N, dtype=bool)
    hits = []
    for lg in parsed:
        vals, elig, kind = leg_values(R, lg, sport)
        hits.append(hit_mask(vals, elig, lg["line"], lg["side"], kind))
        eligible &= elig
    idx = np.flatnonzero(eligible)
    if len(idx) < 20:
        return {"n": int(len(idx)), "pred": None, "hit": None, "gap": None}
    even, odd = idx[idx % 2 == 0], idx[idx % 2 == 1]
    stacked = np.vstack(hits)
    pred = float(np.all(stacked[:, even], axis=0).mean()) if len(even) else None
    hit = float(np.all(stacked[:, odd], axis=0).mean()) if len(odd) else None
    gap = None if pred is None or hit is None else hit - pred
    return {"n_fit": int(len(even)), "n_score": int(len(odd)),
            "pred": pred, "hit": hit, "gap": gap,
            "brier": None if hit is None or pred is None else (pred - hit) ** 2}


def walk_forward_sgp(games, price_fn):
    """Score pre-priced SGP tickets against held-out results.

    games: iterable of {pred, hit} where hit is 0/1 for that ticket on a
    later date. Returns Brier, mean predicted, mean hit rate.
    """
    rows = [g for g in games if g.get("pred") is not None and g.get("hit") is not None]
    if not rows:
        return {"n": 0, "brier": None, "pred": None, "hit": None}
    pred = np.array([float(g["pred"]) for g in rows])
    hit = np.array([float(g["hit"]) for g in rows])
    return {
        "n": int(len(rows)),
        "brier": float(np.mean((pred - hit) ** 2)),
        "pred": float(pred.mean()),
        "hit": float(hit.mean()),
        "gap": float(hit.mean() - pred.mean()),
    }
