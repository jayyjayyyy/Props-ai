"""Live monitor (run by .github/workflows/live-monitor.yml every 10 minutes in game hours).

Watches ESPN's live scoreboards so grading happens as games play out, with no
app open and no odds credits:

0. Before tip (6 hours out): when a player is newly ruled OUT and it touches
   your bets or tonight's PLAY/HIGH picks, one push: his bets void, his
   teammates were priced with him playing. When he matters (a starter-level
   line on tonight's board, or he touches your bets or picks) his game is
   queued and the odds pull starts at once, so his teammates are re-priced
   and re-simmed without him within ~10 minutes (news_repull.py).
   About an hour out, and again each run until tip, the lineup check runs by
   itself (lineup_auto.py) and Explore shows the result.
1. Bets you placed: each run reads the live box score. The moment one is
   settled mid-game (an Over already cleared, an Under already passed, a
   player ruled out) you get a phone push. One push per bet, ever.
2. Finished games: graded within ~10 minutes of ESPN marking them final
   (picks, placed bets, tickets and the whole board for learning), instead
   of waiting for the 4-hour sweep. ESPN's completed flag is still required.
3. Sim training: when new boards were graded, the sim calibration refit runs
   (at most once every 2 hours; it reads every graded row).

Locked props are pushed live but only written to the record and the training
data once the game is final: saving an Over the moment it clears, before the
rest of the game's props settle, would feed learn() a lopsided half-game
(early wins on Overs, early losses on Unders) whenever it ran mid-game.

Needs SUPABASE_URL, SUPABASE_KEY; NTFY_TOPIC for pushes.
"""
import os
os.environ.setdefault("PROPS_JOB", "1")
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402
import news_repull  # noqa: E402
import price_first  # noqa: E402
import propline  # noqa: E402
import live_scores  # noqa: E402

LEDGER_KEY = "live_alert_ledger_v1"
REFIT_KEY = "live_sim_refit_at_v1"
REFIT_EVERY_H = 2
GRADE_MIN_AGE_H = 0.75   # earliest a game could be final; ESPN's completed flag decides
RECENT_FINAL_H = 8
SCRATCH_WINDOW_MIN = 360  # watch injury reports this long before tip (6h; was 2h until Dec 25 2026)


def _sports():
    raw = os.environ.get("PULL_SPORTS") or "NBA,NHL,NFL,MLB"
    return [s.strip().upper() for s in raw.split(",") if s.strip().upper() in core.SPORTS]


def slate(sport, now):
    """Today's ESPN games for a sport (NFL: the current week)."""
    path = core.SPORTS[sport][1]
    day = None if sport in ("NFL", "NCAAF") else live_scores.sports_day(now.astimezone(core.LOCAL_TZ))
    return live_scores.parse_games(live_scores.scoreboard(path, day))


find_game = live_scores.find_game


def open_bets(now):
    return live_scores.open_bets(now, hours=RECENT_FINAL_H)


def bet_key(b):
    return f"{b.get('id')}"


def watch_bets(by_sport, now, ledger, notify=core.notify):
    """Push once per bet when it settles (mid-game lock or final). Returns pushes sent."""
    sent, boxes = 0, {}
    for b in open_bets(now):
        sport = b.get("sport")
        g = find_game(by_sport.get(sport) or [], b.get("game"))
        if not g or g["state"] == "pre" or bet_key(b) in ledger:
            continue
        path = core.SPORTS[sport][1]
        if g["id"] not in boxes:
            raw = live_scores.summary(path, g["id"])
            boxes[g["id"]] = (live_scores.box_dict(raw), live_scores.parse_box(raw))
        bx, box = boxes[g["id"]]
        frac = live_scores.game_fraction(sport, box.get("period"), box.get("clock"))
        p = live_scores.live_props([{**b, "_mine": True}], bx, box["state"] or g["state"], frac)
        if not p or p[0]["tone"] not in ("hit", "dead"):
            continue
        p = p[0]
        side = {"Over": "O", "Under": "U"}.get(p["side"], p["side"])
        line = "" if p["line"] is None else f"{p['line']:g} "
        score = f"{g['away']['abbr']} {box['away']['score'] if box.get('away') else g['away']['score']}–" \
                f"{box['home']['score'] if box.get('home') else g['home']['score']} {g['home']['abbr']}"
        when = "final" if box["state"] == "post" else (box.get("short") or g["short"])
        what = "Parlay leg" if (b.get("legs_n") or 1) > 1 else "Bet"
        if p["status"] == "Not playing":
            title = f"⚪ {what} void: {p['player']} is out ({side} {line}{p['market']})"
        elif p["tone"] == "hit":
            title = f"✅ {what} {'won' if box['state'] == 'post' else 'locked'}: {p['player']} {side} {line}{p['market']}"
        else:
            title = f"❌ {what} {'lost' if box['state'] == 'post' else 'busted'}: {p['player']} {side} {line}{p['market']}"
        now_txt = "" if p["now"] is None else f"He has {p['now']:g}. "
        body = f"{now_txt}{score} ({when})."
        tag = "white_circle" if p["status"] == "Not playing" else \
            ("white_check_mark" if p["tone"] == "hit" else "x")
        if notify(title, body, tags=tag):
            ledger[bet_key(b)] = now.isoformat()
            sent += 1
    return sent


