"""Scheduled odds pulls (run by .github/workflows/pull-odds.yml every 30 minutes).

Each run, for every sport in PULL_SPORTS (NBA, NHL, NFL, MLB by default;
add NCAAB,NCAAF to pull college too):
  1. Main lines for EVERY game in the next 36h in one cheap flat-cost
     call -> opening/closing line snapshots saved immediately, college
     included (the call costs the same however many games it returns;
     only full props boards stay watch-only for college).
  2. Full props board (all 5 gates) for today's games when it's due:
       - the first time we see the game ("opening"),
       - again inside the last PREGAME_MIN minutes before start ("closing" + lineup news),
       - otherwise every PROPS_EVERY_MIN minutes.
     Boards are saved to Supabase, so the app's home screen costs no credits.
  3. Push alerts (ntfy) for bets that newly become PLAY or HIGH %:
     one digest summary per run by default (Settings -> Phone alerts
     can switch to a push per bet, PLAY-only, a minimum hit chance,
     or off). Watchlist price-target hits fold into the same digest.
  4. Grades finished picks and your placed bets.
  5. Grades every bet on each finished game's last pre-game board (props_outcomes) so learn() trains on
     the whole board, not just the picks.

Settings (GitHub repo -> Settings -> Secrets and variables -> Actions):
  secrets:   ODDS_API_KEY, SUPABASE_URL, SUPABASE_KEY, NTFY_TOPIC (optional)
  variables: PULL_SPORTS, PROPS_EVERY_MIN, PREGAME_MIN, MIN_CREDITS, MIN_PROB, ALERT_HIGH,
             PULL_SHARP, PULL_EXCHANGES, PULL_ALTS,
             PULL_WATCH_ONLY (default NCAAB,NCAAF: only watchlisted games; "none" = all)
"""
import os
os.environ.setdefault("PROPS_JOB", "1")  # scheduled job: learners may do their heavy refits here
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402
import credit_pace  # noqa: E402
from logutil import redact  # noqa: E402
import ease  # noqa: E402
import watchlist  # noqa: E402
import price_first  # noqa: E402
import signals  # noqa: E402

env = lambda k, d: os.environ.get(k) or d
SPORTS = list(dict.fromkeys(s.strip().upper() for s in env("PULL_SPORTS", "NBA,NHL,NFL,MLB").split(",") if s.strip()))  # dupes would pull/alert twice
# Opening-line window: main lines are snapshotted for every game this far
# out, so tomorrow's games (and NFL games days ahead once inside it) get a
# true opening look without Justin clicking anything. Full props boards
# stay inside BOARD_WINDOW_H (props post later and cost per game).
OPENING_WINDOW_H = 36
BOARD_WINDOW_H = 14
# Sports the schedule pulls only for games on the watchlist or with a saved
# bet. College games have no stats model yet (their chances copy the books),
# and on Dec 16 2026 36 college basketball boards used most of a run's
# credits and gave no picks, on course to hit the credit floor within days
# and stop the NBA/NHL closing lines too. Set
# PULL_WATCH_ONLY to "none" to pull every college game again.
WATCH_ONLY = {s.strip() for s in env("PULL_WATCH_ONLY", "NCAAB,NCAAF").split(",")
              if s.strip() and s.strip().lower() != "none"}
def news_due(event_id, age_min, mins_to_start, news):
    """This board is due because injury news broke after it was pulled (news_repull)."""
    if not news:
        return False
    import news_repull
    return news_repull.due(event_id, age_min, mins_to_start, news)


def _env_int(k, d, lo=None, hi=None):
    try:
        v = int(float(env(k, str(d))))
    except (ValueError, OverflowError):
        return d
    return max(lo, min(hi, v)) if lo is not None else v
PROPS_EVERY_MIN = _env_int("PROPS_EVERY_MIN", 360, 30, 1440)
PREGAME_MIN = _env_int("PREGAME_MIN", 45, 0, 720)
MIN_CREDITS = _env_int("MIN_CREDITS", 1500, 0, 10**9)
# Daily credit pacing (credit_pace.py): on unless PACE_CREDITS is "0".
# CREDIT_RESET_DAY is the day of the month the Odds API plan refills;
# blank = learned from the first refill (the 1st until then).
PACE = env("PACE_CREDITS", "1") != "0"
RESET_DAY = _env_int("CREDIT_RESET_DAY", 0, 0, 31) or None
MIN_PROB = _env_int("MIN_PROB", 60, 0, 100)
ALERT_HIGH = env("ALERT_HIGH", "1") == "1"
SHARP = env("PULL_SHARP", "1") == "1"
# Exchanges (Kalshi, Novig, ProphetX...) are on by default since Dec 17 2026: they feed
# the sharp anchor and the market-anchored game script. PULL_EXCHANGES=0 turns them off.
# Cost: one more region per odds call (core.region_count), under the same credit floor.
EXCH = env("PULL_EXCHANGES", "1") == "1"
ALTS = env("PULL_ALTS", "0") == "1"
TEAM_PROPS = env("PULL_TEAM_PROPS", "0") == "1"   # 0 PLAYs in 3 weeks; ~40% of a board's cost
# Prop markets the scheduled pull asks for. Trimmed Dec 18 2026 to what
# made PLAYs over the prior 3 weeks: NHL shots on goal (0 of 1,538 picks),
# NFL anytime TD (0 of 554) and pass yds (0 of 85), NBA threes (1 of 55)
# cost a credit per game per pull and never played. Override one sport
# with PULL_MARKETS_<SPORT>="player_points,player_assists".
# NFL receptions were added back on Dec 20 2026 at Justin's request: about
# one more credit per region per NFL board pull (~33% more per NFL board).
SCHED_PROPS = {
    "NBA": ["player_points", "player_rebounds", "player_assists", "player_points_rebounds_assists"],
    "NHL": ["player_points", "player_assists"],
    "NFL": ["player_reception_yds", "player_rush_yds", "player_receptions"],   # receptions added Dec 20 2026
    "MLB": ["batter_hits", "pitcher_strikeouts", "batter_total_bases"],
}


