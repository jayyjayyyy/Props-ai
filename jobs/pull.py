"""Scheduled odds pulls (run by .github/workflows/pull-odds.yml every 30 minutes).

Each run, for every sport in PULL_SPORTS:
  1. Main lines for every upcoming game in one cheap call -> line-movement snapshots.
  2. Full props board (all 5 gates) for today's games when it's due:
       - the first time we see the game ("opening"),
       - again inside the last PREGAME_MIN minutes before start ("closing" + lineup news),
       - otherwise every PROPS_EVERY_MIN minutes.
     Boards are saved to Supabase, so the app's home screen costs no credits.
  3. Push alert (ntfy) for every bet that newly becomes PLAY or HIGH %.
  4. Grades finished picks and your placed bets.
  5. Grades every bet on each finished game's last pre-game board (props_outcomes) so learn() trains on
     the whole board, not just the picks.

Settings (GitHub repo -> Settings -> Secrets and variables -> Actions):
  secrets:   ODDS_API_KEY, SUPABASE_URL, SUPABASE_KEY, NTFY_TOPIC (optional)
  variables: PULL_SPORTS, PROPS_EVERY_MIN, PREGAME_MIN, MIN_CREDITS, MIN_PROB, ALERT_HIGH,
             PULL_SHARP, PULL_EXCHANGES, PULL_ALTS
"""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402
import watchlist  # noqa: E402

env = lambda k, d: os.environ.get(k) or d
SPORTS = [s.strip() for s in env("PULL_SPORTS", "NBA,NHL,NFL,NCAAB,NCAAF").split(",") if s.strip()]
def _env_int(k, d):
    try:
        return int(env(k, str(d)))
    except ValueError:
        return d
PROPS_EVERY_MIN = _env_int("PROPS_EVERY_MIN", 240)
PREGAME_MIN = _env_int("PREGAME_MIN", 75)
MIN_CREDITS = max(0, _env_int("MIN_CREDITS", 1500))
MIN_PROB = _env_int("MIN_PROB", 60)
ALERT_HIGH = env("ALERT_HIGH", "1") == "1"
SHARP = env("PULL_SHARP", "1") == "1"
EXCH = env("PULL_EXCHANGES", "0") == "1"
ALTS = env("PULL_ALTS", "0") == "1"
TEAM_PROPS = env("PULL_TEAM_PROPS", "1") == "1"
APP_URL = env("APP_URL", "https://props-ai-justin.streamlit.app")


def credits_ok(left, est=0):
    """Fail CLOSED: unknown/garbage balance never authorizes a spend,
    and the estimated cost must fit above the reserve floor."""
    n = core.parse_credits(left)
    return n is not None and n - max(0, est) >= MIN_CREDITS


def known_keys(event_id):
    try:
        return {p["pick_key"] for p in core.sb("GET", "props_picks", params={
            "select": "pick_key", "event_id": f"eq.{event_id}"}) or []}
    except Exception:
        return None  # unknown: suppress new alerts, do not re-send


def _heartbeat_gap():
    """Minutes since the last successful pull, or None when there isn't one yet."""
    raw = core.setting("pull_ok_at")
    if not raw:
        return None
    try:
        return (datetime.now(timezone.utc) - core.ts(raw)).total_seconds() / 60
    except (TypeError, ValueError):
        return None


