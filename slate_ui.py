"""Pure filtering and sorting helpers for the nightly game slate.

This module intentionally has no Streamlit, network, or database dependencies.
"""
from __future__ import annotations

FILTERS = ("All", "PLAY", "HIGH", "Unpulled")
SORTS = ("Start time", "Most PLAYs", "Most props")
PICK_SORTS = ("Engine order", "Highest hit chance", "Best EV", "Biggest edge")


def _number(value):
    try:
        number = float(value)
        return number if number == number and abs(number) != float("inf") else None
    except (TypeError, ValueError, OverflowError):
        return None


def sort_props(rows, mode="Engine order"):
    """Presentation-only sort of already-ranked props; never changes engine rank.

    Missing/malformed metrics sort last. Python's stable sort preserves the
    engine's original order for ties and for the default Engine order view.
    """
    items = list(rows or [])
    fields = {
        "Highest hit chance": "prob",
        "Best EV": "ev",
        "Biggest edge": "edge_pp",
    }
    field = fields.get(mode)
    if not field:
        return items
    return sorted(
        items,
        key=lambda row: (
            _number(row.get(field)) is not None,
            _number(row.get(field)) if _number(row.get(field)) is not None else 0,
        ),
        reverse=True,
    )


def filter_counts(games, statuses):
    """Counts of games represented by each quick filter, not prop totals."""
    rows = [g for g in games or [] if isinstance(g, dict) and g.get("id")]
    statuses = statuses if isinstance(statuses, dict) else {}
    counts = {"All": len(rows), "PLAY": 0, "HIGH": 0, "Unpulled": 0}
    for game in rows:
        stat = statuses.get(str(game.get("id")))
        stat = stat if isinstance(stat, dict) else {}
        counts["PLAY"] += int(_count(stat.get("plays")) > 0)
        counts["HIGH"] += int(_count(stat.get("high")) > 0)
        counts["Unpulled"] += int(not bool(stat.get("pulled")))
    return counts


def _count(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def filter_games(games, statuses, query="", show="All", sort="Start time"):
    """Return visible games using precomputed status counts.

    statuses is keyed by game id and contains plays/high/pending/props/pulled.
    """
    rows = [g for g in games or [] if isinstance(g, dict) and g.get("id")]
    statuses = statuses if isinstance(statuses, dict) else {}
    needle = " ".join(str(query or "").casefold().split())
    selected = []
    for game in rows:
        stat = statuses.get(str(game.get("id")))
        stat = stat if isinstance(stat, dict) else {}
        if needle:
            names = " ".join((str(game.get("away_team") or ""),
                              str(game.get("home_team") or ""))).casefold()
            if needle not in names:
                continue
        plays, high, props = (_count(stat.get(k)) for k in ("plays", "high", "props"))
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
