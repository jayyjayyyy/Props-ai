#!/usr/bin/env python3
"""Background alert worker: free exchange polls + pre-tip Odds API bursts.

    python3 scripts/alert_worker.py

Environment (all optional except keys you already use):
    ALERT_WINDOW_START_MIN   default 90  (start Odds API burst this many minutes before tip)
    ALERT_WINDOW_END_MIN     default 60
    ALERT_POLL_SEC           default 20  (free Kalshi / Polymarket loop)
    ALERT_COOLDOWN_SEC       default 1800
    ALERT_SPORTS             default NBA,NHL,NFL,MLB
    NTFY_TOPIC               reused from the rest of the app
    ODDS_API_KEY             only used inside the burst window
    DEMO=1                   labeled sample rows, no Odds API calls
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import alert_engine  # noqa: E402
import live_pbp  # noqa: E402


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


def _sports():
    raw = os.environ.get("ALERT_SPORTS", "NBA,NHL,NFL,MLB")
    return [s.strip().upper() for s in raw.split(",") if s.strip()]


def load_games_and_rows():
    demo = str(os.environ.get("DEMO", "")).strip().lower() in ("1", "true", "yes")
    games, rows = [], []
    try:
        import core
        sb_on = bool(getattr(core, "SB_ON", False))
    except Exception:
        core = None
        sb_on = False
    if sb_on and not demo and core is not None:
        for sport in _sports():
            try:
                boards = core.load_boards(sport, limit=20) or {}
            except Exception:
                boards = {}
            for eid, gv in boards.items():
                if not isinstance(gv, dict):
                    continue
                game = gv.get("game") if isinstance(gv.get("game"), dict) else {}
                games.append({
                    "event_id": eid,
                    "sport": sport,
                    "commence_time": game.get("commence_time") or gv.get("commence_time"),
                    "home_team": game.get("home_team"),
                    "away_team": game.get("away_team"),
                })
                for row in gv.get("rows") or []:
                    if isinstance(row, dict):
                        item = dict(row)
                        item.setdefault("sport", sport)
                        item.setdefault("event_id", eid)
                        rows.append(item)
        return games, rows, False
    import demo_board
    for row in demo_board.night_rows():
        item = dict(row)
        item["sample"] = True
        rows.append(item)
        games.append({
            "event_id": item.get("event_id"),
            "sport": item.get("sport"),
            "commence_time": None,
        })
    return games, rows, True


def poll_free_quotes():
    quotes = []
    for sport in _sports():
        try:
            quotes.extend(live_pbp.fetch_kalshi_game_quotes(sport) or [])
        except Exception:
            continue
    try:
        import polymarket_combos as pmc
        quotes.extend(pmc.fetch_markets() or [])
    except Exception:
        pass
    return quotes


def maybe_refresh_odds(games, start_min, end_min):
    """Call The Odds API only for games inside the burst window."""
    now = datetime.now(timezone.utc)
    due = alert_engine.games_in_burst_window(games, now, start_min, end_min)
    if not due:
        return []
    if str(os.environ.get("DEMO", "")).strip().lower() in ("1", "true", "yes"):
        return due
    if not os.environ.get("ODDS_API_KEY"):
        try:
            import core
            if not core.odds_key():
                return due
        except Exception:
            return due
    # Credits: one events list per sport is enough to know the window is live.
    # Full prop pulls stay with jobs/pull.py; this worker only flags that a
    # burst is allowed and re-reads saved boards after the scheduled pull.
    return due


def push_alerts(alerts):
    sent = 0
    try:
        import core
        notify = core.notify
    except Exception:
        notify = None
    for alert in alerts:
        packed = alert_engine.format_ntfy(alert)
        if notify and notify(packed["title"], packed["body"], tags=packed["tags"]):
            sent += 1
        else:
            print(f"[alert] {packed['title']}: {packed['body']}")
    return sent


def loop(once=False):
    start_min = _env_float("ALERT_WINDOW_START_MIN", alert_engine.DEFAULT_WINDOW_START_MIN)
    end_min = _env_float("ALERT_WINDOW_END_MIN", alert_engine.DEFAULT_WINDOW_END_MIN)
    poll_sec = max(5.0, _env_float("ALERT_POLL_SEC", 20))
    cooldown = _env_float("ALERT_COOLDOWN_SEC", alert_engine.DEFAULT_COOLDOWN_SEC)
    book = alert_engine.AlertBook(cooldown_sec=cooldown)
    while True:
        games, rows, sample = load_games_and_rows()
        poll_free_quotes()
        burst = maybe_refresh_odds(games, start_min, end_min)
        alerts = book.filter(alert_engine.detect_alerts(rows))
        if sample:
            for alert in alerts:
                alert["body"] = (alert.get("body") or "") + " · sample board"
        if burst:
            print(f"[burst] Odds API window open for {len(burst)} game(s)")
        push_alerts(alerts)
        if once:
            return {"games": len(games), "rows": len(rows), "alerts": len(alerts),
                    "burst": len(burst), "sample": sample}
        time.sleep(poll_sec)


def main(argv=None):
    argv = list(argv or sys.argv[1:])
    once = "--once" in argv
    result = loop(once=once)
    if once:
        print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
