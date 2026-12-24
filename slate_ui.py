"""Pure filtering and sorting helpers for the nightly game slate.

This module intentionally has no Streamlit, network, or database dependencies.
"""
from __future__ import annotations


FILTERS = ("All", "PLAY", "HIGH", "Unpulled")
SORTS = ("Start time", "Most PLAYs", "Most props")


def filter_games(games, statuses, query="", show="All", sort="Start time"):
    """Return visible games using precomputed status counts.

    statuses is keyed by game id and contains plays/high/pending/props/pulled.
    Unknown status values are treated as unpulled only when pulled is false.
    """
    rows = [g for g in games or [] if isinstance(g, dict) and g.get("id")]
    statuses = statuses if isinstance(statuses, dict) else {}
    needle = " ".join(str(query or "").casefold().split())
    selected = []
    for game in rows:
        game_id = str(game.get("id"))
        stat = statuses.get(game_id)
        stat = stat if isinstance(stat, dict) else {}
        if needle:
            names = " ".join((str(game.get("away_team") or ""),
                              str(game.get("home_team") or ""))).casefold()
            if needle not in names:
                continue
        plays = max(0, int(stat.get("plays") or 0))
        high = max(0, int(stat.get("high") or 0))
        props = max(0, int(stat.get("props") or 0))
        pulled = bool(stat.get("pulled"))
        if show == "PLAY" and not plays:
            continue
        if show == "HIGH" and not high:
            continue
        if show == "Unpulled" and pulled:
            continue
        selected.append((game, stat, plays, high, props))
    if sort == "Most PLAYs":
        selected.sort(key=lambda x: (-x[2], -x[4], str(x[0].get("commence_time") or "")))
    elif sort == "Most props":
        selected.sort(key=lambda x: (-x[4], -x[2], str(x[0].get("commence_time") or "")))
    else:
        selected.sort(key=lambda x: str(x[0].get("commence_time") or ""))
    return selected
