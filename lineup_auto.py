"""Automatic lineup and weather check, about an hour before each game.

The scheduled jobs call run(): for every saved board starting within
CHECK_MIN minutes it re-reads the injury report, posted lineup and starting
goalies (free ESPN feeds, no odds credits), plus the kickoff forecast for
outdoor games (Open-Meteo, also free), and saves what it found. The next
job run checks again until the game starts, because starters usually post
closer to tip than an hour out.

The simulator only re-runs when someone who matters changed since the board
was pulled: a player ruled out or back in, a starter, or a goalie. A forecast
that moved enough to matter re-runs the NFL sim too. The app
lays the saved check over Explore, Favorites and Research, and hold() keeps
Upcoming, game pages and parlays from showing a play the news has overtaken.
Saved boards are never rewritten, so grading and training still read exactly what was pulled,
and a board pulled after the check always wins.

Streamlit-free.
"""
import base64
import copy
import hashlib
import json
import time
import zlib
from datetime import datetime, timedelta, timezone

import lineup_check as lc

SETTING_KEY = "lineup_auto_v1"
CHECK_MIN = 65        # jobs run every 10 min, so a game is first seen 55-65 min out
MIN_GAP_MIN = 5       # two jobs landing together don't check the same game twice
BUDGET_S = 240        # start no new game after this; the next run picks it up
RUNS = 10000
WIND_MOVE, RAIN_MOVE, TEMP_MOVE = 5, 40, 10   # mph, points of rain chance, degrees F
SPORTS = ("NBA", "NHL", "NFL", "MLB")
_CTX_KEYS = ("lineup", "lineup_teams", "injuries", "probables", "probable_status",
             "probable_ids", "espn_id", "feeds_at")
_SIM_KEYS = ("prob", "median", "p10", "p90", "runs", "minutes", "raw_prob", "src")


def _when(value):
    if isinstance(value, datetime):
        got = value
    else:
        try:
            got = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def _num(value, default):
    try:
        got = float(value)
    except (TypeError, ValueError):
        return default
    return got if got == got else default


def _wx(w):
    """(wind the models feel, rain %, temp, steady wind). No forecast reads as a mild day."""
    w = w if isinstance(w, dict) else {}
    wind = _num(w.get("wind_mph"), 0.0)
    return (max(wind, 0.7 * _num(w.get("gust_mph"), wind)), _num(w.get("rain_pct"), 0.0),
            _num(w.get("temp_f"), 70.0), wind)


def weather_moved(sport, was, now):
    """Short notes on a forecast that moved enough to change prices, else [].

    NFL: wind past 10 mph, rain, and cold below freezing. MLB: temperature.
    These are the only parts of a forecast the models use, and small wobbles
    between two forecasts are ignored.
    """
    if not isinstance(now, dict):
        return []
    (eff0, rain0, temp0, _), (eff1, rain1, temp1, wind1) = _wx(was), _wx(now)
    had = isinstance(was, dict)
    notes = []
    if sport == "NFL":
        if abs(max(eff1, 10) - max(eff0, 10)) >= WIND_MOVE:
            gust = round(_num(now.get("gust_mph"), wind1))
            before = f" (was {_wx(was)[3]:.0f}, gusts {_num(was.get('gust_mph'), 0):.0f})" if had else ""
            notes.append(f"wind now {wind1:.0f} mph, gusts {gust}{before}")
        known = now.get("rain_pct") is not None and (not had or was.get("rain_pct") is not None)
        if known and abs(rain1 - rain0) >= RAIN_MOVE:
            notes.append(f"rain chance now {rain1:.0f}%" + (f" (was {rain0:.0f}%)" if had else ""))
        cold = abs(min(temp1, 32) - min(temp0, 32)) >= TEMP_MOVE
    else:
        cold = sport == "MLB" and abs(temp1 - temp0) >= TEMP_MOVE
    if cold:
        notes.append(f"temperature now {temp1:.0f}°F" + (f" (was {temp0:.0f}°F)" if had else ""))
    return notes


def _board_info(gv):
    info = (gv.get("ctx") or {}).get(gv.get("id"))
    return info if isinstance(info, dict) else {}


