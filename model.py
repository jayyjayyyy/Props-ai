"""Stats model — a second opinion that doesn't look at the betting market.

Ported from the PropEdge app: a recency-weighted projection from the player's own games
(Poisson for count stats, normal for big continuous ones), blended with hit rates over the last
5 / last 10 / two seasons, home-away split, history vs this opponent, defense vs position compared
with the league average, and adjustments for role (minutes, ice time, NFL snap share), weather,
starting goalies / pitchers, confirmed lineups and injuries.

core.py's fair price says what the market thinks; this says what the player's history thinks.
When both agree, the bet is stronger.
"""
import csv
import io
import json
import math
import numbers
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests
import threading as _threading
import time as _time_mod

import core
import sim_dist
import usage_feeds
from core import ESPN, ESPN_WEB, LOCAL_TZ, cache, get, pkey, stat_value

import time as _time


def get_obj(url, **params):
    """This module's get() for ESPN feeds that answer with a JSON object; any other reply is
    raised so the caller's except path handles it (see core.get_obj). Uses this module's get,
    so a test that replaces it still applies."""
    data, remaining = get(url, **params)
    if not isinstance(data, dict):
        raise ValueError(f"unexpected reply ({type(data).__name__})")
    return data, remaining


LOADED_AT = _time.time()  # app.py reloads this file when it changes on disk

# Big, smooth stats get a normal curve; small counts (threes, shots, TDs...) get Poisson.
CONTINUOUS = {"Points", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast", "Pass Yds", "Rush Yds", "Rec Yds",
              "Rush+Rec Yds", "Completions", "Saves"}
# Markets named like a smooth stat that are small counts in one sport (NHL points are 0, 1 or 2).
COUNT_IN = {("NHL", "Points")}


def is_continuous(market, sport=None):
    return market in CONTINUOUS and (sport, market) not in COUNT_IN


CHECK_MARKETS = {  # what the "Check any prop" tab offers per sport
    "NBA": ["Points", "Rebounds", "Assists", "3PM", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast", "Reb+Ast",
            "Steals", "Blocks", "Turnovers"],
    "NHL": ["Shots on Goal", "Points", "Goals", "Assists", "Saves", "Blocked Shots", "PP Points"],
    "NFL": ["Pass Yds", "Pass TDs", "Completions", "Rush Yds", "Receptions", "Rec Yds", "Rush+Rec Yds"],
    "MLB": ["Hits", "Total Bases", "Strikeouts"],
}
CHECK_MARKETS["NCAAB"] = CHECK_MARKETS["NBA"]
CHECK_MARKETS["NCAAF"] = CHECK_MARKETS["NFL"]
KIND = {"NBA": "nba", "NCAAB": "nba", "NHL": "nhl", "NFL": "nfl", "NCAAF": "nfl", "MLB": "mlb"}
PASS_GAME = {"Pass Yds", "Pass TDs", "Completions", "Rec Yds", "Receptions"}
RUSH_GAME = {"Rush Yds"}
CHECK_W = {}  # learned multipliers per check (core.learn fills this from graded picks)
CHECK_W_SPORT = {}  # sport -> {check: multiplier}, learned per sport when it has enough graded picks
CHECK_W_MKT = {}    # (sport, market) -> {check: multiplier}: a market's own set when its held-out slice adopts one


def check_w(sport=None, market=None):
    """Learned check multipliers: the market's own set when adopted, else
    the sport's, else the pooled set. Per market because the checks mean
    different things by stat: on NBA points the per-minute trial, defense
    and last-10 carry the signal; on Pts+Reb+Ast only the sim does and
    last-5 / luck point the wrong way; on rebounds everything works."""
    if sport and market:
        own = CHECK_W_MKT.get((sport, market))
        if isinstance(own, dict) and own:
            return own
    own = CHECK_W_SPORT.get(sport) if sport else None
    return own if isinstance(own, dict) and own else CHECK_W
# New checks start as trials: they are worked out and saved with each pick, but they don't move
# the number until graded results show they help (core.learn fills TRIAL_ON). Once on, each
# one gets this share of the final number.
TRIAL_SHARE = 0.12
TRIAL_KEYS = ("permin", "oppadj", "fresh", "stack")
# Checks that each tweak his projection for one thing about tonight. In the blend each one is
# averaged with everything else, so it moves the chance by only a slice of its size, and two that
# agree don't add up. The "stack" trial applies them all to the projection at once.
STACK_KEYS = {"blowout", "rest", "return", "mateback", "luck", "nhlrole", "targets", "defout",
              "defense", "mates", "role", "weather", "starter", "env", "pace"}
# Context checks that are computed and shown but no longer move the projection
# or the blend. Graded NBA props (Dec 12-17 2026, ~10k rows): the slope of
# (result - books) on (check - books) was +0.27 for blowout, +0.24 teammate
# back, +0.18 defense -- real information -- but -0.18 for shooting luck
# (n=3,588), -0.16 pace (2,330) and -0.12 rest (4,716): those nudges moved the
# number away from what happened. The combined stack read -0.07 with them in.
# learn.fit_stack_members re-measures every key with a confidence interval
# and can switch a member off or back on; this is the starting set.
STACK_OFF = {"luck", "rest", "pace"}
STACK_OFF_BY_SPORT = {}   # sport -> set, filled by learn.fit_stack_members when a sport has enough rows


def stack_off(sport=None):
    """Context checks shown only, for this sport (its own learned set, else the shared one)."""
    own = STACK_OFF_BY_SPORT.get(sport) if sport else None
    return own if isinstance(own, set) else STACK_OFF
# Date recency half-life (days) by kind; index weights remain a fallback.
# Calendar half-life of a player's past games. NBA 45 and NHL 120 were checked on
# three archived seasons (scripts/archive_fit.py, Dec 2026): NBA 20 vs 45 was a
# wash and 120 worse in every season; NHL improved from 60 to 120 in every
# season and was flat past it (skater points / assists / goals).
RECENCY_HALF_LIFE = {"nba": 45, "nhl": 120, "nfl": 120, "mlb": 60}
# Settings scripts/settings_tuner.py proved on new games, per sport. Only a merged pull request
# changes tuned_settings.json; an empty file is every default below.
#   half_life   days until a past game counts half        games  how many past games the projection reads
#   width       times the spread of results               pull   times REGRESS_MEAN's share
#   slice       times the games a short slice is pulled by (SUB_PRIOR, SUB_PRIOR_HR)
TUNED_LIMITS = {"half_life": (10, 1000), "games": (8, 100), "width": (0.7, 1.4), "pull": (0, 4), "slice": (0.2, 5)}


def load_tuned(path=None):
    """{sport: {setting: number}}. Anything missing, unknown or out of range is left at its default."""
    try:
        with open(path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "tuned_settings.json"),
                  encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for sport, own in (raw.items() if isinstance(raw, dict) else ()):
        for k, v in (own.items() if isinstance(own, dict) else ()):
            lo, hi = TUNED_LIMITS.get(k, (1, 0))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
                out.setdefault(sport, {})[k] = int(v) if k == "games" else float(v)
    return out


TUNED = load_tuned()


def setting(sport, key):
    own = TUNED.get(sport, {}).get(key)
    if own is not None:
        return own
    return RECENCY_HALF_LIFE.get(KIND.get(sport), 60) if key == "half_life" else 20 if key == "games" else 1.0


# Fresh-form trial: older-season games and games for another team count this much as much as
# this season's games with his current team.
OLD_GAME_W = 0.5
SEASON_GAP_DAYS = 75  # a gap this long between two of his games is an off-season
# Injury tag: a player who plays through one tends to play a bit less. A player who sits gets
# his prop voided, so the tag only moves the projection, it never cuts both sides.
TAG_SCALE = {"doubtful": 0.85, "pending": 0.95}
TRIAL_ON = set()
TRIAL_ON_MKT = {}   # (sport, market) -> set of trial keys that market's own graded picks back


def trial_on(key, sport=None, market=None):
    """Whether a trial check counts for this sport and market: the market's
    own verdict when its graded picks have decided (on or off), else the
    pooled one. The per-minute trial is the strongest Points signal and
    noise on Rebounds, so the pooled switch was never right for both."""
    if sport and market and (sport, market) in TRIAL_ON_MKT:
        return key in TRIAL_ON_MKT[(sport, market)]
    return key in TRIAL_ON
# Each check's default weight in the blend, and its display name.
# l5 / venue / h2h start at half their old weight: on the same graded rows their
# slopes were -0.06, -0.03 and -0.03 (the books already know a player's last five
# and his splits), l10 +0.08. learn.walk_forward still tunes multipliers on top.
# season, venue and h2h were doubled on Dec 25 2026 with core.SIM_W (see the
# note there); no other check's weight made a reliable difference.
BASE_W = {"proj": 0.30, "l5": 0.06, "l10": 0.18, "season": 0.24, "venue": 0.16, "h2h": 0.12,
          "defense": 0.18, "env": 0.25, "volume": 0.25, "blowout": 0.15, "rest": 0.10, "return": 0.15,
          "mateback": 0.12, "luck": 0.15, "nhlrole": 0.12, "targets": 0.15, "defout": 0.12,
          "role": 0.15, "weather": 0.12, "starter": 0.12, "mates": 0.12, "pace": 0.15,
          # The user's own minutes/role override: 0.9 in scaled(), and the
          # same here so rebuilding the blend around the stack (below) does
          # not dilute it to the 0.12 default.
          "override": 0.9}
CHECK_NAMES = {"proj": "Weighted projection", "l5": "Last 5 games", "l10": "Last 10 games",
               "season": "Season hit rate", "venue": "Home / away split", "h2h": "vs this opponent",
               "defense": "Defense vs position", "env": "Game environment (team total)",
               "volume": "Volume (attempts × rate)", "blowout": "Blowout risk", "rest": "Rest & travel",
               "return": "Back from injury", "mateback": "Teammate returning", "luck": "Shooting luck",
               "nhlrole": "NHL ice role", "targets": "NFL target share", "defout": "Opponent defenders out",
               "role": "Minutes / snaps trend", "weather": "Weather", "starter": "Goalie / pitcher matchup",
               "mates": "Teammates out", "sim": "Game simulation",
               "override": "Your minutes / role change",
               "permin": "Per-minute rate × expected minutes", "oppadj": "Past games adjusted for opponent",
               "permin_trial": "Per-minute rate (trial)", "oppadj_trial": "Opponent-adjusted games (trial)",
               "skew_trial": "Lopsided curve (trial)", "bell": "Bell curve (for comparison)"}
ENV_MARKETS = {"Points", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast", "Assists", "3PM", "Pass Yds", "Pass TDs",
               "Completions", "Rush Yds", "Rec Yds", "Receptions", "Rush+Rec Yds", "Goals", "Shots on Goal",
               "PP Points", "Hits", "Total Bases"}
BLOWOUT = {"NBA": 10, "NCAAB": 13, "NFL": 13, "NCAAF": 17}
ALTITUDE = {"denver", "salt lake city", "mexico city"}
VOLUME = {  # market: (attempts stat, makes stat, prior rate, prior attempts)
    "3PM": ("threePointFieldGoalsMade-threePointFieldGoalsAttempted", None, 0.36, 120),
    "Goals": ("shotsTotal", "goals", 0.10, 80),
    "Receptions": ("receivingTargets", "receptions", 0.65, 30),
}
NFL_COVER = {"QB": {"DE", "DT", "LB", "OLB", "ILB", "CB", "S", "FS", "SS"}, "WR": {"CB", "S", "FS", "SS"},
             "TE": {"LB", "OLB", "ILB", "S", "SS"}, "RB": {"DE", "DT", "LB", "OLB", "ILB", "NT"}}
_FOOTBALL_ZERO_KEYS = ("passingYards", "passingTouchdowns", "completions", "rushingYards",
                       "rushingTouchdowns", "receivingYards", "receptions", "receivingTouchdowns")
USAGE_STAT = {"nba": ("minutes", "min"), "nhl": ("timeOnIcePerGame", "TOI"), "mlb": ("atBats", "AB")}


def to_num(raw):
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw)
    if re.match(r"^\d+:\d\d$", s):  # mm:ss ice time -> minutes
        mm, ss = s.split(":")
        return int(mm) + int(ss) / 60
    if re.match(r"^\d+-\d+$", s):
        s = s.split("-")[0]
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None  # "nan"/"inf" is missing data


def value(market, stats):
    if not isinstance(stats, dict):
        return None
    v = stat_value(stats, market)
    if v is None and market == "Total Bases" and stats.get("hits") is not None:
        parts = [to_num(stats.get(k)) for k in ("hits", "doubles", "triples", "homeRuns")]
        if parts[0] is not None and all(x is None or x >= 0 for x in parts):
            h, d, t, hr = (x or 0 for x in parts)
            v = h + d + 2 * t + 3 * hr
    return v if v is not None and math.isfinite(v) else None


def _stored_log(espn_path, pid):
    """Player's stored game lines from props_player_game_logs (the
    finals-memory capture), in season_log's shape. Same stat names as
    the ESPN gamelog (both are ESPN box-score keys), so projections,
    rotation context, and priors read them unchanged. [] on any
    failure or when Supabase is off."""
    league = DVP_LEAGUE.get(espn_path)
    if not league or not core.SB_ON or not pid:
        return []
    try:
        rows = core.sb("GET", "props_player_game_logs", params={
            "select": "espn_event_id,game_date,opponent_id,opponent_abbr,"
                      "home_away,team_id,stats",
            "league": f"eq.{league}", "player_id": f"eq.{pid}",
            # Finals-memory rows only: historical-warehouse rows
            # (source history_*) are reference/training data and must
            # never enter a live projection until the gate passes.
            "source": "not.like.history*",
            "played": "eq.true", "order": "game_date.desc",
            "limit": "100"}) or []
    except Exception:
        return []
    games = []
    for r in rows:
        raw = dict(r.get("stats") or {})
        if league == "NHL" and raw.get("timeOnIcePerGame") is None and raw.get("timeOnIce") is not None:
            # Box scores say timeOnIce; the ESPN game log (and USAGE_STAT) say
            # timeOnIcePerGame, so every ice-time feature went quiet on stored lines.
            raw["timeOnIcePerGame"] = raw["timeOnIce"]
        if league in ("NFL", "NCAAF") and raw:
            # A box score lists a player only in the groups he recorded something in;
            # he played (played=true), so a missing group is a zero, not a missing game
            # (else a back's catch-less games dropped and his Rec Yds average inflated).
            for _k in _FOOTBALL_ZERO_KEYS:
                raw.setdefault(_k, "0")
        nums = {k: to_num(v) for k, v in raw.items()}
        if not any(v for k, v in nums.items()
                   if v and "pct" not in k.lower() and "rating" not in k.lower()) \
                or nums.get("minutes") == 0:
            continue
        home = r.get("home_away") == "home"
        abbr = r.get("opponent_abbr") or ""
        games.append({"id": str(r.get("espn_event_id") or ""),
                      "date": r.get("game_date") or "",
                      "opp_id": str(r.get("opponent_id") or ""),
                      "opp_abbr": abbr, "opp": ("vs " if home else "@ ") + abbr,
                      "home": home, "away": not home, "result": "",
                      "team_id": str(r.get("team_id") or ""),
                      "team_pts": None, "opp_pts": None,
                      "stats": raw, "nums": nums, "stored": True})
    return games


