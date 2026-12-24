"""Downloads and caches the free box-score data each simulator needs, applies injury reports, and
looks up weather. No Streamlit here, so the scheduled pull job can use it too."""
import hashlib
import json
import os
import time
from datetime import date, datetime

import requests
import threading
from concurrent.futures import ThreadPoolExecutor

import feeds
from . import nba, nfl_prep, nhl, splits
from .common import norm, today_et

CACHE = os.environ.get("BSIM_CACHE", "/tmp/bsim_cache")
NFLV = "https://github.com/nflverse/nflverse-data/releases/download"
SDV = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
ESPN_INJ = "https://site.api.espn.com/apis/site/v2/sports/{path}/injuries"
ESPN_PATH = {"NFL": "football/nfl", "NBA": "basketball/nba", "NHL": "hockey/nhl"}
STATS_TTL = 3 * 3600      # box scores change once a day
ESPN_ROSTER = "https://site.api.espn.com/apis/site/v2/sports/{path}/teams/{id}/roster"
INJ_TTL = 20 * 60         # injury news moves fast

NFL_TEAMS = {"Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL", "Buffalo Bills": "BUF",
             "Carolina Panthers": "CAR", "Chicago Bears": "CHI", "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE",
             "Dallas Cowboys": "DAL", "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
             "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX", "Kansas City Chiefs": "KC",
             "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC", "Los Angeles Rams": "LA", "Miami Dolphins": "MIA",
             "Minnesota Vikings": "MIN", "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
             "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT", "San Francisco 49ers": "SF",
             "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB", "Tennessee Titans": "TEN", "Washington Commanders": "WAS"}
TEAMS = {"NFL": NFL_TEAMS, "NBA": nba.TEAMS, "NHL": nhl.TEAMS}
STADIUM = {"ARI": (33.528, -112.263), "ATL": (33.755, -84.401), "BAL": (39.278, -76.623), "BUF": (42.774, -78.787),
           "CAR": (35.226, -80.853), "CHI": (41.862, -87.617), "CIN": (39.096, -84.516), "CLE": (41.506, -81.700),
           "DAL": (32.747, -97.095), "DEN": (39.744, -105.020), "DET": (42.340, -83.046), "GB": (44.501, -88.062),
           "HOU": (29.685, -95.411), "IND": (39.760, -86.164), "JAX": (30.324, -81.637), "KC": (39.049, -94.484),
           "LV": (36.091, -115.183), "LAC": (33.954, -118.339), "LA": (33.954, -118.339), "MIA": (25.958, -80.239),
           "MIN": (44.974, -93.258), "NE": (42.091, -71.264), "NO": (29.951, -90.081), "NYG": (40.814, -74.075),
           "NYJ": (40.814, -74.075), "PHI": (39.901, -75.168), "PIT": (40.447, -80.016), "SF": (37.403, -121.970),
           "SEA": (47.595, -122.332), "TB": (27.976, -82.503), "TEN": (36.166, -86.771), "WAS": (38.908, -76.865)}
WX0 = {"wind": 8, "temp": 40, "precip": "none"}


def abbr(sport, name):
    """Odds API / ESPN team name -> the simulator's abbreviation (falls back to the nickname)."""
    T = TEAMS[sport]
    if name in T:
        return T[name]
    nick = (name or "").lower().replace(".", "").split()[-1:] or [""]
    for full, ab in T.items():
        if full.lower().replace(".", "").split()[-1] == nick[0]:
            return ab
    return None


def seasons(today=None):
    t = today or today_et()
    nfl = t.year if t.month >= 8 else t.year - 1
    end = t.year + 1 if t.month >= 8 else t.year    # NBA/NHL files are named by the season's end year
    return nfl, end