def _key(row):
    return hashlib.sha1(lc._row_id(row).encode()).hexdigest()[:12]


def material(states):
    """The part of a lineup that changes prices: who sits, who starts, and the goalie."""
    out = {}
    for key, value in (states or {}).items():
        if str(key).startswith("goalie:"):
            name = str(value).partition("|")[0].strip().lower()
            if name:
                out[key] = name
        elif value in lc.SIT:
            out[key] = "out"
        elif value == "starter":
            out[key] = "starter"
    return out


def what_changed(view, base, states, rows, inj):
    """Short notes on who moved since the odds pull, players with props first."""
    was, now = material(base), material(states)
    has_props = {lc._pkey(r.get("selection")) for r in rows}
    names = {lc._pkey(p.get("name")): p.get("name") for t in view.get("teams") or []
             for p in t.get("out") or []}
    names.update({lc._pkey(n): n for t in view.get("teams") or [] for n in t.get("starters") or []})
    for item in inj or []:
        if isinstance(item, dict):
            names.setdefault(lc._pkey(item.get("player")), item.get("player"))
    notes = []
    for key in sorted(set(was) | set(now), key=lambda k: (k not in has_props, k)):
        if was.get(key) == now.get(key):
            continue
        if key.startswith("goalie:"):
            name = str(states.get(key) or "").partition("|")[0]
            if name:
                notes.append(f"{name} in goal")
        elif names.get(key) and now.get(key) == "out":
            notes.append(f"{names[key]} out")
        elif names.get(key) and was.get(key) == "out":
            notes.append(f"{names[key]} no longer listed out")
    return notes[:8]


def _player_rows(gv, team_markets):
    """The board's player props with the names the lineup check matches on."""
    game = gv.get("game") or {}
    out = []
    info = (gv.get("ctx") or {}).get(gv.get("id")) or {}
    for row in gv.get("rows") or []:
        if not isinstance(row, dict) or row.get("alt") or row.get("market") in team_markets:
            continue
        if not str(row.get("selection") or "").strip():
            continue
        out.append({**row, "sport": gv.get("sport"), "event_id": gv.get("id"),
                    "home_team": game.get("home_team"), "away_team": game.get("away_team"),
                    "commence_time": game.get("commence_time"),
                    "ctx": {k: info[k] for k in ("abbr", "espn_id", "weather") if info.get(k)}})
    return lc.with_game_lines(out, gv.get("rows"), game.get("home_team"))


def _board_states(gv):
    """Who was in, out and starting when the board was pulled."""
    game = gv.get("game") or {}
    ctx = dict((gv.get("ctx") or {}).get(gv.get("id")) or {})
    ctx["injuries"] = gv.get("inj") or []
    _, states = lc.build_game_view(gv.get("sport"), game.get("home_team"),
                                   game.get("away_team"), ctx, {})
    return states