def board_for(sport, g):
    """(odds event id, ctx, players out when the board was pulled) for an ESPN game."""
    if not g.get("start"):
        return None, {}, set()
    lo = (g["start"] - timedelta(hours=8)).isoformat()
    hi = (g["start"] + timedelta(hours=8)).isoformat()
    try:
        got = core.sb("GET", "props_board", params={
            "select": "event_id,home_team,away_team,ctx", "sport": f"eq.{sport}",
            "and": f"(commence_time.gte.{lo},commence_time.lte.{hi})", "limit": "40"}) or []
    except Exception as e:
        print("board read failed:", core.redact(e))
        return None, {}, set()
    want = {core.tkey(g["home"]["name"]), core.tkey(g["away"]["name"])}
    for b in got:
        if isinstance(b, dict) and {core.tkey(b.get("home_team") or ""),
                                    core.tkey(b.get("away_team") or "")} == want:
            c = b.get("ctx") if isinstance(b.get("ctx"), dict) else {}
            was = {core.pkey(i.get("player", "")) for i in (c.get("inj") or [])
                   if isinstance(i, dict) and core.status_kind(i.get("status")) == "out"}
            return b["event_id"], (c.get("ctx") or {}).get(b["event_id"]) or {}, was
    return None, {}, set()


def board_rows(eid):
    """Tonight's board rows for one game (read only when it has new outs)."""
    try:
        got = core.sb("GET", "props_board", params={
            "select": "rows", "event_id": f"eq.{eid}", "order": "pulled_at.desc", "limit": "1"}) or []
    except Exception as e:
        print("board rows read failed:", core.redact(e))
        return []
    rows = got[0].get("rows") if got and isinstance(got[0], dict) else None
    return rows if isinstance(rows, list) else []


