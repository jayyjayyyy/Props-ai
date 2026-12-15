"""One-time 5-week backfill + rolling refresh, piggybacking on the pull.

Justin is phone-only and cannot create a workflow file, so jobs/pull.py
runs this automatically: each pull, after odds/grading, spends a bounded
budget on the next unfinished chunk (one league-week, or the NBA prior
upsert) and records progress in props_settings. Once the 5 weeks are in,
a daily rolling refresh re-pulls the last 2 days per league (chunked,
budget-guarded, same idempotent upserts) so the backfilled tables stay
current instead of going stale the day the backfill finishes.

Anchoring: the newest chunk ends YESTERDAY in America/New_York, never
today -- today's games are incomplete and must not be marked done. A
failed chunk is logged and skipped for this pull (the rest still run);
it stays unfinished and retries next pull. A corrupt/future marker date
resets instead of wedging the backfill forever. The budget is checked
before starting each chunk. Never raises into the pull.
"""
import json
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

MARKER_KEY = "auto_backfill_5wk_v1"
REFRESH_KEY = "auto_refresh_2d_v1"
LEAGUES = ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]
WEEKS = 5
LOCAL_TZ = ZoneInfo("America/New_York")


def yesterday_et(today=None):
    """Yesterday on the app's ET day boundary (today injectable for tests)."""
    today = today or datetime.now(LOCAL_TZ).date()
    return today - timedelta(days=1)


def work_units():
    """Ordered units: NBA prior first (fast), then league-weeks newest
    first so the most useful recent data lands earliest."""
    units = ["prior", "prior_nhl", "prior_nfl", "prior_moneypuck",
             "prior_nfl_teams"]
    for i in range(WEEKS):
        for league in LEAGUES:
            units.append(f"{league}:{i}")
    return units


def parse_marker(raw):
    try:
        m = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    except (ValueError, TypeError):
        m = {}
    if not isinstance(m, dict):
        m = {}
    return {"anchor": m.get("anchor"), "done": list(m.get("done") or [])}


def next_units(marker):
    done = set(marker.get("done") or [])
    return [u for u in work_units() if u not in done]


def _valid_anchor(marker, yesterday, log):
    """(anchor_date, marker) with a corrupt/future anchor repaired."""
    raw = marker.get("anchor")
    if not raw:
        return None, marker
    try:
        anchor = date.fromisoformat(str(raw))
    except ValueError:
        log(f"auto-backfill: marker anchor {raw!r} is not a date; resetting")
        return None, {"anchor": None, "done": []}
    if anchor > yesterday:
        # Anchored on today/future (old UTC-date bug): the newest week may
        # hold incomplete games marked done. Re-anchor to yesterday and
        # re-do only the newest week; older chunks stay done.
        log(f"auto-backfill: anchor {anchor} is after yesterday {yesterday}; "
            "re-anchoring and re-doing the newest week")
        done = [u for u in marker["done"] if not u.endswith(":0")]
        return yesterday, {"anchor": yesterday.isoformat(), "done": done}
    return anchor, marker


def maybe_run(get_setting, save_setting, run_chunk, upsert_prior,
              budget_s=480, clock=time.monotonic, today=None, log=print,
              run_refresh=None):
    """Run unfinished chunks until the time budget is spent, then (once the
    initial backfill is complete) the daily rolling refresh if wired.

    get_setting(key)->raw marker, save_setting(key, json_str),
    run_chunk(league, end_date)->summary dict with failures count,
    upsert_prior()->count, run_refresh(league, end_date)->summary.
    Returns list of units completed this call. Never raises.
    """
    completed = []
    try:
        yesterday = yesterday_et(today)
        marker = parse_marker(get_setting(MARKER_KEY))
        anchor, marker = _valid_anchor(marker, yesterday, log)
        if anchor is None:
            anchor = yesterday
            marker = {"anchor": anchor.isoformat(), "done": marker["done"]}
            save_setting(MARKER_KEY, json.dumps(marker))
        elif marker["anchor"] != anchor.isoformat():
            marker["anchor"] = anchor.isoformat()
            save_setting(MARKER_KEY, json.dumps(marker))
        start = clock()
        failed = []
        for unit in next_units(marker):
            if clock() - start >= budget_s:
                log(f"auto-backfill: budget spent before {unit}, "
                    f"{len(next_units(marker))} chunk(s) left for next pull")
                break
            try:
                if unit.startswith("prior"):
                    n = upsert_prior(unit)
                    log(f"auto-backfill: {unit} upserted ({n} players)")
                else:
                    league, idx = unit.split(":")
                    end = anchor - timedelta(days=7 * int(idx))
                    summary = run_chunk(league, end)
                    stats = (summary or {}).get(league) or {}
                    if stats.get("failures"):
                        log(f"auto-backfill: {unit} had {stats['failures']} "
                            "failure(s); skipping it this pull, will retry")
                        failed.append(unit)
                        continue
                    log(f"auto-backfill: {unit} done "
                        f"({stats.get('games', 0)} games, "
                        f"{stats.get('player_rows', 0)} player rows)")
            except Exception as e:
                log(f"auto-backfill: {unit} failed ({e}); "
                    "skipping it this pull, will retry")
                failed.append(unit)
                continue
            marker["done"].append(unit)
            try:
                save_setting(MARKER_KEY, json.dumps(marker))
            except Exception as e:
                log(f"auto-backfill: marker save failed after {unit} ({e}); "
                    "chunk is idempotent and will re-run next pull")
            completed.append(unit)
        if failed:
            log(f"auto-backfill: {len(failed)} chunk(s) failed this pull: "
                + ", ".join(failed))
        if not next_units(marker):
            log("auto-backfill: 5-week backfill complete")
            if run_refresh is not None:
                completed += _rolling_refresh(
                    get_setting, save_setting, run_refresh, yesterday,
                    budget_s, start, clock, log)
    except Exception as e:
        log(f"auto-backfill: skipped ({e})")
    return completed