def check_board(gv, team_markets, previous=None, now=None, check=None, reprice=None,
                forecast=None):
    """One game's saved check, or None when a lineup feed didn't answer.

    forecast(gv) returns (applies, weather). A forecast that didn't load never
    costs the game its lineup check: the last one for this board is kept.
    """
    now = now or datetime.now(timezone.utc)
    check, reprice = check or lc.check_lineup, reprice or lc.reprice
    rows = _player_rows(gv, team_markets)
    if not rows:
        return None
    game = gv["game"]
    pulled = str(gv.get("pulled") or "")
    base = _board_states(gv)
    # Statuses first: cheap, and most runs find nothing new.
    got = check(rows, previous={gv["id"]: base}, project=False, now=now)
    if not got.get("ok") or not got.get("overlay") or not got.get("games"):
        return None
    ctx = next(iter(got["overlay"].values())).get("ctx") or {}
    ctx = {k: copy.deepcopy(ctx[k]) for k in _CTX_KEYS if k in ctx}
    prev = previous if isinstance(previous, dict) and previous.get("pulled") == pulled else None
    outdoor, wx = forecast(gv) if forecast else (False, None)
    missed = bool(outdoor and not wx)
    if missed and prev:
        wx = (prev.get("ctx") or {}).get("weather")
    if wx:
        ctx["weather"] = dict(wx)
    moved = weather_moved(gv["sport"], _board_info(gv).get("weather"), wx)
    view = got["games"][0]
    states = next(iter((got.get("states") or {}).values()), {}) or {}
    entry = {"sport": gv["sport"], "game": f"{game['away_team']} @ {game['home_team']}",
             "start": game["commence_time"], "pulled": pulled,
             "checked_at": now.isoformat(), "posted": bool(ctx.get("lineup")),
             "material": material(states),
             "changes": moved + what_changed(view, base, states, rows, gv.get("inj")),
             "ctx": ctx, "sims": {}}
    if missed:
        entry["weather_missed"] = True
    # Only the NFL sim reads a forecast.
    if entry["material"] == material(base) and not (moved and gv["sport"] == "NFL"):
        return entry  # the board already priced this lineup and forecast
    if (prev and prev.get("material") == entry["material"] and prev.get("sims")
            and not weather_moved(gv["sport"], prev.get("sim_weather"), wx)):
        entry["sims"] = prev["sims"]
        if prev.get("sim_weather"):
            entry["sim_weather"] = prev["sim_weather"]
        return entry
    priced, _win, note = reprice(gv["sport"], rows, game["home_team"], game["away_team"],
                                 ctx, runs=RUNS)
    for row in priced or []:
        sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
        # reprice() hands back the board's own sim for a player it couldn't match.
        if sim.get("src") != "lineup check" or sim.get("sat"):
            continue
        entry["sims"][_key(row)] = {k: sim[k] for k in _SIM_KEYS if sim.get(k) is not None}
    if wx:
        entry["sim_weather"] = dict(wx)  # what these chances were run with
    if note:
        entry["note"] = note
    return entry


def pack(checks):
    """Compressed: a full slate's checks go from hundreds of KB to a few dozen."""
    raw = json.dumps(checks, separators=(",", ":"), ensure_ascii=False, default=str)
    return {"v": 1, "z": base64.b64encode(zlib.compress(raw.encode("utf-8"), 6)).decode("ascii")}


def unpack(value):
    """{event id: check}. Anything unreadable is an empty dict, never an error."""
    try:
        got = json.loads(zlib.decompress(base64.b64decode(value["z"])).decode("utf-8"))
        return {k: v for k, v in got.items() if isinstance(v, dict)}
    except Exception:
        return {}


_UNPACKED = {"z": None, "got": {}}


def unpack_cached(value):
    """unpack() for the app, which asks once per game on every rerun."""
    z = value.get("z") if isinstance(value, dict) else None
    if z is None:
        return {}
    if _UNPACKED["z"] != z:
        _UNPACKED["got"], _UNPACKED["z"] = unpack(value), z
    return _UNPACKED["got"]


def prune(checks, now):
    """Drop games that started: their boards are closed."""
    keep = {}
    for eid, entry in (checks or {}).items():
        start = _when(entry.get("start"))
        if start and start > now - timedelta(minutes=30):
            keep[eid] = entry
    return keep


def due(core, now, sports=SPORTS):
    """[(sport, event id)] for saved boards starting within CHECK_MIN minutes, soonest first."""
    rows = core.sb("GET", "props_board", params={
        "select": "event_id,sport,commence_time", "sport": f"in.({','.join(sports)})",
        "and": f"(commence_time.gt.{now.isoformat()},"
               f"commence_time.lte.{(now + timedelta(minutes=CHECK_MIN)).isoformat()})",
        "order": "commence_time.asc", "limit": "60"}) or []
    return [(r["sport"], r["event_id"]) for r in rows if isinstance(r, dict) and r.get("event_id")]


