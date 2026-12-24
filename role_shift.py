"""Role-shift detection from already stored player game logs.

This is a research/display layer only. It detects sustained changes in repeatable
opportunity (minutes, ice time, attempts, carries, targets, plate appearances),
not scoring streaks. It never returns a probability or changes a live projection.
"""
import math
import statistics
from datetime import datetime, timezone

from names import player_key


# (label, aliases, minimum absolute change, minimum relative change)
_METRICS = {
    "NBA": (
        ("Minutes", ("minutes",), 2.5, 0.12),
        ("Field-goal attempts", ("fieldGoalsAttempted", "fieldGoalAttempts", "fga"), 2.0, 0.20),
        ("Free-throw attempts", ("freeThrowsAttempted", "freeThrowAttempts", "fta"), 1.5, 0.25),
        ("Three-point attempts", ("threePointFieldGoalsAttempted", "threePointFieldGoalAttempts", "threePointFieldGoalsMadeAttempted"), 1.5, 0.25),
    ),
    "NCAAB": (
        ("Minutes", ("minutes",), 2.5, 0.12),
        ("Field-goal attempts", ("fieldGoalsAttempted", "fieldGoalAttempts", "fga"), 2.0, 0.20),
        ("Free-throw attempts", ("freeThrowsAttempted", "freeThrowAttempts", "fta"), 1.5, 0.25),
    ),
    "NFL": (
        ("Carries", ("rushingAttempts", "rushAttempts", "carries"), 2.0, 0.25),
        ("Targets", ("targets", "receivingTargets", "targetCount"), 2.0, 0.25),
        ("Pass attempts", ("passingAttempts", "passAttempts"), 3.0, 0.20),
    ),
    "NCAAF": (
        ("Carries", ("rushingAttempts", "rushAttempts", "carries"), 2.0, 0.25),
        ("Targets", ("targets", "receivingTargets", "targetCount"), 2.0, 0.25),
        ("Pass attempts", ("passingAttempts", "passAttempts"), 3.0, 0.20),
    ),
    "NHL": (
        ("Time on ice", ("timeOnIcePerGame", "timeOnIce"), 1.5, 0.12),
        ("Shots on goal", ("shotsOnGoal", "shots"), 1.0, 0.25),
        ("Power-play ice time", ("powerPlayTimeOnIce", "powerPlayTimeOnIcePerGame"), 0.75, 0.25),
    ),
    "MLB": (
        ("Plate appearances", ("plateAppearances",), 1.0, 0.20),
        ("At-bats", ("atBats",), 1.0, 0.20),
        ("Batters faced", ("battersFaced",), 2.0, 0.15),
    ),
}

# Keep opportunity features market-relevant: a receiver's target increase
# should not be cancelled by fewer carries when evaluating receiving yards.
_MARKET_METRICS = {
    "NBA": {
        "Points": ("Minutes", "Field-goal attempts", "Free-throw attempts",
                   "Three-point attempts"),
        "3PM": ("Minutes", "Three-point attempts"),
        "Pts+Reb+Ast": ("Minutes", "Field-goal attempts",
                        "Free-throw attempts"),
        "Pts+Reb": ("Minutes", "Field-goal attempts"),
        "Pts+Ast": ("Minutes", "Field-goal attempts"),
        "Reb+Ast": ("Minutes",),
        "Rebounds": ("Minutes",), "Assists": ("Minutes",),
        "Blocks": ("Minutes",), "Steals": ("Minutes",),
        "Turnovers": ("Minutes", "Field-goal attempts"),
    },
    "NCAAB": {
        "Points": ("Minutes", "Field-goal attempts", "Free-throw attempts"),
        "3PM": ("Minutes", "Field-goal attempts"),
        "Rebounds": ("Minutes",), "Assists": ("Minutes",),
    },
    "NFL": {
        "Pass Yds": ("Pass attempts",), "Pass TDs": ("Pass attempts",),
        "Completions": ("Pass attempts",),
        "Rush Yds": ("Carries",),
        "Rec Yds": ("Targets",), "Receptions": ("Targets",),
        "Rush+Rec Yds": ("Carries", "Targets"),
        "Anytime TD": ("Carries", "Targets"),
    },
    "NCAAF": {
        "Pass Yds": ("Pass attempts",), "Rush Yds": ("Carries",),
        "Rec Yds": ("Targets",),
    },
    "NHL": {
        "Shots on Goal": ("Time on ice", "Shots on goal"),
        "Points": ("Time on ice", "Shots on goal"),
        "Assists": ("Time on ice", "Shots on goal"),
        "Goals": ("Time on ice", "Shots on goal"),
        "Blocked Shots": ("Time on ice",), "Saves": ("Time on ice",),
    },
    "MLB": {
        "Hits": ("Plate appearances", "At-bats"),
        "Total Bases": ("Plate appearances", "At-bats"),
        "Strikeouts": ("Batters faced",),
    },
}