def _rolling_refresh(get_setting, save_setting, run_refresh, yesterday,
                     budget_s, start, clock, log):
    """Daily: re-pull the last 2 days per league, one league per chunk.
    Marker is per-yesterday, so each league refreshes once a day and a
    failure retries on the next pull without blocking the others."""
    done_today = []
    try:
        raw = get_setting(REFRESH_KEY)
        try:
            m = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except (ValueError, TypeError):
            m = {}
        prev_date = m.get("date") if isinstance(m, dict) else None
        if not isinstance(m, dict) or m.get("date") != yesterday.isoformat():
            m = {"date": yesterday.isoformat(), "done": []}
        # Gap catch-up: if pulls paused >2 days (or backfill took days),
        # refresh enough days to cover the hole, capped at 14.
        refresh_days = 2
        try:
            if prev_date:
                gap = (yesterday - date.fromisoformat(str(prev_date))).days
                refresh_days = max(2, min(14, gap + 1))
        except ValueError:
            pass
        m["refresh_days"] = refresh_days
        for league in LEAGUES:
            if league in m["done"]:
                continue
            if clock() - start >= budget_s:
                log("auto-refresh: budget spent, remaining leagues next pull")
                break
            try:
                try:
                    summary = run_refresh(league, yesterday, m.get("refresh_days", 2))
                except TypeError:
                    summary = run_refresh(league, yesterday)
                stats = (summary or {}).get(league) or {}
                if stats.get("failures"):
                    log(f"auto-refresh: {league} had {stats['failures']} "
                        "failure(s); will retry next pull")
                    continue
            except Exception as e:
                log(f"auto-refresh: {league} failed ({e}); will retry next pull")
                continue
            m["done"].append(league)
            save_setting(REFRESH_KEY, json.dumps(m))
            done_today.append(f"refresh:{league}")
            log(f"auto-refresh: {league} last-2-days refreshed "
                f"({stats.get('games', 0)} games)")
        if len(m["done"]) >= len(LEAGUES):
            log(f"auto-refresh: all leagues current through {yesterday}")
    except Exception as e:
        log(f"auto-refresh: skipped ({e})")
    return done_today


def run_from_pull(core, log=print):
    """Wire maybe_run to the real backfill/prior using pull's env secrets."""
    import os
    import backfill_5wk
    import nba_prior

    budget = float(os.environ.get("AUTO_BACKFILL_BUDGET_MIN") or 8) * 60

    def run_chunk(league, end):
        return backfill_5wk.run_backfill(leagues=[league], weeks=1, end=end,
                                         log=log)

    def run_refresh(league, end, days=2):
        return backfill_5wk.run_backfill(leagues=[league], days=days, end=end,
                                         log=log)

    def upsert_prior(unit="prior"):
        if unit == "prior_nfl_teams":
            import nfl_team_stats
            return nfl_team_stats.upsert_all(save_setting=core.save_setting)
        if unit == "prior_moneypuck":
            import moneypuck
            return moneypuck.upsert_all(save_setting=core.save_setting)
        if unit in ("prior_nhl", "prior_nfl"):
            import league_priors
            return (league_priors.upsert_nhl() if unit == "prior_nhl"
                    else league_priors.upsert_nfl())
        priors, _stats = nba_prior.load_prior_with_stats()
        return nba_prior.upsert_priors(priors)

    return maybe_run(core.setting, core.save_setting, run_chunk,
                     upsert_prior, budget_s=budget, log=log,
                     run_refresh=run_refresh)

