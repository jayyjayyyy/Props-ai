"""One-time 5-week backfill, piggybacking on the scheduled odds pull.

Justin is phone-only and cannot create a workflow file, so instead of a
manual backfill run this module lets jobs/pull.py do it automatically:
each pull, after all odds/grading work is done, spends a bounded time
budget on the next unfinished chunk (one league-week, or the NBA prior
upsert) and records progress in props_settings. The pull job has a
20-minute workflow timeout, so chunks are small and the budget keeps a
backfill from ever crowding out odds work. Every write is the existing
idempotent upsert, a chunk is only marked done on success, and any
failure is logged and retried on the next pull -- never raised into
the pull.
"""
import json
import time
from datetime import date, timedelta

MARKER_KEY = "auto_backfill_5wk_v1"
LEAGUES = ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]
WEEKS = 5


def work_units():
    """Ordered units: NBA prior first (fast), then league-weeks newest
    first so the most useful recent data lands earliest."""
    units = ["prior"]
    for i in range(WEEKS):
        for league in LEAGUES:
            units.append(f"{league}:{i}")
    return units


def parse_marker(raw):
    try:
        m = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    except (ValueError, TypeError):
        m = {}
    return {"anchor": m.get("anchor"), "done": list(m.get("done") or [])}


def next_units(marker):
    done = set(marker.get("done") or [])
    return [u for u in work_units() if u not in done]


def maybe_run(get_setting, save_setting, run_chunk, upsert_prior,
              budget_s=480, clock=time.monotonic, today=None, log=print):
    """Run unfinished chunks until the time budget is spent.

    get_setting(key)->raw marker, save_setting(key, json_str),
    run_chunk(league, end_date)->summary dict with failures count,
    upsert_prior()->count. Returns list of units completed this call.
    Never raises: failures are logged and left for the next pull.
    """
    completed = []
    try:
        marker = parse_marker(get_setting(MARKER_KEY))
        todo = next_units(marker)
        if not todo:
            return completed
        if not marker["anchor"]:
            marker["anchor"] = (today or date.today()).isoformat()
            save_setting(MARKER_KEY, json.dumps(marker))
        anchor = date.fromisoformat(marker["anchor"])
        start = clock()
        for unit in todo:
            if completed and clock() - start >= budget_s:
                log(f"auto-backfill: budget spent, {len(todo) - len(completed)} "
                    "chunk(s) left for next pull")
                break
            try:
                if unit == "prior":
                    n = upsert_prior()
                    log(f"auto-backfill: NBA prior upserted ({n} players)")
                else:
                    league, idx = unit.split(":")
                    end = anchor - timedelta(days=7 * int(idx))
                    summary = run_chunk(league, end)
                    stats = (summary or {}).get(league) or {}
                    if stats.get("failures"):
                        log(f"auto-backfill: {unit} had {stats['failures']} "
                            "failure(s); will retry next pull")
                        break
                    log(f"auto-backfill: {unit} done "
                        f"({stats.get('games', 0)} games, "
                        f"{stats.get('player_rows', 0)} player rows)")
            except Exception as e:
                log(f"auto-backfill: {unit} failed ({e}); will retry next pull")
                break
            marker["done"].append(unit)
            save_setting(MARKER_KEY, json.dumps(marker))
            completed.append(unit)
        if not next_units(marker):
            log("auto-backfill: 5-week backfill complete")
    except Exception as e:
        log(f"auto-backfill: skipped ({e})")
    return completed


def run_from_pull(core, log=print):
    """Wire maybe_run to the real backfill/prior using pull's env secrets."""
    import os
    import backfill_5wk
    import nba_prior

    budget = float(os.environ.get("AUTO_BACKFILL_BUDGET_MIN") or 8) * 60

    def run_chunk(league, end):
        return backfill_5wk.run_backfill(leagues=[league], weeks=1, end=end,
                                         log=log)

    def upsert_prior():
        priors, _stats = nba_prior.load_prior_with_stats()
        return nba_prior.upsert_priors(priors)

    return maybe_run(core.setting, core.save_setting, run_chunk,
                     upsert_prior, budget_s=budget, log=log)
