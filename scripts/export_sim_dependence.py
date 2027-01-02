"""Read-only exporter for the shadow game-dependence experiment.

Loads already-graded pregame boards and player-game logs from Supabase,
rehydrates compressed board rows, and joins by league/date/player key. It
never writes to Supabase and never touches live simulation probabilities.
"""
import argparse
import json
import math
from datetime import datetime, timedelta, timezone


def _dt(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
                else parsed.astimezone(timezone.utc))
    except (TypeError, ValueError):
        return None


def _num(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def to_residual_rows(boards, logs_by_day, stat_value_fn, player_key_fn):
    """Join unpacked board snapshots to same-day actual player logs.

    Only rows with a saved pregame model mean and a unique played player-log
    match are emitted. Ambiguous names, missing actuals, and missing sides are
    omitted instead of guessed.
    """
    out = []
    for board in boards or ():
        if not isinstance(board, dict):
            continue
        sport = str(board.get("sport") or "").upper()
        start = _dt(board.get("commence_time"))
        if not sport or start is None:
            continue
        day = start.date().isoformat()
        logs = logs_by_day.get((sport, day), ())
        by_player = {}
        ambiguous = set()
        for log in logs:
            if not isinstance(log, dict) or not log.get("played"):
                continue
            key = str(log.get("player_key") or player_key_fn(log.get("player_name")) or "")
            if not key:
                continue
            if key in by_player:
                ambiguous.add(key)
            else:
                by_player[key] = log
        for key in ambiguous:
            by_player.pop(key, None)

        board_time = board.get("pulled_at")
        event_id = str(board.get("event_id") or "")
        for row in board.get("rows") or ():
            if not isinstance(row, dict):
                continue
            market = str(row.get("market") or "").strip()
            selection = str(row.get("selection") or "").strip()
            model = row.get("model") if isinstance(row.get("model"), dict) else {}
            mean = _num(row.get("proj") if row.get("proj") is not None
                        else model.get("proj"))
            if not market or not selection or mean is None:
                continue
            player_key = player_key_fn(selection)
            log = by_player.get(str(player_key or ""))
            if not log:
                continue
            actual = _num(stat_value_fn(log.get("stats") or {}, market))
            side = str(log.get("home_away") or "").strip().lower()
            if actual is None or side not in ("home", "away"):
                continue
            fetched = _dt(log.get("fetched_at"))
            predicted_at = row.get("_board_pulled_at") or board_time
            if fetched is None or not predicted_at:
                continue
            out.append({
                "event_id": event_id,
                "player_id": str(log.get("player_id") or ""),
                "market": market,
                "team_side": side,
                "predicted_at": predicted_at,
                "event_start": start.isoformat(),
                "predicted_mean": mean,
                "actual": actual,
                "graded_at": fetched.isoformat(),
            })
    return out


def enrich_pick_rows_with_player_context(outcomes, logs_by_day, player_key_fn):
    """Attach player/team IDs only when the same-day played-log match is unique."""
    enriched = []
    counts = {"matched": 0, "missing": 0, "ambiguous": 0}
    player_lookup = {}
    for day_key, logs in (logs_by_day or {}).items():
        by_key = {}
        for log in logs or ():
            if not isinstance(log, dict) or not log.get("played"):
                continue
            log_key = str(log.get("player_key") or player_key_fn(log.get("player_name")) or "")
            if log_key:
                by_key.setdefault(log_key, []).append(log)
        player_lookup[day_key] = by_key
    for row in outcomes or ():
        if not isinstance(row, dict):
            continue
        item = dict(row)
        sport = str(row.get("sport") or "").upper()
        start = _dt(row.get("commence_time"))
        key = player_key_fn(row.get("selection"))
        if not sport or start is None or not key:
            counts["missing"] += 1
            enriched.append(item)
            continue
        matches = player_lookup.get(
            (sport, start.date().isoformat()), {}).get(str(key), [])
        if len(matches) == 1:
            log = matches[0]
            item["player_id"] = str(log.get("player_id") or "")
            item["team_id"] = str(log.get("team_id") or "")
            item["opponent_id"] = str(log.get("opponent_id") or "")
            if item["player_id"] and item["team_id"]:
                counts["matched"] += 1
            else:
                counts["missing"] += 1
        elif len(matches) > 1:
            counts["ambiguous"] += 1
        else:
            counts["missing"] += 1
        enriched.append(item)
    return enriched, counts


def load_from_supabase(cutoff):
    """Load completed board snapshots and same-day actual logs, read-only."""
    import core
    from names import player_key
    from board_pack import unpack_board_rows

    if not getattr(core, "SB_ON", False):
        raise RuntimeError("Supabase is not configured in this environment")
    boards = core._paged("props_board", {
        "select": "event_id,sport,commence_time,pulled_at,graded_at",
        "graded_at": "not.is.null",
        "rows": "not.is.null",
        "commence_time": f"lt.{cutoff}",
        "order": "commence_time.asc",
    }, cap=5000, strict=True)
    loaded = []
    for board in boards:
        if not isinstance(board, dict) or not board.get("event_id"):
            continue
        got = core.sb("GET", "props_board", params={
            "select": "rows", "event_id": f"eq.{board['event_id']}", "limit": "1"})
        if not isinstance(got, list) or not got or not isinstance(got[0], dict):
            continue
        board["rows"] = unpack_board_rows(got[0].get("rows"))
        loaded.append(board)

    outcomes = core._paged("props_outcomes", {
        "select": "sport,event_id,selection,market,side,point,prob,market_prob,result,board_pulled_at,commence_time,graded_at",
        "result": "in.(win,loss)",
        "prob": "not.is.null",
        "event_id": "not.is.null",
        "selection": "not.is.null",
        "board_pulled_at": "not.is.null",
        "graded_at": "not.is.null",
        "commence_time": f"lt.{cutoff}",
    }, cap=150000, strict=True)
    days_set = {(str(b.get("sport") or "").upper(),
                 _dt(b.get("commence_time")).date().isoformat())
                for b in loaded if _dt(b.get("commence_time"))}
    days_set.update((str(row.get("sport") or "").upper(),
                     _dt(row.get("commence_time")).date().isoformat())
                    for row in outcomes if isinstance(row, dict)
                    and _dt(row.get("commence_time")))
    days = sorted(days_set)
    logs_by_day = {}
    for sport, day in days:
        start = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        logs_by_day[(sport, day)] = core._paged("props_player_game_logs", {
            "select": "league,game_date,player_id,player_name,player_key,team_id,opponent_id,home_away,played,stats,fetched_at",
            "league": f"eq.{sport}",
            "and": f"(game_date.gte.{start.isoformat()},game_date.lt.{end.isoformat()})",
            "order": "game_date.asc",
        }, cap=10000, strict=True)
    rows = to_residual_rows(loaded, logs_by_day, core.stat_value, player_key)
    outcomes, relation_context = enrich_pick_rows_with_player_context(
        outcomes, logs_by_day, player_key)
    return rows, outcomes, {"boards": len(loaded), "date_league_pairs": len(days),
                            "player_log_rows": sum(len(v) for v in logs_by_day.values()),
                            "eligible_outcome_rows": len(outcomes),
                            "relation_context": relation_context}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", default=datetime.now(timezone.utc).isoformat(),
                        help="train only on events strictly before this ISO timestamp")
    parser.add_argument("--min-events", type=int, default=30)
    parser.add_argument("--output", help="optional JSON file for the shadow report")
    args = parser.parse_args(argv)
    cutoff = _dt(args.cutoff)
    if cutoff is None:
        parser.error("--cutoff must be a valid ISO timestamp")
    import sim_dependence

    rows, outcomes, source_counts = load_from_supabase(cutoff.isoformat())
    stat_report = sim_dependence.fit_event_dependence(
        rows, cutoff.isoformat(), min_events=args.min_events)
    pick_report = sim_dependence.fit_pick_outcome_dependence(
        outcomes, cutoff.isoformat(), min_events=args.min_events)
    pick_pairs = []
    for (a, b), fit in sorted(pick_report["correlations"].items()):
        pick_pairs.append({"column_a": a, "column_b": b, **fit})
    stat_pairs = []
    for (a, b), fit in sorted(stat_report["correlations"].items()):
        stat_pairs.append({"column_a": a, "column_b": b, **fit})
    result = {
        "cutoff": cutoff.isoformat(),
        "source_counts": source_counts,
        "pick_outcome_residuals": {
            "rows_seen": len(outcomes),
            "events": pick_report["events"],
            "eligible_player_groups": pick_report["eligible_player_groups"],
            "skipped": pick_report["skipped"],
            "interpretation": pick_report["interpretation"],
            "correlations": pick_pairs,
        },
        "raw_stat_residuals": {
            "rows_seen": len(rows),
            "events": stat_report["events"],
            "eligible_player_rows": stat_report["eligible_player_rows"],
            "skipped": stat_report["skipped"],
            "correlations": stat_pairs,
        },
        "production_safe": False,
    }
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(rendered + "\\n")
    print(rendered)


if __name__ == "__main__":
    main()
