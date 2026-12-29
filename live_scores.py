"""Live tab: scores and full player box scores from ESPN's free public feed.

Display only. Nothing here touches pricing, verdicts, grading or the Odds
API (no credits). Fetches are short-cached (12s) so the auto-refreshing tab
never hammers ESPN, and every failure returns an empty result instead of
raising, so a feed hiccup shows a message rather than crashing the page.

Parsing is pure (dict in, dict out) so it is testable offline.
"""
import math
import threading
import time
from datetime import datetime, timedelta

import requests

import core
import grading

ESPN = core.ESPN


def sports_day(now=None):
    """ESPN's sports day (ET) as a date: a 12:30am game is still 'tonight'."""
    now = (now or datetime.now(core.LOCAL_TZ)).astimezone(core.LOCAL_TZ)
    return (now - timedelta(days=1) if now.hour < 6 else now).date()


@core.cache(12, max_entries=24, max_bytes=6 * 1024 * 1024)
def _fetch(path, params=()):
    try:
        r = requests.get(f"{ESPN}/{path}", params=dict(params), timeout=6)
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        core.log_fail("live_scores.fetch", exc, level="debug")
        return {}


def scoreboard(espn_path, day):
    """Raw scoreboard for one day (date). NFL with no date -> current week."""
    # College boards list only featured games without ESPN's groups
    # filter (core.ESPN_DAY_EXTRA), so most NCAAB/NCAAF bets never got a
    # live card, push or early grade (Dec 23 2026 review).
    extra = getattr(core, "ESPN_DAY_EXTRA", {}).get(espn_path, {})
    params = tuple((k, v) for k, v in {"limit": 500, **extra}.items())
    if day is not None:
        params += (("dates", day.strftime("%Y%m%d")),)
    return _fetch(f"{espn_path}/scoreboard", params)


def summary(espn_path, event_id):
    return _fetch(f"{espn_path}/summary", (("event", str(event_id)),))


# ---------------------------------------------------------------- parsing
_ORDER = {"in": 0, "pre": 1, "post": 2}


def _logo(team):
    team = team or {}
    return team.get("logo") or ((team.get("logos") or [{}])[0] or {}).get("href") or ""


def _side(c, state):
    team = c.get("team") or {}
    recs = c.get("records") or []
    return {"abbr": (team.get("abbreviation") or "").strip(),
            "name": team.get("displayName") or team.get("shortDisplayName") or "",
            "logo": _logo(team),
            "record": (recs[0] or {}).get("summary", "") if recs else "",
            "score": "" if state == "pre" else str(c.get("score") or "0"),
            "winner": c.get("winner"),
            "lines": [str(l.get("displayValue", l.get("value", "")))
                      for l in (c.get("linescores") or []) if isinstance(l, dict)]}


def _sides(comp, state):
    cs = [c for c in (comp.get("competitors") or []) if isinstance(c, dict)]
    away = next((c for c in cs if c.get("homeAway") == "away"), None)
    home = next((c for c in cs if c.get("homeAway") == "home"), None)
    if not away or not home:
        return None, None
    return _side(away, state), _side(home, state)


LIVE_FILTERS = ("All", "Live", "Upcoming", "Final")


def filter_games(games, status="All"):
    """Filter parsed scoreboard games without changing their source ordering."""
    rows = [g for g in (games or []) if isinstance(g, dict)]
    if status == "Live":
        return [g for g in rows if str(g.get("state") or "").lower() == "in"]
    if status == "Upcoming":
        return [g for g in rows if str(g.get("state") or "").lower() == "pre"]
    if status == "Final":
        return [g for g in rows
                if str(g.get("state") or "").lower() not in ("in", "pre")]
    return rows


def search_games(games, query=""):
    """Case-insensitive team search across names and abbreviations."""
    rows = [g for g in (games or []) if isinstance(g, dict)]
    needle = str(query or "").strip().casefold()
    if not needle:
        return rows
    return [
        g for g in rows
        if any(needle in str(side.get(field) or "").casefold()
               for side in (g.get("away") or {}, g.get("home") or {})
               for field in ("name", "abbr"))
    ]



def search_box_rows(group, query=""):
    """Return matching player rows while retaining a team's totals row."""
    if not isinstance(group, dict):
        return []
    rows = group.get("rows") or []
    needle = str(query or "").strip().casefold()
    if not needle:
        return list(rows)
    return [
        row for row in rows
        if isinstance(row, (list, tuple))
        and row
        and needle in str(row[0] or "").casefold()
    ]