def sched_markets(sport):
    raw = os.environ.get(f"PULL_MARKETS_{sport}", "")
    if raw.strip():
        return [m.strip() for m in raw.split(",") if m.strip()]
    return SCHED_PROPS.get(sport) or core.PROP_MARKETS[sport][:core.DEFAULT_PROPS[sport]]
APP_URL = env("APP_URL", "https://props-ai-justin.streamlit.app")


def board_est(sport):
    """Credits one full board pull costs for this sport."""
    return (3 + len(sched_markets(sport))
            + (len(core.TEAM_PROPS.get(sport, [])) if TEAM_PROPS else 0)) \
        * core.region_count(SHARP, EXCH) + 1


def tonight_reserve(tracked, now):
    """Credits tonight's closing pulls still need (credit_pace.closing_reserve).
    The games list is free and cached. A sport whose list fails is left out:
    its own pull reports the failure."""
    games = []
    for sport in SPORTS:
        if sport not in core.SPORTS:
            continue
        try:
            events, _ = only_tracked(sport, core.list_events(sport), tracked)
            games += [(sport, core.ts(e["commence_time"]), board_est(sport)) for e in events]
        except Exception as e:
            print(sport, "closing reserve skipped:", redact(e))
    return credit_pace.closing_reserve(games, now, core.LOCAL_TZ, 3 * core.region_count(SHARP, EXCH))


def credits_ok(left, est=0):
    """Fail CLOSED: unknown/garbage balance never authorizes a spend,
    and the estimated cost must fit above the reserve floor."""
    n = core.parse_credits(left)
    return n is not None and n - max(0, est) >= MIN_CREDITS


def known_verdicts(event_id):
    """{pick_key: verdict} already saved for this game, or None when the
    lookup failed (unknown: suppress alerts, do not re-send)."""
    try:
        return {p["pick_key"]: p.get("verdict") for p in core.sb(
            "GET", "props_picks", params={
                "select": "pick_key,verdict", "event_id": f"eq.{event_id}"}) or []}
    except Exception:
        return None


def new_alerts(rows, before, alert_high=True):
    """PLAY/HIGH cards worth a push: brand-new highlights, plus a HIGH (or
    NO) that upgraded to PLAY. Key-existence alone (the old test) meant an
    upgrade never alerted, because the pick was already saved as HIGH.
    log_picks now updates the saved verdict, so an upgrade alerts once.

    Rows are combined into one card per bet first (headline = most
    likely to hit), so Over 3.5 PLAY + Over 4.5 PLAY is one alert, not
    two. A headline line switch between pulls (3.5 was the headline,
    now 4.5 is) does not re-alert: any saved PLAY/HIGH for the same
    game + market + selection + side counts as already known."""
    if before is None:
        return []
    # Saved verdicts by card identity (pick_key minus the point).
    known = {}
    for k, v in before.items():
        parts = str(k).rsplit("|", 1)
        if len(parts) == 2:
            known.setdefault(parts[0], set()).add(v)
    originals = {}
    for r in rows or []:
        if isinstance(r, dict):
            originals.setdefault(core.pk(r), r)
    out = []
    for card in core.combine_cards(rows):
        # Alert on the board row itself, not the combined copy: the
        # ledger snapshot and alert line read the row's own fields.
        r = originals.get(core.pk(card), card)
        v = r.get("verdict")
        group = core.pk(r).rsplit("|", 1)[0]
        if v == "PLAY":
            if "PLAY" not in known.get(group, set()):
                out.append(r)
        elif v == "HIGH" and alert_high and not (
                known.get(group, set()) & {"PLAY", "HIGH"}):
            out.append(r)
    return out


# --- alert idempotency ledger (props_settings "alert_ledger") ---
# {pick_key|verdict|board_pulled_at: {"state": sent|pending, "row": snap}}
# A PLAY whose save failed must not alert (it would re-fire every pull);
# a PLAY whose push failed must retry (the saved verdict suppresses
# new_alerts next pull, so pending snapshots re-enter from the ledger).
ALERT_LEDGER_KEY = "alert_ledger"
ALERT_LEDGER_MAX = 2000
ALERT_LEDGER_DAYS = 3
_SNAP_FIELDS = ("event_id", "market", "selection", "side", "point", "verdict",
                "prob", "pick", "player/team", "best odds", "book", "ev",
                "game", "time", "units", "_board_pulled_at")


def _alert_key(r):
    return f"{core.pk(r)}|{r.get('verdict')}|{r.get('_board_pulled_at') or ''}"


def load_alert_ledger():
    v = core.setting(ALERT_LEDGER_KEY)
    return dict(v) if isinstance(v, dict) else {}


def _ledger_state(v):
    return v.get("state") if isinstance(v, dict) else v


def _prune_ledger(ledger, now=None):
    now = now or datetime.now(timezone.utc)
    keep = {}
    stamped = []
    for k, v in ledger.items():
        stamp = str(k).rsplit("|", 1)[-1]
        try:
            age = (now - core.ts(stamp)).total_seconds()
        except Exception:
            continue  # unparseable stamp: age 0 kept it (and its pending retry) forever
        if -3600 <= age <= ALERT_LEDGER_DAYS * 86400:  # future stamps expire too
            stamped.append((age, k, v))
    stamped.sort(key=lambda x: x[0], reverse=True)  # oldest first...
    keep = {k: v for _age, k, v in stamped[-ALERT_LEDGER_MAX:]}  # ...cap keeps newest
    return keep