def scratch_watch(by_sport, now, ledger, notify=core.notify, injuries=None, queue=None):
    """Before tip: push when a player is newly ruled OUT and it touches your
    bets or tonight's PLAY/HIGH picks (his own voids; teammates were priced
    with him in). One push per player per game. Returns pushes sent.

    queue: a list that gets (sport, event id, player, reason) for each newly out player who
    matters (starter-level line on the board, or on your bets or picks), so main() can have his
    game re-priced. A starter with nothing of yours on the game is queued without a push."""
    injuries = injuries or core.injuries
    sent = 0
    soon = now + timedelta(minutes=SCRATCH_WINDOW_MIN)
    bets = None
    for sport, games in by_sport.items():
        path = core.SPORTS[sport][1]
        for g in games:
            if g["state"] != "pre" or not g.get("start") or not (now <= g["start"] <= soon):
                continue
            eid, ctx, was_out = board_for(sport, g)
            if not eid:
                continue
            got = injuries(path, (g["home"]["name"], g["away"]["name"]))
            if not isinstance(got, list):
                continue  # injury feed down for this game: skip it, not the whole run
            outs = [i for i in got
                    if core.status_kind(i.get("status")) == "out"
                    and core.pkey(i.get("player", "")) not in was_out]
            outs = [i for i in outs if f"scratch|{eid}|{core.pkey(i['player'])}" not in ledger]
            if not outs:
                continue
            try:
                picks = core.sb("GET", "props_picks", params={
                    "select": "selection,market,side,point,verdict", "event_id": f"eq.{eid}",
                    "verdict": "in.(PLAY,HIGH)", "result": "is.null", "limit": "200"}) or []
            except Exception:
                picks = []
            if bets is None:
                bets = [b for b in open_bets_window(now, soon)]
            my = [b for b in bets if find_game([g], b.get("game"))]
            idx = core.player_index(path, ctx) if ctx else {}
            rows = None
            for i in outs:
                who = core.pkey(i["player"])
                team = idx.get(who, (None, None))[1]
                mine = [b for b in my if core.pkey(b.get("selection") or "") == who]
                own = [p for p in picks if core.pkey(p.get("selection") or "") == who]
                mates = [p for p in picks + my if team and core.pkey(p.get("selection") or "") != who
                         and idx.get(core.pkey(p.get("selection") or ""), (None, None))[1] == team]
                if queue is not None and f"news|{eid}|{who}" not in ledger:
                    if rows is None:
                        rows = board_rows(eid)
                    if mine or own or mates:
                        reason = "your bets or picks"
                    elif news_repull.is_starter(sport, i["player"], rows):
                        reason = "starter"
                    else:
                        reason = None
                    if reason:
                        queue.append((sport, eid, i["player"], reason))
                        ledger[f"news|{eid}|{who}"] = now.isoformat()
                if not (mine or own or mates):
                    continue
                lines = []
                if mine:
                    lines.append("Your bet on him should void: " + ", ".join(_leg(b) for b in mine[:3]))
                if own:
                    lines.append("His picks are off: " + ", ".join(_leg(p) for p in own[:3]))
                if mates:
                    names = sorted({p.get("selection") for p in mates})[:4]
                    lines.append("Priced with him playing: " + ", ".join(names)
                                 + (". Re-pricing the game without him now; new plays will push."
                                    if queue is not None else
                                    ". Open the game in Live and tap Update lines."))
                title = f"🚑 {i['player']} OUT: {g['away']['abbr']} @ {g['home']['abbr']}"
                if notify(title, "\n".join(lines), tags="ambulance"):
                    ledger[f"scratch|{eid}|{who}"] = now.isoformat()
                    sent += 1
    return sent


def _leg(b):
    side = {"Over": "O", "Under": "U"}.get(b.get("side"), b.get("side") or "")
    pt = b.get("point")
    return f"{side} {'' if pt is None else f'{float(pt):g} '}{b.get('market') or ''}".strip()


def open_bets_window(lo, hi):
    try:
        got = core.sb("GET", "props_bets", params={
            "select": "id,sport,game,commence_time,market,selection,side,point",
            "result": "is.null",
            "and": f"(commence_time.gte.{lo.isoformat()},commence_time.lte.{hi.isoformat()})",
            "limit": "200"}) or []
        return [b for b in got if isinstance(b, dict)]
    except Exception as e:
        print("upcoming bets read failed:", core.redact(e))
        return []


def load_ledger(now):
    try:
        led = core.setting(LEDGER_KEY)
    except Exception:
        led = None
    led = led if isinstance(led, dict) else {}
    cut = now - timedelta(days=3)
    keep = {}
    for k, v in led.items():
        try:
            if datetime.fromisoformat(str(v)) >= cut:
                keep[str(k)] = v
        except ValueError:
            pass
    return keep


def maybe_refit(now):
    try:
        last = core.setting(REFIT_KEY)
        last = datetime.fromisoformat(str(last)) if last else None
    except Exception:
        last = None
    if last and now - last < timedelta(hours=REFIT_EVERY_H):
        print("sim refit: ran", last.isoformat(), "- next one later")
        return False
    try:
        import sim_cal
        sim_cal.refit_from_core(core)
        core.save_setting(REFIT_KEY, now.isoformat())
        print("sim refit: done")
        return True
    except Exception as e:
        print("sim refit failed (will retry):", core.redact(e))
        return False


def auto_lineups(now):
    """Lineup check for games about an hour out (lineup_auto.py). Never stops the run."""
    try:
        import lineup_auto
        got = lineup_auto.run(core, now, _sports())
        print("auto lineup check:", got)
        return got
    except Exception as e:
        print("auto lineup check failed:", core.redact(e))
        return {}