def filter_counts(games):
    rows = [g for g in (games or []) if isinstance(g, dict)]
    return {
        "All": len(rows),
        "Live": sum(str(g.get("state") or "").lower() == "in" for g in rows),
        "Upcoming": sum(str(g.get("state") or "").lower() == "pre" for g in rows),
        "Final": sum(str(g.get("state") or "").lower() not in ("in", "pre") for g in rows),
    }


def parse_games(board):
    """Scoreboard JSON -> games sorted live, upcoming, final."""
    out = []
    for e in (board or {}).get("events") or []:
        try:
            comp = (e.get("competitions") or [{}])[0]
            st = ((comp.get("status") or e.get("status") or {}).get("type") or {})
            state = (st.get("state") or "pre").lower()
            away, home = _sides(comp, state)
            if not away:
                continue
            try:
                start = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                start = None
            sit = comp.get("situation") or {}
            out.append({"id": str(e.get("id") or ""), "state": state, "start": start,
                        "short": st.get("shortDetail") or "", "detail": st.get("detail") or "",
                        "away": away, "home": home,
                        "situation": sit.get("downDistanceText") or "" if state == "in" else "",
                        "tv": ((comp.get("broadcasts") or [{}])[0].get("names") or [""])[0]
                        if comp.get("broadcasts") else ""})
        except Exception:
            continue
    far = datetime.max.replace(tzinfo=core.LOCAL_TZ)
    out.sort(key=lambda g: (_ORDER.get(g["state"], 3), g["start"] or far))
    return out


def period_labels(n, sport):
    labs = []
    for i in range(n):
        if sport == "MLB":
            labs.append(str(i + 1))
        elif sport == "NHL":
            labs.append(str(i + 1) if i < 3 else ("OT" if i == 3 else "SO"))
        elif i < 4:
            labs.append(f"Q{i + 1}")
        else:
            labs.append("OT" if n == 5 or sport not in ("NBA", "NCAAB") else f"OT{i - 3}")
    return labs


