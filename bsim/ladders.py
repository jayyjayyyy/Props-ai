"""Reconciled milestone and alt-ladder prices off the same full-roster trials.

Every probability here is a frequency on one game's trial arrays. Combo
stats are summed trial-by-trial, so PTS + REB + AST equals PRA on every
run. Alt-ladder chances are non-increasing in the threshold by construction.
"""
import numpy as np

from . import dfs, trials
from .trials import (
    aligned_stat, fair_odds, kalshi_edge, n_runs, played_mask, sport_of,
)

# 1st Basket needs the tip and the first shot. The NBA sim draws a full-game
# box from minutes and rates; it has no jump ball and no possession order.
FIRST_BASKET = {
    "available": False,
    "reason": (
        "bsim NBA trials have no jump-ball or first-possession sequence. "
        "1st Basket needs a dedicated play-by-play first-shot model; it is "
        "not priced off these box-score trials."
    ),
}

NBA_DD_STATS = ("pts", "reb", "ast", "stl", "blk")

DEFAULT_LADDERS = {
    "NBA": {
        "pts": [9.5, 14.5, 19.5, 24.5, 29.5, 34.5, 39.5],
        "reb": [3.5, 5.5, 7.5, 9.5, 11.5, 13.5],
        "ast": [3.5, 5.5, 7.5, 9.5, 11.5],
        "fg3m": [0.5, 1.5, 2.5, 3.5, 4.5],
        "pts+reb+ast": [19.5, 24.5, 29.5, 34.5, 39.5, 44.5, 49.5],
    },
    "NFL": {
        "pyds": [199.5, 224.5, 249.5, 274.5, 299.5, 324.5, 349.5],
        "ryds": [39.5, 49.5, 59.5, 69.5, 79.5, 89.5, 99.5, 109.5],
        "recyds": [39.5, 49.5, 59.5, 69.5, 79.5, 89.5, 99.5, 109.5],
        "rec": [2.5, 3.5, 4.5, 5.5, 6.5, 7.5],
        "td": [0.5, 1.5, 2.5],
        "ptd": [0.5, 1.5, 2.5, 3.5],
    },
    "NHL": {
        "hpts": [0.5, 1.5, 2.5, 3.5],
        "hsog": [1.5, 2.5, 3.5, 4.5, 5.5],
        "hg": [0.5, 1.5, 2.5],
        "ha": [0.5, 1.5, 2.5],
    },
    "MLB": {
        "H": [0.5, 1.5, 2.5, 3.5],
        "TB": [0.5, 1.5, 2.5, 3.5],
        "K": [3.5, 4.5, 5.5, 6.5, 7.5],
    },
}

MILESTONES = {
    "NBA": [
        {"id": "dd", "label": "Double-Double", "kind": "nba_dd"},
        {"id": "td", "label": "Triple-Double", "kind": "nba_td"},
    ],
    "NFL": [
        {"id": "rush100", "label": "100+ rush yds", "stat": "ryds", "at_least": 100},
        {"id": "rec100", "label": "100+ rec yds", "stat": "recyds", "at_least": 100},
        {"id": "pass300", "label": "300+ pass yds", "stat": "pyds", "at_least": 300},
        {"id": "td2", "label": "2+ TDs", "stat": "td", "at_least": 2},
        {"id": "anytime_td", "label": "Anytime TD", "stat": "td", "at_least": 1},
    ],
    "NHL": [
        {"id": "pts2", "label": "2+ points", "stat": "hpts", "at_least": 2},
        {"id": "sog3", "label": "3+ SOG", "stat": "hsog", "at_least": 3},
        {"id": "anytime_goal", "label": "Anytime Goal", "stat": "hg", "at_least": 1},
    ],
}


def _eligible_values(R, player, stat, sport):
    arr = aligned_stat(R, player, stat, sport)
    if arr is None:
        return None, None
    mask = played_mask(R, player)
    return arr, mask


def _p_over(arr, mask, line):
    v = np.asarray(arr, dtype=float)[np.asarray(mask, dtype=bool)]
    if not len(v):
        return 0.0
    # Milestone / alt: P(stat > line) on nights he played. A 100+ yard
    # market is line 99.5, matching sportsbook half-points; integer
    # "at_least" uses stat >= at_least.
    return float(np.mean(v > float(line)))


def _p_at_least(arr, mask, k):
    v = np.asarray(arr, dtype=float)[np.asarray(mask, dtype=bool)]
    if not len(v):
        return 0.0
    return float(np.mean(v >= float(k)))


def _price_row(p, cal_key=None, kalshi_ask=None):
    raw = float(p)
    cal = dfs.calibrate(raw, cal_key) if cal_key else raw
    row = {
        "prob": raw,
        "prob_cal": cal,
        "fair": fair_odds(raw),
        "fair_cal": fair_odds(cal),
    }
    if kalshi_ask is not None:
        row["kalshi"] = kalshi_edge(cal, kalshi_ask)
        row["kalshi_raw"] = kalshi_edge(raw, kalshi_ask)
    return row