def collect_alerts(rows, before, after, save_error, failures):
    """New PLAY/HIGH rows confirmed saved, safe to alert. Save failure or
    an unreadable re-read defers to the next pull (before still shows the
    old verdict, so the alert fires once the save lands)."""
    if save_error:
        failures.append(f"alert save: {save_error}")
        return []
    if after is None:
        return []
    return [r for r in new_alerts(rows, before, alert_high=True)
            if after.get(core.pk(r)) == r.get("verdict")]


def pending_alert_rows(ledger):
    return [v["row"] for v in (ledger or {}).values()
            if isinstance(v, dict) and v.get("state") == "pending"
            and isinstance(v.get("row"), dict)]


def filter_unalerted(rows, ledger):
    out, seen = [], set()
    for r in rows or []:
        k = _alert_key(r)
        if k in seen or _ledger_state((ledger or {}).get(k)) == "sent":
            continue
        seen.add(k)
        out.append(r)
    return out


def record_alerts(ledger, worthy, sent_rows):
    """Mark worthy rows sent/pending in the ledger (mutates + returns it).
    Pending rows keep a snapshot so the next run can retry the push."""
    sent_keys = {_alert_key(r) for r in sent_rows or []}
    for r in worthy or []:
        k = _alert_key(r)
        if k in sent_keys:
            ledger[k] = {"state": "sent"}
        else:
            ledger[k] = {"state": "pending",
                         "row": {f: r.get(f) for f in _SNAP_FIELDS}}
    return _prune_ledger(ledger)


def send_alerts(rows, watch_hits, prefs, notify, app_url="", sent_rows=None):
    """Send this run's alerts per Justin's Settings -> Phone alerts.

    rows: new PLAY/HIGH rows across every sport pulled this run.
    watch_hits: [(entry, row)] from watchlist.pending_hits.
    Returns (sent_count, watch_hits_to_mark). Watchlist hits are only
    marked once their push actually went out, so a failed/off push
    re-alerts next run instead of silently swallowing the hit.
    """
    if prefs.get("mode") == "off":
        return 0, []
    worthy = [r for r in rows or [] if isinstance(r, dict) and ease.alert_worthy(r, prefs)]
    if prefs.get("mode") == "each":
        sent = 0
        def _prob(r):
            try:
                v = float(r.get("prob") or 0)
            except (TypeError, ValueError):
                return 0.0
            return v if v == v and abs(v) != float("inf") else 0.0
        for r in sorted(worthy, key=lambda r: (r.get("verdict") != "PLAY",
                                               -_prob(r)))[:12]:
            lab = "✅ PLAY" if r.get("verdict") == "PLAY" else "🔥 HIGH %"
            pick, who_name = str(r.get("pick") or ""), str(r.get("player/team") or "")
            who = "" if pick.startswith(who_name) else f"{who_name} "
            if notify(f"{lab}: {who}{pick} {r.get('market') or ''}",
                      ease.alert_line(r).split(" — ", 1)[-1],
                      tags="white_check_mark" if r.get("verdict") == "PLAY" else "fire",
                      click=app_url):
                sent += 1
                if sent_rows is not None:
                    sent_rows.append(r)
        marked = []
        for entry, row in watch_hits or []:
            if notify(f"⭐ Watchlist hit: {watchlist.label(entry)}",
                      watchlist.hit_line(entry, row).split(" — ", 1)[-1],
                      tags="star", click=app_url):
                sent += 1
                marked.append((entry, row))
        return sent, marked
    push = ease.digest_push(
        worthy, [watchlist.hit_line(e, r) for e, r in watch_hits or []])
    if not push:
        return 0, []
    title, body = push
    if notify(title, body, tags="bell", click=app_url):
        if sent_rows is not None:
            sent_rows.extend(worthy)
        return 1, list(watch_hits or [])
    return 0, []


PRICE_ALERT_KEY = "price_alerts_v1"


def push_prices(boards, prefs, now, notify, app_url=""):
    """Push the price-first lines on boards pulled this run. Remembered only once the push went
    out, so a failed one tries again next run. Returns how many pushes were sent."""
    if prefs.get("mode") == "off" or not prefs.get("price", True) or not boards:
        return 0
    found = price_first.tonight(boards, core.BOOK_WEIGHT, signals.stale_flag, now)
    title, body, sent = price_first.alert_push(
        found, credit_pace.as_dict(core.setting_fresh(PRICE_ALERT_KEY)), now)
    if not title or not notify(title, body, tags="moneybag", click=app_url):
        return 0
    core.save_setting(PRICE_ALERT_KEY, sent)
    return 1


def _heartbeat_gap():
    """Minutes since the last successful pull, or None when there isn't one yet."""
    raw = core.setting("pull_ok_at")
    if not raw:
        return None
    try:
        gap = (datetime.now(timezone.utc) - core.ts(raw)).total_seconds() / 60
    except (TypeError, ValueError):
        return float("inf")  # corrupt stamp is not a healthy heartbeat
    return gap if gap >= -5 else float("inf")  # far-future stamp likewise

# The pull is scheduled every 30 minutes from 13:00 to 05:30 UTC
# (.github/workflows/pull-odds.yml), so nothing is due in between.
QUIET_UTC = (5.5, 13.0)


