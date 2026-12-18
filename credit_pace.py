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

The reset day comes from the CREDIT_RESET_DAY variable when set;
otherwise it is learned the first time the balance jumps up (the plan
refilled) and saved, with the 1st of the month until then. All the
functions here are pure; jobs/pull.py loads and saves the state.
"""
import calendar
import json
from datetime import date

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


def allows(state, today, left, est, floor, mins_to_start, env_reset_day=None):
    """Whether a spend of `est` fits today's pace. Last-minute work
    always fits (the floor still applies separately); an unknown
    balance never does."""
    if left is None:
        return False
    if mins_to_start is not None and 0 < mins_to_start <= CLOSING_MIN:
        return True
    start = as_dict(state).get("start_left")
    if not isinstance(start, (int, float)):
        return True  # no state yet: the floor alone decides
    spent = max(0, start - left)
    return spent + max(0, est) <= budget(state, today, floor, env_reset_day)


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