def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        if ":" in value:
            bits = value.split(":")
            if len(bits) == 2:
                try:
                    value = float(bits[0]) + float(bits[1]) / 60.0
                except (TypeError, ValueError):
                    return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) and out >= 0 else None


def _metric(stats, aliases):
    if not isinstance(stats, dict):
        return None
    for key in aliases:
        if key in stats:
            value = _number(stats.get(key))
            if value is not None:
                return value
    return None


def _event_key(row):
    return str(row.get("espn_event_id") or row.get("event_id") or "")


def analyze(rows, league, *, recent_games=3, baseline_games=8,
            min_total_games=6, min_baseline_games=3):
    """Return auditable role-change candidates from newest-first or unordered log rows.

    A signal requires at least 3 recent and 3 prior games, plus both an absolute
    and relative change threshold. Recent box-score output is not itself treated
    as a role change. Only opportunity proxies listed for that league are used.
    """
    league = str(league or "").upper()
    metrics = _METRICS.get(league)
    if not metrics:
        return []
    grouped = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("player_name") or row.get("name") or "").strip()
        key = str(row.get("player_key") or player_key(name) or "").strip()
        stats = row.get("stats")
        if not key or not name or not isinstance(stats, dict):
            continue
        if row.get("played") is False or row.get("did_not_play") is True:
            continue
        event = _event_key(row)
        date = str(row.get("game_date") or row.get("date") or "")
        bucket = grouped.setdefault(key, {"name": name, "games": [], "events": set()})
        if event and event in bucket["events"]:
            continue
        if event:
            bucket["events"].add(event)
        bucket["games"].append({"date": date, "stats": stats})

    out = []
    for key, player in grouped.items():
        games = sorted(player["games"], key=lambda g: g["date"], reverse=True)
        if len(games) < max(min_total_games, recent_games + min_baseline_games):
            continue
        signals = []
        for label, aliases, min_abs, min_pct in metrics:
            values = [_metric(g["stats"], aliases) for g in games]
            values = [v for v in values if v is not None]
            if len(values) < max(min_total_games, recent_games + min_baseline_games):
                continue
            recent = values[:recent_games]
            baseline = values[recent_games:recent_games + baseline_games]
            if len(recent) < recent_games or len(baseline) < min_baseline_games:
                continue
            recent_avg = statistics.fmean(recent)
            baseline_avg = statistics.fmean(baseline)
            if baseline_avg <= 0:
                continue
            delta = recent_avg - baseline_avg
            change_pct = delta / baseline_avg
            if abs(delta) < min_abs or abs(change_pct) < min_pct:
                continue
            # Require the majority of recent games to show a meaningful move,
            # not merely sit a fraction above/below the baseline after one spike.
            aligned_margin = max(min_abs * 0.35, baseline_avg * min_pct * 0.35)
            aligned = sum(
                v >= baseline_avg + aligned_margin if delta > 0
                else v <= baseline_avg - aligned_margin
                for v in recent)
            if aligned < 2:
                continue
            signals.append({
                "metric": label, "recent_avg": round(recent_avg, 2),
                "baseline_avg": round(baseline_avg, 2),
                "delta": round(delta, 2), "change_pct": round(change_pct * 100, 1),
                "recent_n": len(recent), "baseline_n": len(baseline),
                "aligned_recent": aligned,
                "direction": "up" if delta > 0 else "down",
            })
        if not signals:
            continue
        signals.sort(key=lambda x: abs(x["change_pct"]), reverse=True)
        directions = {x["direction"] for x in signals}
        direction = "mixed" if len(directions) > 1 else next(iter(directions))
        out.append({
            "player_key": key, "player": player["name"], "league": league,
            "direction": direction, "signals": signals,
            "games_seen": len(games),
            "sample_label": "Developing evidence" if max(x["baseline_n"] for x in signals) >= 5
                            else "Early signal",
            "latest_game": games[0]["date"],
        })
    out.sort(key=lambda x: (x["direction"] == "mixed",
                            -max(abs(s["change_pct"]) for s in x["signals"]),
                            x["player"].lower()))
    return out