@cache(10800, max_entries=160, max_bytes=16*1024*1024)
def season_log(espn_path, pid):
    """This season + last season (regular + playoffs), newest first, without games he didn't
    really play (0 minutes / an all-zero line). Stored finals-memory
    lines fill gaps when the ESPN gamelog is empty, thin, or stale
    (e.g. last night's final captured before ESPN posts the gamelog,
    or ESPN is down): merged by event id, ESPN wins ties."""
    base = f"{ESPN_WEB}/{espn_path}/athletes/{pid}/gamelog"
    docs = []
    try:
        first, _ = get(base)
        docs.append(first)
        season = next((f.get("value") for f in first.get("filters", []) if f.get("name") == "season"), None)
        if season:
            try:
                docs.append(get(base, season=int(season) - 1)[0])
            except Exception:
                pass
    except Exception:
        docs = []
    games = {}
    for d in docs:
        names, evmap = d.get("names", []), d.get("events", {})
        for stype in d.get("seasonTypes", []):
            if "preseason" in stype.get("displayName", "").lower():
                continue
            for cat in stype.get("categories", []):
                for e in cat.get("events", []):
                    eid = e.get("eventId")
                    meta = evmap.get(eid)
                    if not meta or eid in games:
                        continue
                    raw = dict(zip(names, e.get("stats", [])))
                    nums = {k: to_num(v) for k, v in raw.items()}
                    if not any(v for k, v in nums.items() if v and "pct" not in k.lower() and "rating" not in k.lower()) \
                            or nums.get("minutes") == 0:
                        continue
                    team_id = str((meta.get("team") or {}).get("id", ""))
                    home = str(meta.get("homeTeamId")) == team_id if team_id and meta.get("homeTeamId") \
                        else meta.get("atVs") == "vs"
                    abbr = (meta.get("opponent") or {}).get("abbreviation", "")
                    tp = op = None
                    hs, as_ = to_num(meta.get("homeTeamScore")), to_num(meta.get("awayTeamScore"))
                    if hs is not None and as_ is not None:
                        tp, op = (hs, as_) if home else (as_, hs)
                    else:
                        sc = re.findall(r"\d+", str(meta.get("score", "")))
                        if len(sc) >= 2 and meta.get("gameResult") in ("W", "L"):
                            hi_, lo_ = max(float(sc[0]), float(sc[1])), min(float(sc[0]), float(sc[1]))
                            tp, op = (hi_, lo_) if meta.get("gameResult") == "W" else (lo_, hi_)
                    games[eid] = {"id": eid, "date": meta.get("gameDate", ""),
                                  "opp_id": str((meta.get("opponent") or {}).get("id", "")),
                                  "opp_abbr": abbr, "opp": ("vs " if home else "@ ") + abbr,
                                  "home": home, "away": not home, "result": meta.get("gameResult", ""),
                                  "team_id": team_id,
                                  "team_pts": tp, "opp_pts": op,
                                  "stats": raw, "nums": nums}
    # Fill from stored finals memory only when ESPN looks incomplete,
    # so the common path pays no extra query per player.
    newest = max((g["date"] for g in games.values()), default="")
    stale = True
    if newest:
        try:
            t = datetime.fromisoformat(str(newest).replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            stale = (datetime.now(timezone.utc) - t).total_seconds() > 36 * 3600
        except ValueError:
            stale = True
    if len(games) < 5 or stale:
        for g in _stored_log(espn_path, pid):
            if g["id"] and g["id"] not in games:
                games[g["id"]] = g
    return sorted(games.values(), key=lambda g: g["date"], reverse=True)


# ---------- the core math ----------
def poisson_cdf(k, lam):
    try:
        k, lam = float(k), float(lam)
    except (TypeError, ValueError):
        return 0.5
    if not (math.isfinite(k) and math.isfinite(lam)):
        return 0.5
    k = int(math.floor(k))
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0
    if lam > 50:  # exp(-lam) underflows; P(X<=k) = Q(k+1, lam)
        return max(0.0, min(1.0, 1.0 - gamma_p(k + 1, lam)))
    term, total = math.exp(-lam), 0.0
    for i in range(k + 1):
        if i:
            term *= lam / i
        total += term
    return min(total, 1.0)


# Game-to-game spread for NBA count stats, as 1/shape of a negative binomial (gamma-Poisson).
# The shapes are bsim.nba's, fit on 2025-26 player-games; a plain Poisson is too narrow for
# these. On 2024-25 and late 2025-26 games the wider curve lowered the Brier on lines below,
# at and above the player's average. Markets without a fitted shape stay Poisson.
NB_SHAPE = {"Rebounds": 11.5, "Assists": 11.6, "3PM": 8.6, "Steals": 4.3, "Blocks": 4.8, "Turnovers": 7.8}
NB_SPORTS = {"NBA", "NCAAB"}
# NHL and NFL shapes, picked on older seasons of public box scores and kept only where the newest
# season's Brier beat a plain Poisson at lines below, at and above the player's average
# (scripts/nb_shape_fit.py; NHL scored on 2025-26, NFL on 2025). NHL points used a normal curve
# before, which scored worse than both.
NB_SHAPE_SPORT = {
    "NHL": {"Shots on Goal": 10.0, "Points": 3.0, "Goals": 0.75, "Assists": 1.5, "Blocked Shots": 4.0},
    "NFL": {"Receptions": 15.0, "Anytime TD": 2.0},
    # Total bases come in lumps (a home run is four), so they spread far more than a Poisson:
    # on 2025-26 Retrosheet games a Poisson said Over 0.5 65-66% where 60-63% happened; with
    # shape 1.43 (overdispersion 0.7) Brier fell at 0.5, 1.5 and 2.5 in both seasons
    # (Over 1.5: 0.2452 to 0.2410, 0.2341 to 0.2298).
    "MLB": {"Total Bases": 1.43},
}


def nb_phi(market, sport=None):
    """Overdispersion for a count market: 0 means a plain Poisson."""
    k = NB_SHAPE_SPORT.get(sport, {}).get(market)
    if k is None and market in NB_SHAPE and (sport is None or sport in NB_SPORTS):
        k = NB_SHAPE[market]
    return 1 / k if k else 0.0
# How hard a slice of games (last 5, home/away, vs opponent) is pulled toward the full projection.
# Picked on 2024-25 and late 2025-26 NBA games: both lowered the Brier against raw hit rates.
SUB_PRIOR = 8      # count stats: games' worth of the projected mean
SUB_PRIOR_HR = 6   # smooth stats (points, yards): games' worth of the projection's chance


def nb_cdf(k, mu, phi):
    """P(X <= k) for a negative binomial with mean mu and overdispersion phi (variance mu + phi*mu^2)."""
    try:
        k, mu, phi = float(k), float(mu), float(phi)
    except (TypeError, ValueError):
        return 0.5
    if not (math.isfinite(k) and math.isfinite(mu) and math.isfinite(phi)):
        return 0.5
    k = int(math.floor(k))
    if k < 0:
        return 0.0
    if phi <= 1e-9 or mu <= 0:
        return poisson_cdf(k, mu)
    r = 1 / phi
    q = mu / (r + mu)
    term = (1 - q) ** r
    total = term
    for x in range(k):
        term *= (x + r) / (x + 1) * q
        total += term
    return min(total, 1.0)


def normal_cdf(x, mu, sd):
    try:
        x, mu, sd = float(x), float(mu), float(sd)
    except (TypeError, ValueError):
        return 0.5
    if not (math.isfinite(x) and math.isfinite(mu)):
        return 0.5
    if not math.isfinite(sd) or sd <= 0:
        return 1.0 if x >= mu else 0.0
    return 0.5 * (1 + math.erf((x - mu) / (sd * math.sqrt(2))))


# Yards and points are lopsided: a few big games, and a floor near zero. A shifted gamma curve
# with the same average and spread as the bell curve has that long right tail. The shift is how
# far below zero the stat can go (rush yards can be negative) plus some slack, which sets how
# lopsided it is. These are starting values; the curve only replaces the bell curve for a market
# once graded results show it does better there (core.learn fills SKEW_ON).
SKEW_SHIFT = {"Pass Yds": 100.0, "Rush Yds": 15.0, "Rec Yds": 5.0, "Rush+Rec Yds": 10.0,
              "Points": 10.0, "Pts+Reb+Ast": 8.0, "Pts+Reb": 6.0, "Pts+Ast": 6.0}
SKEW_ON = set()
# Start on the lopsided curve for these until graded picks have a say (core.learn): on each
# player's own earlier games against his next game (nflverse, 2025 and 2026 seasons), the bell
# curve said Over 55-56% at the line nearest his usual game on receiving yards where 45-48%
# happened; the lopsided curve said 47-48%, and its Brier was lower at both the median and the
# average line in both seasons (Rec Yds 0.2482 to 0.2393 and 0.2522 to 0.2456; Rush Yds 0.2398
# to 0.2388 and 0.2413 to 0.2330; Rush+Rec Yds 0.2473 to 0.2404 and 0.2457 to 0.2405). Passing
# yards were no better on it and stay on the bell.
# NBA points (scripts/nba_model_diag.py, 2025-26 and 2026-27 to date, 110,000+ lines a
# season around each player's projection): the average was right (+0.2%) but the bell curve
# said Over 49.7% where 46.1% happened, 4-5 points too high across the range, because a
# scorer's median night sits below his average. The lopsided curve (shift 10) said 46.6% and
# beat the bell in both seasons (Brier +0.0010 [+0.0005, +0.0014] and +0.0024 [+0.0017,
# +0.0031]). The points combos were mixed (worse 2025-26, better 2026-27) and stay on the
# bell until graded picks decide. NBA only: college points were not tested.
SKEW_DEFAULT = {"Rec Yds", "Rush Yds", "Rush+Rec Yds", "Points"}
SKEW_DEFAULT_ONLY = {"Points": {"NBA"}}   # a default that holds for these sports only
SKEW_LEARNED = set()                      # markets graded picks put on the curve (core.learn)
SKEW_ON.update(SKEW_DEFAULT)


def skew_in_use(market, sport=None):
    """Whether this market prices on the lopsided curve for this sport."""
    if market not in SKEW_ON:
        return False
    only = SKEW_DEFAULT_ONLY.get(market)
    return not only or sport in only or market in SKEW_LEARNED


def gamma_p(a, x):
    """Regularized lower incomplete gamma P(a, x)."""
    try:
        a, x = float(a), float(x)
    except (TypeError, ValueError):
        return 0.5
    if not (math.isfinite(a) and math.isfinite(x)):
        return 0.5
    if x <= 0:
        return 0.0
    if a <= 0:
        return 1.0
    lg = math.lgamma(a)
    if x < a + 1:  # series
        term = total = 1.0 / a
        ap = a
        for _ in range(1000):
            ap += 1
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-12:
                break
        return min(1.0, total * math.exp(-x + a * math.log(x) - lg))
    # continued fraction for the upper tail (Lentz)
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return max(0.0, 1.0 - math.exp(-x + a * math.log(x) - lg) * h)


def skew_cdf(x, mu, sd, shift):
    """P(X <= x) for a gamma curve shifted down by `shift`, matched to mean mu and spread sd."""
    m = mu + shift
    if m <= 0 or sd <= 0:
        return normal_cdf(x, mu, sd)
    k = (m / sd) ** 2
    if k > 5000:  # so symmetric that it is the bell curve
        return normal_cdf(x, mu, sd)
    return gamma_p(k, (x + shift) * m / (sd * sd))


def skew_market(market, sport=None):
    return is_continuous(market, sport) and market in SKEW_SHIFT


def date_weights(dates, half_life_days, as_of=None):
    """Calendar recency weights, newest first. Falls back to 0.9**i."""
    parsed = []
    for d in dates or []:
        try:
            parsed.append(datetime.fromisoformat(str(d).replace("Z", "+00:00")))
        except (TypeError, ValueError):
            parsed.append(None)
    parsed = [d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d
              for d in parsed]
    known = [d for d in parsed if d is not None]
    try:
        half_life_days = float(half_life_days)
    except (TypeError, ValueError):
        half_life_days = 0
    if not known or not math.isfinite(half_life_days) or half_life_days <= 0:
        return [0.9 ** i for i in range(len(dates or []))]
    ref = as_of or max(known)
    if isinstance(ref, str):
        try:
            ref = datetime.fromisoformat(ref.replace("Z", "+00:00"))
        except ValueError:
            ref = max(known)
    if not isinstance(ref, datetime):
        ref = max(known)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    out = []
    for i, d in enumerate(parsed):
        if d is None:
            out.append(0.9 ** i)
        else:
            age = max(0.0, (ref - d).total_seconds() / 86400.0)
            out.append(0.5 ** (age / float(half_life_days)))
    return out


def _weighted_mean_var(values, weights):
    """Weighted population mean/variance; ignores invalid pairs and zero weights."""
    pairs = []
    for value, weight in zip(values or [], weights or []):
        try:
            value, weight = float(value), float(weight)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and math.isfinite(weight) and weight > 0:
            pairs.append((value, weight))
    total = sum(w for _v, w in pairs)
    if not pairs or total <= 0:
        return 0.0, 0.0
    mean = sum(v * w for v, w in pairs) / total
    variance = sum(w * (v - mean) ** 2 for v, w in pairs) / total
    return mean, max(0.0, variance)


def outcome_spread(vals, market, sport=None, weights=None, minutes_cv=0.0):
    """(average, spread, overdispersion) for his next game from his recent games, newest first.

    The average of a handful of games is itself a guess, so his next game can land further from
    it than his past games sit from each other. With games weighted 0.9, 0.81, ..., twenty games
    are worth about fifteen, and five games about four. The spread is widened by that:
    the weighted sample spread is corrected for being measured around its own average, and the
    average's own uncertainty is added on top. Count stats get the same widening through the
    overdispersion of the negative binomial (0 means a plain Poisson)."""
    vals = [float(v) for v in vals or []
            if isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)]
    if not vals:
        return 0.0, 1.0, nb_phi(market, sport)
    w = list(weights)[:len(vals)] if weights else [0.9 ** i for i in range(len(vals))]
    if len(w) < len(vals):
        w += [0.9 ** i for i in range(len(w), len(vals))]
    if any(not isinstance(x, (int, float)) or isinstance(x, bool)
           or not math.isfinite(x) or x < 0 for x in w) or sum(w) <= 0:
        w = [0.9 ** i for i in range(len(vals))]
    tot = sum(w)
    mu = sum(a * b for a, b in zip(w, vals)) / tot
    n = tot * tot / sum(a * a for a in w)
    # Player-specific dispersion: his own game values, shrunk toward the
    # market prior (a cached league aggregate when one is parked in sim_dist,
    # else the static NB_SHAPE table). A steady player prices tighter than a
    # volatile one in the same market.
    #
    # Minutes CV is NOT added on top of the fitted dispersion: phi_hat / the
    # sample variance are measured on per-game totals, which already swing
    # with the minutes he actually played, and minutes_cv is estimated from
    # that same usage spread -- adding cv^2 again double-counted it and
    # inflated predictive variance by ~1.5x in synthetic recovery. Instead
    # the minutes share is carved out of the fitted dispersion and put back:
    # intrinsic = max(fitted - cv^2, floor), total = intrinsic + cv^2. That
    # is a no-op when the fitted dispersion already covers the minutes
    # swing, and only widens the curve when his usage is more volatile than
    # his stat totals have been (role change, questionable tag), where the
    # floor keeps a minimum intrinsic rate dispersion. Mean uncertainty
    # (his average is estimated from n games) is still added on top; that
    # part really is not in the fitted dispersion. The light sim spends
    # this same total budget: its minutes multiplier is one of the shared
    # factors scaled into the phi/sd budget, not added to it.
    width = setting(sport, "width")
    phi0 = sim_dist.league_phi(sport, market)
    prior = nb_phi(market, sport) if phi0 is None else phi0
    fit = sim_dist.fitted_phi(vals, prior, weights=w)
    phi = fit["phi"]
    try:
        cv = float(minutes_cv or 0.0)
    except (TypeError, ValueError):
        cv = 0.0
    cv = min(abs(cv), 0.5) if math.isfinite(cv) else 0.0
    if is_continuous(market, sport):
        var = sum(a * (v - mu) ** 2 for a, v in zip(w, vals)) / tot
        if n > 1.5:
            var = var / (1 - 1 / n) * (1 + 1 / n)
        if cv > 0:
            mins_var = (cv * mu) ** 2
            intrinsic = max(var - mins_var, (0.10 * mu) ** 2)
            var = intrinsic + mins_var
        return mu, max(math.sqrt(var) * width, 1.0), phi
    if cv > 0:
        intrinsic = max(phi - cv ** 2, 0.10 * prior)
        phi = intrinsic + cv ** 2
    if mu > 0 and n > 0:
        phi = phi + (1 / mu + phi) / n
    return mu, None, phi * width ** 2


def dispersion_info(vals, market, sport=None, weights=None):
    """Provenance of the fitted phi for this player/market (see sim_dist).

    phi here is the fitted total dispersion (his per-game totals already
    include his minutes swing) before outcome_spread adds mean uncertainty
    and rebalances the minutes share; source/n say how much of it is his
    own log vs the market prior."""
    phi0 = sim_dist.league_phi(sport, market)
    fit = sim_dist.fitted_phi(vals, nb_phi(market, sport) if phi0 is None else phi0,
                              weights=weights)
    if phi0 is not None and fit["source"] != "prior":
        fit["source"] = "player+league"
    elif phi0 is not None:
        fit["source"] = "league"
    return fit


