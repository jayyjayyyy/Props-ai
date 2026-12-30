"""Re-price a game when injury news breaks (Dec 25 2026).

The live monitor (jobs/live.py, every 10 minutes, no credits) reads ESPN's injury reports from
6 hours before tip. When a player is newly ruled OUT and he matters, meaning he is a starter-level
player on tonight's board or he touches your bets or tonight's picks, it queues his game here and
starts the odds pull (pull-odds.yml) at once. The pull treats a queued game's board as due when
the board is older than the news, so his teammates are re-priced and re-simmed without him within
about 10 minutes instead of at the next 6-hour or 45-minute pull. New plays push as usual.

Spending: one board pull per queued game (about 10-12 credits for NBA), at most MAX_PER_DAY
games a day, and every pull still goes through the pull job's credit floor and pacing.
"""
from datetime import datetime, timedelta, timezone

STATE_KEY = "news_repull_v1"
MAX_PER_DAY = 10          # games re-pulled on news per (Eastern) day: ~120 credits at most
KEEP_H = 8                # forget queued news this long after it broke

# Starter-level lines: books post these only for players who carry real minutes or volume, so
# losing one of them moves his teammates' numbers. Any listed market at or above the line counts.
STARTER_LINES = {
    "NBA": {"Points": 12.5, "Pts+Reb+Ast": 20.5, "Rebounds": 6.5, "Assists": 4.5},
    "NHL": {"Shots on Goal": 2.5, "Points": 0.5, "Saves": 20.5},
    "NFL": {"Pass Yds": 150.5, "Rush Yds": 40.5, "Rec Yds": 40.5, "Receptions": 3.5},
    "MLB": {"Hits": 0.5, "Total Bases": 1.5, "Strikeouts": 3.5},
    "NCAAB": {"Points": 12.5},
    "NCAAF": {"Pass Yds": 150.5, "Rush Yds": 50.5, "Rec Yds": 40.5},
}


def _pkey(x):
    import core
    return core.pkey(x or "")


def is_starter(sport, player, rows):
    """True when tonight's board has this player at a starter-level line."""
    want = _pkey(player)
    lines = STARTER_LINES.get(sport, {})
    for r in rows or []:
        if not isinstance(r, dict) or _pkey(r.get("selection")) != want:
            continue
        need = lines.get(r.get("market"))
        try:
            pt = float(r.get("point"))
        except (TypeError, ValueError):
            continue
        if need is not None and pt >= need:
            return True
    return False


def _day(now):
    from zoneinfo import ZoneInfo
    return now.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def clean_state(raw, now):
    """Stored state -> {"day": str, "count": int, "games": {eid: {...}}}, expired news dropped."""
    st = raw if isinstance(raw, dict) else {}
    games = st.get("games") if isinstance(st.get("games"), dict) else {}
    keep = {}
    for eid, g in games.items():
        if not isinstance(g, dict):
            continue
        try:
            at = datetime.fromisoformat(str(g.get("at")))
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if timedelta(0) <= now - at <= timedelta(hours=KEEP_H):
            keep[str(eid)] = {**g, "at": at.isoformat()}
    day = _day(now)
    count = st.get("count") if st.get("day") == day and isinstance(st.get("count"), int) else 0
    return {"day": day, "count": max(0, count), "games": keep}


def enqueue(state, items, now, max_per_day=MAX_PER_DAY):
    """Add news to the queue. items: [(sport, event_id, player, reason)]. One entry per game; a
    game already queued only gains the player (and a newer time, so a second scratch re-pulls
    again). Returns (state, added event ids)."""
    st = clean_state(state, now)
    added = []
    for sport, eid, player, reason in items:
        eid = str(eid)
        g = st["games"].get(eid)
        if g is None:
            if st["count"] >= max_per_day:
                continue
            st["count"] += 1
            g = {"sport": sport, "players": []}
        if player not in g["players"]:
            g["players"] = (g["players"] + [player])[-6:]
        g["at"], g["reason"] = now.isoformat(), reason
        st["games"][eid] = g
        if eid not in added:
            added.append(eid)
    return st, added


def news_minutes(state, now):
    """{event_id: minutes since its newest news} for the pull's due check."""
    st = clean_state(state, now)
    return {eid: (now - datetime.fromisoformat(g["at"])).total_seconds() / 60
            for eid, g in st["games"].items()}


def due(event_id, age_min, mins_to_start, news):
    """A queued game's board is due when it was pulled before the news broke and tip is ahead."""
    m = (news or {}).get(str(event_id))
    return m is not None and age_min is not None and mins_to_start > 0 and age_min > m + 1


def dispatch_pull(token=None, repo=None, ref="main", post=None, workflow="pull-odds.yml"):
    """Start a workflow, the odds pull unless told otherwise, now (GitHub workflow_dispatch). True if GitHub took it."""
    import os
    token = token or os.environ.get("GH_DISPATCH_TOKEN")
    repo = repo or os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return False
    if post is None:
        import requests
        post = requests.post
    try:
        r = post(f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches",
                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                 json={"ref": ref}, timeout=20)
        return getattr(r, "status_code", 0) == 204
    except Exception:
        return False
