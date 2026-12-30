"""Makes sure every finished game this season is saved: final score, quarter/period scores, every player's stats.

The odds pull already saves finals the same night (auto_backfill.py) and rechecks the day before. But that
history began five weeks before the day it was first switched on (Nov 11 2026), so the start of the season
was never saved: 285 NHL, 154 NBA and 136 NFL games. Nothing would have noticed, or noticed a game that
slipped through later. So, twice a day from jobs/grade.py, with no odds credits:

1. RECENT. The last RECENT_DAYS days are compared with ESPN. A game that isn't saved is fetched, and every
   score is written again, so a corrected final replaces the old one.
2. SEASON. Once a season, the same from opening day on, a week at a time, stopping when the time is up and
   carrying on at the next run. Preseason is left out: it isn't the same game.

When the season pass has added games, the score model (game_cal.py: home edge, spread of results, totals,
team ratings carried over) is refitted straight away instead of at its weekly turn.

What learns from it: the score side of the sim (game_cal), and the Streaks page. Player prop learning needs
the lines from before the game as well as the result, so it uses the saved boards (core.grade_boards) and
the ESPN line archive (scripts/settings_tuner.py), not this.
"""
import json
import time
from datetime import date, datetime, timedelta, timezone

import backfill_5wk

KEY = "finals_audit_v1"
OPENS = {"NBA": (10, 15), "NHL": (9, 25), "NFL": (9, 1), "MLB": (3, 20)}   # on or before opening day
LASTS = {"NBA": 260, "NHL": 280, "NFL": 175, "MLB": 235}                    # days until the last game is played
RECENT_DAYS = 10
STEP_DAYS = 7
BUDGET_S = 420


def season_start(league, today):
    m, d = OPENS[league]
    start = date(today.year, m, d)
    return start if start <= today else date(today.year - 1, m, d)


def _state(raw):
    try:
        got = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        got = None
    lg = got.get("leagues") if isinstance(got, dict) else None
    return {k: dict(v) for k, v in lg.items() if k in OPENS and isinstance(v, dict)} if isinstance(lg, dict) else {}


def _through(own, start):
    """Last day of this season already checked, or None."""
    try:
        if own.get("season") == start.isoformat():
            return date.fromisoformat(str(own.get("through")))
    except ValueError:
        pass
    return None


def run(core, today=None, budget_s=BUDGET_S, fetch=None, stored=None, refit=None, clock=time.monotonic, log=print):
    """One pass. Returns {league: {"checked", "added", "through", "done"}}."""
    fetch = fetch or backfill_5wk.run_backfill
    stored = stored or backfill_5wk.stored_completed_ids
    today = today or datetime.now(backfill_5wk.LOCAL_TZ).date()
    yesterday, t0 = today - timedelta(days=1), clock()
    state, out = _state(core.setting_fresh(KEY)), {}

    def check(league, first, last, have):
        got = fetch(leagues=[league], days=(last - first).days + 1, end=last, skip_events=have,
                    skip_season_types=(1,), log=lambda *_: None)
        s = got.get(league) or {}
        return s.get("completed", 0), s.get("summaries", 0), s.get("failures", 0) or 0

    def save():
        core.save_setting(KEY, json.dumps({"at": datetime.now(timezone.utc).isoformat(), "leagues": state}))

    live = [lg for lg in OPENS if (today - season_start(lg, today)).days <= LASTS[lg]]
    for league in live:
        start = season_start(league, today)
        first = max(start, yesterday - timedelta(days=RECENT_DAYS - 1))
        if first > yesterday:
            continue
        try:
            n, new, bad = check(league, first, yesterday, stored(league, first))
        except Exception as e:
            log(f"finals check: {league} recent games failed ({core.redact(e)})")
            continue
        out[league] = {"checked": n, "added": new, "through": None, "done": False}
        log(f"finals check: {league} last {RECENT_DAYS} days, {n} finals, {new} box scores added"
            + (f", {bad} failed (next run retries)" if bad else ""))

    filled = False
    for league in live:
        start = season_start(league, today)
        own = state.get(league) or {}
        at = _through(own, start)
        if at is None:
            own = {"season": start.isoformat(), "added": 0, "done": False}
            at = start - timedelta(days=1)
        state[league] = own
        have = None
        while not own.get("done") and clock() - t0 < budget_s:
            last = min(at + timedelta(days=STEP_DAYS), yesterday)
            if last <= at:
                break
            try:
                have = stored(league, start) if have is None else have
                n, new, bad = check(league, at + timedelta(days=1), last, have)
            except Exception as e:
                log(f"finals check: {league} {last} failed ({core.redact(e)}); next run retries")
                break
            own["added"] = int(own.get("added") or 0) + new
            if bad and own.get("stuck") != last.isoformat():
                own["stuck"] = last.isoformat()       # one more try next run, then move on
                log(f"finals check: {league} week to {last} had {bad} failure(s); next run retries")
                save()
                break
            own.pop("stuck", None)
            at = last
            own.update(through=at.isoformat(), done=at >= yesterday)
            filled = filled or (own["done"] and own["added"] > 0)
            log(f"finals check: {league} season to {at}, {n} finals, {new} box scores added")
            save()
        out.setdefault(league, {"checked": 0, "added": 0})
        out[league].update(through=own.get("through"), done=bool(own.get("done")))

    if filled:
        try:
            if refit is None:
                import game_cal
                refit = game_cal.maybe_refit
            how, specs = refit(core, force=True)
            log(f"finals check: score model {how} on the fuller season: "
                + ", ".join(f"{k} {v.get('n')} games" for k, v in (specs or {}).items() if k in OPENS))
        except Exception as e:
            log(f"finals check: score model refit failed ({core.redact(e)}); its weekly refit will catch up")
    return out