# A player's recent average runs ahead of his next game when it is high and behind when it is
# low (some of a hot or cold stretch is luck): his next game lands (share) of the way back
# toward the average rotation player's (level). Fitted Dec 19 2026 on each player's own
# earlier games against his next game (NBA 2025-26 and 2026-27 to Dec 17): Brier fell at
# every line in both seasons (NBA players averaging 18.7 points scored 18.0), and on the
# app's graded real NBA lines (Dec, 8,010 props) Points 0.2513 to 0.2506, Rebounds 0.2350 to
# 0.2342, Pts+Reb+Ast 0.2605 to 0.2599. Left out where the real lines disagreed: NBA assists
# and threes, and NHL points and assists (books post those on stars, whom the pull drags
# down); NHL shots on goal improved on the real lines too (0.2457 to 0.2449).
REGRESS_MEAN = {
    "NBA": {"Points": (0.05, 12.5), "Rebounds": (0.05, 4.8), "Pts+Reb+Ast": (0.05, 20.0),
            "Turnovers": (0.05, 1.4), "Steals": (0.1, 0.8), "Blocks": (0.1, 0.5)},
    "NHL": {"Shots on Goal": (0.08, 2.0)},
    # NFL (scripts/nfl_model_diag.py, nflverse 2022-26: fitted on 2022-24, judged on 2025 and
    # 2026). The projection ran 2.5-4.5% high overall and 6-7% high for the top third (a
    # 280-yard passing projection lands near 260). Brier improved in both held-out seasons:
    # Pass Yds +0.0034 / +0.0011, Completions +0.0045 / +0.0017, Pass TDs +0.0050 / +0.0022,
    # Rush Yds +0.0017 / +0.0016, Receptions +0.0015 / +0.0004. Receiving yards and rush+rec
    # yards were mixed across the two seasons and are left out.
    "NFL": {"Pass Yds": (0.29, 208.0), "Completions": (0.26, 18.9), "Pass TDs": (0.42, 1.4),
            "Rush Yds": (0.14, 43.3), "Receptions": (0.15, 2.9)},
}

BINOM_MARKETS = {("MLB", "Hits")}   # counted out of a handful of tries: see model_prob(trials=)


def _binom_tail(k, n, p):
    """P(X > k) for X ~ Binomial(n, p)."""
    if k < 0:
        return 1.0
    q, term, cdf = 1 - p, (1 - p) ** n, 0.0
    for i in range(0, min(k, n) + 1):
        if i:
            term *= (n - i + 1) / i * (p / q) if q > 0 else 0.0
        cdf += term
    return max(0.0, 1.0 - cdf)


def model_prob(vals, line, side, market, scale=1.0, sport=None, shape=None,
               weights=None, minutes_cv=0.0, trials=None):
    """Recency-weighted mean -> chance of the side. Returns (prob, projected mean).

    A whole-number line can push. A push is a refund, not a win for either side, so the
    chance is of winning given the bet doesn't push.
    shape: "normal" or "skew" to force a curve for a smooth stat; None uses the learned choice.
    trials: his usual tries per game (at-bats) for a stat counted out of them (BINOM_MARKETS).
    A batter's hits are a few at-bats each hit or not, so they spread less than a Poisson
    count: with 2025-26 Retrosheet games the Poisson said Over 0.5 hits 55-56% where 60-63%
    happened; a binomial over his at-bats said 61-62% (Brier 0.2403 to 0.2368 and 0.2400 to
    0.2384). His at-bats are split between the two whole numbers around his average."""
    vals = [v for v in vals or []
            if isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)]
    if not vals:
        return 0.5, 0.0
    mu, sd, phi = outcome_spread(vals, market, sport, weights=weights, minutes_cv=minutes_cv)
    try:
        line = float(line)
        scale = float(scale)
    except (TypeError, ValueError):
        return 0.5, mu
    if not math.isfinite(line) or side not in ("Over", "Under", "Yes", "No"):
        return 0.5, mu
    if not math.isfinite(scale) or scale <= 0:
        scale = 1.0  # a corrupt context scale must not flip/erase the projection
    rg = REGRESS_MEAN.get(sport, {}).get(market)
    if rg and mu > 0:
        scale *= 1 - min(1.0, rg[0] * setting(sport, "pull")) * (1 - rg[1] / mu)
    scale = max(0.05, min(3.0, scale))
    whole = line.is_integer()
    if is_continuous(market, sport):
        sd *= scale
        mu *= scale
        if shape is None:
            shape = "skew" if skew_in_use(market, sport) and skew_market(market, sport) else "normal"
        if shape == "skew" and market in SKEW_SHIFT:
            sh = SKEW_SHIFT[market] * scale
            cdf = lambda x: skew_cdf(x, mu, sd, sh)
        else:
            cdf = lambda x: normal_cdf(x, mu, sd)
        if whole:
            p_over = 1 - cdf(line + 0.5)
            p_under = cdf(line - 0.5)
        else:
            p_over = 1 - cdf(line)
            p_under = 1 - p_over
    elif (sport, market) in BINOM_MARKETS and isinstance(trials, (int, float)) and math.isfinite(trials) \
            and trials >= 2:
        mu = max(mu, 0.0) * scale
        n0 = int(math.floor(trials))
        a1 = trials - n0
        p = min(0.95, mu / trials)
        tail = lambda k: (1 - a1) * _binom_tail(k, n0, p) + a1 * _binom_tail(k, n0 + 1, p)
        if whole:
            p_over = tail(int(line))
            p_under = 1 - tail(int(line) - 1)
        else:
            p_over = tail(int(math.floor(line)))
            p_under = 1 - p_over
    else:
        mu = max(mu, 0.0) * scale
        cdf = lambda k: nb_cdf(k, mu, phi)
        if whole:
            p_over = 1 - cdf(int(line))
            p_under = cdf(int(line) - 1)
        else:
            p_over = 1 - cdf(int(math.floor(line)))
            p_under = 1 - p_over
    total = p_over + p_under
    p_over = p_over / total if total > 0 and math.isfinite(total) else 0.5
    if not math.isfinite(p_over):
        p_over = 0.5
    return (p_over if side in ("Over", "Yes") else 1 - p_over), mu


def hit(v, line, side):
    try:
        v, line = float(v), float(line)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(v) and math.isfinite(line)):
        return False
    over = v >= line if line.is_integer() else v > line
    return over if side in ("Over", "Yes") else not over


def hit_rate(vals, line, side):
    """Share of games the side won. Games that would have pushed on a whole-number line don't count."""
    try:
        line = float(line)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(line):
        return None
    graded = [v for v in vals or []
              if isinstance(v, numbers.Real) and not isinstance(v, bool)
              and math.isfinite(v) and v != line]
    return sum(hit(v, line, side) for v in graded) / len(graded) if graded else None


# ---------- defense vs position, against the league average ----------
BOX_RENAME = {"rebounds": "totalRebounds"}


def group_of(kind, pos):
    p = (pos or "").upper()
    if kind == "nba":
        return "C" if p == "C" else "F" if "F" in p else "G"
    if kind == "nhl":
        return "GK" if p == "G" else "D" if p == "D" else "F"
    if kind == "mlb":
        return "P" if p in ("P", "SP", "RP") else "B"
    return "ALL"


@cache(21600, max_entries=32, max_bytes=8*1024*1024)
def box_lines(espn_path, kind, eid):
    """[(team id, group, stats)] for every player in a finished game."""
    try:
        s, _ = get_obj(f"{ESPN}/{espn_path}/summary", event=eid)
    except Exception:
        return []
    out = {}
    for team in s.get("boxscore", {}).get("players", []):
        tid = str(team.get("team", {}).get("id", ""))
        for cat in team.get("statistics", []):
            keys = cat.get("keys") or cat.get("names") or []
            cname = (cat.get("name") or "").lower()
            for a in cat.get("athletes", []):
                if not a.get("stats"):
                    continue
                aid = str(a.get("athlete", {}).get("id", ""))
                if kind == "nhl":
                    grp = {"forwards": "F", "defenses": "D", "goalies": "GK"}.get(cname)
                    if not grp:
                        continue
                elif kind == "mlb":
                    grp = "P" if "pitch" in cname else "B"
                elif kind == "nba":
                    grp = group_of("nba", a.get("athlete", {}).get("position", {}).get("abbreviation", ""))
                else:
                    grp = "ALL"
                entry = out.setdefault((tid, aid + grp), (tid, grp, {}))
                for k, v in zip(keys, a["stats"]):
                    entry[2][BOX_RENAME.get(k, k)] = str(v).split("/")[0]
    rows = list(out.values())
    for _, _, st in rows:
        if kind == "nhl" and st.get("points") is None and "goals" in st and "assists" in st:
            st["points"] = str((to_num(st["goals"]) or 0) + (to_num(st["assists"]) or 0))
    return rows


def _group_minutes(kind, st):
    for k in ("minutes", "timeOnIcePerGame", "timeOnIce", "atBats"):
        v = to_num(st.get(k))
        if v:
            return v
    return None


def allowed(espn_path, kind, eid, defending, grp, market):
    """Allowed stat per game, pace-normalized by group minutes when present.

    Returns per-240-team-minutes (NBA) / per-180 skater-minutes (NHL) style
    rates scaled back to a typical game, so fast teams don't look leaky
    merely for playing more possessions/shifts.
    """
    totals, mins = {}, {}
    for tid, g, st in box_lines(espn_path, kind, eid):
        if g != grp or (defending and tid == defending):
            continue
        v = value(market, st)
        if v is not None:
            totals[tid] = totals.get(tid, 0) + v
            m = _group_minutes(kind, st)
            if m:
                mins[tid] = mins.get(tid, 0) + m
    typical = {"nba": 240.0, "nhl": 180.0}.get(kind)
    out = []
    for tid, v in totals.items():
        if typical and mins.get(tid):
            out.append(v * typical / mins[tid])
        else:
            out.append(v)
    return out


@cache(21600, max_entries=12, max_bytes=6*1024*1024)
def league_events(espn_path, kind):
    days = 14 if kind == "nfl" else 4
    now = datetime.now(LOCAL_TZ)
    done = []
    for d in range(1, days + 1):
        for e in core.espn_day(espn_path, (now - timedelta(days=d)).strftime("%Y%m%d")):
            if (e.get("status") or {}).get("type", {}).get("completed") or \
                    ((e.get("competitions") or [{}])[0].get("status") or {}).get("type", {}).get("completed"):
                done.append(e["id"])
    return done[:24]


# ---------- defense vs position from stored player game logs ----------
# props_player_game_logs (5-week backfill + rolling refresh) is the primary
# DvP source when it is fresh and position coverage is real: it replaces the
# opponent-last-6 vs 4-day-league ESPN estimate below, it is never added to
# it (that would double-count the same defense). Any gate failure falls
# back to the ESPN estimate unchanged.
DVP_LEAGUE = {"basketball/nba": "NBA", "hockey/nhl": "NHL", "football/nfl": "NFL",
              "basketball/mens-college-basketball": "NCAAB",
              "football/college-football": "NCAAF", "baseball/mlb": "MLB"}
DVP_WINDOW_DAYS = {"NBA": 35, "NHL": 35, "NFL": 42, "NCAAB": 21, "NCAAF": 42, "MLB": 35}
DVP_STALE_DAYS = {"nba": 10, "nhl": 10, "nfl": 21, "mlb": 10}
DVP_K = 6.0            # effective games of league average shrunk toward
DVP_MIN_COVERAGE = 0.80
# Positions we trust to map to a group. group_of() defaults blanks to G/F/B,
# which would silently misfile players, so blanks/unknowns count against
# coverage instead of being guessed. NFL group is ALL: position irrelevant.
DVP_POSITIONS = {
    "nba": {"PG", "SG", "G", "SF", "PF", "F", "C", "G-F", "F-G", "F-C", "C-F"},
    "nhl": {"C", "LW", "RW", "F", "D", "G"},
    "mlb": {"P", "SP", "RP", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "OF", "DH", "IF"},
}


def _dvp_group(kind, pos):
    pos = (pos or "").strip().upper()
    if kind == "nfl":
        return "ALL"
    if pos not in DVP_POSITIONS.get(kind, set()):
        return None
    return group_of(kind, pos)


