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

Finals memory (what Justin sees): on top of the backfill/refresh, each
pull also sweeps TODAY's board and saves every game that has finished
(final score + player lines) the same night, skipping box scores
already stored so repeat pulls stay cheap; unfinished games are stored
as not-completed and overwritten by tomorrow's refresh. The rolling
refresh runs per league as soon as that league's newest week is in --
one permanently failing old chunk must not freeze finals capture --
and catch-up segments are capped per league so a long gap (app unused,
pulls down) advances in pieces that fit the pull budget instead of
re-dying on the same oversized segment. Every run saves a
`finals_memory` status (per-league through dates, backfill progress,
tonight's finals, stored counts when available) that the app banner
shows in plain English.
"""
import json
import math
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MARKER_KEY = "auto_backfill_5wk_v1"
REFRESH_KEY = "auto_refresh_2d_v1"
MEMORY_KEY = "finals_memory"
LEAGUES = ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]
WEEKS = 5
LOCAL_TZ = ZoneInfo("America/New_York")
# Catch-up segment caps (days per pull per league). NCAAB plays 100+
# games a day; a 14-day segment is ~1,500 box-score fetches and cannot
# finish inside the pull budget, so it would die mid-segment every
# pull and never advance the through date. Smaller segments always
# complete and the next pull takes the next piece.
SEGMENT_DAYS = {"NCAAB": 3, "NCAAF": 7, "MLB": 7}
DEFAULT_SEGMENT_DAYS = 14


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
    valid = set(work_units())
    clean = []
    for u in done:
        u = str(u)
        if u in valid and u not in clean:
            clean.append(u)
    anchor = m.get("anchor")
    return {"anchor": anchor if isinstance(anchor, str) else None, "done": clean}


def next_units(marker):
    done = set(marker.get("done") or [])
    return [u for u in work_units() if u not in done]


def _failures(stats):
    if not isinstance(stats, dict):
        return 1
    try:
        n = float(stats.get("failures") or 0)
    except (TypeError, ValueError):
        return 1
    return int(n) if math.isfinite(n) and n > 0 else 0


def _count(v):
    try:
        n = float(v or 0)
    except (TypeError, ValueError):
        return 0
    return int(n) if math.isfinite(n) and n > 0 else 0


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
              run_refresh=None, run_today=None, memory_counts=None):
    """Run unfinished chunks until the time budget is spent, then the
    rolling refresh for every league whose newest week is in, then
    tonight's finals sweep, then save the finals-memory status.

    get_setting(key)->raw marker, save_setting(key, json_str),
    run_chunk(league, end_date)->summary dict with failures count,
    upsert_prior()->count, run_refresh(league, end_date, days)->summary,
    run_today(today_date)->{league: summary}, memory_counts()->
    {league: {games, player_rows, latest}} (optional, for the status).
    Returns list of units completed this call. Never raises.
    """
    completed = []
    try:
        if not isinstance(budget_s, (int, float)) or not math.isfinite(budget_s) \
                or budget_s < 0:
            budget_s = 480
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
                    stats = summary.get(league) if isinstance(summary, dict) else None
                    stats = stats if isinstance(stats, dict) else {}
                    if _failures(stats):
                        log(f"auto-backfill: {unit} had {_failures(stats)} "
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
        # Rolling refresh per league once its newest week is stored.
        # Waiting for ALL chunks meant one failing old chunk (or a slow
        # NCAAB week) froze finals capture for every league.
        done_set = set(marker["done"])
        refresh_leagues = [lg for lg in LEAGUES if f"{lg}:0" in done_set]
        if run_refresh is not None and refresh_leagues:
            completed += _rolling_refresh(
                get_setting, save_setting, run_refresh, yesterday,
                budget_s, start, clock, log, anchor=anchor,
                leagues=refresh_leagues)
        today_finals = {}
        if run_today is not None and clock() - start < budget_s:
            today_finals = _today_sweep(run_today, today or
                                        datetime.now(LOCAL_TZ).date(), log)
            completed += [f"today:{lg}" for lg, n in today_finals.items()
                          if n is not None]
        _save_memory_status(get_setting, save_setting, marker, anchor,
                            today_finals, memory_counts, log)
    except Exception as e:
        log(f"auto-backfill: skipped ({e})")
    return completed


def _today_sweep(run_today, today, log):
    """Save today's finished games tonight. Returns {league: finals
    saved or None on failure}. Never raises."""
    try:
        summary = run_today(today) or {}
        if not isinstance(summary, dict):
            summary = {}
    except Exception as e:
        log(f"finals sweep: failed ({e}); will retry next pull")
        return {}
    out = {}
    for league in LEAGUES:
        stats = summary.get(league)
        if not isinstance(stats, dict):
            continue
        if _failures(stats):
            log(f"finals sweep: {league} had {_failures(stats)} "
                "failure(s); stored rows kept, retry next pull")
            out[league] = None
        else:
            out[league] = _count(stats.get("completed"))
    saved = sum(n for n in out.values() if n)
    if saved:
        log(f"finals sweep: {saved} finished game(s) saved tonight")
    return out


def _save_memory_status(get_setting, save_setting, marker, anchor,
                        today_finals, memory_counts, log):
    """Persist the plain-English finals-memory status the banner reads.
    Counts are best-effort: a failed count query still saves through
    dates and progress. Never raises."""
    try:
        through = {}
        try:
            raw = get_setting(REFRESH_KEY)
            m = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
            if isinstance(m, dict) and isinstance(m.get("through"), dict):
                through = {str(k): str(v) for k, v in m["through"].items()}
        except Exception:
            through = {}
        counts = {}
        if memory_counts is not None:
            try:
                counts = memory_counts() or {}
            except Exception as e:
                log(f"finals memory: counts unavailable ({e})")
        status = {
            "at": datetime.now(timezone.utc).isoformat(),
            "anchor": anchor.isoformat() if anchor else None,
            "backfill_done": len(marker.get("done") or []),
            "backfill_total": len(work_units()),
            "through": through,
            "today_finals": {k: v for k, v in (today_finals or {}).items()
                             if v},
            "counts": counts,
        }
        save_setting(MEMORY_KEY, json.dumps(status))
    except Exception as e:
        log(f"finals memory: status save failed ({e})")


def _rolling_refresh(get_setting, save_setting, run_refresh, yesterday,
                     budget_s, start, clock, log, anchor=None, leagues=None):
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
        raw_through = m.get("through") if isinstance(m.get("through"), dict) else {}
        through = {lg: str(raw_through[lg]) for lg in LEAGUES
                   if isinstance(raw_through.get(lg), str)}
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
        for league in (leagues or LEAGUES):
            if clock() - start >= budget_s:
                log("auto-refresh: budget spent, remaining leagues next pull")
                break
            raw_through = through.get(league) or (anchor.isoformat() if anchor else None)
            try:
                cur = date.fromisoformat(str(raw_through)) if raw_through else yesterday - timedelta(days=2)
            except ValueError:
                cur = yesterday - timedelta(days=2)
            if cur > yesterday:
                # A future through-date is corruption; left alone it would
                # freeze this league's finals capture until that date.
                log(f"auto-refresh: {league} through {cur} is in the future; resetting")
                cur = yesterday - timedelta(days=2)
            if cur >= yesterday:
                continue
            # Recheck last completed day for corrections; segment capped
            # per league so catch-up pieces fit the pull budget.
            cap = SEGMENT_DAYS.get(league, DEFAULT_SEGMENT_DAYS)
            seg_end = min(yesterday, cur + timedelta(days=cap - 1))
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
        if not math.isfinite(budget) or budget <= 0:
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

    def run_today(today):
        # Tonight's finals: today's board per league, box scores only
        # for finished games not already stored (repeat pulls are one
        # scoreboard call per league plus genuinely new finals).
        out = {}
        for league in LEAGUES:
            try:
                skip = backfill_5wk.stored_completed_ids(league, today)
                summary = backfill_5wk.run_backfill(
                    leagues=[league], days=1, end=today, skip_events=skip,
                    log=log)
                if isinstance(summary, dict):
                    out.update(summary)
            except Exception as e:
                # One league's failure must not freeze tonight's finals
                # capture for the other five.
                log(f"finals sweep: {league} failed ({e}); retry next pull")
                out[league] = {"completed": 0, "failures": 1}
        return out

    def memory_counts():
        return backfill_5wk.stored_counts()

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
                     run_refresh=run_refresh, run_today=run_today,
                     memory_counts=memory_counts)