def run(core, now=None, sports=SPORTS, check=None, reprice=None, clock=time.monotonic,
        forecast=None):
    """Check every game that's close. Returns {"due", "checked", "repriced", "failed"}."""
    now = now or datetime.now(timezone.utc)
    out = {"due": 0, "checked": 0, "repriced": 0, "failed": 0}
    games = due(core, now, [s for s in sports if s in SPORTS] or SPORTS)
    out["due"] = len(games)
    if not games:
        return out
    if forecast is None and hasattr(core, "game_weather"):
        def forecast(gv):
            try:
                source, wx = core.game_weather(gv["sport"], _board_info(gv), gv["game"]["commence_time"])
            except Exception as e:
                print("forecast failed for a game:", core.redact(e))
                return True, None
            return source not in ("", "dome"), wx
    began = clock()
    saved = unpack(core.setting_fresh(SETTING_KEY))
    for sport, eid in games:
        last = _when((saved.get(eid) or {}).get("checked_at"))
        if last and now - last < timedelta(minutes=MIN_GAP_MIN):
            continue
        if clock() - began > BUDGET_S:
            print("lineup check: out of time this run, the rest go next run")
            break
        try:
            gv = core.load_boards(sport, [eid]).get(eid)
            if not gv:
                continue
            entry = check_board(gv, core.TEAM_MARKETS, previous=saved.get(eid), now=now,
                                check=check, reprice=reprice, forecast=forecast)
        except Exception as e:
            print("lineup check failed for a game:", core.redact(e))
            entry = None
        if entry is None:
            out["failed"] += 1  # keep the last good check; the next run tries again
            continue
        # Merge over a fresh read: the other job may have saved a game meanwhile.
        saved = prune({**unpack(core.setting_fresh(SETTING_KEY)), eid: entry}, now)
        core.save_setting(SETTING_KEY, pack(saved))
        wx = entry["ctx"].get("weather")
        if entry.get("weather_missed"):
            print(f"weather: {entry['game']}: forecast didn't load")
        elif wx:
            print(f"weather: {entry['game']}: {wx.get('temp_f')}F, wind {wx.get('wind_mph')}, "
                  f"gusts {wx.get('gust_mph')}, rain {wx.get('rain_pct')}%")
        out["checked"] += 1
        out["repriced"] += 1 if entry["sims"] else 0
    return out


# ----- app side ----------------------------------------------------------

def is_newer(entry, pulled):
    """True when the check ran after this board was pulled."""
    checked, board = _when((entry or {}).get("checked_at")), _when(pulled)
    return bool(checked and (board is None or checked > board))


def apply(rows, entry, pulled=None):
    """Rows with the saved check laid over them. Inputs are not changed.

    A board pulled since the check has fresher odds and its own lineup read,
    so it is returned as is. Sims go on only over the board they were run for.
    """
    rows = list(rows or [])
    if not isinstance(entry, dict) or not is_newer(entry, pulled):
        return rows
    sims = entry.get("sims") if isinstance(entry.get("sims"), dict) else {}
    if _when(entry.get("pulled")) != _when(pulled):
        sims = {}
    out = []
    for row in lc.stamp_rows(rows, entry.get("ctx") or {}):
        sim = sims.get(_key(row))
        now_sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
        if sim and not now_sim.get("sat"):
            row["sim"], row["rsim"] = dict(sim), dict(sim)
            if sim.get("minutes") is not None:
                row["exp_min"] = sim["minutes"]
        row["_lineup_at"] = entry.get("checked_at")
        out.append(row)
    return out


def news_since(gv, entry):
    """{player or team key: note} for news on this board since its odds were pulled:
    someone with props on it ruled out or back in, or a different starting goalie.
    A goalie named for the first time isn't a change, and neither is a deep bench
    player nobody has a line on. A forecast that moved enough to matter counts."""
    was, now = material(_board_states(gv)), entry.get("material") or {}
    names = {lc._pkey(r.get("selection")): r.get("selection")
             for r in gv.get("rows") or [] if isinstance(r, dict)}
    out = {}
    for key in sorted(set(was) | set(now)):
        a, b = was.get(key), now.get(key)
        if key.startswith("goalie:"):
            if a and b and a != b:
                full = next((n for n in ((entry.get("ctx") or {}).get("probables") or {}).values()
                             if str(n).strip().lower() == b), b.title())
                out[key] = f"{full} now in goal"
        elif names.get(key) and "out" in (a, b) and a != b:
            out[key] = f"{names[key]} {'out' if b == 'out' else 'no longer listed out'}"
    for i, note in enumerate(weather_moved(gv.get("sport"), _board_info(gv).get("weather"),
                                           (entry.get("ctx") or {}).get("weather"))):
        out[f"weather:{i}"] = note
    return out


