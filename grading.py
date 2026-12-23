"""Grading edge cases: NHL shootouts and players who are on the box score but didn't play.

ESPN's NHL final score adds one goal for the shootout winner, and that is the score books
and exchanges settle every full-game market on: moneyline, puck line, game total and team
total (Kalshi's NHL total and team-total contracts, theScore, Pinnacle and US house rules all
credit the shootout winner with one goal; checked Dec 20 2026). Until then the app took that
goal off totals, team totals and puck lines, which graded about one NHL game in ten a goal
low. Player goals and points never include the shootout. A player listed with didNotPlay, or
with 0:00 of ice time / minutes, is a void, not a zero.
"""


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def regulation_score(display, linescores):
    """Regulation-plus-overtime goals (no shootout goal). Not used for settlement: books count
    the shootout winner's goal in every full-game market (see the module note).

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


def _period_values(linescores):
    """[(period number or None, goals)] in order; None when a value is unreadable."""
    out = []
    for i, x in enumerate(linescores or []):
        if isinstance(x, dict):
            per = x.get("period")
            if isinstance(per, str) and per.strip().upper() in ("SO", "SHOOTOUT", "S/O"):
                per_n = 99.0
            else:
                per_n = _num(per)
            v = _num(x.get("value", x.get("displayValue")))
        else:
            per_n, v = float(i + 1), _num(x)
        if v is None:
            return None
        out.append((per_n if per_n is not None else float(i + 1), v))
    return out


def nhl_shootout(home_display, home_lines, away_display, away_lines, postseason=False):
    """True when the final score includes a shootout winner's goal: regular season, a one-goal
    final margin, and the two teams level after regulation plus overtime (periods 1-4). For the
    record only; every full-game market settles on the final score with that goal in it."""
    h, a = _num(home_display), _num(away_display)
    if h is None or a is None or postseason or abs(h - a) != 1:
        return False
    hp, ap = _period_values(home_lines), _period_values(away_lines)
    if not hp or not ap:
        return False
    hr = sum(v for per, v in hp if per < 5)
    ar = sum(v for per, v in ap if per < 5)
    return hr == ar and min(h, a) == hr


def counting_score(display, linescores, sport, base_market):
    """Score that settles a full-game market: the final score, for every sport and market
    (an NHL shootout winner's goal included, as books and exchanges settle it)."""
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


# Football box scores list a player only in the stat groups he recorded
# something in: a running back with 5 carries and no catches has a
# rushing line and no receiving line at all. Being on the sheet means he
# played, so a missing group is a zero, not "can't find him". Before this,
# those bets were never graded: picks sat until the 3-day void and whole-
# board grading skipped them, so low-usage Overs/Yes that lost (and the
# Unders that won) never reached the record or learning (Dec 23 2026 review).
FOOTBALL_ZERO_MARKETS = frozenset({
    "Pass Yds", "Rush Yds", "Rec Yds", "Receptions", "Pass TDs",
    "Completions", "Rush+Rec Yds", "Anytime TD"})


def football_zero(stats, market):
    """0.0 when a football player is on the box score (any stat group) but
    has no line in this market's group; None otherwise."""
    if market not in FOOTBALL_ZERO_MARKETS or not isinstance(stats, dict):
        return None
    if stats.get("__played") == "0" or stats.get("__dnp") == "1":
        return None
    return 0.0 if any(not str(k).startswith("__") for k in stats) else None