def _fetch(url, ttl, binary=False, max_stale=None):
    """GET with a disk cache, so a rerun or a second user doesn't download 30 MB again.
    max_stale (seconds): how old a cached copy may be when the download fails;
    None keeps any age (box-score files)."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest())
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    try:
        r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0 BetterBetsAI"})
        r.raise_for_status()
        txt = r.text
    except Exception:
        if os.path.exists(path) and (max_stale is None
                                     or time.time() - os.path.getmtime(path) < max_stale):
            with open(path, "r", encoding="utf-8") as f:   # stale beats nothing
                return f.read()
        raise
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(txt)
    os.replace(tmp, path)
    return txt


def _try(url, ttl):
    try:
        return _fetch(url, ttl)
    except Exception:
        return ""


def _roster_injuries(sport, team_id):
    """Unavailable players from one team's roster, or None when it didn't load."""
    try:
        return feeds.roster_injuries(json.loads(_fetch(
            ESPN_ROSTER.format(path=ESPN_PATH[sport], id=team_id), INJ_TTL, max_stale=2 * 3600)))
    except Exception:
        return None


_INJ_SHORT = {}     # sport -> True when players may be missing from the last report


def _injuries(sport):
    """ESPN's injury report: {name key: (status, comment)}."""
    try:
        # A days-old report is worse than none: past 2 hours the fallback below
        # ("couldn't load the report") applies instead (Dec 24 2026 review).
        j = json.loads(_fetch(ESPN_INJ.format(path=ESPN_PATH[sport]), INJ_TTL, max_stale=2 * 3600))
    except Exception:
        return None
    if not isinstance(j, dict):     # an odd reply from ESPN: no injury report, not a failed Sim tab
        return None
    st = {}
    for t in j.get("injuries") or []:
        for x in t.get("injuries") or []:
            nm = norm((x.get("athlete") or {}).get("displayName"))
            if nm:
                st[nm] = (x.get("status") or "", x.get("shortComment") or "")
    # ESPN lists at most 25 a team: the rest come from the team rosters.
    cut = [t for t in j.get("injuries") or [] if feeds.injuries_cut_short(t)]
    more = []
    if cut:
        with ThreadPoolExecutor(8) as ex:
            more = list(ex.map(lambda t: _roster_injuries(sport, t.get("id")), cut))
    _INJ_SHORT[sport] = any(rows is None for rows in more)
    for x in (x for rows in more for x in rows or []):
        nm = norm(x["athlete"]["displayName"])
        if nm:
            st.setdefault(nm, (x["status"], ""))
    return st


_MEM = {}
_MEM_LOCK = threading.Lock()


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def load(sport, fresh=False):
    """The simulator's data for a sport, rebuilt at most every 20 minutes (stats files cached 3 hours).

    Locked: slate pulls now run games concurrently, and an unlocked
    first load had every worker download/build the same data at once
    (racing the same disk-cache tmp files)."""
    hit = _MEM.get(sport)
    if hit and not fresh and time.time() - hit[0] < INJ_TTL:
        return hit[1]
    with _MEM_LOCK:
        hit = _MEM.get(sport)
        if hit and not fresh and time.time() - hit[0] < INJ_TTL:
            return hit[1]
        return _load_impl(sport)


def _load_impl(sport):
    nfl_season, end = seasons()
    if sport == "NFL":
        s = nfl_season
        csv = {"player": _fetch(f"{NFLV}/stats_player/stats_player_week_{s}.csv", STATS_TTL),
               "team": _fetch(f"{NFLV}/stats_team/stats_team_week_{s}.csv", STATS_TTL),
               "games": _fetch("https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv", STATS_TTL),
               "roster": _fetch(f"{NFLV}/weekly_rosters/roster_weekly_{s}.csv", STATS_TTL),
               "injuries": _try(f"{NFLV}/injuries/injuries_{s}.csv", STATS_TTL),
               "prior": _try(f"{NFLV}/stats_team/stats_team_week_{s - 1}.csv", 24 * 3600),
               "snaps": _try(f"{NFLV}/snap_counts/snap_counts_{s}.csv", STATS_TTL)}
        D = nfl_prep.build(csv, s)
        _nfl_live_injuries(D)
        D["logs"] = _safe(lambda: splits.logs_nfl(csv["player"], csv["team"]))
    elif sport == "NBA":
        csv = {"player": _fetch(f"{SDV}/espn_nba_player_boxscores/player_box_{end}.csv", STATS_TTL),
               "team": _fetch(f"{SDV}/espn_nba_team_boxscores/team_box_{end}.csv", STATS_TTL),
               "sched": _fetch(f"{SDV}/espn_nba_schedules/nba_schedule_{end}.csv", STATS_TTL)}
        D = nba.build(csv)
        _espn_injuries(D, "NBA")
        D["logs"] = _safe(lambda: splits.logs_nba(csv["player"]))
    elif sport == "NHL":
        csv = {"skater": _fetch(f"{SDV}/nhl_skater_boxscores/skater_box_{end}.csv", STATS_TTL),
               "goalie": _fetch(f"{SDV}/nhl_goalie_boxscores/goalie_box_{end}.csv", STATS_TTL),
               "team": _fetch(f"{SDV}/nhl_team_boxscores/team_box_{end}.csv", STATS_TTL),
               "sched": _fetch(f"{SDV}/nhl_schedules/nhl_schedule_{end}.csv", STATS_TTL),
               "roster": _try(f"{SDV}/nhl_rosters/rosters_{end}.csv", 24 * 3600)}
        D = nhl.build(csv)
        _espn_injuries(D, "NHL")
        _nhl_probable_goalies(D)
        D["logs"] = _safe(lambda: splits.logs_nhl(csv["skater"]))
        if D["logs"]:  # box scores abbreviate first names: use the roster's full names
            full = {p["id"]: p["n"] for t in D["players"] for p in D["players"][t]}
            D["logs"]["names"].update({k: v for k, v in full.items() if k in D["logs"]["names"]})
    else:
        raise ValueError(f"No simulator for {sport}")
    D["loaded"] = datetime.now().isoformat(timespec="minutes")
    _MEM[sport] = (time.time(), D)
    return D