def main():
    if not (core.odds_key() and core.SB_ON):
        print("Missing ODDS_API_KEY / SUPABASE_URL / SUPABASE_KEY secrets — nothing to do.")
        core.notify("Odds pull did not run", "Missing ODDS_API_KEY or Supabase secrets.", tags="warning")
        return 1
    gap = _heartbeat_gap()
    if gap is not None and gap > 75:
        core.notify("Odds pull missed a run",
                    f"The last successful pull was {gap:.0f} minutes ago. The schedule is every 30 minutes.",
                    tags="warning")
    now = datetime.now(timezone.utc)
    try:
        clicked, watched = watchlist.tracked_event_id_sets(core.sb)
    except Exception as e:
        print("tracked games lookup failed:", e)
        clicked, watched = set(), set()
    tracked = clicked | watched  # closing capture; cadence differs below
    _watch_rows, _closing_ids = [], set()
    failures = []
    # Seed balance with the FREE key check before any spend; unknown
    # balance skips odds work but grading/backfill still run below.
    _ok, _left, _used, _msg = core.check_odds_key(core.odds_key())
    left = core.parse_credits(_left) if _ok else None
    if left is None:
        print("credits unknown/unverified; skipping odds pulls this run")
        failures.append("credits unknown; odds pulls skipped")
    for sport in SPORTS:
        if sport not in core.SPORTS:
            failures.append(f"unknown PULL_SPORTS entry: {sport}"); continue
        key, espn, _ = core.SPORTS[sport]
        try:
            events = core.list_events(sport)
        except Exception as e:
            print(sport, "events failed:", e)
            failures.append(f"{sport} events: {e}")
            continue
        soon = [e for e in events if now < core.ts(e["commence_time"]) < now + timedelta(hours=14)]
        if not soon:
            print(sport, "no games in the next 14h")
            continue

        # 1. Main lines for all of them at once (cheap) -> snapshots for line movement / CLV.
        main_est = 3 * len(core.regions_for(SHARP, EXCH))
        if credits_ok(left, main_est):
            try:
                games, left = core.get(f"{core.BASE}/{key}/odds", apiKey=core.odds_key(),
                                       regions=core.regions_for(SHARP, EXCH),
                                       markets="h2h,spreads,totals", oddsFormat="american")
                rows = []
                for g in games:
                    if g["id"] in {e["id"] for e in soon}:
                        base = {"sport": sport, "event_id": g["id"]}
                        rows += [{**base, **r} for r in core.analyze(g, sport, 30)[0]]
                core.line_moves(rows)
                left = core.parse_credits(left)
                if left is None:
                    print(sport, "main lines: credit header missing; stopping odds work")
                print(sport, "main lines:", len(rows), "credits left:", left)
            except Exception as e:
                left = None  # balance unknown after error: stop spending
                print(sport, "main lines failed:", e)
                failures.append(f"{sport} main lines: {e}")

        # 2. Props boards when due.
        try:
            boards = core.load_boards(sport, [e["id"] for e in soon], strict=True)
        except Exception as e:
            print(sport, "load boards failed:", e)
            failures.append(f"{sport} load boards: {e}")
            continue
        # Follow the app's "Reuse a saved pull for" setting: no re-pulls before then,
        # except the one pre-game pull (lineups and late news).
        every = max(PROPS_EVERY_MIN, min(core.reuse_min(), 24 * 60))
        markets = core.PROP_MARKETS[sport][:core.DEFAULT_PROPS[sport]]
        for g in soon:
            mins_to_start = (core.ts(g["commence_time"]) - now).total_seconds() / 60
            b = boards.get(g["id"])
            age = core.board_age_min(b) if b else None
            # Watchlisted games keep the 30m price-check cadence; a game
            # Justin merely clicked only forces a refresh inside the
            # <=90m closing window (clicked games were burning credits
            # all day at watchlist cadence).
            due = watchlist.pull_due(g["id"], mins_to_start, age,
                                     clicked, watched,
                                     pregame_min=PREGAME_MIN, every_min=every)
            if not due:
                continue
            est = (len(markets) + (len(core.TEAM_PROPS.get(sport, [])) if TEAM_PROPS else 0)) \
                * len(core.regions_for(SHARP, EXCH)) + 3
            if not credits_ok(left, est):
                print("Stopping props pulls: credits unknown/below floor", MIN_CREDITS)
                break
            before = known_keys(g["id"])
            try:
                fn = core.refresh_game if b is not None else core.load_game  # re-pull only markets that moved
                gv = fn(sport, g, markets, SHARP, EXCH, 30, MIN_PROB, alts=ALTS, team_props=TEAM_PROPS)
            except Exception as e:
                left = None  # unknown after error; do not keep spending
                print(sport, g["id"], "board failed:", e)
                failures.append(f"{sport} {g.get('id')}: {e}")
                break
            left = core.parse_credits(gv.get("credits"))
            if left is None:
                print(sport, "credit header missing after board; stopping odds work")
            _watch_rows += gv.get("rows", [])
            if g["id"] in tracked and mins_to_start <= PREGAME_MIN:
                _closing_ids.add(g["id"])
            new = [r for r in gv["rows"] if r["verdict"] == "PLAY" or (ALERT_HIGH and r["verdict"] == "HIGH")]
            new = [r for r in new if before is not None and core.pk(r) not in before]
            print(sport, gv["game"]["away_team"], "@", gv["game"]["home_team"], "rows:", len(gv["rows"]),
                  "new alerts:", len(new), "credits left:", left)
            for r in sorted(new, key=lambda r: (r["verdict"] != "PLAY", -r["prob"]))[:6]:
                who = "" if r["pick"].startswith(r["player/team"]) else f"{r['player/team']} "
                lab = "✅ PLAY" if r["verdict"] == "PLAY" else "🔥 HIGH %"
                units = f" · {r['units']:g}u" if r["verdict"] == "PLAY" and r.get("units") else ""
                core.notify(f"{lab}: {who}{r['pick']} {r['market']}",
                            f"{r['prob']:.0f}% to hit · {r['best odds']} at {r['book']} · "
                            f"{r['ev']:+.1f}% EV{units}\n{r['game']} · {r['time']}",
                            tags="white_check_mark" if r["verdict"] == "PLAY" else "fire", click=APP_URL)

    # 3b. Watchlist price-target alerts against every board we hold, and stamp
    # closing capture for tracked games inside the pre-game window.
    try:
        sent = watchlist.check_and_alert(core.sb, _watch_rows, core.notify,
                                         app_url=APP_URL, now=now)
        if sent:
            print("watchlist alerts:", sent)
        for eid in _closing_ids:
            watchlist.mark_closing(core.sb, eid, when=now)
    except Exception as e:
        print("watchlist check failed:", e)

    # 4. Grading.
    try:
        print("graded picks:", core.grade_pending(300), "graded bets:", core.grade_bets(),
              "graded tickets:", core.grade_tickets())
        g, n = core.grade_boards()
        print("graded boards:", g, "games,", n, "bets saved for learning")
    except Exception as e:
        print("grading failed:", e)
        failures.append(f"grading: {e}")
    # 6. One-time 5-week stats backfill (auto_backfill.py): bounded chunks
    # after all odds/grading work, progress in props_settings, never fatal.
    try:
        core.save_setting("feeds_snapshot", {"at": datetime.now(timezone.utc).isoformat(),
                          "feeds": ["lineups/goalies", "rest/travel", "stadium weather"]})
    except Exception as e:
        print("feeds snapshot failed (non-fatal):", e)
    try:
        import sim_cal
        sim_cal.refit_from_core(core)
    except Exception as e:
        print("sim CAL refit failed (will retry next pull):", e)
    try:
        import auto_backfill
        auto_backfill.run_from_pull(core)
    except Exception as e:
        print("auto-backfill failed (will retry next pull):", e)
    if not failures:
        try:
            core.save_setting("pull_ok_at", datetime.now(timezone.utc).isoformat())
        except Exception as e:
            print("could not save pull heartbeat:", e)
            failures.append(f"heartbeat: {e}")
    if failures:
        core.notify("Odds pull had failures", "\n".join(failures)[:1500], tags="warning")
        print("failures:", len(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main() or 0)

