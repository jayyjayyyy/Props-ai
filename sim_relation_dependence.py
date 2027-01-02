"""Shadow-only relation-aware same-game player-prop dependence.

Unlike a single market-pair correlation applied to every combination, this
challenger separates same-player, same-team, and opposing-team pick pairs.
It consumes point-in-time saved probabilities/outcomes enriched with unique
player-game-log context. It never changes production simulation.
"""
import math
import re
from datetime import datetime, timezone

import numpy as np

import sim_dependence


def _dt(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
                else parsed.astimezone(timezone.utc))
    except (TypeError, ValueError):
        return None


def _finite(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _non_player_market(market):
    normalized = " ".join(str(market or "").split()).casefold()
    if normalized in {"game total", "team total", "moneyline", "spread"}:
        return True
    return re.fullmatch(
        r"(?:(?:\d+(?:st|nd|rd|th)?|first|second|third|fourth)\s*)?"
        r"(?:half|quarter|period|h|q|p)\s+(?:team\s+)?total",
        normalized,
    ) is not None


def _canonical_picks(rows, start_inclusive=None, end_exclusive=None,
                     graded_before=None):
    """Collapse snapshots/alternate lines while retaining unique player context."""
    latest = {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        sport = " ".join(str(row.get("sport") or "").split()).upper()
        event = str(row.get("event_id") or "").strip()
        selection = " ".join(str(row.get("selection") or "").split())
        market = " ".join(str(row.get("market") or "").split()).casefold()
        side = " ".join(str(row.get("side") or "").split()).casefold()
        if not sport or not event or not selection or not market:
            continue
        if side not in ("over", "under") or _non_player_market(market):
            continue
        pulled = _dt(row.get("board_pulled_at"))
        start = _dt(row.get("commence_time"))
        graded = _dt(row.get("graded_at"))
        if pulled is None or start is None or graded is None or pulled >= start or graded < start:
            continue
        if start_inclusive is not None and start < start_inclusive:
            continue
        if end_exclusive is not None and start >= end_exclusive:
            continue
        if graded_before is not None and graded >= graded_before:
            continue
        p = _finite(row.get("prob") if "prob" in row else row.get("model_prob"))
        if p is None:
            continue
        if p > 1.0:
            p /= 100.0
        if not 0.001 <= p <= 0.999:
            continue
        p = min(max(p, 0.01), 0.99)
        market_p = _finite(row.get("market_prob"))
        if market_p is not None:
            if market_p > 1.0:
                market_p /= 100.0
            if not 0.001 <= market_p <= 0.999:
                market_p = None
        point = _finite(row.get("point"))
        result = str(row.get("result") or "").strip().lower()
        if result not in ("win", "loss"):
            continue
        y = 1.0 if result == "win" else 0.0
        residual = (y - p) / math.sqrt(p * (1.0 - p))
        player_id = str(row.get("player_id") or "").strip()
        team_id = str(row.get("team_id") or "").strip()
        opponent_id = str(row.get("opponent_id") or "").strip()
        contract = (sport, event, selection.casefold(), market, side, point)
        old = latest.get(contract)
        candidate = {
            "sport": sport, "event_id": event, "selection": selection,
            "market": market, "side": side, "p": p, "y": y,
            "residual": residual, "point": point, "pulled": pulled,
            "player_id": player_id, "team_id": team_id,
            "opponent_id": opponent_id,
        }
        if old is None or pulled > old["pulled"]:
            latest[contract] = candidate

    mainlines = {}
    for candidate in latest.values():
        key = (candidate["sport"], candidate["event_id"],
               candidate["selection"].casefold(), candidate["market"],
               candidate["side"])
        # Prefer the main line by market probability; fall back to saved model
        # probability when the market anchor is absent.
        line_prob = candidate["p"]
        raw_market = None
        for row in rows or ():
            if (isinstance(row, dict)
                    and str(row.get("sport") or "").upper() == candidate["sport"]
                    and str(row.get("event_id") or "").strip() == candidate["event_id"]
                    and " ".join(str(row.get("selection") or "").split()).casefold() == candidate["selection"].casefold()
                    and " ".join(str(row.get("market") or "").split()).casefold() == candidate["market"]
                    and " ".join(str(row.get("side") or "").split()).casefold() == candidate["side"]
                    and _finite(row.get("point")) == candidate["point"]):
                pulled = _dt(row.get("board_pulled_at"))
                if pulled == candidate["pulled"]:
                    raw_market = _finite(row.get("market_prob"))
                    break
        if raw_market is not None:
            if raw_market > 1.0:
                raw_market /= 100.0
            if 0.001 <= raw_market <= 0.999:
                line_prob = raw_market
        rank = (abs(line_prob - 0.5), -candidate["pulled"].timestamp(),
                str(candidate["point"]))
        old = mainlines.get(key)
        if old is None or rank < old[0]:
            mainlines[key] = (rank, candidate)
    return [item[1] for item in mainlines.values()]


def _relation(a, b):
    if a["player_id"] and a["player_id"] == b["player_id"]:
        return "same_player"
    if a["team_id"] and a["team_id"] == b["team_id"]:
        return "same_team"
    if ((a["opponent_id"] and a["opponent_id"] == b["team_id"])
            or (b["opponent_id"] and b["opponent_id"] == a["team_id"])):
        return "opponents"
    return None


def _pick_pairs(picks):
    by_event = {}
    for pick in picks:
        by_event.setdefault((pick["sport"], pick["event_id"]), []).append(pick)
    for event, group in by_event.items():
        group = sorted(group, key=lambda x: (
            x["market"], x["side"], x["selection"].casefold()))
        for i, left in enumerate(group):
            for right in group[i + 1:]:
                if left["market"] == right["market"]:
                    continue
                relation = _relation(left, right)
                if relation is None:
                    continue
                a, b = (left, right) if (left["market"], left["side"]) < (
                    right["market"], right["side"]) else (right, left)
                yield event, a, b, relation


def fit_relation_correlations(rows, train_cutoff, min_events=30,
                              shrink_k=40.0, max_abs=0.85):
    """Fit relation-specific pair correlations, with one equal-weighted row per game.

    Correlation moments are first averaged within event/relation/market pair;
    the final estimate weights distinct games equally rather than letting
    games with more listed props dominate.
    """
    cutoff = _dt(train_cutoff)
    if cutoff is None:
        raise ValueError("train_cutoff must be a valid timestamp")
    picks = _canonical_picks(rows, graded_before=cutoff)
    moments = {}
    for (sport, event), a, b, relation in _pick_pairs(picks):
        key = (sport, a["market"], a["side"], b["market"], b["side"], relation)
        bucket = moments.setdefault(key, {}).setdefault(event, [])
        bucket.append((a["residual"], b["residual"]))

    correlations = {}
    for key, event_pairs in moments.items():
        if len(event_pairs) < max(4, int(min_events)):
            continue
        per_event = []
        for values in event_pairs.values():
            xs = [v[0] for v in values]
            ys = [v[1] for v in values]
            n = len(values)
            per_event.append((
                sum(xs) / n, sum(ys) / n,
                sum(x * y for x, y in values) / n,
                sum(x * x for x in xs) / n,
                sum(y * y for y in ys) / n,
            ))
        mx = sum(v[0] for v in per_event) / len(per_event)
        my = sum(v[1] for v in per_event) / len(per_event)
        mxy = sum(v[2] for v in per_event) / len(per_event)
        mx2 = sum(v[3] for v in per_event) / len(per_event)
        my2 = sum(v[4] for v in per_event) / len(per_event)
        vx, vy = mx2 - mx * mx, my2 - my * my
        if vx <= 1e-12 or vy <= 1e-12:
            continue
        raw = min(max((mxy - mx * my) / math.sqrt(vx * vy),
                      -max_abs), max_abs)
        weight = (len(per_event) - 3.0) / (
            len(per_event) - 3.0 + max(float(shrink_k), 0.0))
        corr = math.tanh(weight * math.atanh(raw))
        correlations[key] = {
            "corr": corr, "raw_corr": raw, "n_events": len(per_event),
            "weight": weight, "relation": key[-1],
        }
    return {
        "correlations": correlations, "events": len({
            p["event_id"] for p in picks}),
        "eligible_picks": len(picks), "production_safe": False,
        "source": "pregame settled picks + unique player/team game-log context",
    }


def _joint_probs(p1, p2, rho):
    scale = math.sqrt(p1 * (1-p1) * p2 * (1-p2))
    independent = p1 * p2
    lower = (max(0.0, p1 + p2 - 1.0) - independent) / scale
    upper = (min(p1, p2) - independent) / scale
    used = min(max(rho, lower), upper)
    p11 = independent + used * scale
    return (1-p1-p2+p11, p2-p11, p1-p11, p11)


def _pair_gain(a, b, rho):
    independent = ((1-a["p"])*(1-b["p"]), (1-a["p"])*b["p"],
                   a["p"]*(1-b["p"]), a["p"]*b["p"])
    dependent = _joint_probs(a["p"], b["p"], rho)
    outcome = int(a["y"]) * 2 + int(b["y"])
    ll_gain = math.log(max(1e-12, dependent[outcome])) - math.log(
        max(1e-12, independent[outcome]))
    actual = [0.0, 0.0, 0.0, 0.0]
    actual[outcome] = 1.0
    brier_i = sum((p-y)**2 for p, y in zip(independent, actual))
    brier_d = sum((p-y)**2 for p, y in zip(dependent, actual))
    return ll_gain, brier_i - brier_d


def _bootstrap(values, seed, draws):
    if len(values) < 2:
        return None
    rng = np.random.default_rng(seed)
    sample = np.asarray(values, dtype=float)
    means = np.mean(rng.choice(sample, size=(draws, len(sample)), replace=True), axis=1)
    return [float(np.quantile(means, 0.025)),
            float(np.quantile(means, 0.975))]


def evaluate_relation_joint_folds(rows, folds, min_train_events=30,
                                  shrink_k=40.0, bootstrap_draws=2000):
    """Compare relation-aware and generic market-pair correlations on identical picks."""
    reports = []
    for index, fold in enumerate(folds or ()):
        train_end = _dt(fold.get("train_end"))
        test_end = _dt(fold.get("test_end"))
        if train_end is None or test_end is None or test_end <= train_end:
            raise ValueError("each fold requires train_end < test_end")
        train_rows = []
        for row in rows or ():
            if not isinstance(row, dict):
                continue
            start, graded = _dt(row.get("commence_time")), _dt(row.get("graded_at"))
            if start is not None and graded is not None and start < train_end and graded < train_end:
                if not _non_player_market(row.get("market")):
                    train_rows.append(row)
        relation_fit = fit_relation_correlations(
            train_rows, train_end.isoformat(), min_events=min_train_events,
            shrink_k=shrink_k)
        generic_fit = sim_dependence.fit_pick_outcome_dependence(
            train_rows, train_end.isoformat(), min_events=min_train_events,
            shrink_k=shrink_k)
        test_picks = _canonical_picks(
            rows, start_inclusive=train_end, end_exclusive=test_end)
        event_scores = {"relation": {}, "generic": {}}
        pair_count = 0
        for (sport, event), a, b, relation in _pick_pairs(test_picks):
            relation_key = (sport, a["market"], a["side"],
                            b["market"], b["side"], relation)
            rel = relation_fit["correlations"].get(relation_key)
            ka = sport + "|" + a["market"] + "|" + a["side"]
            kb = sport + "|" + b["market"] + "|" + b["side"]
            generic = generic_fit["correlations"].get(tuple(sorted((ka, kb))))
            if not rel or not generic:
                continue
            pair_count += 1
            for model, rho in (("relation", rel["corr"]),
                               ("generic", generic["corr"])):
                ll, br = _pair_gain(a, b, rho)
                event_scores[model].setdefault(event, []).append((ll, br))
        model_reports = {}
        for model, grouped in event_scores.items():
            ll_games = [sum(x[0] for x in vals) / len(vals)
                        for vals in grouped.values() if vals]
            br_games = [sum(x[1] for x in vals) / len(vals)
                        for vals in grouped.values() if vals]
            model_reports[model] = {
                "test_games_scored": len(ll_games),
                "mean_game_logloss_gain": sum(ll_games) / len(ll_games) if ll_games else None,
                "mean_game_brier_gain": sum(br_games) / len(br_games) if br_games else None,
                "game_block_logloss_gain_95ci": _bootstrap(
                    ll_games, 2027 + index, bootstrap_draws),
                "game_block_brier_gain_95ci": _bootstrap(
                    br_games, 2028 + index, bootstrap_draws),
            }
        reports.append({
            "train_end": train_end.isoformat(), "test_end": test_end.isoformat(),
            "train_games": relation_fit["events"],
            "fitted_relation_pairs": len(relation_fit["correlations"]),
            "test_games_scored": min(
                model_reports["relation"]["test_games_scored"],
                model_reports["generic"]["test_games_scored"]),
            "eligible_pick_pairs": pair_count,
            "models": model_reports,
        })
    if not reports:
        raise ValueError("at least one fold is required")
    return {
        "folds": reports, "production_safe": False,
        "interpretation": "shadow-only relation-aware two-pick dependence challenger",
        "limitations": [
            "requires a unique player/team context match from historical game logs",
            "same-player, same-team, and opponent classes only; unmatched pairs are omitted",
            "two-pick scoring only; higher-order SGP combinations are not evaluated",
            "marginals are held fixed; no market-price, vig, ROI, or calibration promotion test",
        ],
    }