# Same removal rule as core.OUT_WORDS / core.status_kind (exact match or prefix).
# Matching only the word "out" left ESPN's "Injured Reserve", "Suspension" and
# "Out For Season" in the sim at a 90% play chance whenever missed <= 5.
_OUT_WORDS = ("out", "doubtful", "suspen", "suspended", "suspension", "injured reserve", "injury reserve", "inactive", "physically unable", "non football injury", "pup", "nfi", "ir")


def status_out(status):
    """True when ESPN's status should sit the player, including IR and suspensions."""
    s = " ".join(str(status or "").lower().replace("-", " ").replace("_", " ").split())
    return any(w == s or s.startswith(w + " ") for w in _OUT_WORDS)


def _play_prob(status, is_out):
    if is_out:
        return 0.0
    low = (status or "").lower()
    if "doubtful" in low:
        return 0.55
    if "questionable" in low or "day" in low:
        return 0.75
    return 0.9


def _mark_status(p, status):
    is_out = status_out(status)
    p["inj"] = status
    p["out"] = is_out
    p["q"] = not is_out
    p["pp"] = _play_prob(status, is_out)


def _espn_injuries(D, sport):
    """Out / IR / suspension removes a player; day-to-day keeps him in but flags him.

    Not on the report: out only if he has missed his team's last 3 games (2 when the
    report couldn't load). Goalies live on D['goalies'], not the skater list, and get
    the same status so an IR goalie is not drawn as a starter.
    """
    st = _injuries(sport)
    n = 0
    groups = [D["players"][t] for t in D["players"]]
    if sport == "NHL":
        for lst in (D.get("goalies") or {}).values():
            groups.append(lst)
    for group in groups:
        for p in group:
            x = st.get(norm(p["n"])) if st else None
            if x:
                _mark_status(p, x[0])
                n += 1
            else:
                if "missed" in p:
                    p["out"] = p["missed"] >= (3 if st is not None else 2)
                else:
                    p["out"] = False
                p["q"] = False
                p["pp"] = 1.0
    D["inj_msg"] = (f"Injury report: {n} players listed (ESPN)." if st is not None else
                    "Couldn't load the injury report, so players who missed their last 2 games are treated as out.")


# ESPN's scoreboard abbreviations that are not the sim's.
_ESPN_NHL_ABBR = {"LA": "LAK", "TB": "TBL", "NJ": "NJD", "SJ": "SJS", "MON": "MTL", "WAS": "WSH"}


def _sim_nhl_abbr(display, espn_abbr):
    if display in nhl.TEAMS:
        return nhl.TEAMS[display]
    ab = _ESPN_NHL_ABBR.get(espn_abbr or "", espn_abbr)
    if ab in set(nhl.TEAMS.values()):
        return ab
    return abbr("NHL", display)