# One compact per-league / slate-date feature index. model._dvp_rows already
# owns the six-hour database cache; this layer only avoids re-analyzing those
# same rows once for every prop on the board.
_FEATURE_CACHE = {}


def _utc_date(value):
    """Calendar date in UTC; naive stored timestamps are treated as UTC."""
    try:
        raw = str(value)
        # Date-only rows cannot prove when the game finished relative to tip.
        if len(raw) <= 10:
            return None
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        else:
            parsed = parsed.astimezone(timezone.utc)
        return parsed.date().isoformat()
    except (TypeError, ValueError):
        return None


def feature_for_pick(rows, league, selection, commence_time, market=None):
    """Point-in-time, market-specific role snapshot for one player prop.

    Only timestamped games whose UTC calendar date is strictly before the
    target event's UTC date are eligible. Same-day and date-only logs are
    excluded because they cannot prove final-before-tip ordering.
    """
    league = str(league or "").upper()
    if league not in _METRICS or not isinstance(rows, list) or not rows:
        return None
    target_date = _utc_date(commence_time)
    key = player_key(selection or "")
    if not target_date or not key:
        return None

    relevant = _MARKET_METRICS.get(league, {}).get(str(market or ""))
    cache_key = (id(rows), league, target_date)
    cached = _FEATURE_CACHE.get(cache_key)
    base_index = None
    if cached is not None and cached[0] is rows[0] and cached[1] == len(rows):
        base_index = cached[2]
        _FEATURE_CACHE.pop(cache_key, None)
        _FEATURE_CACHE[cache_key] = cached
    elif cached is not None:
        # CPython may reuse a list id after a prior board is released. The
        # first-row identity token prevents stale cross-slate feature reuse.
        _FEATURE_CACHE.pop(cache_key, None)
    if base_index is None:
        eligible_rows = []
        events, latest, metric_coverage = {}, {}, {}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("stats"), dict):
                continue
            if row.get("played") is False or row.get("did_not_play") is True:
                continue
            game_date = _utc_date(row.get("game_date") or row.get("date"))
            if not game_date or game_date >= target_date:
                continue
            name = str(row.get("player_name") or row.get("name") or "").strip()
            pkey = str(row.get("player_key") or player_key(name) or "").strip()
            if not pkey or not name:
                continue
            event = _event_key(row) or game_date
            seen = events.setdefault(pkey, set())
            if event in seen:
                continue
            seen.add(event)
            prepared = dict(row)
            prepared["game_date"] = game_date
            eligible_rows.append(prepared)
            latest[pkey] = max(latest.get(pkey, ""), game_date)
            covered = metric_coverage.setdefault(pkey, {})
            for label, aliases, _abs, _pct in _METRICS[league]:
                if _metric(row["stats"], aliases) is not None:
                    covered[label] = covered.get(label, 0) + 1
        detected = {item["player_key"]: item for item in analyze(
            eligible_rows, league)}
        base_index = {}
        for pkey, seen in events.items():
            n = len(seen)
            covered = metric_coverage.get(pkey, {})
            if n < 6 or max(covered.values() or [0]) < 6:
                continue
            signal = detected.get(pkey)
            base_index[pkey] = {
                "games_seen": n, "feature_cutoff": latest.get(pkey),
                "coverage": covered,
                "signals": ([{"metric": x["metric"],
                              "direction": x["direction"],
                              "change_pct": x["change_pct"]}
                             for x in signal["signals"]] if signal else []),
            }
        _FEATURE_CACHE[cache_key] = (rows[0], len(rows), base_index)
        while len(_FEATURE_CACHE) > 4:
            _FEATURE_CACHE.pop(next(iter(_FEATURE_CACHE)))

    base = base_index.get(key)
    if not base:
        return None
    covered = base.get("coverage") or {}
    coverage_values = ([covered.get(label, 0) for label in relevant]
                       if relevant else list(covered.values()))
    if max(coverage_values or [0]) < 6:
        return None
    signals = [x for x in base.get("signals", [])
               if not relevant or x["metric"] in relevant]
    directions = {x["direction"] for x in signals}
    direction = ("mixed" if len(directions) > 1 else
                 next(iter(directions)) if directions else "none")
    return {
        "v": 1, "eligible": True, "direction": direction,
        "strength_pct": (max(abs(x["change_pct"]) for x in signals)
                         if signals else 0.0),
        "games_seen": base["games_seen"],
        "feature_cutoff": base["feature_cutoff"],
    }
