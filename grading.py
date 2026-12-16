"""Grading edge cases: NHL shootouts and players who are on the box score but didn't play.

ESPN's NHL final score adds one goal for the shootout winner. Sportsbook game totals,
team totals, and puck lines are scored on regulation plus overtime only. The moneyline
uses the shootout winner. A player listed with didNotPlay, or with 0:00 of ice time /
minutes, is a void, not a zero.
"""


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def regulation_score(display, linescores):
    """Points that count for an NHL total or team total.

    Periods labeled shootout, and any period number 5 or higher, are dropped.
    If the displayed score is exactly one above the sum of the remaining periods,
    that extra goal is the shootout and is not counted. With no period scores,
    the displayed score is all we have.
    """
    display = _num(display)
    if display is None:
        return None
    nums = []
    for x in linescores or []:
        if isinstance(x, dict):
            per = x.get("period")
            if isinstance(per, str) and per.strip().upper() in ("SO", "SHOOTOUT", "S/O"):
                continue
            per_n = _num(per)
            if per_n is not None and per_n >= 5:
                continue
            v = x.get("value", x.get("displayValue"))
        else:
            v = x
        n = _num(v)
        if n is None:
            return display
        nums.append(n)
    if not nums:
        return display
    period_sum = sum(nums)
    if display - period_sum == 1 or abs(display - period_sum) < 0.01:
        return period_sum
    return display


def counting_score(display, linescores, sport, base_market):
    """Score that settles this market. NHL totals and spreads drop the shootout goal."""
    if sport == "NHL" and base_market in ("Game Total", "Team Total", "Spread"):
        return regulation_score(display, linescores)
    return _num(display)


def player_played(athlete, stats):
    """False when the box score lists him but he did not play."""
    athlete = athlete if isinstance(athlete, dict) else {}
    stats = stats if isinstance(stats, dict) else {}
    if athlete.get("didNotPlay"):
        return False
    reason = str(athlete.get("reason") or "")
    if "dnp" in reason.lower() or "did not play" in reason.lower():
        return False
    for key in ("minutes", "timeOnIce", "timeOnIcePerGame"):
        raw = stats.get(key)
        if raw is None:
            continue
        s = str(raw).strip().lower()
        if s in ("", "dnp", "--", "nan", "none"):
            return False
        # Any all-zero clock spelling ("0:00.0", "00:00:00") is a DNP,
        # not a played zero; a bare number is minutes played.
        parts = s.replace(".", ":").split(":")
        try:
            if all(float(x) == 0 for x in parts):
                return False
        except ValueError:
            pass
        return True
    # No minutes column: a did-not-play flag would already have returned. Treat a
    # row of all zeros with an explicit DNP stat as a scratch.
    if str(stats.get("minutes", "")).upper() == "DNP":
        return False
    return True