def _nhl_probable_goalies(D):
    """Stamp each upcoming game with ESPN's confirmed or probable starter ids.

    prop_checks prefers the board's own context; the Sim tab and game_report read
    this when they have no board context. A failed scoreboard leaves goalie_ids unset.
    """
    try:
        import feeds
        from datetime import timedelta
        from names import team_name_key
        events = []
        for i in range(2):
            day = (today_et() + timedelta(days=i)).strftime("%Y%m%d")
            url = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates=" + day
            j = json.loads(_fetch(url, INJ_TTL))
            if isinstance(j, dict):
                events.extend(j.get("events") or [])
    except Exception:
        return
    by_pair = {}
    for ev in events:
        comps = ev.get("competitions") or []
        comp = comps[0] if comps else {}
        sides = {}
        for c in comp.get("competitors") or []:
            team = c.get("team") or {}
            ha = c.get("homeAway")
            ab = _sim_nhl_abbr(team.get("displayName") or "", team.get("abbreviation") or "")
            if ha in ("home", "away") and ab:
                sides[ha] = (ab, team.get("displayName") or "")
        if "home" not in sides or "away" not in sides:
            continue
        ctx_ids, ctx_st = {}, {}
        for disp, info in (feeds.parse_probables(comp) or {}).items():
            tk = team_name_key(disp)
            ctx_ids[tk] = {"id": info.get("id"), "name": info.get("name")}
            ctx_st[tk] = info.get("status") or ""
        by_pair[(sides["home"][0], sides["away"][0])] = {
            "probable_ids": ctx_ids, "probable_status": ctx_st,
            "home_name": sides["home"][1], "away_name": sides["away"][1]}
    for g in D.get("games") or []:
        hit = by_pair.get((g.get("home"), g.get("away")))
        if not hit:
            continue
        ids = nhl.starters_from_context(D, g, hit, hit["home_name"], hit["away_name"])
        if ids:
            g["goalie_ids"] = ids


_NFL_MAP = {"out": "Out", "doubtful": "Doubtful", "questionable": "Questionable", "injured reserve": "IR",
            "ir": "IR", "suspension": "Inactive", "physically unable to perform": "IR", "pup": "IR"}


def _nfl_live_injuries(D):
    """ESPN's live designations override the (slower) official weekly report file."""
    st = _injuries("NFL")
    if st is None:
        D["inj_msg"] = f"Official injury report, week {D['injury_week']:g}."
        return
    changed = 0
    for t in D["players"]:
        for p in D["players"][t]:
            x = st.get(norm(p["n"]))
            live = _NFL_MAP.get(x[0].lower(), "") if x else ""
            if live == (p.get("st") or ""):
                continue
            if not live and p.get("st") in ("Released", "Retired", "Practice squad"):
                continue
            if not x and p.get("st") and _INJ_SHORT.get("NFL"):
                continue  # a roster didn't load: not being listed doesn't mean he's healthy
            p["st"] = live
            changed += 1
            if live == "Questionable":
                p.setdefault("pp", 0.7)
            else:
                p.pop("pp", None)
    D["inj_msg"] = f"Injury report: official week {D['injury_week']:g} plus ESPN live ({changed} changes)."


def nfl_weather(g):
    """Kickoff forecast for an outdoor NFL game (Open-Meteo, free). Falls back to mild defaults."""
    if g.get("roof") in ("dome", "closed"):
        return None
    c = STADIUM.get(g["home"])
    try:
        days = (date.fromisoformat(g["day"]) - today_et()).days
    except Exception:
        days = 99
    if not c or days > 15 or days < 0:
        return dict(WX0)
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={c[0]}&longitude={c[1]}&hourly=temperature_2m,"
           f"wind_speed_10m,wind_gusts_10m,precipitation,snowfall&temperature_unit=fahrenheit&wind_speed_unit=mph"
           f"&timezone=America%2FNew_York&start_date={g['day']}&end_date={g['day']}")
    try:
        H = json.loads(_fetch(url, 3600))["hourly"]
        h0 = max(0, int(str(g.get("time") or "13").split(":")[0] or 13))
        hrs = [h for h in (h0, h0 + 1, h0 + 2, h0 + 3) if h < len(H["time"])]
        avg = lambda a: sum((a[h] or 0) for h in hrs) / len(hrs)
        snow = sum((H["snowfall"][h] or 0) for h in hrs)
        rain = sum((H["precipitation"][h] or 0) for h in hrs)
        return {"wind": round(avg(H["wind_speed_10m"])),
                "gust": round(avg(H.get("wind_gusts_10m") or H["wind_speed_10m"])),
                "temp": round(avg(H["temperature_2m"])),
                "rain_mm": round(rain, 2), "snow_cm": round(snow, 2),
                "precip": "snow" if snow >= 0.5 else "rain" if rain >= 1.5 else "none", "src": "kickoff forecast"}
    except Exception:
        return dict(WX0)