def dvp_from_logs(rows, kind, grp, market, now=None, pos_map=None):
    """Pure DvP table from props_player_game_logs rows, or None.

    Returns {"teams": {defending_id: {...factor/allowed/games...}},
             "baseline": league allowed/game, "coverage": float,
             "teams_n": int, "games_n": int, "newest": iso}
    Gates: position coverage, freshness, enough teams/games. Recency
    half-life 21 days; per-game allowed pace-normalized like allowed().
    """
    now = now or datetime.now(timezone.utc)
    per_game = {}   # (defending, event) -> [allowed, group_minutes, date]
    dated = []
    eligible = covered = 0
    if now is not None and getattr(now, "tzinfo", None) is None:
        now = now.replace(tzinfo=timezone.utc)
    for r in rows or []:
        # played can arrive as the string "false" from a stored row;
        # `is False` let a did-not-play ghost row into the table.
        if not isinstance(r, dict) or r.get("played") is False \
                or str(r.get("played")).strip().lower() in ("false", "0", "no"):
            continue
        stats = dict(r.get("stats") or {}) if isinstance(r.get("stats"), dict) else {}
        for k, v in list(stats.items()):
            stats[BOX_RENAME.get(k, k)] = v
        if kind == "nhl" and stats.get("points") is None and "goals" in stats and "assists" in stats:
            stats["points"] = str((to_num(stats["goals"]) or 0) + (to_num(stats["assists"]) or 0))
        v = value(market, stats)
        if v is None or v < 0:
            continue
        eligible += 1
        g = _dvp_group(kind, r.get("position"))
        if g is None and kind == "nhl" and pos_map:
            # Stored NHL logs may lack positions; Justin's uploaded NHL
            # leaders CSV has Pos for every stat row -- use it as fallback
            # only (never override a stored position).
            # Stored keys may predate the accent-folding pkey; the stored
            # name re-keys correctly, so try it before giving up coverage.
            g = _dvp_group(kind, pos_map.get(r.get("player_key"))
                           or pos_map.get(pkey(r.get("player_name") or "")))
        if g is None:
            continue
        covered += 1
        if g != grp:
            continue
        defending = str(r.get("opponent_id") or "")
        eid = str(r.get("espn_event_id") or "")
        if not defending or not eid:
            continue
        try:
            gd = datetime.fromisoformat(str(r.get("game_date") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if gd.tzinfo is None:
            gd = gd.replace(tzinfo=timezone.utc)
        if gd > now + timedelta(days=1):
            # Future-dated logs are not history: they must not count
            # toward coverage or defeat the freshness gate below
            # (newest in the future made (now - newest).days negative).
            # One day of grace for date-only stamps in another zone.
            eligible -= 1
            covered -= 1
            continue
        dated.append(gd)
        entry = per_game.setdefault((defending, eid), [0.0, 0.0, gd])
        entry[0] += v
        m = _group_minutes(kind, stats)
        if m:
            entry[1] += m
    if not eligible or not per_game or not dated:
        return None
    coverage = covered / eligible
    newest = max(dated)
    if coverage < DVP_MIN_COVERAGE:
        return None
    if (now - newest).days > DVP_STALE_DAYS.get(kind, 10):
        return None
    typical = {"nba": 240.0, "nhl": 180.0}.get(kind)
    by_team = {}
    for (defending, _eid), (allowed_v, mins, gd) in per_game.items():
        val = allowed_v * typical / mins if typical and mins else allowed_v
        age = max(0.0, (now - gd).total_seconds() / 86400.0)
        w = 0.5 ** (age / 21.0)
        by_team.setdefault(defending, []).append((val, w))
    teams = {t: xs for t, xs in by_team.items() if len(xs) >= 3}
    games_n = sum(len(xs) for xs in by_team.values())
    if len(teams) < 10 or games_n < 30:
        return None
    base_w = sum(w for xs in by_team.values() for _v, w in xs)
    baseline = sum(v * w for xs in by_team.values() for v, w in xs) / base_w if base_w else 0
    if not baseline:
        return None
    out = {}
    for t, xs in by_team.items():
        eff = sum(w for _v, w in xs)
        allowed_avg = sum(v * w for v, w in xs) / eff if eff else baseline
        raw = allowed_avg / baseline
        factor = 1.0 + (raw - 1.0) * eff / (eff + DVP_K)
        out[t] = {"factor": max(0.6, min(1.5, factor)), "raw_factor": raw,
                  "allowed": allowed_avg, "baseline": baseline,
                  "games": len(xs), "eff_games": round(eff, 2)}
    ranked = sorted((t for t in out if out[t]["games"] >= 3),
                    key=lambda t: out[t]["allowed"])
    for i, t in enumerate(ranked):
        out[t]["rank"] = i + 1
        out[t]["of"] = len(ranked)
        out[t]["rank_of"] = len(ranked)
        out[t]["percentile"] = (i + 1) / len(ranked)
    return {"teams": out, "baseline": baseline, "coverage": round(coverage, 3),
            "teams_n": len(teams), "games_n": games_n,
            "newest": newest.isoformat(), "source": "logs"}


_DVP_ROWS = {}
_DVP_ROWS_LOCK = _threading.Lock()


_DVP_FETCH = {}   # league -> lock, so only one thread downloads a league at a time


def _dvp_rows(league):
    """_dvp_load, one download per league at a time. A board's players are priced side by side, and
    before Dec 29 2026 each thread that found nothing saved fetched its own copy of the league."""
    with _DVP_ROWS_LOCK:
        lock = _DVP_FETCH.setdefault(league, _threading.Lock())
    with lock:
        return _dvp_load(league)


def _dvp_load(league):
    """League game-log rows fetched ONCE per league (6h), shared by every
    (group, market) DvP table. Before, each combo re-downloaded up to 60k
    rows. Stable order (date, event, player) so paging can't shuffle rows
    between pages and tables are reproducible."""
    if not core.SB_ON:
        return None
    # Own memo, not core.cache: cache deep-copies on every hit, and
    # deep-copying 60k rows per (group, market) combo would eat the win.
    # Rows are read-only downstream (dvp_from_logs copies stats).
    with _DVP_ROWS_LOCK:
        hit = _DVP_ROWS.get(league)
        if hit and _time_mod.time() - hit[0] < 21600:
            _DVP_ROWS[league] = _DVP_ROWS.pop(league)  # LRU touch
            return hit[1]
        for k in [k for k, v in _DVP_ROWS.items()
                  if _time_mod.time() - v[0] >= 21600]:
            _DVP_ROWS.pop(k, None)
    days = DVP_WINDOW_DAYS.get(league, 35)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        rows = core._paged("props_player_game_logs", {
            "select": "espn_event_id,game_date,position,opponent_id,played,stats,player_name,player_key",
            "league": f"eq.{league}", "game_date": f"gte.{since}",
            "played": "eq.true",
            "order": "game_date.desc,espn_event_id.asc,player_key.asc"}, cap=30000)
    except Exception:
        return None
    with _DVP_ROWS_LOCK:
        _DVP_ROWS.pop(league, None)
        _DVP_ROWS[league] = (_time_mod.time(), rows)
        # Up to 60k rows per league: keeping all six resident OOM'd the
        # app. Two leagues covers a slate + its DvP tables; a third
        # league simply re-fetches (free DB read, no odds credits).
        while len(_DVP_ROWS) > 1:
            _DVP_ROWS.pop(next(iter(_DVP_ROWS)))
    return rows


@cache(21600, max_entries=16, max_bytes=4*1024*1024)
def _dvp_table(espn_path, kind, grp, market):
    league = DVP_LEAGUE.get(espn_path)
    if not league or not core.SB_ON:
        return None
    rows = _dvp_rows(league)
    if rows is None:
        return None
    pos_map = None
    if kind == "nhl":
        try:
            import league_priors
            pos_map = league_priors.nhl_position_map()
        except Exception:
            pos_map = None
    # Populate league dispersion prior from same rows (no extra query).
    try:
        import sim_dist
        vals=[{"player":r.get("player_key"),"value":value(market,dict(r.get("stats") or {}))}
              for r in rows]
        agg=sim_dist.league_phi_from_logs([v for v in vals if v["value"] is not None])
        if agg: sim_dist.set_league_phi(league, market, agg["phi"], agg["games"])
    except Exception:
        pass
    return dvp_from_logs(rows, kind, grp, market, pos_map=pos_map)


@cache(21600, max_entries=256, max_bytes=4*1024*1024)
def defense_factor(espn_path, kind, opp_id, grp, market):
    if opp_id:
        tbl = _dvp_table(espn_path, kind, grp, market)
        team = (tbl or {}).get("teams", {}).get(str(opp_id))
        if team and team["games"] >= 4:
            return {**team, "source": "logs", "coverage": tbl["coverage"],
                    "league_teams": tbl["teams_n"], "league_games": tbl["games_n"]}
    games = [g["id"] for g in core.team_games(espn_path, opp_id)][:6] if opp_id else []
    lg = league_events(espn_path, kind)
    if not games or not lg:
        return None
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda e: box_lines(espn_path, kind, e), set(games + lg)))
    a = [v for e in games for v in allowed(espn_path, kind, e, str(opp_id), grp, market)]
    b = [v for e in lg for v in allowed(espn_path, kind, e, None, grp, market)]
    if len(a) < 3 or len(b) < 6 or not sum(b):
        return None
    aa, bb = sum(a) / len(a), sum(b) / len(b)
    rank, n_teams = _defense_rank(espn_path, kind, str(opp_id), grp, market, lg)
    raw = aa / bb if bb else 1.0
    # Shrink by games observed (OPP_ADJ_K games of league average).
    factor = 1.0 + (raw - 1.0) * len(a) / (len(a) + OPP_ADJ_K)
    return {"factor": max(0.6, min(1.5, factor)), "raw_factor": raw, "allowed": aa,
            "baseline": bb, "games": len(a), "rank": rank, "of": n_teams,
            "rank_of": n_teams,
            "percentile": (rank / n_teams if rank and n_teams else None)}


def _game_allowed(espn_path, kind, eid, grp, market):
    """{defending team id: stat that team allowed to this position group}."""
    produced = {}
    for tid, g, st in box_lines(espn_path, kind, eid):
        if g != grp:
            continue
        v = value(market, st)
        if v is not None:
            produced[tid] = produced.get(tid, 0) + v
    if len(produced) != 2:
        return {}
    (a, av), (b, bv) = produced.items()
    return {a: bv, b: av}


@cache(21600, max_entries=16, max_bytes=4*1024*1024)
def league_allowed(espn_path, kind, grp, market):
    """{team id: how much that defense allows to this position group vs the league average},
    from the same recent league games the defense check reads. A team seen in one or two games
    is pulled most of the way back to average."""
    tbl = _dvp_table(espn_path, kind, grp, market)
    if tbl and tbl["teams"]:
        return {t: max(0.75, min(1.3, x["factor"])) for t, x in tbl["teams"].items()
                if x.get("games", 0) >= 3 and isinstance(x.get("factor"), (int, float))
                and math.isfinite(x["factor"])}
    per = {}
    for eid in league_events(espn_path, kind) or []:
        for tid, a in _game_allowed(espn_path, kind, eid, grp, market).items():
            per.setdefault(tid, []).append(a)
    allv = [x for v in per.values() for x in v]
    if len(per) < 6 or not allv or not sum(allv):
        return {}
    base = sum(allv) / len(allv)
    return {t: max(0.75, min(1.3, 1 + (sum(v) / len(v) / base - 1) * len(v) / (len(v) + OPP_ADJ_K)))
            for t, v in per.items()}


OPP_ADJ_K = 3  # games' worth of league average each team's number is pulled toward
# How much of a defense-vs-position factor reaches his next game (scripts/dvp_slope.py: actual
# = base x (1 + b x (factor - 1)), fitted separately on older and newer seasons). The model
# applied b = 0.6 everywhere. NBA 2023-27 (192,301 player-game-stats), season-to-date factor:
# points 0.30 / 0.20, threes 0.25 / 0.20, rebounds 0.16 / 0.31, assists 0.48 / 0.30; a factor
# from only the last 6 games carried 0.07-0.21. NFL 2022-26: pass yards 0.54 / 0.34, receiving
# yards 0.47 / 0.34, receptions 0.41 / 0.50, rush yards 0.64 / 0.36.
DEF_SLOPE = {"NBA": {"Assists": 0.40, "*": 0.28}, "NFL": {"*": 0.45}}
DEF_SLOPE_SHORT = {"NBA": 0.12}     # factor built from the opponent's last few games only


def defense_slope(sport, market, source=None):
    if source != "logs" and sport in DEF_SLOPE_SHORT:
        return DEF_SLOPE_SHORT[sport]
    by = DEF_SLOPE.get(sport)
    return by.get(market, by["*"]) if by else 0.6


def _defense_rank(espn_path, kind, opp_id, grp, market, league_ids):
    """1 = stingiest. None when there aren't enough teams to rank."""
    per = {}
    for eid in league_ids or []:
        for tid, allowed in _game_allowed(espn_path, kind, eid, grp, market).items():
            per.setdefault(tid, []).append(allowed)
    allv = [x for v in per.values() for x in v]
    base = sum(allv) / len(allv) if allv else 0
    avgs = {t: (sum(v) + OPP_ADJ_K * base) / (len(v) + OPP_ADJ_K)
            for t, v in per.items() if len(v) >= 2}
    if opp_id not in avgs or len(avgs) < 8:
        return None, len(avgs)
    opp = avgs[opp_id]
    rank = 1 + sum(1 for v in avgs.values() if v < opp - 1e-9)
    return rank, len(avgs)


# ---------- role, starters, lineups ----------
@cache(43200, max_entries=2, max_bytes=10*1024*1024)
def nfl_snaps():
    now = datetime.now(timezone.utc)
    season = now.year if now.month >= 8 else now.year - 1
    out = {}
    try:
        r = requests.get("https://github.com/nflverse/nflverse-data/releases/download/snap_counts/"
                         f"snap_counts_{season}.csv", timeout=30)
        for row in csv.DictReader(io.StringIO(r.text)):
            if row.get("game_type") not in ("REG", "POST"):
                continue
            pct = to_num(row.get("offense_pct"))
            if pct is None or row.get("offense_snaps") in ("", "0", None):
                continue
            wk = int(row.get("week") or 0) + (30 if row.get("game_type") == "POST" else 0)
            out.setdefault(pkey(row["player"]), []).append((wk, pct))
        for v in out.values():
            v.sort(reverse=True)
    except Exception:
        return {}
    return out


def role_check(kind, name, pos, games):
    if kind == "nfl":
        snaps = nfl_snaps().get(pkey(name))
        if not snaps or len(snaps) < 4:
            return None
        usage, unit, label = [p * 100 for _, p in snaps[:12]], "% snaps", "Snap share"
    else:
        if kind == "nhl" and pos == "G":
            return None
        stat, unit = USAGE_STAT[kind]
        if kind == "mlb" and pos in ("P", "SP", "RP"):
            stat, unit = "battersFaced", "BF"
        usage = [g["nums"].get(stat) for g in games[:15] if g["nums"].get(stat) is not None]
        label = {"nba": "Minutes trend", "nhl": "Ice time trend", "mlb": "Playing time"}[kind]
    if len(usage) < 4:
        return None
    recent, base = sum(usage[:3]) / 3, sum(usage) / len(usage)
    if base <= 0:
        return None
    ratio = recent / base
    change = (ratio - 1) * 100
    trend = "steady role" if abs(change) < 6 else ("role growing" if change > 0 else "role shrinking")
    return {"label": label, "scale": max(0.6, min(1.5, 1 + 0.7 * (ratio - 1))), "weight": 0.15,
            "n": len(usage), "detail": f"Last 3: {recent:.1f} {unit} vs {base:.1f} avg ({change:+.0f}%) — {trend}"}


def weather_check(kind, market, w):
    if kind not in ("nfl", "mlb") or not w:
        return None
    wind, temp = w["wind_mph"], w["temp_f"]
    gust = w.get("gust_mph") or w.get("gust") or wind
    eff_wind = max(wind, 0.7 * gust)
    rain_pct = float(w.get("rain_pct") or 0)
    scale = 1.0
    if kind == "nfl":
        dent = (min(0.15, 0.01 * max(0, eff_wind - 10))
                + 0.05 * min(1.0, rain_pct / 100.0)
                + 0.03 * min(1.0, max(0.0, (32 - temp) / 20.0)))
        scale = 1 - dent if market in PASS_GAME else 1 + dent * 0.5 if market in RUSH_GAME else 1.0
    elif market in ("Hits", "Total Bases"):
        scale = max(0.85, min(1.12, 1 + 0.003 * (temp - 70)))
    desc = f"{temp}°F, wind {wind} mph (gusts {gust}), rain {w.get('rain_pct') or 0}%"
    if abs(scale - 1) < 0.01:
        return {"label": "Weather", "scale": None, "detail": f"{desc} — no real impact"}
    return {"label": "Weather", "scale": scale, "weight": 0.12,
            "detail": f"{desc} → {(scale - 1) * 100:+.0f}% to projection"}


def starter_check(kind, espn_path, name, pos, market, opp_starter, my_starter, games):
    """NHL: opposing goalie's save % (for goals/points/assists). MLB: hitter vs probable pitcher.
    Goalies/pitchers themselves: are they the confirmed starter?"""
    word = "goalie" if kind == "nhl" else "pitcher"
    if (kind == "nhl" and pos == "G") or (kind == "mlb" and pos in ("P", "SP", "RP")):
        if not my_starter:
            return {"label": f"Starting {word}", "scale": None, "detail": "Starter not announced yet"}
        if pkey(my_starter["name"]) == pkey(name):
            return {"label": f"Starting {word}", "scale": None, "detail": "Confirmed as the probable starter"}
        return {"label": f"Starting {word}", "scale": None, "risk": True,
                "detail": f"{my_starter['name']} is listed to start instead"}
    if not opp_starter:
        return {"label": f"Opposing {word}", "scale": None, "detail": "Probable starter not announced yet"}
    if kind == "nhl":
        if market not in ("Goals", "Points", "Assists", "PP Points"):
            return {"label": f"vs {opp_starter['name']}", "scale": None,
                    "detail": "Probable opposing goalie (shots aren't affected by goalie quality)"}
        glog = season_log(espn_path, opp_starter["id"])[:10] if opp_starter.get("id") else []
        sa = sum(g["nums"].get("shotsAgainst") or 0 for g in glog)
        sv = sum(g["nums"].get("saves") or 0 for g in glog)
        if sa < 50:
            return None
        pct = sv / sa
        return {"label": f"vs {opp_starter['name']}", "scale": max(0.75, min(1.3, 1 + 0.6 * ((1 - pct) / 0.1 - 1))),
                "weight": 0.12, "detail": f"Probable goalie saving {pct:.3f} over last 10 (league ≈ .900)"}
    if kind == "mlb":
        try:
            ids = []
            for nm in (name, opp_starter["name"]):
                d, _ = get("https://statsapi.mlb.com/api/v1/people/search", names=nm)
                ids.append((d.get("people") or [{}])[0].get("id"))
            if not all(ids):
                return None
            d, _ = get(f"https://statsapi.mlb.com/api/v1/people/{ids[0]}/stats", stats="vsPlayer",
                       opposingPlayerId=ids[1], group="hitting")
        except Exception:
            return None
        tot = {}
        for st in d.get("stats", []):
            if "total" not in (st.get("type", {}).get("displayName", "") or "").lower() and len(d.get("stats", [])) > 1:
                continue
            for sp in st.get("splits", []):
                for k in ("atBats", "hits", "totalBases", "homeRuns", "strikeOuts"):
                    tot[k] = tot.get(k, 0) + float(sp.get("stat", {}).get(k, 0) or 0)
        ab = tot.get("atBats", 0)
        line = f"{int(tot.get('hits', 0))}-for-{int(ab)}, {int(tot.get('homeRuns', 0))} HR career"
        if ab < 5 or market not in ("Hits", "Total Bases"):
            return {"label": f"vs {opp_starter['name']}", "scale": None, "detail": line}
        key = "hits" if market == "Hits" else "totalBases"
        my_ab = sum(g["nums"].get("atBats") or 0 for g in games[:60])
        my_v = sum(value(market, g["stats"]) or 0 for g in games[:60])
        if my_ab <= 0 or my_v <= 0:
            return None
        ratio = (tot.get(key, 0) / ab) / (my_v / my_ab)
        trust = ab / (ab + 40)
        scale = max(0.7, min(1.4, 1 + trust * (ratio - 1)))
        return {"label": f"vs {opp_starter['name']} (BvP)", "scale": scale, "weight": 0.12,
                "detail": f"{line} → {(scale - 1) * 100:+.0f}% to projection"}
    return None