def queue_news(queue, now, dispatch=None):
    """Queue games hit by injury news and start the odds pull. Returns games queued."""
    if not queue:
        return 0
    try:
        state, added = news_repull.enqueue(core.setting_fresh(news_repull.STATE_KEY), queue, now)
        core.save_setting(news_repull.STATE_KEY, state)
    except Exception as e:
        print("news queue failed:", core.redact(e))
        return 0
    if not added:
        print("news re-pull: daily cap reached, nothing queued")
        return 0
    started = (dispatch or news_repull.dispatch_pull)()
    print(f"news re-pull: {len(added)} game(s) queued for "
          + ", ".join(f"{p} ({r})" for _s, _e, p, r in queue)
          + ("; odds pull started" if started else "; the next scheduled pull will take it"))
    return len(added)


def start_propline(by_sport, now, dispatch=None):
    """Start the PropLine trial (propline.py) when a game is within 45 minutes. True if started.
    Off until its key is saved; off again once its days are up and its finds are graded."""
    if os.environ.get("PROPLINE_ON") != "true":
        return False
    try:
        near = any(g["state"] == "pre" and g.get("start")
                   and now < g["start"] <= now + timedelta(minutes=price_first.ALERT_MIN)
                   for s in propline.SPORTS for g in by_sport.get(s) or [])
        if not near:
            return False
        state = propline.clean_state(core.setting(propline.STATE_KEY), now)
        if propline.over(state, now) and not propline.to_grade(state, now):
            return False
        ok = (dispatch or news_repull.dispatch_pull)(workflow="propline-trial.yml")
        print("PropLine trial", "started" if ok else "could not be started")
        return bool(ok)
    except Exception as e:
        print("PropLine trial check failed:", core.redact(e))
        return False


def main(now=None):
    if not core.SB_ON:
        print("Supabase isn't set up (SUPABASE_URL / SUPABASE_KEY); nothing to monitor.")
        return {}
    now = now or datetime.now(timezone.utc)
    by_sport, live_n, final_n = {}, 0, 0
    for sport in _sports():
        games = slate(sport, now)
        by_sport[sport] = games
        live_n += sum(1 for g in games if g["state"] == "in")
        final_n += sum(1 for g in games if g["state"] == "post" and g.get("start")
                       and g["start"] >= now - timedelta(hours=RECENT_FINAL_H))
    soon_n = sum(1 for gs in by_sport.values() for g in gs if g["state"] == "pre" and g.get("start")
                 and now <= g["start"] <= now + timedelta(minutes=SCRATCH_WINDOW_MIN))
    print(f"live games: {live_n}, finished in the last {RECENT_FINAL_H}h: {final_n}, "
          f"starting within {SCRATCH_WINDOW_MIN} min: {soon_n}")
    out = {"live": live_n, "final": final_n, "soon": soon_n, "pushes": 0, "scratches": 0, "boards": 0}
    # Its own window and board read, so it runs even when ESPN's slate didn't load.
    out["lineups"] = auto_lineups(now)
    start_propline(by_sport, now)
    if not live_n and not final_n and not soon_n:
        return out
    ledger = load_ledger(now)
    if live_n or final_n:
        out["pushes"] = watch_bets(by_sport, now, ledger)
    queue = []
    if soon_n:
        try:
            out["scratches"] = scratch_watch(by_sport, now, ledger, queue=queue)
        except Exception as e:
            print("scratch watch failed:", core.redact(e))
        print("late-scratch pushes sent:", out["scratches"])
    out["repull"] = queue_news(queue, now)
    if out["pushes"] or out["scratches"] or queue:
        try:
            core.save_setting(LEDGER_KEY, ledger)
        except Exception as e:
            print("alert ledger save failed:", core.redact(e))
    print("bet pushes sent:", out["pushes"])
    if final_n:
        try:
            print("graded picks:", core.grade_pending(300, min_age_h=GRADE_MIN_AGE_H),
                  "graded bets:", core.grade_bets(), "graded tickets:", core.grade_tickets())
            g, n = core.grade_boards(20, min_age_h=GRADE_MIN_AGE_H)
            out["boards"] = g
            print("graded boards:", g, "games,", n, "props saved for learning")
        except Exception as e:
            print("grading failed:", core.redact(e))
        if out["boards"]:
            maybe_refit(now)
    return out


if __name__ == "__main__":
    main()