def parse_box(data):
    """Summary JSON -> {status, away, home, situation, teams:[{abbr, groups}]}.

    Each group is {title, columns, rows, totals}; rows are lists that line up
    with columns (first column is the player). Works for any ESPN sport: NBA
    has one stat group per team, NFL has passing/rushing/receiving/etc."""
    data = data or {}
    try:
        comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
    except Exception:
        comp = {}
    st = ((comp.get("status") or {}).get("type") or {})
    state = (st.get("state") or "pre").lower()
    away, home = _sides(comp, state)
    teams = []
    for p in ((data.get("boxscore") or {}).get("players") or []):
        if not isinstance(p, dict):
            continue
        team = p.get("team") or {}
        groups = []
        for g in p.get("statistics") or []:
            if not isinstance(g, dict):
                continue
            labels = [str(x) for x in (g.get("labels") or [])]
            rows = []
            for a in g.get("athletes") or []:
                ath = (a or {}).get("athlete") or {}
                name = ath.get("shortName") or ath.get("displayName") or ""
                pos = ((ath.get("position") or {}).get("abbreviation") or "")
                who = f"{name} {pos}".strip()
                stats = [str(s) for s in (a.get("stats") or [])]
                if a.get("didNotPlay") or not stats:
                    rows.append([who] + [a.get("reason") or "DNP"] + [""] * max(len(labels) - 1, 0))
                else:
                    rows.append([who] + (stats + [""] * len(labels))[:len(labels)])
            name = g.get("text") or (g.get("name") or "Players").replace("_", " ").title()
            totals = [str(t) for t in (g.get("totals") or [])]
            groups.append({"title": name, "columns": ["Player"] + labels, "rows": rows,
                           "totals": (["Team"] + (totals + [""] * len(labels))[:len(labels)])
                           if any(totals) else None})
        teams.append({"abbr": team.get("abbreviation") or team.get("displayName") or "",
                      "groups": groups})
    sit = data.get("situation") or {}
    status = comp.get("status") or {}
    try:
        start = datetime.fromisoformat(str(comp.get("date")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        start = None
    return {"state": state, "short": st.get("shortDetail") or "",
            "period": status.get("period"), "clock": status.get("displayClock") or "",
            "start": start,
            "detail": st.get("detail") or st.get("shortDetail") or "",
            "away": away, "home": home, "teams": teams,
            "situation": sit.get("downDistanceText") or "" if state == "in" else ""}


# ------------------------------------------------------------ live props
# Minutes per period and periods in regulation, for pace.
_CLOCK = {"NBA": (12, 4), "NFL": (15, 4), "NCAAF": (15, 4), "NHL": (20, 3), "NCAAB": (20, 2)}


def box_dict(data):
    """Summary JSON -> {player key: {statName: value, "__played": "0"/"1"}}.

    The same shape core.box_stats builds for grading, from the summary this
    tab already fetched, so core.stat_value reads a live stat exactly the way
    the bet will be graded."""
    import grading
    out = {}
    for team in ((data or {}).get("boxscore") or {}).get("players") or []:
        for entry in (team or {}).get("statistics") or []:
            keys = entry.get("keys") or entry.get("names") or []
            pitching = "earnedRuns" in keys
            for a in entry.get("athletes") or []:
                name = ((a or {}).get("athlete") or {}).get("displayName", "")
                if not name:
                    continue
                d = out.setdefault(core.pkey(name), {})
                for k, v in zip(keys, a.get("stats") or []):
                    d[("p_" + k) if pitching else k] = v
                d["__played"] = "0" if (a.get("didNotPlay") or not grading.player_played(a, d)) else "1"
                # Ruled out by ESPN (not just 0:00 on the bench early in a live game).
                d["__dnp"] = "1" if (a.get("didNotPlay") or not grading.player_played(a, {})) else "0"
    return out


def game_fraction(sport, period, clock):
    """Share of regulation played (0..1), or None where pace isn't meaningful."""
    if sport not in _CLOCK:
        return None
    mins, periods = _CLOCK[sport]
    try:
        per = int(period)
    except (TypeError, ValueError):
        return None
    if per < 1:
        return 0.0
    if per > periods:
        return 1.0
    try:
        raw = str(clock or "0:00").strip()
        if ":" in raw:
            mm, _, ss = raw.partition(":")
            left = float(mm) + (float(ss) / 60 if ss else 0)
        else:
            # ESPN writes the last minute as bare seconds ("34.5"); read as
            # minutes it clamped to a full quarter left (Dec 23 2026 review).
            left = float(raw) / 60
    except ValueError:
        left = mins / 2
    left = min(max(left, 0.0), mins)
    return min(((per - 1) * mins + (mins - left)) / (mins * periods), 1.0)


def minutes_left(sport, period, clock):
    """Regulation minutes left (rounded), or None where it doesn't apply."""
    f = game_fraction(sport, period, clock)
    if f is None:
        return None
    mins, periods = _CLOCK[sport]
    return max(int(round((1 - f) * mins * periods)), 0)


def summary_counts(props):
    """{hit, on, off, dead, wait} counts for a list of live props."""
    out = {"hit": 0, "on": 0, "off": 0, "dead": 0, "wait": 0}
    for p in props or []:
        out[p.get("tone") if p.get("tone") in out else "wait"] += 1
    return out


def prop_key(p):
    return f'{core.pkey(p.get("player") or "")}|{p.get("market")}|{p.get("side")}|{p.get("line")}'


def new_hits(props, seen):
    """Props that turned to hit since the last refresh. seen: the set of
    keys already hit (updated in place). First call for a game returns []."""
    now = {prop_key(p) for p in props or [] if p.get("tone") == "hit"}
    if seen is None:
        return []
    fresh = [p for p in props if p.get("tone") == "hit" and prop_key(p) not in seen]
    seen |= now
    return fresh


# Stats that can go DOWN mid-game (a sack, a loss on a carry or catch), so
# being past the line before the final settles nothing.
CAN_DROP = frozenset({"Pass Yds", "Rush Yds", "Rec Yds", "Rush+Rec Yds"})


def prop_status(side, line, now, state, frac=None, market=None):
    """{need, pace, status, tone} for one prop given the player's live number.
    need: how many more an Over needs (Under: room left before it loses).
    tone: hit / dead / on / off / wait (for colouring and sorting)."""
    out = {"need": None, "pace": None, "status": "", "tone": "wait"}
    if now is None or line is None:
        out["status"] = "Not started" if state == "pre" else "No stat yet"
        return out
    under = side in ("Under", "No")
    if state == "post":
        if now == line:
            out["status"] = "Push"
            return out
        win = now < line if under else now > line
        out.update(status="✅ Won" if win else "❌ Lost", tone="hit" if win else "dead")
        return out
    if market in CAN_DROP and now > line:
        # Yards can still fall: never lock or bust before the final (the
        # monitor pushed a one-time lock/bust and never the real result).
        out.update(status="Over the line (can still change)", tone="off" if under else "on")
        return out
    if under and now > line:
        out.update(status="❌ Over the line", tone="dead")
        return out
    if not under and now > line:
        out.update(status="✅ Hit", tone="hit")
        return out
    gap = line - now
    out["need"] = (math.floor(gap) + 1) if not under else max(math.ceil(gap) - 1, 0)
    words = f"Needs {out['need']:g}" if not under else f"Room {out['need']:g}"
    if frac is not None and frac >= 0.1:
        out["pace"] = round(now / frac, 1)
        good = out["pace"] < line if under else out["pace"] > line
        out["tone"] = "on" if good else "off"
        words += " · on pace" if good else (" · behind" if not under else " · trending over")
    out["status"] = words
    return out


def checks_passed(r):
    """How many of the 5 gates (Lineup, Price, Matchup, Situation, Risk) the
    prop passed on its pre-game board, or None if it was never checked."""
    if isinstance(r, dict) and r.get("_g") is not None:
        return r["_g"]
    g = r.get("gates") if isinstance(r, dict) else None
    if not isinstance(g, dict) or not g:
        return None
    return sum(1 for name in core.GATES
               if isinstance(g.get(name), (list, tuple)) and g[name] and g[name][0] == "pass")


def _sim_bits(r):
    """The sim's chance for this side (0-1) and the projections, kept on the trimmed card."""
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    m = r.get("model") if isinstance(r.get("model"), dict) else {}
    out = {}
    try:
        p = float(sm.get("prob"))
        if 0 < p < 100:
            out["_sim"] = p / 100
    except (TypeError, ValueError):
        pass
    for src, k, dst in ((sm, "median", "_sim_med"), (m, "proj", "_proj")):
        try:
            v = float(src.get(k))
            if math.isfinite(v):
                out[dst] = v
        except (TypeError, ValueError):
            pass
    return out


def _prob(r):
    if isinstance(r, dict) and r.get("_p") is not None:
        return r["_p"]
    try:
        return core.canonical_prob(r)
    except Exception:
        return None


def live_props(rows, box, state, frac=None):
    """Board/bet rows -> live prop lines.

    rows: dicts with selection, market, side, point (+ optional verdict,
    prob, price, book). Team markets are skipped. Players not in the box
    score yet show 'No stat yet'. Sorted: your bets, then PLAY/HIGH,
    then closest to hitting."""
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("market") in core.TEAM_MARKETS:
            continue
        name, mk = r.get("selection"), r.get("market")
        if not name or not mk:
            continue
        try:
            line = None if r.get("point") is None else float(r["point"])
        except (TypeError, ValueError):
            line = None
        if line is None and mk in ("Anytime TD", "Anytime Goal", "First TD"):
            line = 0.5
        d = box.get(core.pkey(name)) if isinstance(box, dict) else None
        dnp = bool(d) and (d.get("__dnp") == "1" or (state == "post" and d.get("__played") == "0"))
        now = core.stat_value(d, mk) if d else None
        if now is None and d:
            now = grading.football_zero(d, mk)   # on the sheet, nothing in this group yet
        stt = prop_status(r.get("side"), line, now, state, frac, market=mk)
        if dnp and now in (None, 0, 0.0):
            stt = {"need": None, "pace": None, "status": "Not playing", "tone": "dead"}
        prob = _prob(r)
        out.append({"player": name, "market": mk, "side": r.get("side") or "",
                    "line": line, "now": now, **stt,
                    "verdict": r.get("verdict") or "", "prob": prob,
                    "checks": checks_passed(r),
                    "sim": r.get("_sim") if r.get("_sim") is not None else _sim_bits(r).get("_sim"),
                    "proj": r.get("_proj", r.get("_sim_med")),
                    "mine": bool(r.get("_mine")),
                    "price": r.get("price"), "book": r.get("book") or ""})
    rank = {"hit": 0, "on": 1, "wait": 2, "off": 3, "dead": 4}
    out.sort(key=lambda p: (not p["mine"], p["verdict"] not in ("PLAY", "HIGH"),
                            rank.get(p["tone"], 5),
                            p["need"] if p["need"] is not None else 99))
    return out


def best_side(cards):
    """One card per player+market: the side the app gives the better chance,
    unless the other side is a PLAY/HIGH."""
    best = {}
    for r in cards or []:
        k = (core.pkey(r.get("selection") or ""), r.get("market"))
        cur = best.get(k)
        def score(x):
            return (x.get("verdict") in ("PLAY", "HIGH"), checks_passed(x) or 0, _prob(x) or 0)
        if cur is None or score(r) > score(cur):
            best[k] = r
    return list(best.values())


# -------------------------------------------------- the game's saved board
# Pre-game total by odds event, kept when its board is read, so the score card can project a final.
_TOTALS = {}

# Share of a game's points usually scored by the end of each period, and how far the final landed from
# project_total at each break (one standard deviation). Stored games Nov 11 - Dec 28 2026: 324 NBA, 103 NFL,
# 333 NHL, with the two teams' averages standing in for the line. SIM_REVIEW.md, Dec 28 2026.
_SCORED_BY = {"NBA": (0, .25, .50, .75, 1), "NFL": (0, .19, .50, .72, 1), "NHL": (0, .30, .62, 1)}
_MISS = {"NBA": (18.7, 16, 13, 9.5, 0), "NFL": (15.3, 13, 10, 7, 0), "NHL": (2.6, 2.0, 1.5, 0)}
_CARRY = 0.12   # how much of a hot or cold start carries into the rest


def _at(points, frac):
    x = min(max(frac, 0.0), 1.0) * (len(points) - 1)
    i = min(int(x), len(points) - 2)
    return points[i] + (points[i + 1] - points[i]) * (x - i)


def project_total(sport, line, scored, frac):
    """{proj, miss, diff, ahead} for a live game, or None.

    Points so far, plus the pre-game line's share of what's left, plus a little of the pace so far.
    "On pace for" (score divided by time) missed by 29 points after one NBA quarter; this missed by 16."""
    line, scored = core._num(line), core._num(scored)
    if sport not in _SCORED_BY or not line or scored is None or frac is None or not 0 < frac < 0.97:
        return None
    done = _at(_SCORED_BY[sport], frac)
    ahead = scored - line * done
    proj = scored + line * (1 - done) + _CARRY * ahead * (1 - done)
    return {"proj": proj, "miss": _at(_MISS[sport], frac), "diff": proj - line, "ahead": ahead, "line": line}


def pregame_total(event_id):
    return _TOTALS.get(str(event_id or ""))


@core.cache(600, max_entries=6, max_bytes=16 * 1024 * 1024)
def board_rows(sport, home, away, start_iso):
    """(odds event id, headline prop cards) from the game's saved pre-game
    board, matched on team nicknames within 8 hours of ESPN's start time.
    Read-only; ([], None) when there's no board or no database."""
    if not core.SB_ON or not home or not away or not start_iso:
        return None, []
    try:
        start = datetime.fromisoformat(str(start_iso).replace("Z", "+00:00"))
        lo, hi = (start - timedelta(hours=8)).isoformat(), (start + timedelta(hours=8)).isoformat()
        got = core.sb("GET", "props_board", params={
            "select": "event_id,home_team,away_team,commence_time", "sport": f"eq.{sport}",
            "and": f"(commence_time.gte.{lo},commence_time.lte.{hi})", "limit": "40"}) or []
        want = {core.tkey(home), core.tkey(away)}
        hit = next((b for b in got if isinstance(b, dict)
                    and {core.tkey(b.get("home_team") or ""), core.tkey(b.get("away_team") or "")} == want), None)
        if not hit:
            return None, []
        eid = hit["event_id"]
        rows = core.sb("GET", "props_board", params={
            "select": "rows", "event_id": f"eq.{eid}", "limit": "1"}) or []
        rows = core.unpack_board_rows((rows[0] or {}).get("rows")) if rows else []
        total = next((core._num(r.get("point")) for r in rows if isinstance(r, dict)
                      and r.get("market") == "Game Total" and not r.get("alt")), None)
        if total:
            _TOTALS[str(eid)] = total
            while len(_TOTALS) > 200:
                _TOTALS.pop(next(iter(_TOTALS)))
        rows = [{**r, "event_id": eid} for r in rows if isinstance(r, dict)
                and r.get("market") not in core.TEAM_MARKETS]
        cards = core.combine_cards(rows)
        keep = ("selection", "market", "side", "point", "price", "book", "verdict", "event_id", "sport")
        # The chance is computed here, on the full card: canonical_prob reads
        # calibration fields that the trimmed copy below leaves out.
        return eid, [{**{k: c.get(k) for k in keep if k in c}, "_p": _prob(c),
                      "_g": checks_passed(c), **_sim_bits(c)} for c in cards]
    except Exception as exc:
        core.log_fail("live_scores.board_rows", exc, level="debug")
        return None, []


@core.cache(60, max_entries=12, max_bytes=512 * 1024)
def my_bets(event_id):
    """Bets Justin placed on this game (props_bets), as prop rows."""
    if not core.SB_ON or not event_id:
        return []
    try:
        got = core.sb("GET", "props_bets", params={
            "select": "selection,market,side,point,price,book,stake,pick_key",
            "event_id": f"eq.{event_id}", "limit": "100"}) or []
        return [{**b, "_mine": True} for b in got if isinstance(b, dict)
                and b.get("market") not in core.TEAM_MARKETS]
    except Exception as exc:
        core.log_fail("live_scores.my_bets", exc, level="debug")
        return []


def odds_event(sport, home, away, start):
    """The Odds API event for an ESPN game (the events list is free), so an
    upcoming game with no saved board can be pulled like Tonight pulls it."""
    if not home or not away or start is None:
        return None
    try:
        want = {core.tkey(home), core.tkey(away)}
        for e in core.list_events(sport):
            t = core.pricing.instant(e.get("commence_time"))
            if t is None or abs((t - start).total_seconds()) > 8 * 3600:
                continue
            if {core.tkey(e.get("home_team") or ""), core.tkey(e.get("away_team") or "")} == want:
                return e
    except Exception as exc:
        core.log_fail("live_scores.odds_event", exc, level="debug")
    return None


def scorecard(props):
    """How the pre-game numbers did on a finished game: settled props only
    (pushes and no-stat rows out). Brier: lower is better."""
    done = [p for p in props or [] if p.get("tone") in ("hit", "dead") and p.get("now") is not None
            and p.get("status") in ("✅ Won", "❌ Lost")]
    if not done:
        return None
    y = [1.0 if p["status"] == "✅ Won" else 0.0 for p in done]
    # Sim vs app on the same props only, so the two numbers are comparable.
    both = [p.get("sim") is not None and p.get("prob") is not None for p in done]

    def brier(key):
        pairs = [(p[key], t) for p, t, ok in zip(done, y, both) if ok]
        return (round(sum((q - t) ** 2 for q, t in pairs) / len(pairs), 3), len(pairs)) if pairs else (None, 0)
    errs = {}
    for p in done:
        if p.get("proj") is not None:
            errs[(core.pkey(p["player"]), p["market"])] = abs(p["proj"] - p["now"])
    three = [t for p, t in zip(done, y) if (p.get("checks") or 0) >= 3]
    return {"n": len(done), "won": int(sum(y)),
            "sim_brier": brier("sim"), "app_brier": brier("prob"),
            "proj_mae": round(sum(errs.values()) / len(errs), 2) if errs else None, "proj_n": len(errs),
            "three_won": int(sum(three)), "three_n": len(three)}


_GRADED = set()
_GRADING = set()
_GRADE_RETRY_AT = {}
GRADE_RETRY_S = 45
_GRADE_LOCK = threading.Lock()


def grade_now(event_id):
    """Grade a just-finished game's board in the background, once per process,
    so its outcomes feed learn() and the sim calibration hours sooner.

    A (0, 0) miss — game not final yet, empty box, ESPN hiccup — is not
    treated as done. Those ids wait out a short cooldown and retry."""
    if not core.SB_ON or not event_id:
        return False
    now = time.time()
    with _GRADE_LOCK:
        if event_id in _GRADED or event_id in _GRADING:
            return False
        retry_at = _GRADE_RETRY_AT.get(event_id)
        if retry_at is not None and now < retry_at:
            return False
        _GRADING.add(event_id)

    def work():
        try:
            games, _saved = core.grade_boards(max_games=1, event_id=event_id)
            with _GRADE_LOCK:
                if games:
                    _GRADED.add(event_id)
                    _GRADE_RETRY_AT.pop(event_id, None)
                else:
                    # Soft miss: do not pin the id in _GRADED.
                    _GRADE_RETRY_AT[event_id] = time.time() + GRADE_RETRY_S
        except Exception as exc:
            with _GRADE_LOCK:
                _GRADE_RETRY_AT[event_id] = time.time() + GRADE_RETRY_S
            core.log_fail("live_scores.grade_now", exc)
        finally:
            with _GRADE_LOCK:
                _GRADING.discard(event_id)
    threading.Thread(target=work, name="live-grade", daemon=True).start()
    return True


# ------------------------------------------------ your bets across games
def find_game(games, matchup):
    """The ESPN game for a bet's "Away @ Home" text, matched on nicknames."""
    away, _, home = str(matchup or "").partition(" @ ")
    if not home:
        return None
    want = {core.tkey(home), core.tkey(away)}
    for g in games or []:
        if {core.tkey(g["home"]["name"]), core.tkey(g["away"]["name"])} == want:
            return g
    return None


def open_bets(now, hours=8, until=None):
    """Placed singles still ungraded whose game started in the last `hours`
    (or starts by `until`)."""
    if not core.SB_ON:
        return []
    hi = until or now
    try:
        got = core.sb("GET", "props_bets", params={
            "select": "id,sport,game,commence_time,market,selection,side,point,price,book,stake",
            "result": "is.null",
            "and": f"(commence_time.gte.{(now - timedelta(hours=hours)).isoformat()},"
                   f"commence_time.lte.{hi.isoformat()})",
            "limit": "200"}) or []
        bets = [b for b in got if isinstance(b, dict) and b.get("market") not in core.TEAM_MARKETS]
    except Exception as exc:
        core.log_fail("live_scores.open_bets", exc, level="debug")
        bets = []
    return bets + open_ticket_legs(now, hours, hi)


def open_ticket_legs(now, hours, hi):
    """Player legs of saved tickets (slips and parlays) in the same window. A
    ticket already lost keeps its other legs here until their games age out."""
    lo = now - timedelta(hours=hours)
    try:
        tix = core.sb("GET", "props_tickets", params={
            "select": "id,legs,book", "last_start": f"gte.{lo.isoformat()}",
            "first_start": f"lte.{hi.isoformat()}", "order": "id.desc", "limit": "100"}) or []
    except Exception as exc:
        core.log_fail("live_scores.open_ticket_legs", exc, level="debug")
        return []
    out = []
    for t in tix:
        legs = t.get("legs") if isinstance(t, dict) else None
        for i, leg in enumerate(legs if isinstance(legs, list) else []):
            if not isinstance(leg, dict) or not leg.get("pick_key") or leg.get("market") in core.TEAM_MARKETS:
                continue
            try:
                if not lo <= core.ts(leg["commence"]) <= hi:
                    continue
            except Exception:
                continue
            out.append({"id": f"t{t.get('id')}-{i}", "legs_n": len(legs), "commence_time": leg["commence"],
                        "book": t.get("book"), "stake": None,
                        **{k: leg.get(k) for k in ("sport", "game", "market", "selection", "side", "point", "price")}})
    return out


def bets_live(bets, now):
    """[(game, live prop)] for each bet, scored off its game's live box score.
    Games not started come back with state 'pre'."""
    by_sport, boxes, out = {}, {}, []
    for b in bets or []:
        sport = b.get("sport")
        if sport not in core.SPORTS:
            continue
        path = core.SPORTS[sport][1]
        if sport not in by_sport:
            day = None if sport in ("NFL", "NCAAF") else sports_day(now.astimezone(core.LOCAL_TZ))
            by_sport[sport] = parse_games(scoreboard(path, day))
        g = find_game(by_sport[sport], b.get("game"))
        if not g:
            continue
        if g["state"] == "pre":
            p = live_props([{**b, "_mine": True}], {}, "pre")
            out.append((g, p[0] if p else None))
            continue
        if g["id"] not in boxes:
            raw = summary(path, g["id"])
            boxes[g["id"]] = (box_dict(raw), parse_box(raw))
        bx, box = boxes[g["id"]]
        frac = game_fraction(sport, box.get("period"), box.get("clock")) if box["state"] == "in" else None
        p = live_props([{**b, "_mine": True}], bx, box["state"] or g["state"], frac)
        out.append((g, p[0] if p else None))
    return out
