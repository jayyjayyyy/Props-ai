"""Role-shift detection from already stored player game logs.

This is a research/display layer only. It detects sustained changes in repeatable
opportunity (minutes, ice time, attempts, carries, targets, plate appearances),
not scoring streaks. It never returns a probability or changes a live projection.
"""
import math
import statistics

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