def _due_gap(gap, now):
    """The part of the last `gap` minutes when a pull was due. The planned
    overnight pause used to count, so every morning's first run pushed a false
    "missed a run"."""
    if gap is None or gap == float("inf") or gap <= 0:
        return gap
    start = now - timedelta(minutes=gap)
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    quiet = 0.0
    while day <= now:
        a, b = (day + timedelta(hours=h) for h in QUIET_UTC)
        quiet += max(0.0, (min(b, now) - max(a, start)).total_seconds() / 60)
        day += timedelta(days=1)
    return gap - quiet


def only_tracked(sport, events, tracked, watch_only=None):
    """(events to pull, how many were skipped). A watch-only sport keeps only
    games on the watchlist or with a saved bet; other sports keep them all."""
    watch_only = WATCH_ONLY if watch_only is None else watch_only
    if sport not in watch_only:
        return list(events), 0
    keep = [e for e in events if e.get("id") in tracked]
    return keep, len(events) - len(keep)


CLOSING_MIN = 90  # boards inside this window are the closing capture: pull first


def tier_of(mins_to_start):
    """0 = closing tier (<=90m), 1 = everything else due."""
    return 0 if 0 < mins_to_start <= CLOSING_MIN else 1


def _mins(job, now):
    return (core.ts(job["game"]["commence_time"]) - now).total_seconds() / 60


def order_due(jobs, now):
    """Closing tier first (soonest first inside a tier), recomputed at `now`
    so a game that slipped inside 90m while earlier sports were collected
    still jumps the queue."""
    return sorted(jobs, key=lambda j: (tier_of(_mins(j, now)), _mins(j, now)))


def run_due(jobs, handler, now_fn=None):
    """Run due board pulls in closing-first order. handler(job, mins) ->
    "pulled" | "credit" | "paced" | "failed". Pure orchestration (testable):

    - now is recomputed before every job; a game that started while
      earlier boards pulled is skipped, never pulled late;
    - a failure or credit shortage in the lower tier never blocks a
      closing board (closes already ran first, and we continue);
    - if a CLOSING board can't afford its pull, lower-tier boards are
      skipped too (don't spend the reserve a cheaper close might need),
      but other closing boards still get their chance.
    Returns coverage counters."""
    now_fn = now_fn or (lambda: datetime.now(timezone.utc))
    counters = {"due": len(jobs), "closing_due": 0, "pulled": 0,
                "closing_pulled": 0, "skipped_started": 0,
                "skipped_credit": 0, "skipped_paced": 0, "failed": 0}
    jobs = order_due(jobs, now_fn())
    counters["closing_due"] = sum(tier_of(_mins(j, now_fn())) == 0 for j in jobs)
    closing_credit_blocked = False
    for job in jobs:
        mins = _mins(job, now_fn())  # recompute: time passed during pulls
        if mins <= 0:
            counters["skipped_started"] += 1
            continue
        tier = tier_of(mins)
        if closing_credit_blocked and tier > 0:
            counters["skipped_credit"] += 1
            continue
        status = handler(job, mins)
        if status == "pulled":
            counters["pulled"] += 1
            counters["closing_pulled"] += tier == 0
        elif status == "credit":
            counters["skipped_credit"] += 1
            if tier == 0:
                closing_credit_blocked = True
        elif status == "paced":
            counters["skipped_paced"] += 1
        else:
            counters["failed"] += 1
    return counters


def scheduled_every_min(props_every_min=PROPS_EVERY_MIN, reuse=None):
    """Board re-pull cadence for the scheduled pull.

    reuse_min() defaults to "all day" (10**6) when Justin never touched the
    Settings reuse choice, and the old max(PROPS_EVERY, min(reuse, 1440))
    turned that default into a 24h cadence: a morning opening board sat
    stale until the pregame window (the 11h-old board). An unset/all-day
    reuse is a manual-pull preference, not a scheduled-freshness one, so
    anything beyond 12h falls back to PROPS_EVERY_MIN. An explicit shorter
    reuse still stretches the cadence, capped at 12h."""
    try:
        reuse = float(reuse)
    except (TypeError, ValueError):
        reuse = None
    if reuse is None or reuse > 720:
        return max(60, props_every_min)
    return max(60, props_every_min, min(int(reuse), 720))


def main_lines_due(mins_list, now, all_boards_due=False, last_at=None):
    """Whether this run spends credits on the all-games main-lines call
    (h2h/spreads/totals snapshots for line movement / CLV).

    It used to run every 30m for every sport with a game inside 14h:
    3 markets x regions per sport per run, ~200 credits/day/sport, most
    of it re-snapshotting far-out games whose boards weren't due. Now:
    - every soon game is getting a board pull anyway -> skip (the board
      pull includes main markets and snapshots them itself);
    - nearest game <=8h -> hourly. (It was every run inside 3h until Dec 26
      2026. At 6 credits a sport that was up to half a day's budget, and the
      closing board inside 45 minutes saves the main lines again anyway. An
      hourly look still always lands in the 90-minute closing window.);
    - >8h -> every 4h (opening snapshot still lands
      >=10h before start for a game entering the 14h window).
    Deterministic on the clock, so a missed run self-heals next run.
    last_at (ISO of the last SUCCESSFUL main-lines save for the sport,
    False = never) overrides the clock: a failed/skipped slot retries
    next run instead of waiting for the next clock slot, and a sport
    seen for the first time snapshots its opening lines immediately."""
    mins = [m for m in (mins_list or []) if m is not None and m > 0]
    if not mins or all_boards_due:
        return False
    nearest = min(mins)
    if last_at is not None:
        if not last_at:
            return True
        interval = 60 if nearest <= 480 else 240
        try:
            age = (now - core.ts(last_at)).total_seconds() / 60
        except Exception:
            return True
        return age >= interval - 5
    if nearest <= 480:
        return now.minute < 30
    return now.hour % 4 == 0 and now.minute < 30


