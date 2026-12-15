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
    done = m.get("done")
    if not isinstance(done, list):
        done = []  # corrupt marker type must not wedge every pull
    return {"anchor": m.get("anchor"), "done": [str(u) for u in done]}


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
                    budget_s, start, clock, log, anchor=anchor)
    except Exception as e:
        log(f"auto-backfill: skipped ({e})")
    return completed


def _rolling_refresh(get_setting, save_setting, run_refresh, yesterday,
                     budget_s, start, clock, log, anchor=None):
    """Daily rolling refresh with PER-LEAGUE through-dates.

    Old design: one global date + done list; same-day retry recomputed
    catch-up days from the advanced date and shrank the window (9 days
    lost for remaining leagues), and a failing league's hole slid away
    as others advanced the date. Now each league stores `through` =
    last date fully refreshed; window covers through..yesterday in
    <=14-day oldest-first segments, advancing only on success."""
    done_today = []
    try:
        raw = get_setting(REFRESH_KEY)
        try:
            m = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except (ValueError, TypeError):
            m = {}
        if not isinstance(m, dict):
            m = {}
        through = m.get("through") if isinstance(m.get("through"), dict) else {}
        # Migrate old {date, done} marker conservatively (idempotent upserts).
        if not through and m.get("date"):
            try:
                old = date.fromisoformat(str(m["date"]))
                done_old = m.get("done") if isinstance(m.get("done"), list) else []
                for league in LEAGUES:
                    through[league] = (old if league in done_old
                                       else old - timedelta(days=2)).isoformat()
            except ValueError:
                through = {}
        for league in LEAGUES:
            if clock() - start >= budget_s:
                log("auto-refresh: budget spent, remaining leagues next pull")
                break
            raw_through = through.get(league) or (anchor.isoformat() if anchor else None)
            try:
                cur = date.fromisoformat(str(raw_through)) if raw_through else yesterday - timedelta(days=2)
            except ValueError:
                cur = yesterday - timedelta(days=2)
            if cur >= yesterday:
                continue
            # Recheck last completed day for corrections; segment <=14d.
            seg_end = min(yesterday, cur + timedelta(days=13))
            days = max(2, (seg_end - cur).days + 1)
            try:
                summary = run_refresh(league, seg_end, days)
                stats = (summary or {}).get(league) or {}
                if stats.get("failures"):
                    log(f"auto-refresh: {league} had {stats['failures']} "
                        f"failure(s); will retry next pull")
                    continue
            except Exception as e:
                log(f"auto-refresh: {league} failed ({e}); will retry next pull")
                continue
            through[league] = seg_end.isoformat()
            try:
                save_setting(REFRESH_KEY, json.dumps({"through": through}))
            except Exception as e:
                log(f"auto-refresh: marker save failed for {league} ({e}); "
                    "idempotent, will re-run")
            done_today.append(f"refresh:{league}")
            log(f"auto-refresh: {league} refreshed through {seg_end} "
                f"({stats.get('games', 0)} games)")
        if all((through.get(l) or "") >= yesterday.isoformat() for l in LEAGUES):
            log(f"auto-refresh: all leagues current through {yesterday}")
    except Exception as e:
        log(f"auto-refresh: skipped ({e})")
    return done_today


def run_from_pull(core, log=print):
    """Wire maybe_run to the real backfill/prior using pull's env secrets."""
    import os
    import backfill_5wk
    import nba_prior

    try:
        budget = float(os.environ.get("AUTO_BACKFILL_BUDGET_MIN") or 8) * 60
        if budget <= 0:
            raise ValueError
    except ValueError:
        log("auto-backfill: invalid AUTO_BACKFILL_BUDGET_MIN; using 8 min")
        budget = 480.0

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

