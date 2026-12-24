"""Historical prop-system builder over graded, point-in-time picks.

This evaluates filters on picks the app actually recorded. It is not a
backtest of every player/market combination: missing timestamps, prices,
or outcomes are excluded and sample size is always shown.
"""
from datetime import datetime, timedelta, timezone
import math

from pricing import decimal as american_decimal, post_tip, time_key, valid_american


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def _prob(value):
    n = _number(value)
    if n is None:
        return None
    if n > 1:
        n /= 100.0
    return n if 0 < n < 1 else None


def _decimal_odds(value):
    n = _number(value)
    # This evaluator consumes American prices. Reject malformed feed values
    # such as -50 instead of silently converting them into plausible odds.
    if n is None or not valid_american(n):
        return None
    odds = american_decimal(n)
    return odds if math.isfinite(odds) else None


def _parse_time(value):
    try:
        s = str(value or "").replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        # All comparisons and chronological splits use absolute instants.
        # Treat legacy naive timestamps as UTC, matching pricing.instant().
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def point_in_time(rows):
    """Keep graded rows with a recorded pre-tip board timestamp and price."""
    usable, excluded = [], {"missing_timestamp": 0, "post_tip": 0,
                            "missing_price": 0, "missing_outcome": 0,
                            "push": 0, "void": 0}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        result = str(row.get("result") or "").lower()
        # Pushes/ties and void/refunded picks are not wins or losses. Keep
        # them visible as their own exclusions instead of quietly counting
        # them as losses or as malformed outcomes.
        if result in ("push", "tie", "tied"):
            excluded["push"] += 1
            continue
        if result in ("void", "refund", "refunded", "cancelled", "canceled",
                      "no_action", "no action"):
            excluded["void"] += 1
            continue
        if result not in ("win", "loss", "hit", "miss"):
            excluded["missing_outcome"] += 1
            continue
        pulled_at = _parse_time(row.get("board_pulled_at"))
        commence_at = _parse_time(row.get("commence_time"))
        if pulled_at is None or commence_at is None:
            excluded["missing_timestamp"] += 1
            continue
        if post_tip(pulled_at, commence_at):
            excluded["post_tip"] += 1
            continue
        odds = _decimal_odds(row.get("price"))
        if odds is None:
            excluded["missing_price"] += 1
            continue
        usable.append({**row, "_system_odds": odds,
                       "_system_win": result in ("win", "hit")})
    usable.sort(key=lambda r: (time_key(r.get("commence_time")),
                               str(r.get("pick_key") or "")))
    return usable, excluded


def evaluate(rows, sport="All", market="All", verdict="All", side="All",
             min_prob=0.0, days=0, now=None):
    """Apply a transparent filter set and score flat one-unit singles."""
    data, excluded = point_in_time(rows)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(days=max(0, int(days))) if days else None
    matched = []
    for row in data:
        if sport != "All" and str(row.get("sport") or "").upper() != sport.upper():
            continue
        if market != "All" and str(row.get("market") or "") != market:
            continue
        if verdict != "All" and str(row.get("verdict") or "").upper() != verdict.upper():
            continue
        row_side = str(row.get("side") or "").lower()
        if side != "All" and row_side != side.lower():
            continue
        p = _prob(row.get("p_canonical") or row.get("p_cal")
                  or row.get("prob") or row.get("market_prob"))
        if p is None or p < float(min_prob):
            continue
        dt = _parse_time(row.get("commence_time"))
        if cutoff and (dt is None or dt < cutoff):
            continue
        matched.append((row, p))

    n = len(matched)
    wins = sum(1 for r, _p in matched if r["_system_win"])
    losses = n - wins
    profit = sum((r["_system_odds"] - 1.0) if r["_system_win"] else -1.0
                 for r, _p in matched)
    avg_prob = sum(p for _r, p in matched) / n if n else None
    brier = (sum((p - (1.0 if r["_system_win"] else 0.0)) ** 2
                 for r, p in matched) / n) if n else None
    # Reliability buckets compare recorded confidence with actual outcomes.
    # Small buckets remain visible with their sample counts; they are not
    # presented as reliable estimates when only a handful of picks exist.
    bins = {}
    for row, probability in matched:
        lower = min(95, max(0, int(probability * 100 // 5) * 5))
        bucket = bins.setdefault(lower, {"n": 0, "wins": 0, "prob_sum": 0.0})
        bucket["n"] += 1
        bucket["wins"] += int(row["_system_win"])
        bucket["prob_sum"] += probability
    calibration = [{
        "Probability band": f"{lower}–{lower + 5}%",
        "Picks": bucket["n"],
        "Average chance": bucket["prob_sum"] / bucket["n"],
        "Actual hit rate": bucket["wins"] / bucket["n"],
    } for lower, bucket in sorted(bins.items())]
    # Chronological holdout: group by game start so picks from the same
    # event can never leak across the train/test boundary. This is a
    # descriptive check on already-recorded probabilities, not model training.
    # Normalize offsets before splitting: 18:00Z and 13:00-05:00 are
    # the same kickoff, not two independent chronological boundaries.
    start_keys = {id(r): (_parse_time(r.get("commence_time")).isoformat()
                          if _parse_time(r.get("commence_time")) else None)
                  for r, _p in matched}
    game_starts = sorted({key for key in start_keys.values() if key is not None})
    holdout = {"available": False, "reason": "Need at least 10 distinct game start times "
                              "and 10 eligible picks for a chronological holdout."}
    if len(game_starts) >= 10:
        split_at = max(1, min(len(game_starts) - 1,
                              int(math.floor(len(game_starts) * 0.70))))
        train_starts = set(game_starts[:split_at])
        train = [(r, p) for r, p in matched if start_keys[id(r)] in train_starts]
        test = [(r, p) for r, p in matched if start_keys[id(r)] in set(game_starts[split_at:])]
        if len(train) >= 5 and len(test) >= 5:
            def holdout_metrics(items):
                count = len(items)
                won = sum(int(r["_system_win"]) for r, _p in items)
                units = sum((r["_system_odds"] - 1.0) if r["_system_win"] else -1.0
                            for r, _p in items)
                score = sum((p - (1.0 if r["_system_win"] else 0.0)) ** 2
                            for r, p in items) / count
                return {"n": count, "wins": won, "losses": count - won,
                        "hit_rate": won / count, "roi": units / count,
                        "brier": score}
            holdout = {
                "available": True,
                "split": "Chronological 70/30 by distinct game start",
                "train": holdout_metrics(train),
                "test": holdout_metrics(test),
                "test_start": game_starts[split_at],
                "test_end": game_starts[-1],
                "distinct_start_times": len(game_starts),
            }
        else:
            holdout = {"available": False,
                       "reason": "The chronological split needs at least 5 picks "
                                 "in both the earlier and later samples."}
    return {
        "holdout": holdout,
        "n": n, "wins": wins, "losses": losses,
        "hit_rate": wins / n if n else None,
        "profit_units": profit,
        "roi": profit / n if n else None,
        "avg_prob": avg_prob, "brier": brier,
        "calibration": calibration,
        "excluded": excluded,
        "sample_strength": ("not meaningful" if n < 30 else
                            "developing" if n < 100 else
                            "moderate" if n < 300 else "larger sample"),
        "rows": [r for r, _p in matched],
    }