def alt_ladder(R, player, stat, lines=None, sport=None, kalshi_asks=None, calibrate=True):
    """P(stat > line) for each alt line, strictly from the same trials."""
    sport = sport_of(R, sport)
    key = trials.resolve_stat_key(sport, stat)
    arr, mask = _eligible_values(R, player, key, sport)
    if arr is None:
        return None
    if lines is None:
        lines = list((DEFAULT_LADDERS.get(sport) or {}).get(key) or [])
        if not lines:
            med = float(np.median(arr[mask])) if mask.any() else 0.5
            lines = [med - 1.5, med - 0.5, med + 0.5, med + 1.5, med + 2.5]
    asks = kalshi_asks or {}
    rows = []
    prev = 1.0
    for line in lines:
        p = _p_over(arr, mask, line)
        # Monte Carlo noise cannot lift a higher rung above a lower one
        # on the raw frequency: the events are nested. Keep the running
        # min so a caller never sees a rising ladder.
        p = min(p, prev)
        prev = p
        cal_key = key if calibrate and key in (dfs.CAL or {}) else None
        row = {"line": float(line), **_price_row(p, cal_key, asks.get(line, asks.get(str(line))))}
        rows.append(row)
    return {
        "player": player,
        "stat": key,
        "sport": sport,
        "n_trials": n_runs(R),
        "n_played": int(np.asarray(mask).sum()),
        "rungs": rows,
        "monotone": all(rows[i]["prob"] + 1e-15 >= rows[i + 1]["prob"] for i in range(len(rows) - 1)),
    }


def nba_double_triple(R, player, kalshi_ask_dd=None, kalshi_ask_td=None):
    """Double-double / triple-double from PTS/REB/AST/STL/BLK on each trial."""
    sport = sport_of(R, "NBA")
    if sport != "NBA":
        raise ValueError("double-doubles are an NBA market")
    mask = played_mask(R, player)
    cats = []
    for st in NBA_DD_STATS:
        arr = aligned_stat(R, player, st, "NBA")
        if arr is None:
            raise ValueError(f"missing {st} trials for {player}")
        cats.append(np.asarray(arr) >= 10)
    stacked = np.vstack(cats)
    n_cats = stacked.sum(axis=0)
    played = np.asarray(mask, dtype=bool)
    dd = float(np.mean(n_cats[played] >= 2)) if played.any() else 0.0
    td = float(np.mean(n_cats[played] >= 3)) if played.any() else 0.0
    return {
        "player": player,
        "sport": "NBA",
        "dd": {"label": "Double-Double", **_price_row(dd, None, kalshi_ask_dd)},
        "td": {"label": "Triple-Double", **_price_row(td, None, kalshi_ask_td)},
        "td_leq_dd": td <= dd + 1e-15,
        "n_played": int(played.sum()),
        "first_basket": FIRST_BASKET,
    }


def milestones(R, player, sport=None, kalshi_asks=None):
    """Sport milestones for one player, priced off this game's trials."""
    sport = sport_of(R, sport)
    asks = kalshi_asks or {}
    out = {"player": player, "sport": sport, "markets": {}}
    if sport == "NBA":
        ddtd = nba_double_triple(R, player, asks.get("dd"), asks.get("td"))
        out["markets"]["dd"] = ddtd["dd"]
        out["markets"]["td"] = ddtd["td"]
        out["td_leq_dd"] = ddtd["td_leq_dd"]
        out["first_basket"] = FIRST_BASKET
        return out
    for m in MILESTONES.get(sport) or []:
        arr, mask = _eligible_values(R, player, m["stat"], sport)
        if arr is None:
            continue
        p = _p_at_least(arr, mask, m["at_least"])
        cal_key = m["stat"] if m["stat"] in (dfs.CAL or {}) else None
        out["markets"][m["id"]] = {
            "label": m["label"], "stat": m["stat"], "at_least": m["at_least"],
            **_price_row(p, cal_key, asks.get(m["id"])),
        }
    return out


def player_board(R, player, sport=None, ladders=None, kalshi_asks=None):
    """Milestones plus default alt ladders for one player, same trials."""
    sport = sport_of(R, sport)
    board = milestones(R, player, sport, kalshi_asks)
    keys = ladders or list((DEFAULT_LADDERS.get(sport) or {}).keys())
    board["ladders"] = {}
    for stat in keys:
        lad = alt_ladder(R, player, stat, sport=sport, kalshi_asks=(kalshi_asks or {}).get(stat))
        if lad:
            board["ladders"][stat] = lad
    return board


def reconcile_pra(R, player):
    """Trial-level check: pts + reb + ast equals the PRA combo on every run."""
    pts = aligned_stat(R, player, "pts", "NBA")
    reb = aligned_stat(R, player, "reb", "NBA")
    ast = aligned_stat(R, player, "ast", "NBA")
    pra = aligned_stat(R, player, "pts+reb+ast", "NBA")
    if any(x is None for x in (pts, reb, ast, pra)):
        return {"ok": False, "reason": "missing arrays"}
    combo = pts + reb + ast
    ok = bool(np.allclose(combo, pra))
    return {"ok": ok, "max_abs": float(np.max(np.abs(combo - pra))) if len(combo) else 0.0}


def ladder_monotone(ladder):
    rungs = (ladder or {}).get("rungs") or []
    return all(rungs[i]["prob"] + 1e-15 >= rungs[i + 1]["prob"] for i in range(len(rungs) - 1))
