"""Daily odds-credit pacing for the scheduled pull (Dec 18 2026).

The pull used to spend freely (about 1,600 credits on Dec 17) and then
stop every odds call at the reserve floor, so nothing at all was pulled
for the rest of the month. Pacing splits what's above the floor evenly
over the days left until the plan resets:

    today's budget = (balance at the start of today - floor) / days left

Last-minute work (a board or main lines for a game <= 90 minutes away)
is never held by the budget, only by the floor, because closing lines
are what grading and CLV learn from. Everything else waits for the
next day's budget once today's is spent.

That made closing pulls an extra on top of the budget, and on Dec 26 2026
they were on course to empty the plan about a week before its refill, so
the last nights would have had no closing lines at all. What tonight's
closing pulls will cost is now set aside first (closing_reserve), and
earlier pulls share what is left.

The reset day comes from the CREDIT_RESET_DAY variable when set;
otherwise it is learned the first time the balance jumps up (the plan
refilled) and saved, with the 1st of the month until then. All the
functions here are pure; jobs/pull.py loads and saves the state.
"""
import calendar
import json
from datetime import date, timedelta

STATE_KEY = "credit_pace"
CLOSING_MIN = 90          # minutes to start that count as last-minute
REFILL_JUMP = 500         # a balance rise this big means the plan reset
DEFAULT_RESET_DAY = 1


def as_dict(v):
    """props_settings values come back as text: parse a JSON object."""
    if isinstance(v, dict):
        return dict(v)
    if isinstance(v, str) and v.strip():
        try:
            d = json.loads(v)
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}
    return {}


def _clamp_day(year, month, day):
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_reset(today, reset_day):
    """The next date (after today) the plan refills."""
    reset_day = max(1, min(31, int(reset_day or DEFAULT_RESET_DAY)))
    this_month = _clamp_day(today.year, today.month, reset_day)
    if this_month > today:
        return this_month
    y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return _clamp_day(y, m, reset_day)


def days_left(today, reset_day):
    """Days to spread over, today included (always at least 1)."""
    return max(1, (next_reset(today, reset_day) - today).days)


def roll(state, today, left):
    """Start a new day (or re-base after a refill). Returns the new state
    and whether it changed (so the caller saves only when needed)."""
    state = as_dict(state)
    day = today.isoformat()
    start = state.get("start_left")
    changed = False
    if left is None:
        return state, False
    if isinstance(start, (int, float)) and left - start >= REFILL_JUMP:
        # The plan refilled mid-day: learn the reset day and re-base.
        state["reset_day"] = today.day
        state["start_left"] = left
        state["day"] = day
        changed = True
    elif state.get("day") != day or not isinstance(start, (int, float)):
        state["day"] = day
        state["start_left"] = left
        changed = True
    return state, changed


def reset_day_of(state, env_reset_day=None):
    if env_reset_day:
        return env_reset_day
    rd = as_dict(state).get("reset_day")
    return rd if isinstance(rd, int) and 1 <= rd <= 31 else DEFAULT_RESET_DAY


def budget(state, today, floor, env_reset_day=None):
    """Credits the pull may spend today on work that isn't last-minute."""
    start = as_dict(state).get("start_left")
    if not isinstance(start, (int, float)):
        return 0
    spare = max(0, start - floor)
    return int(spare // days_left(today, reset_day_of(state, env_reset_day)))


def closing_reserve(games, now, tz, main_est=0):
    """Credits today's closing pulls still need. games: [(sport, start, board cost)], aware
    datetimes. Each game that starts later today gets one closing board; each sport also gets
    a main-lines call per hour that touches the last CLOSING_MIN minutes before a game."""
    today, need, hours = now.astimezone(tz).date(), 0, set()
    for sport, start, est in games:
        if start <= now or start.astimezone(tz).date() != today:
            continue
        need += est
        first = max(now, start - timedelta(minutes=CLOSING_MIN))
        hours |= {(sport, h) for h in range(int(first.timestamp() // 3600),
                                            int((start.timestamp() - 1) // 3600) + 1)}
    return need + len(hours) * main_est


def allows(state, today, left, est, floor, mins_to_start, env_reset_day=None, reserve=0):
    """Whether a spend of `est` fits today's pace. Last-minute work
    always fits (the floor still applies separately); an unknown
    balance never does. reserve: credits kept back for tonight's
    closing pulls."""
    if left is None:
        return False
    if mins_to_start is not None and 0 < mins_to_start <= CLOSING_MIN:
        return True
    start = as_dict(state).get("start_left")
    if not isinstance(start, (int, float)):
        return True  # no state yet: the floor alone decides
    spent = max(0, start - left)
    return spent + max(0, est) + max(0, reserve) <= budget(state, today, floor, env_reset_day)


def games_that_fit(state, today, left, est, n, floor, reserve=0):
    """How many of n games, at est credits each, today's budget still covers."""
    state, _ = roll(state, today, left)
    return sum(allows(state, today, left, est * k, floor, None, reserve=reserve)
               for k in range(1, n + 1))


def summary(state, today, left, floor, env_reset_day=None):
    """Small dict for pull_coverage / the app's status line."""
    st = as_dict(state)
    start = st.get("start_left")
    rd = reset_day_of(st, env_reset_day)
    return {"budget": budget(st, today, floor, env_reset_day),
            "spent": (max(0, start - left)
                      if isinstance(start, (int, float)) and left is not None
                      else None),
            "resets": next_reset(today, rd).isoformat(),
            "reset_day_known": bool(env_reset_day or st.get("reset_day"))}