@cache(300, max_entries=32, max_bytes=4*1024*1024)
def nba_starters(espn_path, eid):
    """{player key: starter?} once ESPN posts tonight's box score (about 30 min before tip)."""
    try:
        s, _ = get_obj(f"{ESPN}/{espn_path}/summary", event=eid)
    except Exception:
        return {}
    out = {}
    for team in s.get("boxscore", {}).get("players", []):
        for cat in team.get("statistics", []):
            for a in cat.get("athletes", []):
                out[pkey(a.get("athlete", {}).get("displayName", ""))] = bool(a.get("starter"))
    return out


# ---------- usage data: NHL power play / lines, NFL target share ----------
@cache(21600, max_entries=32, max_bytes=6*1024*1024)
def nhl_usage(espn_path, team_id):
    """Each skater's average power-play and even-strength ice time over the team's last 5 games,
    with his rank on the team: {player key: {pp, es, pp_rank, es_rank, grp}}."""
    games = [g["id"] for g in core.team_games(espn_path, team_id)][:5]
    per = {}
    for eid in games:
        try:
            s, _ = get_obj(f"{ESPN}/{espn_path}/summary", event=eid)
        except Exception:
            continue
        for team in s.get("boxscore", {}).get("players", []):
            if str(team.get("team", {}).get("id")) != str(team_id):
                continue
            for cat in team.get("statistics", []):
                grp = {"forwards": "F", "defenses": "D"}.get((cat.get("name") or "").lower())
                if not grp:
                    continue
                keys = cat.get("keys") or []
                for a in cat.get("athletes", []):
                    st = dict(zip(keys, a.get("stats", [])))
                    name = pkey(a.get("athlete", {}).get("displayName", ""))
                    p = per.setdefault(name, {"grp": grp, "pp": [], "es": []})
                    for k, dst in (("powerPlayTimeOnIce", "pp"), ("evenStrengthTimeOnIce", "es")):
                        v = to_num(st.get(k))
                        if v is not None:
                            p[dst].append(v)
    out = {k: {"grp": v["grp"], "pp": sum(v["pp"]) / len(v["pp"]) if v["pp"] else 0.0,
               "es": sum(v["es"]) / len(v["es"]) if v["es"] else 0.0} for k, v in per.items() if v["es"]}
    for key in ("pp", "es"):
        for grp in ("F", "D"):
            ranked = sorted((k for k in out if out[k]["grp"] == grp), key=lambda k: -out[k][key])
            for i, k in enumerate(ranked):
                out[k][f"{key}_rank"] = i + 1
    pp_all = sorted(out, key=lambda k: -out[k]["pp"])
    for i, k in enumerate(pp_all):
        out[k]["pp_unit"] = 1 if i < 5 and out[k]["pp"] >= 1.0 else 2 if i < 10 and out[k]["pp"] >= 0.5 else 0
    return out


@cache(43200, max_entries=2, max_bytes=10*1024*1024)
def nfl_usage():
    """nflverse weekly player stats: {player key: [(week, target share, air-yards share, targets,
    air yards)], newest first}."""
    now = datetime.now(timezone.utc)
    season = now.year if now.month >= 8 else now.year - 1
    urls = [f"https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{season}.csv",
            f"https://github.com/nflverse/nflverse-data/releases/download/player_stats/player_stats_{season}.csv"]
    out = {}
    for url in urls:
        try:
            r = requests.get(url, timeout=40)
            if r.status_code != 200 or not r.text.startswith(("player", "season", '"')):
                continue
            for row in csv.DictReader(io.StringIO(r.text)):
                if row.get("season_type") not in ("REG", "POST", None):
                    continue
                ts_ = to_num(row.get("target_share"))
                if ts_ is None:
                    continue
                name = row.get("player_display_name") or row.get("player_name") or ""
                wk = int(to_num(row.get("week")) or 0) + (30 if row.get("season_type") == "POST" else 0)
                out.setdefault(pkey(name), []).append(
                    (wk, ts_, to_num(row.get("air_yards_share")) or 0.0, to_num(row.get("targets")) or 0.0,
                     to_num(row.get("receiving_air_yards")) or 0.0))
            if out:
                break
        except Exception:
            continue
    for v in out.values():
        v.sort(reverse=True)
    return out


def absence(games, team_games_):
    """(team games he missed most recently, games played since that absence, games before it).
    Uses ESPN game ids, so it only counts games his team actually played."""
    played = {g["id"] for g in games}
    ids = [g["id"] for g in team_games_ if g.get("id")]
    lead = 0
    for gid in ids:
        if gid in played:
            break
        lead += 1
    if lead:
        return lead, 0
    # Back recently? Find a 3+ game gap inside the last 10 team games.
    since, gap = 0, 0
    for i, gid in enumerate(ids):
        if gid in played:
            if gap >= 3:
                return gap, since
            if gap == 0:
                since += 1
            else:
                return 0, 0
        else:
            gap += 1
    return (gap, since) if gap >= 3 else (0, 0)


# ---------- one prop ----------
def fresh_mean(rows, weights=None):
    """(recency-weighted mean with older games at OLD_GAME_W, how many were older, why), or None
    when there are fewer than 3 older games or fewer than 3 current ones. rows: (game, value),
    newest first. Older means before an off-season gap, or for a team other than his newest."""
    if len(rows) < 6:
        return None
    now_team = rows[0][0].get("team_id") or ""
    old, season_cut, traded = [], False, False
    prev = None
    for g, _ in rows:
        try:
            d = datetime.fromisoformat(str(g.get("date", "")).replace("Z", "+00:00"))
        except ValueError:
            d = None
        if prev and d and (prev - d).days >= SEASON_GAP_DAYS:
            season_cut = True
        if d:
            prev = d
        moved = bool(now_team and g.get("team_id") and g["team_id"] != now_team)
        traded |= moved
        old.append(season_cut or moved)
    n_old = sum(old)
    if n_old < 3 or len(rows) - n_old < 3:
        return None
    base = list(weights) if weights and len(weights) >= len(rows) else [0.9 ** i for i in range(len(rows))]
    w = [base[i] * (OLD_GAME_W if o else 1.0) for i, o in enumerate(old)]
    mu_f = sum(a * v for a, (_, v) in zip(w, rows)) / sum(w)
    why = "from last season or another team" if season_cut and traded else \
        "from another team" if traded else "from last season"
    return mu_f, n_old, why


_LEAGUE_PRIORS = {}


def _uploaded_prior(sport):
    if sport not in _LEAGUE_PRIORS:
        if sport == "NBA":
            import nba_prior
            _LEAGUE_PRIORS[sport] = nba_prior.load_prior()
        else:
            import league_priors
            loader = league_priors.load_nhl if sport == "NHL" else league_priors.load_nfl
            _LEAGUE_PRIORS[sport] = loader()[0]
    return _LEAGUE_PRIORS[sport]


# Thin-log thresholds: current-season games below which an uploaded prior
# may blend (and only with no prior-season games already in the ESPN log,
# else it double-counts). NFL season is short, so the bar is lower; NFL
# prior covers rush/rec only (upload had no passing stats).
PRIOR_THIN = {"NBA": 10, "NHL": 10, "NFL": 6}
PRIOR_LABEL = {"NBA": "2025 prior", "NHL": "2025 NHL prior",
               "NFL": "2026 depth-chart prior"}


def league_prior_mu(sport, name, market, mu, current_games, has_prior_season, game_time=None):
    """Narrow uploaded-prior hook: (blended_mu, detail) or (mu, None)."""
    if sport not in PRIOR_THIN or has_prior_season or not mu:
        return mu, None
    if not (0 < current_games < PRIOR_THIN[sport]):
        return mu, None
    try:
        if sport == "NBA":
            import nba_prior as mod
        else:
            import league_priors as mod
        prior = _uploaded_prior(sport).get(pkey(name))
        if not prior or market not in prior["per_game"]:
            return mu, None
        prior_games = prior["games"]
        if sport == "NFL":
            # The NFL upload is a same-season snapshot (through 2026-12-15),
            # not a prior season: its totals include games already in the
            # ESPN log. Never apply before the snapshot (leakage), and cap
            # its strength so it cannot double-count at full weight.
            snap = datetime(2026, 12, 15, tzinfo=timezone.utc)
            gt = game_time
            if isinstance(gt, str):
                try:
                    gt = datetime.fromisoformat(gt.replace("Z", "+00:00"))
                except ValueError:
                    gt = None
            if gt is None or gt < snap:
                return mu, None
            prior_games = min(prior_games, 4)
        blended = mod.blend(prior["per_game"][market], mu,
                            prior_games, current_games)
        if blended is None or blended <= 0 or abs(blended - mu) < 1e-9:
            return mu, None
        w = mod.prior_weight(prior_games, current_games)
        return blended, (f"Thin log ({current_games} games, no prior season in ESPN log): "
                         f"{PRIOR_LABEL[sport]} {prior['per_game'][market]:.1f}/gm over "
                         f"{prior['games']} games blended at {w:.0%} -> mu {mu:.1f} to {blended:.1f}")
    except Exception:
        return mu, None


def nba_prior_mu(sport, name, market, mu, current_games, has_prior_season):
    return league_prior_mu(sport, name, market, mu, current_games, has_prior_season)