def load_main_last(fresh=False):
    """{sport: ISO of the last saved main-lines snapshot}. Saved as JSON
    text: reading it back as a dict only (as before Dec 18 2026) always
    saw {}, so every sport looked never snapshotted and main lines were
    pulled every run (about 1,000 credits a day) instead of on
    main_lines_due's cadence."""
    try:
        raw = core.setting_fresh("main_lines_last") if fresh \
            else core.setting("main_lines_last")
        return credit_pace.as_dict(raw)
    except Exception:
        return {}


def main():
    _pull_started = time.monotonic()
    if not (core.odds_key() and core.SB_ON):
        print("Missing ODDS_API_KEY / SUPABASE_URL / SUPABASE_KEY secrets — nothing to do.")
        core.notify("Odds pull did not run", "Missing ODDS_API_KEY or Supabase secrets.", tags="warning")
        return 1
    now = datetime.now(timezone.utc)
    gap = _due_gap(_heartbeat_gap(), now)
    if gap is not None and gap > 75:
        core.notify("No clean odds pull lately",
                    "There is no readable time for the last clean pull." if gap == float("inf") else
                    f"No pull has finished without errors for {gap:.0f} minutes of scheduled time. "
                    "One is due every 30 minutes.",
                    tags="warning")
    try:
        clicked, watched = watchlist.tracked_event_id_sets(core.sb)
    except Exception as e:
        print("tracked games lookup failed:", redact(e))
        clicked, watched = set(), set()
    tracked = clicked | watched  # closing capture; cadence differs below
    # Games hit by injury news since their board was pulled (queued by the live monitor).
    try:
        import news_repull
        news = news_repull.news_minutes(core.setting_fresh(news_repull.STATE_KEY), now)
        if news:
            print("injury news queued for", len(news), "game(s)")
    except Exception as e:
        print("news queue read failed:", redact(e))
        news = {}
    _watch_rows, _closing_ids, _alert_rows = [], set(), []
    _price_boards = {}
    failures = []
    # Seed balance with the FREE key check before any spend; unknown
    # balance skips odds work but grading/backfill still run below.
    _ok, _left, _used, _msg = core.check_odds_key(core.odds_key())
    left = core.parse_credits(_left) if _ok else None
    if left is None:
        print("credits unknown/unverified; skipping odds pulls this run")
        failures.append("credits unknown; odds pulls skipped")
    def refresh_credits():
        """Free key check: restore a known balance after an error/header
        miss so one failure doesn't block every later closing board.
        Returns int or None (unknown = fail closed, as before)."""
        try:
            ok, left_, _u, _m = core.check_odds_key(core.odds_key())
            return core.parse_credits(left_) if ok else None
        except Exception:
            return None

    # Collect due boards across ALL sports first, then pull closing-tier
    # (<=90m) first: a slow/failed/expensive lower-tier board in an early
    # sport must never eat the window or credits of a game about to start.
    due_jobs, not_due = [], 0
    main_pulled = main_skipped = 0
    games_seen = main_line_games = snapshot_rows_saved = 0
    main_last = load_main_last()
    # Daily pacing: start today's tally (or re-base after a refill).
    today = now.astimezone(core.LOCAL_TZ).date()
    try:
        pace = credit_pace.as_dict(core.setting_fresh(credit_pace.STATE_KEY))
    except Exception:
        pace = {}
    pace, pace_changed = credit_pace.roll(pace, today, left)
    if pace_changed:
        try:
            core.save_setting(credit_pace.STATE_KEY, pace)
        except Exception as e:
            print("credit pace save failed (non-fatal):", redact(e))

    reserve = tonight_reserve(tracked, now) if PACE and left is not None else 0

    def paced(est, mins_to_start):
        """Today's pace allows this spend (last-minute work always does)."""
        return not PACE or credit_pace.allows(
            pace, today, left, est, MIN_CREDITS, mins_to_start, RESET_DAY, reserve)
    if PACE and left is not None:
        _p = credit_pace.summary(pace, today, left, MIN_CREDITS, RESET_DAY)
        print(f"credit pace: {_p['budget']} for today, {_p['spent']} used, "
              f"{reserve} kept for tonight's closing pulls, plan resets {_p['resets']}"
              + ("" if _p["reset_day_known"] else " (assumed; set CREDIT_RESET_DAY)"))
    for sport in SPORTS:
        if sport not in core.SPORTS:
            failures.append(f"unknown PULL_SPORTS entry: {sport}"); continue
        key, espn, _ = core.SPORTS[sport]
        try:
            events = core.list_events(sport)
        except Exception as e:
            print(sport, "events failed:", redact(e))
            failures.append(f"{sport} events: {redact(e)}")
            continue
        # Every game inside the opening window gets main-line snapshots
        # (opening -> closing -> CLV), no clicking required. Only full
        # props boards are watch-only for college (per-game credit cost).
        events = [e for e in events if isinstance(e, dict) and e.get("id")
                  and core.pricing.instant(e.get("commence_time")) is not None] \
            if isinstance(events, list) else []
        _seen_ev, _uniq = set(), []
        for e in events:  # duplicate event rows would pull/alert the game twice
            if e["id"] not in _seen_ev:
                _seen_ev.add(e["id"]); _uniq.append(e)
        events = _uniq
        upcoming = [e for e in events
                    if now < core.ts(e["commence_time"])
                    < now + timedelta(hours=OPENING_WINDOW_H)]
        games_seen += len(upcoming)
        soon = [e for e in upcoming
                if core.ts(e["commence_time"])
                < now + timedelta(hours=BOARD_WINDOW_H)]
        soon, skipped_untracked = only_tracked(sport, soon, tracked)
        if skipped_untracked:
            print(sport, skipped_untracked, "college boards skipped: not on the watchlist (main lines still captured for all)")
        if not upcoming:
            print(sport, f"no games in the next {OPENING_WINDOW_H}h")
            continue

        # 1. Boards first: which games are due decides whether the
        # main-lines call is needed at all (a due board snapshots the
        # main markets itself).
        boards = {}
        if soon:
            try:
                boards = core.load_boards(sport, [e["id"] for e in soon], strict=True)
            except Exception as e:
                # Partial sport failure: board due-ness is unknown (don't
                # re-pull blind), but main-line opening/closing snapshots
                # below must still land for this sport.
                print(sport, "load boards failed:", redact(e))
                failures.append(f"{sport} load boards: {redact(e)}")
                boards = None
        every = scheduled_every_min(PROPS_EVERY_MIN, core.reuse_min())
        markets = sched_markets(sport)
        due_here = []
        for g in soon if boards is not None else []:
            mins_to_start = (core.ts(g["commence_time"]) - now).total_seconds() / 60
            b = boards.get(g["id"])
            age = core.board_age_min(b) if b else None
            due = watchlist.pull_due(g["id"], mins_to_start, age,
                                     clicked, watched,
                                     pregame_min=PREGAME_MIN, every_min=every, news=news)
            if not due:
                not_due += 1
                continue
            due_here.append({"sport": sport, "game": g, "board": b,
                             "markets": markets, "est": board_est(sport),
                             "news": bool(b) and news_due(g["id"], age, mins_to_start, news)})

        # 2. Main lines for all soon games at once -> snapshots for line
        # movement / CLV, on the cadence in main_lines_due().
        mins_list = [(core.ts(e["commence_time"]) - now).total_seconds() / 60
                     for e in upcoming]
        # Skip only when every upcoming game is getting a board pull
        # (boards snapshot main markets themselves); games outside the
        # board window or watch-only college games still need this call
        # for their opening/closing main lines.
        if main_lines_due(mins_list, now,
                          all_boards_due=len(due_here) == len(upcoming),
                          last_at=main_last.get(sport, False)):
            main_est = 3 * core.region_count(SHARP, EXCH)
            # Credit exhaustion mid-pull: main lines must not eat the
            # reserve closing-tier boards (<=90m) still need this run.
            closing_reserve = sum(
                j["est"] for j in due_here
                if (core.ts(j["game"]["commence_time"]) - now).total_seconds() <= 90 * 60)
            if not paced(main_est, min(m for m in mins_list if m > 0)):
                main_skipped += 1
                print(sport, "main lines held: today's credit budget is used")
            elif credits_ok(left, main_est + closing_reserve):
                try:
                    games, left = core.get(f"{core.BASE}/{key}/odds", apiKey=core.odds_key(),
                                           **core.scope_params(core.regions_for(SHARP, EXCH)),
                                           markets="h2h,spreads,totals", oddsFormat="american")
                    rows = []
                    upcoming_ids = {e["id"] for e in upcoming}
                    for g in games if isinstance(games, list) else []:
                        if isinstance(g, dict) and g.get("id") in upcoming_ids:
                            base = {"sport": sport, "event_id": g["id"]}
                            rows += [{**base, **r} for r in core.analyze(g, sport, 30)[0]]
                    snap = core.line_moves(rows) or {}
                    if snap.get("error"):
                        # Not saved = not captured: record it, don't stamp
                        # last-success, so the next run retries the save.
                        failures.append(f"{sport} main-line snapshots: {snap['error']}")
                        print(sport, "main-line snapshot save failed:", redact(snap["error"]))
                    else:
                        main_pulled += 1
                        main_line_games += len({r["event_id"] for r in rows})
                        snapshot_rows_saved += snap.get("saved", 0)
                        main_last[sport] = datetime.now(timezone.utc).isoformat()
                    left = core.parse_credits(left)
                    if left is None:
                        left = refresh_credits()
                        print(sport, "main lines: credit header missing; balance",
                              "recovered" if left is not None else "unknown, stopping odds work")
                    print(sport, "main lines:", len(rows), "credits left:", left)
                except Exception as e:
                    left = refresh_credits()  # known balance or fail closed
                    print(sport, "main lines failed:", redact(e))
                    failures.append(f"{sport} main lines: {redact(e)}")
            else:
                main_skipped += 1
                print(sport, "main lines skipped: credits unknown/below floor")
        else:
            main_skipped += 1
        due_jobs.extend(due_here)

    def pull_one(job, mins_to_start):
        nonlocal left, snapshot_rows_saved
        sport, g, b, markets = job["sport"], job["game"], job["board"], job["markets"]
        if not credits_ok(left, job["est"]):
            print(sport, g["id"], "skipped: credits unknown/below floor", MIN_CREDITS,
                  f"({mins_to_start:.0f}m to start)")
            return "credit"
        # Injury news can't wait for tomorrow's budget: like closing pulls it answers only to the
        # floor above. news_repull caps it at MAX_PER_DAY games a day.
        if not job.get("news") and not paced(job["est"], mins_to_start):
            print(sport, g["id"], "held: today's credit budget is used",
                  f"({mins_to_start:.0f}m to start)")
            return "paced"
        before = known_verdicts(g["id"])
        try:
            fn = core.refresh_game if b is not None else core.load_game
            gv = fn(sport, g, markets, SHARP, EXCH, 30, MIN_PROB, alts=ALTS, team_props=TEAM_PROPS)
        except Exception as e:
            left = refresh_credits()
            print(sport, g["id"], "board failed:", redact(e), "credits left:", left)
            failures.append(f"{sport} {g.get('id')}: {redact(e)}")
            return "failed"
        left = core.parse_credits(gv.get("credits"))
        if left is None:
            left = refresh_credits()
            if left is None:
                print(sport, "credit header missing after board; balance unknown")
        snapshot_rows_saved += gv.get("snapshots_saved", 0)
        _watch_rows.extend(gv.get("rows", []))
        if mins_to_start <= price_first.WINDOW_H * 60:
            _price_boards[g["id"]] = {k: gv.get(k) for k in ("game", "rows", "pulled")}
        if g["id"] in tracked and mins_to_start <= PREGAME_MIN:
            _closing_ids.add(g["id"])
        # Collect, don't push yet: one digest for the whole run (all
        # sports + watchlist hits) instead of up to 6 pushes per game.
        # ALERT_HIGH env is only the pre-Settings default level now;
        # sensitivity filtering happens in send_alerts.
        save_error = gv.get("save_error")
        after = None if save_error else known_verdicts(g["id"])
        new = collect_alerts(gv["rows"], before, after, save_error, failures)
        _alert_rows.extend(new)
        print(sport, gv["game"]["away_team"], "@", gv["game"]["home_team"], "rows:", len(gv["rows"]),
              "new alerts:", len(new), "credits left:", left,
              f"({mins_to_start:.0f}m to start)")
        if save_error:
            # Pulled but not fully saved (board/picks/snapshots): count it
            # failed so coverage/heartbeat stay honest and the next due
            # run re-captures instead of trusting a hole in the record.
            return "failed"
        return "pulled"

    coverage = run_due(due_jobs, pull_one)
    coverage["not_due"] = not_due
    coverage["credits_left"] = left
    coverage["min_credits"] = MIN_CREDITS
    coverage["main_lines_pulled"] = main_pulled
    coverage["main_lines_skipped"] = main_skipped
    coverage["games_seen"] = games_seen
    coverage["main_line_games"] = main_line_games
    coverage["snapshot_rows_saved"] = snapshot_rows_saved
    if PACE and left is not None:
        coverage["pace"] = {**credit_pace.summary(pace, today, left, MIN_CREDITS, RESET_DAY),
                            "closing_reserve": reserve}
    try:
        # Merge over a fresh read (newest stamp per sport wins): saving
        # this run's stale dict whole would clobber a concurrent run's
        # newer per-sport stamps and re-spend main-line credits.
        fresh = load_main_last(fresh=True)
        merged = dict(fresh)
        for sport_, stamp in main_last.items():
            cur = merged.get(sport_)
            if not cur or str(stamp) > str(cur):
                merged[sport_] = stamp
        if merged != fresh:
            core.save_setting("main_lines_last", merged)
    except Exception as e:
        print("main-lines last-success save failed (non-fatal):", redact(e))
    coverage["board_every_min"] = scheduled_every_min(PROPS_EVERY_MIN,
                                                      core.reuse_min())
    print("pull coverage:", coverage)
    try:
        core.save_setting("pull_coverage",
                          {"at": datetime.now(timezone.utc).isoformat(), **coverage})
    except Exception as e:
        print("pull coverage save failed (non-fatal):", redact(e))

    # 3b. One alert push for the whole run: new PLAY/HIGH rows from every
    # sport plus watchlist price-target hits, filtered by Settings ->
    # Phone alerts (digest / each / off, PLAY-only, minimum chance).
    # Closing capture stamps for tracked games ride along here.
    try:
        prefs = ease.parse_alert_prefs(
            core.setting(ease.ALERT_SETTING_KEY),
            default_level="high" if ALERT_HIGH else "play")
        if core.active_profile().get("id") == "justin":
            core.cap_day_units(_alert_rows, fresh=True)  # push the stake the app will show
        hits = watchlist.pending_hits(core.sb, _watch_rows, now=now)
        ledger = load_alert_ledger()
        alert_rows = filter_unalerted(
            _alert_rows + pending_alert_rows(ledger), ledger)
        worthy = [r for r in alert_rows if ease.alert_worthy(r, prefs)]
        sent_rows = []
        sent, marked = send_alerts(alert_rows, hits, prefs, core.notify,
                                   app_url=APP_URL, sent_rows=sent_rows)
        if prefs.get("mode") != "off" and worthy:
            try:
                core.save_setting(ALERT_LEDGER_KEY,
                                  record_alerts(ledger, worthy, sent_rows))
            except Exception as e:
                # Push may have gone out unrecorded: surface it (heartbeat
                # must not stay green) but still mark watchlist/closing.
                failures.append(f"alert ledger save: {redact(e)}")
        if sent:
            print("alert pushes sent:", sent, f"({prefs['mode']})",
                  "watchlist hits:", len(hits))
        try:
            watchlist.mark_hits(core.sb, marked, now=now)
        except Exception as e:
            failures.append(f"watchlist mark: {redact(e)}")
        for eid in _closing_ids:
            try:
                watchlist.mark_closing(core.sb, eid, when=now)
            except Exception as e:
                failures.append(f"closing mark {eid}: {redact(e)}")
    except Exception as e:
        print("alert/watchlist check failed:", redact(e))
        failures.append(f"alerts: {redact(e)}")  # a silent alert outage kept heartbeat green

    try:
        if push_prices(_price_boards, ease.parse_alert_prefs(core.setting(ease.ALERT_SETTING_KEY)),
                       datetime.now(timezone.utc), core.notify, APP_URL):
            print("best-price push sent")
    except Exception as e:
        print("best-price push failed:", redact(e))
        failures.append(f"best prices: {redact(e)}")

    # Lineup check for games about an hour out. The live monitor does this every
    # 10 minutes in the evening; this covers weekday afternoons.
    try:
        import lineup_auto
        print("auto lineup check:", lineup_auto.run(core, sports=[s for s in SPORTS if s in core.SPORTS]))
    except Exception as e:
        print("auto lineup check failed (non-fatal):", redact(e))
    # 4. Grading.
    try:
        print("graded picks:", core.grade_pending(300), "graded bets:", core.grade_bets(),
              "graded tickets:", core.grade_tickets())
        g, n = core.grade_boards()
        print("graded boards:", g, "games,", n, "bets saved for learning")
    except Exception as e:
        print("grading failed:", redact(e))
        failures.append(f"grading: {redact(e)}")
    # 5. CLV, computed and saved automatically after grading: model CLV
    # over the last 14 days of graded picks vs the qualifying close
    # (last fair look <=90m before start). Saved to props_settings so
    # the status line shows it without Justin opening Record; a failure
    # is recorded and retried next pull, never silently stale.
    try:
        since = (now - timedelta(days=14)).isoformat()
        # Paged: one read stops at 1000 rows, so "14 days" quietly meant
        # the newest 1000 graded picks (clv eligible read exactly 1000).
        graded = core._paged("props_picks", {
            "select": "event_id,market,selection,side,point,price,commence_time",
            "result": "in.(win,loss)", "commence_time": f"gte.{since}",
            "order": "commence_time.desc"}, cap=20000) or []
        clv = core.closing_line_value(graded) if graded else None
        if clv is not None:
            core.save_setting("clv_status", {
                "at": datetime.now(timezone.utc).isoformat(),
                "window_days": 14, **clv})
            print("CLV saved:", clv)
    except Exception as e:
        print("CLV save failed (will retry next pull):", redact(e))
        failures.append(f"clv: {redact(e)}")
    # 6. One-time 5-week stats backfill (auto_backfill.py): bounded chunks
    # after all odds/grading work, progress in props_settings, never fatal.
    try:
        core.save_setting("feeds_snapshot", {
            "at": datetime.now(timezone.utc).isoformat(),
            "feeds": ["lineups/goalies", "rest/travel", "stadium weather",
                      "officials crew", "NFL red-zone/pressure snapshot",
                      "NBA rotation context"],
            "failures": len(failures),
            "boards_pulled": coverage.get("pulled"),
            "closing_pulled": coverage.get("closing_pulled"),
            "credits_left": left})
    except Exception as e:
        print("feeds snapshot failed (non-fatal):", redact(e))
    try:
        import usage_feeds
        print("NFL usage snapshot:", usage_feeds.refresh_snapshot(core))
    except Exception as e:
        print("NFL usage snapshot failed (non-fatal):", redact(e))
    try:
        import sim_cal
        sim_cal.refit_from_core(core)
    except Exception as e:
        print("sim CAL refit failed (will retry next pull):", redact(e))
    # Full-database guard: stat loading is the part of the pull that
    # grows the database, so it pauses near the free plan's 500 MB.
    # Picks, grading and learning above have already written.
    try:
        db_space = core.db_space_check()
    except Exception as e:
        print("database size check failed (non-fatal):", redact(e))
        db_space = {"mb": None, "paused": False}
    if db_space.get("mb") is not None:
        print(f"database size: {db_space['mb']:.0f} of "
              f"{db_space.get('limit_mb', 500)} MB")
    if db_space.get("paused"):
        print(f"auto-backfill and history warehouse paused: database at "
              f"{db_space['mb']:.0f} MB, pause point "
              f"{db_space.get('pause_mb', 0):.0f} MB")
    else:
        try:
            import auto_backfill
            auto_backfill.run_from_pull(core)
        except Exception as e:
            print("auto-backfill failed (will retry next pull):", redact(e))
    # 7. Historical stats warehouse (history_warehouse.py): free
    # multi-season reference data, bounded budget, zero odds credits,
    # never fatal. Reference/training data only -- live probabilities
    # do not read it until the walk-forward gate passes. Off unless the
    # HISTORY_WAREHOUSE variable is "on": its rows filled the free
    # database on Dec 17 2026.
    # Elapsed guard: warehouse (5m) + shadow (4m) budgets stack on
    # top of board work inside a 20-minute workflow timeout. If the
    # odds work already ran long, skip the training steps this pull
    # so the heartbeat below always saves and the next scheduled
    # pull is not queued behind a killed run. Boards/alerts/grading
    # above are already saved either way.
    if time.monotonic() - _pull_started > 600:
        print("history warehouse skipped this pull "
              "(odds work already took over 10 minutes; resumes next pull)")
    else:
        try:
            if not db_space.get("paused"):
                import history_warehouse
                history_warehouse.run_from_pull(core)
        except Exception as e:
            print("history warehouse failed (will retry next pull):", redact(e))
    # 8. Shadow trainer (shadow_trainer.py): refits history-trained
    # challengers as warehouse chunks land, shadow-scores upcoming
    # picks, grades them when finals land. Bounded budget, zero odds
    # credits, never fatal, and live probabilities never read it --
    # promotion needs the walk-forward gate plus Justin's approval.
    if time.monotonic() - _pull_started > 840:
        print("shadow trainer skipped this pull (over 14 minutes "
              "elapsed; resumes next pull)")
    else:
        try:
            import shadow_trainer
            shadow_trainer.run_from_pull(core)
        except Exception as e:
            print("shadow trainer failed (will retry next pull):", redact(e))
    if not failures:
        try:
            core.save_setting("pull_ok_at", datetime.now(timezone.utc).isoformat())
        except Exception as e:
            print("could not save pull heartbeat:", redact(e))
            failures.append(f"heartbeat: {redact(e)}")
    if failures:
        core.notify("Odds pull had failures", "\n".join(failures)[:1500], tags="warning")
        print("failures:", len(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main() or 0)