def hold(gv, entry, team_markets=()):
    """Lay a newer check over a pulled board's Lineup gate, before it's judged.

    It only ever takes a pick away. A player who's out fails, a new question mark
    waits, and when a player with props is ruled out, or the forecast moved enough
    to matter, every other bet in that game waits too: its price and chance are from before the news. Good news can't make
    a play here either; that takes fresh odds. The game page gets the newest
    forecast. Changes gv's rows in memory, puts the
    pulled gates back first (so a later check can undo this one), and returns the
    notes from news_since().
    """
    rows = [r for r in gv.get("rows") or [] if isinstance(r, dict)]
    for r in rows:
        if "_gates_pulled" in r:
            r["gates"], verdict = r.pop("_gates_pulled")
            if verdict is not None:
                r["verdict"] = verdict
    info = _board_info(gv)
    if "_weather_pulled" in info:
        info["weather"] = info.pop("_weather_pulled")
    if not isinstance(entry, dict) or not is_newer(entry, gv.get("pulled")):
        return {}
    news = news_since(gv, entry)
    game = gv.get("game") or {}
    fresh = (entry.get("ctx") or {}).get("weather")
    if info and fresh and fresh != info.get("weather"):
        info["_weather_pulled"], info["weather"] = info.get("weather"), dict(fresh)
    ctx = {**(entry.get("ctx") or {}), "abbr": info.get("abbr") or {}}
    sides = {"home_team": game.get("home_team"), "away_team": game.get("away_team")}
    wait = "; ".join(list(news.values())[:3])
    wait = f"{wait} since these odds. Waiting on fresh prices" if wait else ""
    seen = {}
    for r in rows:
        gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
        pair = gates.get("Lineup")
        pulled = pair[0] if isinstance(pair, (list, tuple)) and pair else "pass"
        bucket, label = "", ""
        if r.get("market") not in team_markets:
            who = (r.get("selection"), r.get("team"))
            if who not in seen:
                team = lc._row_team({**sides, "team": r.get("team")}, ctx)
                seen[who] = lc.classify_player(who[0], team, ctx.get("injuries") or [],
                                               ctx.get("lineup") or {})
            bucket, label = seen[who]
        new = None
        if bucket in lc.SIT:
            new = ("fail", "Inactive in confirmed lineup" if bucket == "scratched"
                   else f"Listed {label or 'Out'}")
        elif pulled == "fail":
            if lc._pkey(r.get("selection")) in news:
                new = ("pending", "No longer listed out. Waiting on fresh prices")
        elif bucket == "questionable" and pulled == "pass":
            new = ("pending", label or "Questionable")
        elif wait and pulled == "pass":
            new = ("pending", wait)
        if new and pulled != new[0]:
            r["_gates_pulled"] = (r.get("gates"), r.get("verdict"))
            r["gates"] = {**gates, "Lineup": new}  # a new dict: rows can share one
    return news


def brief(entry, changes=True):
    """The few fields status_line() reads, so a page needn't keep the whole check."""
    out = {"checked_at": entry.get("checked_at"), "weather_missed": bool(entry.get("weather_missed")),
           "weather": bool((entry.get("ctx") or {}).get("weather")) and not entry.get("weather_missed")}
    return {**out, "changes": entry.get("changes")} if changes else out


def status_line(entries, total):
    """One plain line for the board: how many games are checked, and when."""
    entries = [e for e in entries or [] if isinstance(e, dict) and _when(e.get("checked_at"))]
    if not total:
        return ""
    if not entries:
        return "Lineups check themselves about an hour before each game."
    last = max(_when(e["checked_at"]) for e in entries)
    changed = [c for e in entries for c in (e.get("changes") or [])]
    what = "Lineups and weather" if any(e.get("weather") for e in entries) else "Lineups"
    line = (f"{what} auto-checked {lc.format_refreshed(last)} for {len(entries)} of {total} "
            f"game{'s' if total != 1 else ''}.")
    if changed:
        line += " Changed since the odds pull: " + "; ".join(changed[:3]) + "."
    if any(e.get("weather_missed") for e in entries):
        line += " The latest forecast didn't load for an outdoor game."
    return line