def nfl_depth_note(name, game_time=None):
    """Dated depth/status context from the uploaded snapshot, or None.
    Informational only: never moves the projection and never overrides
    live ESPN injury status. Suppressed once the snapshot is >21 days old
    relative to the game (stale depth charts mislead)."""
    try:
        import league_priors
        prior = _uploaded_prior("NFL").get(pkey(name))
        if not prior:
            return None
        t = prior["totals"]
        snap = datetime.fromisoformat(league_priors.SNAPSHOT_DATE).replace(tzinfo=timezone.utc)
        when = datetime.now(timezone.utc)
        if game_time:
            try:
                when = datetime.fromisoformat(str(game_time).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        if (when - snap).days > 21 or (when - snap).days < -7:
            return None
        bits = []
        if prior["position"]:
            bits.append(prior["position"] + (f" #{int(t['depth_rank'])}" if t.get("depth_rank") else ""))
        if t.get("status"):
            bits.append(t["status"])
        if t.get("injury"):
            bits.append(f"injury: {t['injury']}" + (f" ({t['return_date']})" if t.get("return_date") else ""))
        if not bits:
            return None
        return (f"Depth snapshot {league_priors.SNAPSHOT_DATE}: " + ", ".join(bits)
                + " (context only; live status wins)")
    except Exception:
        return None


# NOTE (Dec 19 2026 backtest, scripts/vacancy_backtest.py): measuring each
# teammate's with/without effect player by player (shrunk log ratio, tau
# 0.15) predicted WORSE than no adjustment on every NBA stat in both held-out
# seasons -- too few games apart, mostly noise. It is no longer used for
# pricing. The usage-vacancy model below replaced it.

# ---------- teammates out: usage vacancy (NBA) ----------
# A missing player's recent production is shared out across the teammates who
# play: his scale = 1 + a * s / (1 - s), s = (absent players' recent average of
# the stat) / (a team's average total of it). a was fitted on 2023-24 and
# 2024-25 box scores and judged on 2025-26 and 2026-27 to date (155,947
# player-games with a regular out); against no adjustment the mean squared error
# fell on every stat in both held-out seasons, about 2-3x what the old flat
# +2% per teammate gained (points: +0.91 / +0.63 vs flat +0.44 / +0.31).
# Each absent player is weighted by how recently he was playing (see vacancy()).
VACANCY_A = {"Points": 0.25, "Rebounds": 0.20, "Assists": 0.30, "3PM": 0.15, "Pts+Reb+Ast": 0.25,
             "Pts+Reb": 0.25, "Pts+Ast": 0.25, "Reb+Ast": 0.25}   # last three: same fit family, not separately tested
NBA_TEAM_TOTAL = {"Points": 114.0, "Rebounds": 44.0, "Assists": 26.5, "3PM": 13.0, "Pts+Reb+Ast": 184.5,
                  "Pts+Reb": 158.0, "Pts+Ast": 140.5, "Reb+Ast": 70.5}
VACANCY_MAX_SHARE = 0.6
VACANCY_WINDOW = 20


# NFL (scripts/nfl_vacancy_backtest.py, nflverse 2022-26, fit 2022-24, judged 2025-26):
# a runner out hands his teammates carries (rush yards: +27.6 [+9.4, +48.7] squared error
# against a level-only baseline, a = 0.30). Pass-catchers: no reliable gain, and the old
# flat +2% per teammate (always at its +6% cap on an NFL injury report) made receptions
# and receiving yards worse, so they get no bump. Quarterbacks throw for LESS when their
# receivers are out (passing yards 0.89 / 0.84 of normal with 30%+ of receiving yards
# missing, both periods), so QB_LOST trims the passing markets instead of raising them.
# NHL (scripts/nhl_vacancy_backtest.py, 2023-27): the flat bump made shots worse
# (-0.0044 [-0.0067, -0.0018]) and a vacancy bump was not distinguishable from nothing,
# so NHL skaters get no teammates-out bump.
NFL_VACANCY_A = {"Rush Yds": 0.30}
NFL_TEAM_TOTAL = {"Rush Yds": 115.0, "Rec Yds": 228.0}
QB_MARKETS = {"Pass Yds", "Completions", "Pass TDs"}
QB_LOST_FROM, QB_LOST_SLOPE, QB_LOST_FLOOR = 0.15, 0.35, 0.88
NO_FLAT_BUMP = {"NFL", "NHL"}      # sports where the flat +2% per teammate out was tested and hurt
RETURN_A = 0.40                    # NBA, a teammate's first game back (scripts/returning_backtest.py)


def _lost_share(market, mate_named, value_fn, my_game_ids, total, window, min_games, missed=False):
    """(share, [(name, avg, weight)]): absent (or, missed=True, returning) teammates'
    recent average of the stat over a team's total, each weighted by the share of this
    player's last `window` games he played in (missed=True: did NOT play in)."""
    mine = [g for g in (my_game_ids or [])][:window]
    lost, who = 0.0, []
    for name, ml in mate_named or ():
        vals = []
        for g in (ml or [])[:window]:
            try:
                v = value_fn(market, g.get("stats") or {})
            except Exception:
                v = None
            if v is not None:
                vals.append(float(v))
        if len(vals) < min_games:
            continue
        w = 0.0 if missed else 1.0
        if mine:
            played = {g.get("id") for g in (ml or []) if isinstance(g, dict)}
            w = sum(1 for gid in mine if (gid in played) != missed) / len(mine)
        avg = sum(vals) / len(vals)
        lost += avg * w
        who.append((name, avg, w))
    return min(VACANCY_MAX_SHARE, lost / total), who


def vacancy(market, mate_named, value_fn, my_game_ids=None, recent=20, sport="NBA"):
    """(scale, share, [(name, avg, weight)]) for teammates out, or None.

    Each absent teammate counts for the share of this player's last games
    (NBA 20, NFL 8) that he PLAYED in (my_game_ids, newest first). A
    teammate out for the whole stretch counts for nothing: the player's own
    recent numbers already are life without him. Without this, on everyone an
    injury report lists (scripts/vacancy_longterm.py, 2025-27 held out), the
    bump was worse than no adjustment (points -0.42) because long absences
    were counted twice; weighted, it is +0.60. my_game_ids None: full weight."""
    if sport == "NFL":
        a, total, window, need = NFL_VACANCY_A.get(market), NFL_TEAM_TOTAL.get(market), 8, 3
    else:
        a, total, window, need = VACANCY_A.get(market), NBA_TEAM_TOTAL.get(market), VACANCY_WINDOW, 5
    if not a or not total:
        return None
    share, who = _lost_share(market, mate_named, value_fn, my_game_ids, total, window, need)
    if not who:
        return None
    return 1 + a * share / (1 - share), share, who


def qb_receivers_lost(mate_named, value_fn, my_game_ids=None):
    """(scale <= 1, share, who) for a quarterback whose pass-catchers are out, or None."""
    share, who = _lost_share("Rec Yds", mate_named, value_fn, my_game_ids, NFL_TEAM_TOTAL["Rec Yds"], 8, 3)
    who = [w for w in who if w[1] * w[2] >= 10]
    if not who or share <= QB_LOST_FROM:
        return None
    return max(QB_LOST_FLOOR, 1 - QB_LOST_SLOPE * (share - QB_LOST_FROM)), share, who


def returning_cut(market, returning, value_fn, my_game_ids):
    """(scale <= 1, share, who) for NBA teammates back tonight, or None: each returner's
    recent average, weighted by the share of this player's last 20 games he MISSED."""
    total = NBA_TEAM_TOTAL.get(market)
    if not total or not my_game_ids:
        return None
    share, who = _lost_share(market, returning, value_fn, my_game_ids, total, VACANCY_WINDOW, 5, missed=True)
    who = [w for w in who if w[2] >= 0.05]
    if not who or share <= 0:
        return None
    return max(0.6, 1 - RETURN_A * share), share, who


def evaluate(sport, pid, name, pos, market, line, side, *, games=None, home=None, opp_id=None,
             opp_abbr="", status=None, mates_out=(), opp_out=(), weather=None, starters=None,
             team_key="", opp_key="", espn_event=None, book_line_mu=None, team_total=None, spread=None,
             game_time=None, city=None, key_def_out=(), mate_logs=(), team_id=None, returning=(),
             mate_named=(), minutes=None, usage_pct=None, pace_ratio=None, team_abbr=""):
    """The stats model's chance for one prop. Returns a dict, or None without enough games.
    minutes: your expected minutes (NBA/NCAAB) or ice time (NHL) tonight; usage_pct: +/- % change in
    his role for other sports. Either one re-projects him and outweighs the normal checks."""
    if sport not in KIND or side not in ("Over", "Under", "Yes", "No"):
        return None
    try:
        line = float(line)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(line):
        return None
    # Corrupt context inputs are ignored, never scaled into mu: a NaN
    # team total priced 91% and an infinite pace 90% on an 80% base.
    def _ctx(v, lo, hi):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) and lo <= v <= hi else None
    team_total = _ctx(team_total, 0.1, 1000)
    pace_ratio = _ctx(pace_ratio, 0.2, 3.0)
    spread = _ctx(spread, -100, 100)
    minutes = _ctx(minutes, 0.1, 200)
    usage_pct = _ctx(usage_pct, -95, 300)
    mates_out = tuple(mates_out) if isinstance(mates_out, (list, tuple, set)) else ()
    opp_out = tuple(opp_out) if isinstance(opp_out, (list, tuple, set)) else ()
    key_def_out = tuple(d for d in key_def_out if isinstance(d, dict)) \
        if isinstance(key_def_out, (list, tuple, set)) else ()
    mate_logs = tuple(mate_logs) if isinstance(mate_logs, (list, tuple)) else ()
    mate_named = tuple((n, ml) for n, ml in mate_named if n) \
        if isinstance(mate_named, (list, tuple)) else ()
    returning = tuple((str(e[0]), e[1]) for e in returning
                      if isinstance(e, (list, tuple)) and len(e) == 2
                      and isinstance(e[1], (list, tuple))) \
        if isinstance(returning, (list, tuple)) else ()
    kind = KIND[sport]
    espn_path = core.SPORTS[sport][1]
    games = games if games is not None else season_log(espn_path, pid)
    clean_games = []
    for g in games or []:
        if not isinstance(g, dict):
            continue
        g = dict(g)
        g["stats"] = g["stats"] if isinstance(g.get("stats"), dict) else {}
        g["nums"] = g["nums"] if isinstance(g.get("nums"), dict) else {}
        g.setdefault("id", ""); g.setdefault("date", ""); g.setdefault("opp", "")
        g.setdefault("opp_id", ""); g.setdefault("home", None); g.setdefault("away", None)
        clean_games.append(g)
    games = clean_games
    # As-of cutoff: never train on games at/after tonight's start.
    if game_time:
        try:
            gt_cut = datetime.fromisoformat(str(game_time).replace("Z", "+00:00"))
            kept = []
            for g in games:
                try:
                    gd = datetime.fromisoformat(str(g.get("date", "")).replace("Z", "+00:00"))
                except ValueError:
                    kept.append(g); continue
                if gd.tzinfo is None and gt_cut.tzinfo is not None:
                    gd = gd.replace(tzinfo=timezone.utc)
                if gd < gt_cut:
                    kept.append(g)
            games = kept
        except ValueError:
            pass
    rows = [(g, v) for g in games if (v := value(market, g["stats"])) is not None]
    if len(rows) < 3:
        return None
    vals = [v for _, v in rows]
    rec_w = date_weights([g.get("date") for g, _ in rows],
                         setting(sport, "half_life"), as_of=game_time)
    # Minutes/usage uncertainty from recent usage spread.
    minutes_cv = 0.0
    uk0 = USAGE_STAT.get(kind, (None,))[0]
    if uk0:
        used = [g["nums"].get(uk0) for g in games[:15]
                if isinstance(g["nums"].get(uk0), (int, float))
                and math.isfinite(g["nums"][uk0]) and g["nums"][uk0] > 0]
        if len(used) >= 5 and sum(used) > 0:
            mean_u = sum(used) / len(used)
            var_u = sum((x - mean_u) ** 2 for x in used) / len(used)
            minutes_cv = min(0.35, (var_u ** 0.5) / mean_u) if mean_u else 0.0
    n_proj = setting(sport, "games")
    mp_kw = {"weights": rec_w[:n_proj], "minutes_cv": minutes_cv}
    if (sport, market) in BINOM_MARKETS:
        abs_ = [g["nums"].get("atBats") for g, _ in rows]
        pairs = [(w_, a) for w_, a in zip(rec_w, abs_) if isinstance(a, (int, float)) and math.isfinite(a) and a > 0]
        if len(pairs) >= 3:
            mp_kw["trials"] = sum(w_ * a for w_, a in pairs) / (sum(w_ for w_, _ in pairs) or 1)
    checks, blend, notes = [], [], []
    # Ratio of the projection in use to the raw log mean. model_prob rebuilds
    # the mean from the raw log, so once the thin-log prior moves the mean,
    # every later context scale has to carry this too, or each check priced
    # off the raw log (stack/defense/role sat near 9% while the projection
    # said 66%; Dec 23 2026 review).
    _pf = [1.0]
    _cw = check_w(sport, market)
    W = lambda key, w: w * _cw.get(key, 1.0)

    def add(key, label, sub, base_w, shrink, detail):
        """A slice of his games (last 5, home games, vs this team...). A slice of a few games
        is mostly noise, so it is pulled toward the full projection before it counts:
        count stats move the projected mean (SUB_PRIOR games of weight), and the smooth
        stats pull the slice's hit rate toward the projection's chance."""
        if not sub:
            return
        raw = hit_rate(sub, line, side)
        if raw is None:
            return
        n = len(sub)
        if is_continuous(market, sport):
            k = SUB_PRIOR_HR * setting(sport, "slice")
            p = (n * raw + k * p_model) / (n + k)
        else:
            m_sub = sum(sub) / n
            k = SUB_PRIOR * setting(sport, "slice")
            shr = (n * m_sub + k * mu) / (n + k)
            p, _ = model_prob(vals[:n_proj], line, side, market, (shr / mu if mu else 1.0) * _pf[0],
                              sport=sport, **mp_kw)
        w = W(key, base_w) * n / (n + shrink)
        blend.append((p, w))
        checks.append({"key": key, "label": label, "prob": p, "n": n, "detail": f"{detail} · hit {raw:.0%}",
                       "avg": sum(sub) / n, "hit": raw})

    stack = []

    _off = stack_off(sport)

    def scaled(key, label, scale, weight, detail, n=0):
        off = key in _off
        if key in STACK_KEYS and not off:
            stack.append((label, scale))
        p_x, _ = model_prob(vals[:n_proj], line, side, market, scale * _pf[0], sport=sport, **mp_kw)
        blend.append((p_x, 0.0 if off else W(key, weight)))
        checks.append({"key": key, "label": label, "prob": p_x, "n": n,
                       "detail": detail + (" · shown only: graded bets say this nudge does not help" if off else ""),
                       **({"off": True} if off else {})})

    trial_mix = []

    def trial(key, label, scale, detail, n=0):
        """A new check that only counts once graded results back it (TRIAL_ON). Until then its
        number is saved with the pick, under key_trial, so learning can score it."""
        p_x, _ = model_prob(vals[:n_proj], line, side, market, scale * _pf[0], sport=sport, **mp_kw)
        on = trial_on(key, sport, market)
        if on:
            trial_mix.append(p_x)
        checks.append({"key": key if on else f"{key}_trial", "label": label if on else f"{label} (trial)",
                       "prob": p_x, "n": n, "trial": not on,
                       "detail": detail + ("" if on else " · not counted until your results back it")})

    p_model, mu = model_prob(vals[:n_proj], line, side, market, sport=sport, **mp_kw)
    # NBA prior, narrow hook only (see nba_prior_mu): current-season count
    # is games before the first off-season gap; any games after it are a
    # prior season already in the log, which disables the hook.
    _cur, _has_prior, _prev_d, _dates_ok = 0, False, None, True
    for g_, _v in rows:
        try:
            _d = datetime.fromisoformat(str(g_.get("date", "")).replace("Z", "+00:00"))
        except ValueError:
            _dates_ok = False
            break
        if _prev_d and (_prev_d - _d).days >= SEASON_GAP_DAYS:
            _has_prior = True
            break
        _cur += 1
        _prev_d = _d
    if _dates_ok and mu:
        _mu_new, _prior_detail = league_prior_mu(sport, name, market, mu, _cur, _has_prior, game_time)
        if _prior_detail:
            p_model, _ = model_prob(vals[:n_proj], line, side, market, _mu_new / mu,
                                    sport=sport, **mp_kw)
            _pf[0] = _mu_new / mu
            mu = _mu_new
            checks.append({"key": f"{sport.lower()}_prior", "label": f"{PRIOR_LABEL.get(sport, 'Prior')} (thin log)",
                           "prob": p_model, "n": _cur, "detail": _prior_detail})
    if sport == "NFL":
        _dn = nfl_depth_note(name, game_time)
        if _dn:
            notes.append(_dn)
        try:
            import nfl_team_stats
            notes.extend(nfl_team_stats.context_notes(
                team_key, opp_abbr, market, game_time, team_total))
        except Exception:
            pass
    if sport == "NHL":
        try:
            import moneypuck
            notes.extend(moneypuck.context_notes(name, market, game_time))
        except Exception:
            pass
    blend.append((p_model, W("proj", 0.30)))
    checks.append({"key": "proj", "label": "Weighted projection", "prob": p_model, "n": min(len(vals), n_proj),
                   "detail": f"Recency-weighted projection of {mu:.1f}", "avg": mu})
    if skew_market(market, sport):
        # The other curve's chance, saved so learning can tell which shape fits this market.
        skew_on = skew_in_use(market, sport)
        p_alt, _ = model_prob(vals[:n_proj], line, side, market, _pf[0], sport=sport,
                              shape="normal" if skew_on else "skew", **mp_kw)
        checks.append({"key": "bell" if skew_on else "skew_trial", "trial": True, "prob": p_alt,
                       "n": min(len(vals), n_proj),
                       "label": "Bell curve (comparison)" if skew_on else "Lopsided curve (trial)",
                       "detail": (f"{p_alt:.0%} on a symmetric bell curve; the lopsided curve is in use"
                                  if skew_on else f"{p_alt:.0%} on a lopsided curve with a long right tail"
                                  " · not counted until your results back it")})
    add("l5", "Last 5 games", vals[:5], 0.12, 2, "Short-term form")
    add("l10", "Last 10 games", vals[:10], 0.18, 3, "Recent form")
    season_vals, prev_d = [], None
    for g_, v_ in rows:
        try:
            d_ = datetime.fromisoformat(str(g_.get("date", "")).replace("Z", "+00:00"))
        except ValueError:
            d_ = None
        if prev_d and d_ and (prev_d - d_).days >= SEASON_GAP_DAYS:
            break
        season_vals.append(v_)
        if d_:
            prev_d = d_
    add("season", "This season", season_vals[:82], BASE_W["season"], 5, "Current-season hit rate")
    if home is not None:
        add("venue", "Home games" if home else "Away games", [v for g, v in rows if g["home"] == home][:20], BASE_W["venue"], 4,
            "Split for this venue")
    if opp_id:
        add("h2h", f"vs {opp_abbr or 'opponent'}", [v for g, v in rows if g["opp_id"] == str(opp_id)][:10], BASE_W["h2h"], 2,
            "Head-to-head, last 2 seasons")

    # Game environment: tonight's implied team total × his share of team scoring
    env_out_done = False
    if team_total and market in ENV_MARKETS:
        pairs = [(v, g["team_pts"]) for g, v in rows[:20] if g.get("team_pts")]
        if len(pairs) >= 5 and sum(t for _, t in pairs):
            share = sum(v for v, _ in pairs) / sum(t for _, t in pairs)
            how = f"{share:.1%} of team scoring"
            # Teammates out are not re-cut here: the books' team total already
            # prices the absence for the team, and the "mates" check below
            # measures how HIS share moves without each specific teammate.
            # A teammate coming back is measured in the "mateback" check below.
            env_proj = share * team_total
            scale = max(0.7, min(1.35, env_proj / mu)) if mu else 1.0
            scaled("env", "Game environment", scale, 0.25,
                   f"Team implied {team_total:.1f} × {how} → {env_proj:.1f}", len(pairs))

    # Volume: attempts × his (regressed) success rate — steadier than makes alone
    if market in VOLUME:
        att_k, mk_k, prior, k = VOLUME[market]
        att, made = [], []
        for game_idx, g in enumerate(games[:82]):
            raw = g["stats"].get(att_k)
            if raw is None:
                continue
            if mk_k is None and "-" in str(raw):  # "3-8" = makes-attempts
                a_, b_ = (to_num(x) for x in str(raw).split("-", 1))
                if a_ is not None and b_ is not None:
                    made.append(a_)
                    att.append((game_idx, b_))
            elif mk_k:
                a_, b_ = to_num(raw), to_num(g["stats"].get(mk_k))
                if a_ is not None and b_ is not None:
                    att.append((game_idx, b_))
                    made.append(a_)
        if len(att) >= 5 and sum(v for _i, v in att):
            # Attempt volume is weighted by the actual game that produced it.
            # Do not zip a compacted list of valid attempts to the first N
            # player-stat weights: a missing attempt log would shift every
            # subsequent weight onto the wrong game.
            game_w = date_weights([g.get("date") for g in games[:82]],
                                  setting(sport, "half_life"), as_of=game_time)
            recent_att = att[:20]
            attempt_values = [v for _i, v in recent_att]
            attempt_weights = [game_w[i] for i, _v in recent_att]
            att_mu, att_var = _weighted_mean_var(attempt_values, attempt_weights)
            rate = (sum(made) + prior * k) / (sum(v for _i, v in att) + k)
            lam = att_mu * rate
            whole = float(line).is_integer()
            kk = int(math.ceil(line)) if whole else int(math.floor(line)) + 1
            # Negative-binomial volume: attempt counts swing game to game.
            phi_vol = max(0.0, (att_var - att_mu) / (att_mu ** 2)) if att_mu > 0 else 0.0
            phi_vol += nb_phi(market, sport)
            if whole:
                # Push-conditional, like every other check. On a whole line L the
                # Over needs L+1 or more, the Under L-1 or fewer, and exactly L pushes.
                L = int(line)
                p_over = 1 - nb_cdf(L, lam, phi_vol)
                p_under = nb_cdf(L - 1, lam, phi_vol)
                denom = p_over + p_under
                p_v = (p_over if side == "Over" else p_under) / denom if denom > 0 else 0.5
            else:
                p_over = 1 - nb_cdf(kk - 1, lam, phi_vol)
                p_v = p_over if side == "Over" else 1 - p_over
            blend.append((p_v, W("volume", 0.25)))
            checks.append({"key": "volume", "label": "Volume model", "prob": p_v, "n": len(att),
                           "detail": f"{att_mu:.1f} attempts × {rate:.0%} rate → {lam:.2f} expected (NB volume)"})

    # Pace: tonight's expected scoring pace vs these teams' recent totals.
    if pace_ratio and market in ENV_MARKETS:
        pace_scale = max(0.88, min(1.12, 1 + 0.6 * (float(pace_ratio) - 1)))
        if abs(pace_scale - 1) >= 0.01:
            scaled("pace", "Pace", pace_scale, 0.15,
                   f"Game pace {float(pace_ratio):.2f}× recent average → {(pace_scale - 1) * 100:+.0f}% to projection")

    # Blowout risk: big spreads mean starters can sit late
    thr = BLOWOUT.get(sport)
    if thr and spread is not None and abs(spread) >= thr:
        mins = [g["nums"].get("minutes") for g in games[:10] if g["nums"].get("minutes") is not None]
        starter = kind != "nba" or (mins and sum(mins) / len(mins) >= 26)
        if starter:
            cut = min(0.08, 0.008 * (abs(spread) - thr + 3))
            scaled("blowout", "Blowout risk", 1 - cut, 0.15,
                   f"Spread {spread:+g}: starters may sit late (−{cut:.0%} to projection)")
            notes.append(f"Blowout risk (spread {spread:+g})")

    # Rest and travel
    if game_time and games:
        try:
            gt = datetime.fromisoformat(str(game_time).replace("Z", "+00:00"))
            past = [datetime.fromisoformat(g["date"].replace("Z", "+00:00")) for g in games[:6] if g.get("date")]
        except ValueError:
            past = []
        if past:
            # Sports-day (ET) dates, not UTC: matinee/late-game swings
            # otherwise flip the back-to-back read.
            et = lambda d: d.astimezone(LOCAL_TZ).date() if d.tzinfo else d.date()
            days = (et(gt) - et(past[0])).days
            dense = sum(1 for d in past if 0 < (et(gt) - et(d)).days <= 3)
            scale, why = 1.0, []
            if kind in ("nba", "nhl"):
                if days <= 1:
                    scale *= 0.96
                    why.append("back-to-back")
                elif dense >= 2:
                    scale *= 0.97
                    why.append("3rd game in 4 nights")
                elif days >= 3:
                    scale *= 1.01
                    why.append(f"{days - 1} days of rest")
                if home is False:
                    trip = next((i for i, g in enumerate(games) if not g.get("away")), len(games))
                    if trip >= 3:
                        scale *= 0.985
                        why.append(f"game {trip + 1} of a road trip")
            if home is False and (city or "").lower() in ALTITUDE:
                scale *= 0.98
                why.append("altitude")
            if why and abs(scale - 1) >= 0.005:
                scaled("rest", "Rest & travel", scale, 0.10, ", ".join(why).capitalize()
                       + f" → {(scale - 1) * 100:+.1f}% to projection")

    # Back from injury: minutes are often limited in the first games back
    if team_id:
        missed, since = absence(games, core.team_games(espn_path, team_id))
        if missed >= 3 and since == 0:
            # scripts/return_from_absence.py (2023-27): NBA regulars in their first game back
            # ran -8% after missing 3-5 games, -16% after 6-10, -24% after 11+ (minutes -11 /
            # -17 / -26%), not one flat -12%. NHL skaters showed no drop in shots (ice time -3
            # to -6%), so their cut is small.
            if kind == "nba":
                cut = 0.08 if missed <= 5 else 0.16 if missed <= 10 else 0.24
            else:
                cut = {"nhl": 0.03}.get(kind, 0.06)
            scaled("return", "Back from injury", 1 - cut, 0.15,
                   f"First game back after missing {missed} — minutes often limited (−{cut:.0%})")
            notes.append(f"Returning from a {missed}-game absence")
        elif missed >= 3 and since <= 3:
            mins_key = {"nba": "minutes", "nhl": "timeOnIcePerGame"}.get(kind)
            if mins_key:
                now_ = [g["nums"].get(mins_key) for g in games[:since]]
                before = [g["nums"].get(mins_key) for g in games[since:since + 10]]
                now_, before = [x for x in now_ if x], [x for x in before if x]
                if now_ and before:
                    ratio = (sum(now_) / len(now_)) / (sum(before) / len(before))
                    if ratio < 0.92:
                        scale = max(0.75, min(1.0, 1 + 0.8 * (ratio - 1)))
                        scaled("return", "Back from injury", scale, 0.15,
                               f"Game {since + 1} back after missing {missed}: playing {ratio:.0%} of his usual "
                               f"minutes → {(scale - 1) * 100:+.0f}%")

    # A teammate returning tonight usually takes some of his share. (A per-
    # teammate with/without measure was tried Dec 19 2026 and lost to no
    # adjustment on held-out seasons; this ratio has graded support: slope +0.24.)
    rcut = returning_cut(market, returning, value, [g.get("id") for g, _ in rows]) if sport == "NBA" and returning else None
    if rcut:
        # NBA: his share shrinks by what the returner brings back, for the games he
        # was missing (beat the with/all ratio below on held-out seasons, pooled).
        scale_r, share_r, who_r = rcut
        if 1 - scale_r >= 0.005:
            scaled("mateback", "Teammate returning", scale_r, 0.12,
                   ", ".join(f"{n.split()[-1]} ({v:.1f}, missed {w:.0%} of his last 20)" for n, v, w in who_r[:2])
                   + f" back tonight → {scale_r - 1:+.0%} to his projection", len(who_r))
    elif returning and market not in ("Saves",):
        with_ = []
        for _, ml in returning:
            played = {g["id"] for g in (ml or [])}
            with_ += [v for g, v in rows[:60] if g["id"] in played]
        allv = vals[:60]
        if len(with_) >= 3 and allv and sum(allv):
            ratio = (sum(with_) / len(with_)) / (sum(allv) / len(allv))
            scale = max(0.85, min(1.1, ratio))
            if abs(scale - 1) >= 0.02:
                names = ", ".join(n for n, _ in returning[:2])
                scaled("mateback", "Teammate returning", scale, 0.12,
                       f"{names} back tonight: he averages {sum(with_) / len(with_):.1f} with him vs "
                       f"{sum(allv) / len(allv):.1f} overall")

    # Shooting luck: hot or cold shooting tends to drift back to normal
    if kind == "nba" and market in ("Points", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast"):
        def ts_parts(gs):
            pts = fga = fta = 0.0
            for g in gs:
                fg = str(g["stats"].get("fieldGoalsMade-fieldGoalsAttempted", ""))
                ft = str(g["stats"].get("freeThrowsMade-freeThrowsAttempted", ""))
                p_ = g["nums"].get("points")
                if "-" not in fg or p_ is None:
                    continue
                pts += p_
                fga += to_num(fg.split("-")[1]) or 0
                fta += (to_num(ft.split("-")[1]) or 0) if "-" in ft else 0
            return pts, fga + 0.44 * fta
        rp, ra = ts_parts(games[:10])
        sp_, sa = ts_parts(games[:82])
        if ra > 40 and sa > 150:
            recent_ts, normal_ts = rp / (2 * ra), sp_ / (2 * sa)
            if abs(recent_ts - normal_ts) >= 0.03:
                scale = max(0.88, min(1.12, 1 + 0.6 * (normal_ts / recent_ts - 1)))
                word = "hot" if recent_ts > normal_ts else "cold"
                scaled("luck", "Shooting luck", scale, 0.15,
                       f"Shooting {recent_ts:.0%} true shooting last 10 vs {normal_ts:.0%} normal — {word} streak, "
                       f"expect {(scale - 1) * 100:+.0f}%")

    # NHL: power-play unit and line
    if kind == "nhl" and team_id and pos != "G":
        u = nhl_usage(espn_path, team_id).get(pkey(name))
        if u:
            unit = {1: "PP1", 2: "PP2"}.get(u.get("pp_unit"), "no PP time")
            line_ = (u.get("es_rank", 99) - 1) // (3 if u["grp"] == "F" else 2) + 1
            lab = f"{'line' if u['grp'] == 'F' else 'pair'} {line_}"
            boost = {1: 1.06, 2: 1.0}.get(u.get("pp_unit"), 0.95) * (1.04 if line_ == 1 else 1.0 if line_ <= 2 else 0.96)
            pp_mk = market in ("Points", "Goals", "Assists", "PP Points", "Shots on Goal")
            if pp_mk and abs(boost - 1) >= 0.02:
                scaled("nhlrole", "Ice role", boost, 0.12,
                       f"{unit} ({u['pp']:.1f} min/gm on the PP) · {lab} ({u['es']:.1f} min even strength) "
                       f"→ {(boost - 1) * 100:+.0f}%", 5)
            else:
                checks.append({"key": "nhlrole", "label": "Ice role", "prob": None, "n": 5,
                               "detail": f"{unit} · {lab} ({u['es']:.1f} min even strength)"})

    # NFL: target share and air yards (receiving props)
    if kind == "nfl" and sport == "NFL" and market in ("Rec Yds", "Receptions", "Rush+Rec Yds"):
        wk = nfl_usage().get(pkey(name))
        if wk and len(wk) >= 4:
            recent = sum(w[1] for w in wk[:4]) / 4
            season_ = sum(w[1] for w in wk) / len(wk)
            ays = sum(w[2] for w in wk[:4]) / 4
            tg = sum(w[3] for w in wk[:4])
            adot = (sum(w[4] for w in wk[:4]) / tg) if tg else 0
            scale = max(0.8, min(1.25, 1 + 0.7 * (recent / season_ - 1))) if season_ else 1.0
            scaled("targets", "Target share", scale, 0.15,
                   f"{recent:.0%} of targets last 4 (season {season_:.0%}) · {ays:.0%} of air yards · "
                   f"aDOT {adot:.1f} → {(scale - 1) * 100:+.0f}%", len(wk))

    # Context-only accuracy feeds (display; prob None, never scale/gate):
    # NBA rotation stability from logs already pulled, NFL red-zone usage
    # and pressure proxy from the daily nflverse snapshot (jobs/pull.py).
    # Target share/air yards above already move the number; these must not
    # double-count role, so they stay evidence Justin can read.
    if kind == "nba":
        rot = usage_feeds.rotation_context(
            [g["nums"].get("minutes") for g in games[:15]])
        if rot:
            checks.append({"key": "rotation", "label": "Rotation", "prob": None,
                           "n": rot["n"], "detail": rot["detail"]})
            if rot["volatile"] and rot["dipping"]:
                notes.append("Rotation unstable and minutes dipping — "
                             "role risk the trend check may understate")
    if kind == "nfl" and sport == "NFL":
        try:
            snap = core.setting(usage_feeds.SETTING_KEY)
        except Exception:
            snap = None
        if usage_feeds.snapshot_fresh(snap, _time.time()):
            if market in ("Anytime TD", "Rec Yds", "Receptions", "Rush Yds",
                          "Rush+Rec Yds"):
                rz = usage_feeds.redzone_detail(snap, name)
                if rz:
                    checks.append({"key": "redzone", "label": "Red-zone usage",
                                   "prob": None, "n": 0, "detail": rz})
            if market in ("Pass Yds", "Pass TDs", "Completions"):
                pr = usage_feeds.pressure_detail(snap, team_abbr, opp_abbr)
                if pr:
                    checks.append({"key": "pressure", "label": "Pressure proxy",
                                   "prob": None, "n": 0, "detail": pr})

    # Opponent missing key defenders at his position
    if key_def_out:
        grp = group_of(kind, pos)
        if kind == "nfl":
            cover = NFL_COVER.get((pos or "").upper(), set())
            hits_ = [d for d in key_def_out if (d.get("pos") or "").upper() in cover]
        elif sport == "NBA":
            # scripts/opp_out_backtest.py (2023-27): any opponent regular out lifts him about
            # +2% (one), +4% (two), +4-5% (three or more), whatever the position; one at his
            # own position was the same +2%, not +4%.
            hits_ = [d for d in key_def_out if (d.get("min") or 0) >= 24]
        else:
            floor = 24 if kind == "nba" else 16
            hits_ = [d for d in key_def_out if group_of(kind, d.get("pos")) == grp and (d.get("min") or 0) >= floor]
        if hits_:
            boost = min(0.045, 0.02 * len(hits_)) if sport == "NBA" else min(0.10, 0.04 * len(hits_))
            scaled("defout", "Opponent missing defenders", 1 + boost, 0.12,
                   "Out: " + ", ".join(d["name"] for d in hits_[:3]) + f" → +{boost:.0%} to projection")
    if opp_id:
        dfn = defense_factor(espn_path, kind, str(opp_id), group_of(kind, pos), market)
        if dfn and isinstance(dfn.get("factor"), (int, float)) and math.isfinite(dfn["factor"]):
            dfn = {**dfn, "factor": max(0.6, min(1.5, dfn["factor"])),
                   "allowed": dfn["allowed"] if isinstance(dfn.get("allowed"), (int, float))
                   and math.isfinite(dfn["allowed"]) else 0.0,
                   "baseline": dfn["baseline"] if isinstance(dfn.get("baseline"), (int, float))
                   and math.isfinite(dfn["baseline"]) and dfn["baseline"] else 1.0,
                   "games": dfn.get("games") or 0}
            scale = 1 + defense_slope(sport, market, dfn.get("source")) * (dfn["factor"] - 1)
            _doff = "defense" in _off   # learned off (fit_stack_members): shown, not counted
            if not _doff:
                stack.append((f"{opp_abbr or 'Opponent'} defense", scale))
            p_def, _ = model_prob(vals[:n_proj], line, side, market, scale * _pf[0], sport=sport, **mp_kw)
            blend.append((p_def, 0.0 if _doff else W("defense", 0.18)))
            pct = (dfn["factor"] - 1) * 100
            rank_bit = f" · rank {dfn['rank']} of {dfn['of']} defending this stat" if dfn.get("rank") else ""
            checks.append({"key": "defense", "label": f"{opp_abbr or 'Opponent'} defense", "prob": p_def,
                           "n": dfn["games"], "avg": dfn["allowed"], "rank": dfn.get("rank"),
                           "rank_of": dfn.get("rank_of") or dfn.get("of"),
                           "percentile": dfn.get("percentile"),
                           "detail": f"Allows {abs(pct):.0f}% {'more' if pct >= 0 else 'less'} "
                           f"than league average to this position ({dfn['allowed']:.1f} vs {dfn['baseline']:.1f}/gm)"
                           + (f" · {dfn['games']} stored games" if dfn.get("source") == "logs" else "")
                           + rank_bit
                           + (" · shown only: graded bets say this nudge does not help" if _doff else ""),
                           **({"off": True} if _doff else {})})
    # Per-minute: his scoring rate per minute times the minutes he is likely to play. Games cut
    # short (foul trouble, an injury exit, a blowout) count at their real rate instead of as a bad game.
    if kind in ("nba", "nhl") and not minutes and market not in ("Saves",):
        uk = USAGE_STAT[kind][0]
        pm = [(v, g["nums"].get(uk)) for g, v in rows[:20] if (g["nums"].get(uk) or 0) > 0]
        if len(pm) >= 8:
            wp = [0.9 ** i for i in range(len(pm))]
            mins_tot = sum(a * m_ for a, (_, m_) in zip(wp, pm))
            rate = sum(a * v for a, (v, _) in zip(wp, pm)) / mins_tot if mins_tot else 0
            recent_m = [m_ for _, m_ in pm[:10]]
            med = sorted(recent_m)[len(recent_m) // 2]
            keep = [m_ for m_ in recent_m if m_ >= 0.6 * med] or recent_m
            wk = [0.9 ** i for i in range(len(keep))]
            exp_m = sum(a * m_ for a, m_ in zip(wk, keep)) / sum(wk)
            proj_pm = rate * exp_m
            if mu and proj_pm > 0:
                sc_ = max(0.8, min(1.25, proj_pm / mu))
                per, unit = (36, "per 36 min") if kind == "nba" else (20, "per 20 min of ice time")
                trial("permin", "Per-minute rate", sc_,
                      f"{rate * per:.2f} {unit} × {exp_m:.1f} expected minutes → {proj_pm:.1f}", len(pm))
    # Opponent-adjusted form: a big game against a weak defense counts for less, and a quiet
    # one against a tough defense for more.
    if opp_id and mu:
        tbl = league_allowed(espn_path, kind, group_of(kind, pos), market)
        if tbl:
            seen = [(v, tbl.get(str(g.get("opp_id") or ""))) for g, v in rows[:20]]
            known = sum(1 for _, f in seen if f)
            if known >= 5:
                wa = rec_w[:len(seen)]
                mu_adj = sum(a * (v / f if f else v) for a, (v, f) in zip(wa, seen)) / sum(wa)
                sc_ = max(0.85, min(1.15, mu_adj / mu))
                trial("oppadj", "Opponent-adjusted form", sc_,
                      f"Adjusted for {known} past opponents' defense: {mu_adj:.1f} vs {mu:.1f} raw average", known)
    # Fresh form: last season's games, and games for a team he has since left, count for less.
    fr = fresh_mean(rows[:20], rec_w[:20])
    if fr and mu:
        mu_f, n_old, why = fr
        sc_ = max(0.8, min(1.25, mu_f / mu))
        trial("fresh", "This season's form", sc_,
              f"{n_old} of his last {min(len(rows), 20)} games are {why}; counting them at half weight "
              f"→ {mu_f:.1f} vs {mu:.1f}", min(len(rows), 20))
    # Your what-if: expected minutes / role tonight (late scratches, minutes limits, promotions)
    if minutes or usage_pct:
        if minutes and kind in USAGE_STAT and kind != "mlb":
            uk = USAGE_STAT[kind][0]
            used = [g["nums"].get(uk) for g in games[:10] if g["nums"].get(uk)]
            if used and abs(float(minutes) - sum(used) / len(used)) >= 0.5:
                avg_m = sum(used) / len(used)
                sc_ = max(0.3, min(1.8, float(minutes) / avg_m))
                scaled("override", "Your minutes", sc_, 0.9,
                       f"You set {float(minutes):g} {USAGE_STAT[kind][1]} vs his {avg_m:.1f} average "
                       f"→ {(sc_ - 1) * 100:+.0f}% to projection")
                notes.append(f"What-if: {float(minutes):g} {USAGE_STAT[kind][1]} (usually {avg_m:.1f})")
        elif usage_pct:
            sc_ = max(0.3, min(1.8, 1 + float(usage_pct) / 100))
            scaled("override", "Your role change", sc_, 0.9,
                   f"You set his role {float(usage_pct):+g}% → {(sc_ - 1) * 100:+.0f}% to projection")
            notes.append(f"What-if: role {float(usage_pct):+g}%")
    # Teammates out: more shots and touches for him, but only for the stats that grow with
    # usage, and only when the game-environment check hasn't already re-cut his share from
    # games those teammates missed. It goes into the blend like every other check.
    pair_out = []
    my_ids = [g.get("id") for g, _ in rows]
    vac = vacancy(market, mate_named, value, my_ids, sport=sport) \
        if sport in ("NBA", "NFL") and mate_named else None
    qbl = qb_receivers_lost(mate_named, value, my_ids) \
        if sport == "NFL" and market in QB_MARKETS and mate_named else None
    if qbl:
        scale_q, share_q, who_q = qbl
        scaled("mates", "Receivers out", scale_q, 0.12,
               ", ".join(f"{n.split()[-1]} ({v:.0f} yds)" for n, v, _ in who_q[:3])
               + f" out: {share_q:.0%} of a team's receiving yards missing → {scale_q - 1:+.0%} to his projection",
               len(who_q))
    if vac:
        scale_v, share_v, who_v = vac
        fresh = [(n, v, w) for n, v, w in who_v if w >= 0.05]
        if fresh and scale_v - 1 >= 0.002:
            names_v = ", ".join(f"{n.split()[-1]} ({v:.1f}" + ("" if w >= 0.95 else f", in {w:.0%} of his recent games") + ")"
                                for n, v, w in fresh[:3])
            scaled("mates", "Teammates out", scale_v, 0.12,
                   f"{names_v} out: {share_v:.0%} of a team's {market.lower()} to share → "
                   f"{scale_v - 1:+.0%} to his projection", len(fresh))
        else:
            # Out the whole stretch: his recent games already are life without them.
            notes.append(", ".join(n for n, _, _ in who_v[:3])
                         + " out for all of his recent games: already in his numbers, no extra bump")
        pair_out = [{"name": n, "n_wo": 0, "raw": 0.0, "shrunk": round(math.log(scale_v) / len(who_v), 4)}
                    for n, _, _ in who_v]
    elif mates_out and market in ENV_MARKETS and not env_out_done and sport not in NO_FLAT_BUMP:
        bump = min(0.02 * len(mates_out), 0.06)
        scaled("mates", "Teammates out", 1 + bump, 0.12,
               f"{len(mates_out)} out → +{bump:.0%} to projection (no games apart to measure)")
    extras = [("role", role_check(kind, name, pos, [g for g, _ in rows])),
              ("weather", weather_check(kind, market, weather))]
    if kind in ("nhl", "mlb") and starters is not None:
        extras.append(("starter", starter_check(kind, espn_path, name, pos, market, starters.get(opp_key),
                                    starters.get(team_key), [g for g, _ in rows])))
    if kind == "nba" and espn_event:
        st = nba_starters(espn_path, espn_event)
        if st:
            starting = st.get(pkey(name))
            extras.append(("lineup", {"label": "Starting lineup", "scale": None, "risk": starting is False,
                           "detail": "Confirmed in the starting five" if starting else "Coming off the bench tonight"
                           if starting is False else "Not listed in tonight's box score"}))
    for key, x in extras:
        if not x:
            continue
        if x.get("scale") is not None:
            off = key in _off
            if key in STACK_KEYS and not off:
                stack.append((x["label"], x["scale"]))
            p_x, _ = model_prob(vals[:n_proj], line, side, market, x["scale"] * _pf[0], sport=sport, **mp_kw)
            blend.append((p_x, 0.0 if off else W(key, x["weight"])))
            checks.append({"key": key, "label": x["label"], "prob": p_x, "n": x.get("n", 0),
                           "detail": x["detail"] + (" · shown only" if off else ""),
                           **({"off": True} if off else {})})
        else:
            checks.append({"key": key, "label": x["label"], "prob": None, "n": 0, "detail": x["detail"]})
        if x.get("risk"):
            notes.append(x["detail"])

    # Intermediate single-mu step (documented in ACCURACY_PACKS.md): every
    # multiplicative context scale is applied ONCE to the projection mu to
    # form mu_adj, and that adjusted projection replaces the individual
    # scaled checks in the blend. Hit-rate slices remain as evidence. This
    # de-duplicates context without a risky full refactor of every check.
    moved = [(lab, sc) for lab, sc in stack if abs(sc - 1) >= 0.005]
    tot_sc = 1.0
    for _, sc in moved:
        tot_sc *= sc
    tot_sc = max(0.7, min(1.35, tot_sc)) if moved else 1.0
    mu_adj = mu * tot_sc
    if moved:
        p_adj, _ = model_prob(vals[:n_proj], line, side, market, tot_sc * _pf[0], sport=sport, **mp_kw)
        checks.append({"key": "stack", "label": "Adjustments together (single mu)", "prob": p_adj,
                       "n": len(moved),
                       "detail": ", ".join(f"{lab} {(sc - 1) * 100:+.0f}%" for lab, sc in moved[:4])
                       + f" → mu {mu:.1f} → {mu_adj:.1f} once"})
        # Remove individual scaled-check blend entries: they are now in mu_adj.
        # Blend entries have no keys, so rebuild from checks with BASE_W.
        keep = []
        for c in checks:
            if c.get("prob") is None or c.get("trial"):
                continue
            if c["key"] in STACK_KEYS:
                continue
            wgt = W(c["key"], BASE_W.get(c["key"], 0.12))
            if c["key"] in ("l5", "l10", "season", "venue", "h2h"):
                wgt *= (c.get("n") or 0) / ((c.get("n") or 0) + 3)
            keep.append((c["prob"], wgt))
        keep.append((p_adj, W("proj", 0.30) + 0.25))
        blend = keep
    blend = [(p, w) for p, w in blend if w > 0] or blend
    prob = sum(p * w for p, w in blend) / sum(w for _, w in blend)
    if trial_mix:
        prob = (1 - TRIAL_SHARE * len(trial_mix)) * prob + TRIAL_SHARE * sum(trial_mix)
    s = (status or "").lower()
    tag = "doubtful" if "doubtful" in s else "pending" if s and s not in ("active", "probable") \
        and "out" not in s else None
    if tag:
        # If he sits, the prop is voided, so this is his chance if he plays: a bit less time on
        # the floor. That lowers the Over and raises the Under, where a flat cut lowered both.
        # Delta at the context-adjusted mu, not the raw projection.
        p_base_adj, _ = model_prob(vals[:n_proj], line, side, market, tot_sc * _pf[0], sport=sport, **mp_kw)
        p_tag, _ = model_prob(vals[:n_proj], line, side, market, tot_sc * TAG_SCALE[tag] * _pf[0],
                              sport=sport, **mp_kw)
        prob += p_tag - p_base_adj
        cut = (1 - TAG_SCALE[tag]) * 100
        checks.append({"key": "tag", "label": "Injury tag", "prob": None, "n": 0,
                       "detail": f"Listed {status}: if he plays, expect about {cut:.0f}% less "
                                 f"→ {(p_tag - p_base_adj) * 100:+.1f} pts on this side"})
        notes.append(f"Listed {status}")
    # Who's out is in the checks above (game environment, teammates out, opponent defenders out).
    # A flat nudge after the blend used to push every pick toward the Over, for every stat,
    # and counted the same absences twice.
    if mates_out:
        notes.append(f"{len(mates_out)} teammate(s) out: " + ", ".join(list(mates_out)[:4]))
    if opp_out:
        notes.append(f"{len(opp_out)} opponent player(s) out")
    if not math.isfinite(prob):
        prob = 0.5  # a NaN check must not clamp to 0.99 via min/max order
    prob = max(0.01, min(0.99, prob))
    # Role-change guard: a book line far from his recent average usually means the market knows
    # something the game log doesn't (new starter, injury return).
    guard = None
    if book_line_mu is not None and line and abs(line - mu) / max(line, mu, 1) > 0.35:
        guard = f"Line is far from his recent average ({mu:.1f}) — possible role change"
        notes.append(guard)
    total_w = sum(w for _, w in blend)
    conf = "High" if len(rows) >= 25 and total_w > 0.85 else "Medium" if len(rows) >= 10 else "Low"
    w20 = [0.9 ** i for i in range(len(vals[:20]))]
    sd20 = math.sqrt(sum(a * (v - mu) ** 2 for a, v in zip(w20, vals[:20])) / sum(w20))
    _, sd_pred, phi_pred = outcome_spread(vals[:n_proj], market, sport, weights=rec_w[:n_proj],
                                          minutes_cv=minutes_cv)
    if sd_pred:
        sd20 = sd_pred
    skew_sh = SKEW_SHIFT[market] if is_continuous(market, sport) and skew_in_use(market, sport) \
        and skew_market(market, sport) else None
    disp = dispersion_info(vals[:n_proj], market, sport, weights=rec_w[:n_proj])
    return {"pair": [{k: e[k] for k in ("name", "n_wo", "raw", "shrunk")} for e in pair_out],
            "prob": round(prob * 100, 1), "proj": round(mu_adj, 1), "mu": round(mu, 2),
            "mu_adj": round(mu_adj, 2), "context_scale": round(tot_sc, 4),
            "minutes_cv": round(minutes_cv, 3), "checks": checks, "notes": notes,
            "line": line, "side": side, "sd": round(max(sd20, 1.0), 2),
            "dist": "normal" if is_continuous(market, sport) else "poisson",
            "phi": round(phi_pred, 4), "skew_shift": skew_sh,
            "phi_player": round(disp["phi"], 4), "phi_hat": round(disp["phi_hat"], 4),
            "phi_prior": round(disp["phi_prior"], 4), "phi_source": disp["source"],
            "phi_n": disp["n"], "status": status,
            "starter": bool(kind != "nba" or (lambda m: m and sum(m) / len(m) >= 26)(
                [g["nums"].get("minutes") for g in games[:10] if g["nums"].get("minutes") is not None])),
            "confidence": conf, "role_guard": bool(guard), "n": len(rows),
            "log": [{"date": g["date"][:10], "opp": g["opp"], "v": v,
                     "hit": hit(v, line, side)} for g, v in rows[:15]]}


def fair_odds(p):
    p = p / 100
    if not 0 < p < 1:
        return ""
    return f"{round(-100 * p / (1 - p))}" if p >= 0.5 else f"+{round(100 * (1 - p) / p)}"


# ---------- player search / profile for "Check any prop" ----------
LEAGUE_SLUG = {"NBA": "nba", "NHL": "nhl", "NFL": "nfl", "MLB": "mlb",
               "NCAAB": "mens-college-basketball", "NCAAF": "college-football"}


@cache(3600, max_entries=24, max_bytes=4*1024*1024)
def search_players(sport, q):
    try:
        data, _ = get_obj("https://site.web.api.espn.com/apis/common/v3/search", query=q, limit=40, type="player")
    except Exception:
        return []
    slug = LEAGUE_SLUG[sport]
    out = []
    for it in data.get("items", []):
        if it.get("league") != slug and it.get("defaultLeagueSlug") != slug:
            continue
        team = (it.get("teamRelationships") or [{}])[0].get("core", {})
        out.append({"id": str(it.get("id")), "name": it.get("displayName"), "team": team.get("abbreviation", ""),
                    "team_name": team.get("displayName", ""), "pos": (it.get("position") or {}).get("abbreviation", ""),
                    "head": (it.get("headshot") or {}).get("href", "")})
    return out[:15]


@cache(1800, max_entries=48, max_bytes=4*1024*1024)
def profile(sport, pid):
    espn_path = core.SPORTS[sport][1]
    try:
        a = get(f"{ESPN_WEB}/{espn_path}/athletes/{pid}")[0].get("athlete", {})
    except Exception:
        return None
    team = a.get("team") or {}
    inj = (a.get("injuries") or [{}])[0]
    return {"id": pid, "name": a.get("displayName", ""), "team_id": str(team.get("id", "")),
            "team": team.get("abbreviation", ""), "team_name": team.get("displayName", ""),
            "pos": (a.get("position") or {}).get("abbreviation", ""),
            "head": (a.get("headshot") or {}).get("href", ""), "status": inj.get("status"),
            "status_note": inj.get("shortComment", ""), "logo": (team.get("logos") or [{}])[0].get("href", "")}


@cache(1800, max_entries=48, max_bytes=4*1024*1024)
def next_game(sport, team_id):
    espn_path = core.SPORTS[sport][1]
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/teams/{team_id}/schedule")
    except Exception:
        return None
    today = datetime.now(timezone.utc).isoformat()[:10]
    for e in data.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        if comp.get("status", {}).get("type", {}).get("completed") or e.get("date", "") < today:
            continue
        mine = next((c for c in comp.get("competitors", []) if str(c.get("team", {}).get("id")) == str(team_id)), None)
        opp = next((c for c in comp.get("competitors", []) if c is not mine), None)
        if mine and opp:
            return {"event_id": e.get("id"), "date": e.get("date"), "home": mine.get("homeAway") == "home",
                    "opp_id": str(opp["team"]["id"]), "opp": opp["team"].get("abbreviation", ""),
                    "opp_name": opp["team"].get("displayName", ""), "probables": {
                        str(c.get("team", {}).get("id")): {
                            "id": str((c.get("probables") or [{}])[0].get("athlete", {}).get("id", "")),
                            "name": (c.get("probables") or [{}])[0].get("athlete", {}).get("displayName", "")}
                        for c in comp.get("competitors", []) if c.get("probables")}}
    return None


@cache(86400, max_entries=12, max_bytes=6*1024*1024)
def teams(sport):
    espn_path = core.SPORTS[sport][1]
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/teams", limit=400)
    except Exception:
        return []
    ts = data.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", [])
    return sorted([{"id": str(t["team"]["id"]), "abbr": t["team"].get("abbreviation", ""),
                    "name": t["team"].get("displayName", "")} for t in ts], key=lambda t: t["name"])

