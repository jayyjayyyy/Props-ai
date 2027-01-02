"""Shadow trainer: history-trained challengers that learn as chunks land.

Justin chose this Dec 16, 2026 instead of waiting for the full warehouse
fill: as each league-season chunk lands in the historical warehouse
(history_warehouse.py), refit a challenger model per league from whatever
training-grade history is loaded so far, score it in shadow mode, and
grade it honestly. Nothing here feeds live pick probabilities, gates,
sizing, or alerts -- shadow output is stored separately and only the
walk-forward promotion gate in history_backtest.py (beat BOTH the current
model and the market out of sample over 200+ test rows per league/market)
can ever argue for promotion, and even then only with Justin's approval.

How it runs: step 8 of the scheduled pull (jobs/pull.py), after the
warehouse step. Guarded, time-budgeted (SHADOW_BUDGET_MIN, default 4),
never fatal to the odds pull, zero Odds API credits. A fingerprint of
the loaded training-grade seasons per league is kept in props_settings;
unchanged data does no work. When a new season lands for a league, that
league refits (one league per pull, most-stale first, so a big refit
never starves the pull).

Challenger design (principled, testable, point-in-time only):
  * Team model: recency-weighted attack/defense ratings + home edge,
    fitted by iterative proportional fitting on final scores, with
    margin/total dispersion and correlation from residuals. Predicts
    moneyline, spread, game total, and team-total probabilities from
    one coherent score distribution.
  * Player model: opportunity first (minutes / time on ice / targets+
    carries+attempts / plate appearances or batters faced), then
    per-opportunity production shrunk toward the league prior by
    sample size, with fitted dispersion (variance/mean) per stat.
    Predicts main prop stat distributions per league.
  * Features for a game use only earlier games. Walk-forward grading
    trains on earlier seasons and tests on the next loaded season;
    blend weight vs market is learned on train rows only
    (history_backtest.py).

Shadow scoring, two streams, both graded automatically:
  1. Historical walk-forward: as soon as a league has 2+ training-grade
     seasons, the newest season is scored by a model trained only on
     the older ones (moneyline/total vs actual scores; player stats vs
     a synthetic line at the player's prior projection, labelled as a
     distribution test, not a market test).
  2. Live shadow picks: upcoming highlighted picks (props_picks) get a
     challenger probability stored next to the live one in
     props_settings; when the pick grades, the shadow row grades with
     it and log loss / Brier / calibration accumulate vs the current
     model and vs market no-vig where prices exist.

Storage: props_settings only (shadow_trainer_v1 state + shadow_trainer
status). No new SQL. Parameters are compact (team ratings, player
projections for players with enough history); raw history stays in the
warehouse tables.
"""
import hashlib
import json
import math
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

import history_backtest
import history_warehouse as hw
from names import player_key as _player_key, team_name_key as _team_name_key

STATE_KEY = "shadow_trainer_v1"

# Bump when shadow projection math changes so cached params are retrained.
PLAYER_FIT_VERSION = 2
STATUS_KEY = "shadow_trainer"
LEAGUES = hw.LEAGUES
_N = NormalDist()

# Main prop markets per league -> (stat keys summed, opportunity key).
# Stat keys are the warehouse stats-dict names (history_warehouse.py).
PLAYER_MARKETS = {
    "NBA": {
        "Points": (("points",), "minutes"),
        "Rebounds": (("rebounds",), "minutes"),
        "Assists": (("assists",), "minutes"),
        "3PM": (("threePointFieldGoalsMade",), "minutes"),
        "Pts+Reb+Ast": (("points", "rebounds", "assists"), "minutes"),
        "Pts+Reb": (("points", "rebounds"), "minutes"),
        "Pts+Ast": (("points", "assists"), "minutes"),
        "Reb+Ast": (("rebounds", "assists"), "minutes"),
        "Blocks": (("blocks",), "minutes"),
        "Steals": (("steals",), "minutes"),
        "Turnovers": (("turnovers",), "minutes"),
    },
    "NCAAB": {
        "Points": (("points",), "minutes"),
        "Rebounds": (("rebounds",), "minutes"),
        "Assists": (("assists",), "minutes"),
        "3PM": (("threePointFieldGoalsMade",), "minutes"),
    },
    "NHL": {
        "Shots on Goal": (("shotsOnGoal",), "timeOnIceMinutes"),
        "Points": (("points",), "timeOnIceMinutes"),
        "Assists": (("assists",), "timeOnIceMinutes"),
        "Goals": (("goals",), "timeOnIceMinutes"),
        "Blocked Shots": (("blockedShots",), "timeOnIceMinutes"),
        "Saves": (("p_saves",), "timeOnIceMinutes"),
    },
    "NFL": {
        "Pass Yds": (("passing_yards",), "attempts"),
        "Rush Yds": (("rushing_yards",), "carries"),
        "Rec Yds": (("receiving_yards",), "targets"),
        "Receptions": (("receptions",), "targets"),
        "Rush+Rec Yds": (("rushing_yards", "receiving_yards"), ("carries", "targets")),
        "Pass TDs": (("passing_tds",), "attempts"),
        "Completions": (("completions",), "attempts"),
        "Anytime TD": (("touchdowns",), None),  # per-game rate
    },
    "NCAAF": {
        "Pass Yds": (("passingYards",), "passingAttempts"),
        "Rush Yds": (("rushingYards",), "rushingAttempts"),
        "Rec Yds": (("receivingYards",), "receptions"),
    },
    "MLB": {
        "Hits": (("hits",), "plateAppearances"),
        "Total Bases": (("totalBases",), "plateAppearances"),
        "Strikeouts": (("p_strikeOuts",), "p_battersFaced"),
    },
}
# Discrete player outcomes are priced with a count distribution in shadow mode.
# Yardage remains continuous-like; NBA/NHL/MLB event stats and NFL volume/TD stats are counts.
COUNT_MARKETS = {
    ("NBA", market) for market in ("Points", "Rebounds", "Assists", "3PM", "Pts+Reb+Ast",
                                    "Pts+Reb", "Pts+Ast", "Reb+Ast", "Steals", "Blocks", "Turnovers")
}
COUNT_MARKETS |= {("NCAAB", market) for _league, market in COUNT_MARKETS}
COUNT_MARKETS |= {("NHL", market) for market in
                  ("Shots on Goal", "Points", "Goals", "Assists", "Blocked Shots", "Saves")}
COUNT_MARKETS |= {("NFL", market) for market in ("Pass TDs", "Completions", "Receptions", "Anytime TD")}
COUNT_MARKETS |= {("MLB", market) for market in ("Hits", "Total Bases", "Strikeouts")}


TEAM_MARKETS = ("Moneyline", "Spread", "Game Total", "Team Total")
# nflverse stores team abbreviations; boards carry full names.
NFL_TEAM_NAMES = {
    "ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons",
    "BAL": "Baltimore Ravens", "BUF": "Buffalo Bills",
    "CAR": "Carolina Panthers", "CHI": "Chicago Bears",
    "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns",
    "DAL": "Dallas Cowboys", "DEN": "Denver Broncos",
    "DET": "Detroit Lions", "GB": "Green Bay Packers",
    "HOU": "Houston Texans", "IND": "Indianapolis Colts",
    "JAX": "Jacksonville Jaguars", "KC": "Kansas City Chiefs",
    "LA": "Los Angeles Rams", "LAC": "Los Angeles Chargers",
    "LV": "Las Vegas Raiders", "MIA": "Miami Dolphins",
    "MIN": "Minnesota Vikings", "NE": "New England Patriots",
    "NO": "New Orleans Saints", "NYG": "New York Giants",
    "NYJ": "New York Jets", "PHI": "Philadelphia Eagles",
    "PIT": "Pittsburgh Steelers", "SF": "San Francisco 49ers",
    "SEA": "Seattle Seahawks", "TB": "Tampa Bay Buccaneers",
    "TEN": "Tennessee Titans", "WAS": "Washington Commanders",
}

# Recency half-life in days per league for rating/projection weights.
HALF_LIFE_DAYS = {"NBA": 540, "NHL": 540, "NFL": 720, "NCAAF": 540,
                  "NCAAB": 450, "MLB": 540}
MIN_PLAYER_GAMES = 8       # history games before a player projection ships
SHRINK_GAMES = 12.0        # prior strength, in games, for player rates
MAX_SHADOW_PICKS = 400     # stored live shadow rows (graded ones pruned)
MAX_PLAYERS_STORED = 300   # per league, by recent opportunity

# ---------- this season's games (Dec 17 2026) ----------
# The history warehouse loads completed seasons only and is off since the
# Dec 17 cleanup, so the test model knew nothing after June 2026. Once a
# day per league the current season's box scores are read from the same
# free files (sportsdataverse / nflverse), fitted in memory, and blended
# with the history-trained model. Raw rows are never written to the
# database; only the compact fit is kept.
CURRENT_LEAGUES = ("NBA", "NHL", "NCAAB", "NFL", "NCAAF")
CURRENT_EVERY_H = 20          # refresh each league about once a day
CURRENT_RETRY_H = 3           # after a failed download
CURRENT_MIN_BUDGET_S = 120    # skip the download when less time is left
CURRENT_MIN_PLAYER_GAMES = 5  # this season's games before a projection
CURRENT_MAX_PLAYERS = 450     # per market, by playing time
# How many games of this season the history model counts as, per team
# (team ratings) and per player (projections), before time decay. A team
# with 20 NBA games this season is weighed equally with its history.
HIST_TEAM_GAMES = {"NBA": 20, "NHL": 20, "NCAAB": 10, "NFL": 6,
                   "NCAAF": 5, "MLB": 30}
HIST_PLAYER_GAMES = {"NBA": 25, "NHL": 25, "NCAAB": 10, "NFL": 6,
                     "NCAAF": 5, "MLB": 40}
MIN_TEAM_GAMES = 5            # drops exhibition teams (All-Star "Team Shaq")

# Share of a full game's scoring in a period, for 1H/1Q/1P lines priced
# from the full-game model (means scale by the share, spreads of scores
# by its square root). Rough league-wide splits; grading shows how well
# they hold per market.
PERIOD_SHARE = {
    "NBA": {"1H": 0.50, "2H": 0.50, "1Q": 0.25, "2Q": 0.25, "3Q": 0.25,
            "4Q": 0.25},
    "NCAAB": {"1H": 0.48, "2H": 0.52},
    "NFL": {"1H": 0.49, "2H": 0.51, "1Q": 0.20, "2Q": 0.29, "3Q": 0.21,
            "4Q": 0.30},
    "NCAAF": {"1H": 0.51, "2H": 0.49, "1Q": 0.24, "2Q": 0.27, "3Q": 0.24,
              "4Q": 0.25},
    "NHL": {"1P": 0.31, "2P": 0.35, "3P": 0.34},
}
_PERIOD_BASE = {"Total": "Game Total", "Game Total": "Game Total",
                "Spread": "Spread", "Moneyline": "Moneyline",
                "Team Total": "Team Total"}
# Renamed teams whose old names the history model learned under.
TEAM_ALIASES = {"utah mammoth": ("utah", "utah hockey club")}


def _num(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _clip(p, lo=0.01, hi=0.99):
    return min(hi, max(lo, p))


def season_of_date(league, iso):
    """Warehouse season label for a game date (matches SEASONS naming)."""
    try:
        y, m = int(str(iso)[:4]), int(str(iso)[5:7])
    except (TypeError, ValueError):
        return None
    if league in ("NBA", "NHL", "NCAAB"):
        return y + 1 if m >= 9 else y
    if league in ("NFL", "NCAAF"):
        return y if m >= 8 else y - 1
    return y  # MLB


def training_grade_seasons(marker):
    """{league: [seasons]} that are fully loaded AND passed the warehouse
    accuracy gate. MLB loads by month: a season counts when every month
    unit is done and month reports show reconciliation exceptions under
    the same 2% bar validate_season uses."""
    marker = hw._parse_marker(marker)
    done = set(marker["done"])
    reports = marker["reports"]
    out = {}
    for league in LEAGUES:
        seasons = []
        for season in hw.SEASONS[league]:
            units = [u for u in hw.work_units()
                     if u.startswith(league + ":")
                     and hw.season_of(u)[1] == season]
            if not units or not all(u in done for u in units):
                continue
            if league == "MLB":
                reps = [reports.get(u) or {} for u in units]
                games = sum(r.get("games_in_month") or r.get("games") or 0
                            for r in reps)
                recon = sum(r.get("recon_exceptions") or 0 for r in reps)
                if games and recon <= 0.02 * 2 * games:
                    seasons.append(season)
            else:
                rep = reports.get(units[0]) or {}
                if rep.get("training_grade"):
                    seasons.append(season)
        out[league] = sorted(seasons)
    return out


def fingerprint(league, seasons):
    raw = league + ":fit-v" + str(PLAYER_FIT_VERSION) + ":" + ",".join(str(s) for s in sorted(seasons))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ---------- team model ----------

def _weight(league, game_date, ref_date):
    try:
        days = (datetime.fromisoformat(str(ref_date)[:10])
                - datetime.fromisoformat(str(game_date)[:10])).days
    except ValueError:
        return 1.0
    return 0.5 ** (max(0, days) / HALF_LIFE_DAYS.get(league, 540))


def _collapse(key):
    """'ny rangers rangers' -> 'ny rangers' (a doubled nickname in some
    source files)."""
    words = key.split()
    return " ".join(w for i, w in enumerate(words) if i == 0 or w != words[i - 1])


def _team_variants(name):
    k = _collapse(_team_name_key(name or ""))
    out = {k}
    if k.startswith("new york "):
        out.add("ny " + k[9:])
    elif k.startswith("ny "):
        out.add("new york " + k[3:])
    return out


_TEAM_IDX = {}


def _team_index(att):
    hit = _TEAM_IDX.get(id(att))
    if hit and hit[0] is att:
        return hit[1]
    idx = defaultdict(list)
    for stored in att:
        for v in _team_variants(stored):
            idx[v].append(stored)
    if len(_TEAM_IDX) > 64:
        _TEAM_IDX.clear()
    _TEAM_IDX[id(att)] = (att, idx)
    return idx


def team_names(params, name):
    """Every stored rating name for one team.

    Dec 17 2026: boards spell teams the Odds API way ("St Louis Blues",
    "Utah Mammoth") and history files spelled them several ways across
    seasons ("St. Louis Blues", "Boston" and "Boston Bruins", "NY Rangers
    Rangers"), so a third of NHL games got no test-model number and some
    teams' ratings were split in two. This finds the exact name, spelling
    variants, renames, and the city-only entry when no other stored team
    shares that city."""
    att = (params or {}).get("att") or {}
    if not name or not att:
        return []
    idx = _team_index(att)
    found = [name] if name in att else []
    for v in _team_variants(name):
        found += idx.get(v, [])
    base = _collapse(_team_name_key(name))
    for alias in TEAM_ALIASES.get(base, ()):
        found += idx.get(alias, [])
    words = base.split()
    for cut in range(len(words) - 1, 0, -1):
        city = " ".join(words[:cut])
        if city in idx:
            nick = words[-1]
            others = [k for k in idx if k.startswith(city + " ")
                      and k.split()[-1] != nick]
            if not others:
                found += idx[city]
            break
    return list(dict.fromkeys(found))


def team_rating(params, name):
    """(attack, defense) for a team, combining every stored entry for it
    (geometric mean), or None when the model doesn't know the team."""
    names_ = team_names(params, name)
    if not names_:
        return None
    att, dfn = params["att"], params["def"]
    la = [math.log(max(1e-6, float(att[n]))) for n in names_]
    ld = [math.log(max(1e-6, float(dfn.get(n, 1.0)))) for n in names_]
    return math.exp(sum(la) / len(la)), math.exp(sum(ld) / len(ld))


def _unify_team_names(names_):
    """{raw name: one name} so a team spelled two ways in one fit
    ("Boston" and "Boston Bruins") gets one rating."""
    keys = {n: _collapse(_team_name_key(n)) for n in names_}
    by_key = defaultdict(list)
    for n, k in keys.items():
        by_key[k].append(n)
    canon = {}
    for k, group in by_key.items():
        longer = sorted({kk for kk in by_key if kk.startswith(k + " ")})
        nicks = {kk.split()[-1] for kk in longer}
        target_key = longer[0] if len(nicks) == 1 else k
        target = sorted(by_key[target_key], key=len)[-1]
        for n in group:
            canon[n] = target
    return canon


def fit_team_model(league, games, ref_date=None):
    """Attack/defense ratings by iterative proportional fitting on
    recency-weighted final scores. games: warehouse game rows (dicts
    with home_team/away_team/home_score/away_score/game_date).
    Returns compact params or None when there is too little data."""
    rows = [g for g in games or []
            if _num(g.get("home_score")) is not None
            and _num(g.get("away_score")) is not None
            and g.get("home_team") and g.get("away_team")]
    canon = _unify_team_names({g["home_team"] for g in rows}
                              | {g["away_team"] for g in rows})
    rows = [dict(g, home_team=canon[g["home_team"]],
                 away_team=canon[g["away_team"]]) for g in rows]
    counts = defaultdict(int)
    for g in rows:
        counts[g["home_team"]] += 1
        counts[g["away_team"]] += 1
    rows = [g for g in rows if counts[g["home_team"]] >= MIN_TEAM_GAMES
            and counts[g["away_team"]] >= MIN_TEAM_GAMES]
    if len(rows) < 40:
        return None
    counts = defaultdict(int)  # recount: filtered games carry no weight
    for g in rows:
        counts[g["home_team"]] += 1
        counts[g["away_team"]] += 1
    ref = ref_date or max(str(g["game_date"])[:10] for g in rows)
    teams = sorted({g["home_team"] for g in rows}
                   | {g["away_team"] for g in rows})
    att = {t: 1.0 for t in teams}
    dfn = {t: 1.0 for t in teams}
    wsum = sum(_weight(league, g["game_date"], ref) for g in rows)
    league_avg = sum(_weight(league, g["game_date"], ref)
                     * (g["home_score"] + g["away_score"]) / 2
                     for g in rows) / max(wsum, 1e-9)
    # Home edge: weighted home-minus-away scoring ratio, shrunk.
    hw_ = sum(_weight(league, g["game_date"], ref) * g["home_score"]
              for g in rows)
    aw_ = sum(_weight(league, g["game_date"], ref) * g["away_score"]
              for g in rows)
    home_edge = min(1.25, max(0.85, (hw_ / max(aw_, 1e-9)) ** 0.5))
    for _ in range(30):
        # Both venues in one pass: looping home then away rebuilt num/den per
        # side, so the away pass overwrote the home one and each rating used
        # half the games (Dec 23 2026 review).
        num, den = defaultdict(float), defaultdict(float)
        for g in rows:
            w = _weight(league, g["game_date"], ref)
            for t, o, scored, base in (
                    (g["home_team"], g["away_team"], g["home_score"], league_avg * home_edge),
                    (g["away_team"], g["home_team"], g["away_score"], league_avg / home_edge)):
                num[t] += w * scored
                den[t] += w * base * dfn[o]
        for t in teams:
            if den[t] > 0:
                att[t] = min(2.5, max(0.3, num[t] / den[t]))
        num, den = defaultdict(float), defaultdict(float)
        for g in rows:
            w = _weight(league, g["game_date"], ref)
            for t, o, allowed, base in (
                    (g["away_team"], g["home_team"], g["home_score"], league_avg * home_edge),
                    (g["home_team"], g["away_team"], g["away_score"], league_avg / home_edge)):
                num[t] += w * allowed
                den[t] += w * base * att[o]
        for t in teams:
            if den[t] > 0:
                dfn[t] = min(2.5, max(0.3, num[t] / den[t]))
        # Normalize so ratings stay identified (mean attack = 1).
        mean_att = sum(att.values()) / len(att)
        for t in teams:
            att[t] /= mean_att
            dfn[t] *= mean_att
    # Residual dispersion: margin and total sd, and their correlation,
    # so moneyline/spread/total/team-total come from one distribution.
    margins, totals, weights = [], [], []
    for g in rows:
        eh, ea = expected_scores({"league_avg": league_avg,
                                  "home_edge": home_edge,
                                  "att": att, "def": dfn},
                                 g["home_team"], g["away_team"],
                                 bool(g.get("neutral_site")))
        margins.append((g["home_score"] - g["away_score"]) - (eh - ea))
        totals.append((g["home_score"] + g["away_score"]) - (eh + ea))
        weights.append(_weight(league, g["game_date"], ref))

    def wsd(xs):
        mu = sum(w * x for w, x in zip(weights, xs)) / sum(weights)
        return math.sqrt(sum(w * (x - mu) ** 2
                             for w, x in zip(weights, xs)) / sum(weights))
    margin_sd, total_sd = wsd(margins), wsd(totals)
    cov = sum(w * a * b for w, a, b in zip(weights, margins, totals)) \
        / sum(weights)
    corr = cov / (margin_sd * total_sd) if margin_sd and total_sd else 0.0
    att_out = {t: round(att[t], 4) for t in teams}
    def_out = {t: round(dfn[t], 4) for t in teams}
    for abbr, full in NFL_TEAM_NAMES.items():
        if abbr in att_out and full not in att_out:
            att_out[full] = att_out[abbr]
            def_out[full] = def_out[abbr]
    return {
        "league_avg": round(league_avg, 3),
        "home_edge": round(home_edge, 4),
        "att": att_out, "def": def_out,
        "margin_sd": round(max(margin_sd, 1.0), 3),
        "total_sd": round(max(total_sd, 1.0), 3),
        "margin_total_corr": round(min(0.9, max(-0.9, corr)), 3),
        "games": len(rows), "ref_date": ref,
        "team_games": {t: counts[t] for t in teams},
    }


def expected_scores(params, home, away, neutral=False):
    edge = 1.0 if neutral else params["home_edge"]
    ah, dh = team_rating(params, home) or (1.0, 1.0)
    aa, da = team_rating(params, away) or (1.0, 1.0)
    eh = params["league_avg"] * edge * ah * da
    ea = params["league_avg"] / edge * aa * dh
    return eh, ea


def team_prob(params, home, away, market, side, point=None, neutral=False):
    """Challenger probability for a team market, or None if the teams
    are unknown to the model (never guess a rating)."""
    if not params or team_rating(params, home) is None \
            or team_rating(params, away) is None:
        return None
    eh, ea = expected_scores(params, home, away, neutral)
    margin_mu, total_mu = eh - ea, eh + ea
    if market == "Moneyline":
        p_home = 1 - _N.cdf((0 - margin_mu) / params["margin_sd"])
        return _clip(p_home if side == "home" else 1 - p_home)
    if market == "Spread" and point is not None:
        # point is the selected team's spread (negative = favored).
        mu = margin_mu if side == "home" else -margin_mu
        return _clip(1 - _N.cdf((-point - mu) / params["margin_sd"]))
    if market == "Game Total" and point is not None:
        p_over = 1 - _N.cdf((point - total_mu) / params["total_sd"])
        return _clip(p_over if side == "over" else 1 - p_over)
    if market == "Team Total" and point is not None:
        mu = eh if side == "home" else ea
        # Team-score sd from margin/total variances: Var(team) =
        # (Var(total)+Var(margin)+2Cov)/4 for home, minus for away.
        cov = params["margin_total_corr"] * params["margin_sd"] \
            * params["total_sd"]
        var = (params["total_sd"] ** 2 + params["margin_sd"] ** 2
               + (2 * cov if side == "home" else -2 * cov)) / 4
        sd = math.sqrt(max(var, 0.25))
        p_over = 1 - _N.cdf((point - mu) / sd)
        return _clip(p_over if side in ("home", "over") else 1 - p_over)
    return None


# ---------- player model ----------

def _opportunity_value(stats, opp_key):
    """Read one opportunity stat or sum a composite opportunity definition."""
    if opp_key is None:
        return 1.0
    keys = opp_key if isinstance(opp_key, (tuple, list)) else (opp_key,)
    values = [_num((stats or {}).get(key)) for key in keys]
    known = [value for value in values if value is not None]
    # Some box-score feeds omit zero-valued stat columns (e.g. no targets).
    # Use available components, but don't turn an entirely absent row into 0.
    return sum(known) if known else None


def _market_stat_value(stats, stat_keys, opp_key):
    """Read market output without confusing a missing stat with a true zero.

    A missing component is only safely zero when its matching opportunity
    count is explicitly zero. If the player had opportunities but the result
    stat is absent, the row is incomplete and must not train the rate/model.
    Composite stat/opportunity definitions are paired by position.
    """
    stats = stats or {}
    stat_keys = tuple(stat_keys or ())
    opp_keys = (tuple(opp_key) if isinstance(opp_key, (tuple, list))
                else (opp_key,) if opp_key is not None else ())
    total = 0.0
    for index, key in enumerate(stat_keys):
        value = _num(stats.get(key))
        if value is not None:
            total += value
            continue
        matching_opp = (opp_keys[index] if len(opp_keys) == len(stat_keys)
                        else opp_keys[0] if len(stat_keys) == 1 and opp_keys
                        else None)
        opportunity = _num(stats.get(matching_opp)) if matching_opp else None
        if opportunity == 0:
            continue
        return None
    return total


def fit_player_model(league, player_rows, ref_date=None,
                     min_games=MIN_PLAYER_GAMES, keep=MAX_PLAYERS_STORED,
                     by_opportunity=False):
    """Per-player opportunity + shrunk per-opportunity rate + dispersion
    for each main market. player_rows: warehouse player rows with a
    stats dict. Returns {market: {player_key: projection}} plus league
    priors; projections carry mean/sd for the next game."""
    markets = PLAYER_MARKETS.get(league) or {}
    rows = [r for r in player_rows or []
            if r.get("played") and isinstance(r.get("stats"), dict)
            and r.get("player_key")]
    if len(rows) < 50 or not markets:
        return None
    ref = ref_date or max(str(r["game_date"])[:10] for r in rows)
    out = {}
    for market, (stat_keys, opp_key) in markets.items():
        per_player = defaultdict(list)
        league_num = league_den = 0.0
        # Dec 17 2026: names can be shared ("S. Aho" in the NHL files, two
        # Michael Carters in the NFL). With player ids we can see it: in
        # each market the key goes to the player with nearly all its games
        # (the receiver, not the linebacker with no targets); when no one
        # player does, the key is left out rather than mixing two players.
        counts = defaultdict(lambda: defaultdict(int))
        for r in rows:
            if r.get("player_id"):
                o = _opportunity_value(r["stats"], opp_key)
                if o is not None and o > 0:
                    counts[r["player_key"]][str(r["player_id"])] += 1
        owner, ambiguous = {}, set()
        for k, by_id in counts.items():
            if len(by_id) < 2:
                continue
            top_id, top_n = max(by_id.items(), key=lambda kv: kv[1])
            if top_n >= 0.9 * sum(by_id.values()):
                owner[k] = top_id
            else:
                ambiguous.add(k)
        for r in rows:
            pk = r["player_key"]
            if pk in ambiguous or (pk in owner and r.get("player_id")
                                   and str(r["player_id"]) != owner[pk]):
                continue
            stats = r["stats"]
            opp = _opportunity_value(stats, opp_key)
            if opp is None or opp < 0:
                continue
            val = _market_stat_value(stats, stat_keys, opp_key)
            # Missing result stats with nonzero/unknown opportunity are not
            # zeros. Exclude the row for this market instead of biasing its
            # league prior and player projection downward.
            if val is None:
                continue
            w = _weight(league, r["game_date"], ref)
            # A played game with an explicit zero-opportunity stat is still
            # part of the player's workload distribution. Excluding it makes
            # projected minutes/targets conditional on getting an opportunity
            # and systematically inflates low-usage players' next-game means.
            per_player[r["player_key"]].append(
                (w, opp, val, r.get("player_name") or ""))
            # Rate estimation has no denominator at zero opportunity; keep
            # those games in workload/variance, not in the rate numerator.
            if opp > 0:
                league_num += w * val
                league_den += w * opp
        if league_den <= 0:
            continue
        prior_rate = league_num / league_den
        projections = {}
        for key, games in per_player.items():
            if len(games) < min_games:
                continue
            wsum = sum(w for w, _, _, _ in games)
            opp_mu = sum(w * o for w, o, _, _ in games) / wsum
            # Opportunity uncertainty: weighted sd, floored so a locked
            # role still carries some minutes risk.
            opp_sd = math.sqrt(sum(w * (o - opp_mu) ** 2
                                   for w, o, _, _ in games) / wsum)
            opp_sd = max(opp_sd, 0.12 * opp_mu)
            eff_games = wsum  # recency-weighted sample size
            rate_num = (sum(w * v for w, _, v, _ in games)
                        + SHRINK_GAMES * prior_rate * opp_mu)
            rate_den = (sum(w * o for w, o, _, _ in games)
                        + SHRINK_GAMES * opp_mu)
            # A player with zero recorded opportunities in every game has
            # no personal per-opportunity denominator. Retain the league
            # prior as the neutral rate; the zero workload still projects 0.
            rate = rate_num / rate_den if rate_den > 0 else prior_rate
            mean = rate * opp_mu
            # Conditional production variance: weighted residual second
            # moment around the rate x opportunity expectation. Keep a
            # Poisson-like floor for count markets / sparse histories.
            residual_var = sum(w * (v - rate * o) ** 2
                               for w, o, v, _ in games) / wsum
            residual_var = max(residual_var, mean, 0.05)
            # Law of total variance:
            # Var(Y) = E[Var(Y|opportunity)] +
            #          Var(E[Y|opportunity]).
            # The old max(residual_var, (rate*opp_sd)^2) selected only the
            # larger component and systematically discarded the other,
            # making the shadow distribution too narrow and its tails too
            # confident. These are separate variance components, so add.
            opportunity_var = (rate * opp_sd) ** 2
            var = residual_var + opportunity_var
            projections[key] = {
                "name": games[-1][3], "mean": round(mean, 3),
                "sd": round(math.sqrt(var), 3),
                "opp_mu": round(opp_mu, 2), "games": len(games),
                "eff_games": round(eff_games, 1),
            }
        if projections:
            # Keep the most relevant players (largest projections) so
            # the settings blob stays compact.
            # by_opportunity (this season's fit): keep who plays the most,
            # so role players with props (low means) are not cut.
            rank = (lambda kv: (-kv[1]["opp_mu"], -kv[1]["mean"])) \
                if by_opportunity and opp_key is not None \
                else (lambda kv: -kv[1]["mean"])
            top = sorted(projections.items(), key=rank)[:keep]
            out[market] = {"prior_rate": round(prior_rate, 5),
                           "players": dict(top), "ref_date": ref,
                           "count": (league, market) in COUNT_MARKETS}
            if ambiguous:
                names_ = {_name_norm(r.get("player_name") or r["player_key"])
                          for r in rows if r["player_key"] in ambiguous}
                out[market]["ambiguous"] = sorted(names_)
    return out or None


_ABBREV = re.compile(r"^[A-Za-z]\.\s*[A-Za-z]")


def _name_norm(name):
    """Letters only: "C. McDavid", "C.McDavid" and "c mcdavid" agree."""
    return re.sub(r"[^a-z]", "", str(name or "").lower())
_PIDX = {}


def _initials_index(players):
    hit = _PIDX.get(id(players))
    if hit and hit[0] is players:
        return hit[1]
    idx = defaultdict(list)
    for key, proj in players.items():
        name = str((proj or {}).get("name") or "").strip()
        if not _ABBREV.match(name):
            continue
        # From the name, not the key: player_key joins a "D." initial to
        # the last name ("D. Strome" -> "dstrome").
        rest = _player_key(name.split(".", 1)[1]).split()
        if rest:
            idx[(name[0].lower(), rest[-1])].append(key)
    if len(_PIDX) > 256:
        _PIDX.clear()
    _PIDX[id(players)] = (players, idx)
    return idx


def _merge_proj(projs):
    """One projection from several entries for the same player, by games."""
    if len(projs) == 1:
        return projs[0]
    g = [max(float(p.get("games") or 1), 1.0) for p in projs]
    tot = sum(g)
    mean = sum(w * float(p["mean"]) for w, p in zip(g, projs)) / tot
    ex2 = sum(w * (float(p["sd"]) ** 2 + float(p["mean"]) ** 2)
              for w, p in zip(g, projs)) / tot
    out = dict(projs[0])
    out.update(mean=mean, sd=math.sqrt(max(ex2 - mean * mean, 1e-6)),
               games=int(tot),
               eff_games=sum(float(p.get("eff_games") or p.get("games") or 0)
                             for p in projs))
    return out


def player_proj(market_model, player_key):
    """One player's projection in a market, or None.

    Dec 17 2026: the NHL box-score files name players "A. Fox", so none of
    the NHL player props on the boards ("Adam Fox") matched. When the full
    name has no entry, entries stored under an initial and the same last
    name are used (combined by games when a source spelled them twice)."""
    players = (market_model or {}).get("players") or {}
    proj = players.get(player_key)
    if proj:
        return proj
    words = str(player_key or "").split()
    if len(words) < 2 or not players:
        return None
    keys = _initials_index(players).get((words[0][0], words[-1])) or []
    projs = [players[k] for k in keys if players.get(k)]
    # Entries under one name ("C. McDavid" stored as "cmcdavid" and
    # "c mcdavid" by different seasons) are one player; entries under
    # different names ("A. Fox", "A.Foxx") are not guessed between.
    if not projs or len({_name_norm(p.get("name")) for p in projs}) != 1:
        return None
    return projs[0] if len(projs) == 1 else _merge_proj(projs)


def anytime_prob(player_model, market, player_key, side):
    """P(at least one) from a per-game rate (Anytime TD), Poisson."""
    proj = player_proj((player_model or {}).get(market), player_key)
    if not proj:
        return None
    p = 1 - math.exp(-max(0.0, float(proj["mean"])))
    return _clip(p if side in ("yes", "over") else 1 - p)


def _count_prob(mean, sd, side, point):
    """Count-tail probability with overdispersion and push conditioning.

    Uses Poisson when variance is at/below the mean and a negative-binomial
    distribution when variance exceeds the mean. Integer lines exclude the
    push outcome, matching sportsbook settlement; half-lines need no adjustment.
    """
    mean, sd, point = _num(mean), _num(sd), _num(point)
    if mean is None or sd is None or point is None or mean < 0 or sd < 0:
        return None
    if point < 0:
        return 1.0 if side == "over" else 0.0
    k = math.floor(point)
    if k > 10000:
        return None
    variance = sd * sd
    if mean <= 1e-12:
        cdf, push = 1.0, 1.0 if point == 0 else 0.0
    else:
        if variance > mean + 1e-9:
            shape = mean * mean / (variance - mean)
            # log1p and the direct failure probability avoid cancellation
            # when the fitted variance is only slightly above the mean.
            ratio = mean / (shape + mean)
            term = math.exp(-shape * math.log1p(mean / shape))
            def advance(value, index):
                return value * (index + shape) / (index + 1) * ratio
        else:
            term = math.exp(-mean)
            ratio = mean
            def advance(value, index):
                return value * ratio / (index + 1)
        cdf = term
        for index in range(k):
            term = advance(term, index)
            cdf += term
        push = term if point == k else 0.0
    denominator = 1.0 - push
    if denominator <= 1e-12:
        return None
    p_over = (1.0 - cdf) / denominator
    p_under = (cdf - push) / denominator
    p = p_over if side == "over" else p_under
    return _clip(min(1.0, max(0.0, p)))


def player_prob(player_model, market, player_key, side, point, league=None):
    """P(over/under point) from the fitted distribution, or None."""
    if not player_model or point is None:
        return None
    market_model = player_model.get(market)
    proj = player_proj(market_model, player_key)
    if not proj:
        return None
    # Old shadow states persisted before this feature have no explicit count
    # marker. Infer from the caller's league so they upgrade without waiting
    # for a warehouse fingerprint change/refit.
    is_count = (market_model.get("count") if isinstance(market_model, dict)
                and "count" in market_model else (league, market) in COUNT_MARKETS)
    if is_count:
        return _count_prob(proj.get("mean"), proj.get("sd"), side, point)
    if _num(proj.get("sd")) is None or proj["sd"] <= 0:
        return None
    p_over = 1 - _N.cdf((float(point) - proj["mean"]) / proj["sd"])
    return _clip(p_over if side == "over" else 1 - p_over)


# ---------- walk-forward grading on loaded history ----------

def walk_forward_history(league, games, player_rows, seasons):
    """Train on earlier loaded seasons, test on the newest one. Returns
    history_backtest rows (challenger vs actual; current/market absent
    for historical games, so the gate honestly reports it cannot pass
    on history alone -- live shadow picks supply those comparisons)."""
    seasons = sorted(seasons)
    if len(seasons) < 2:
        return []
    test_season = seasons[-1]
    train_games = [g for g in games
                   if season_of_date(league, g["game_date"]) < test_season]
    test_games = [g for g in games
                  if season_of_date(league, g["game_date"]) == test_season]
    train_dates = [str(g["game_date"]) for g in train_games] + \
        [str(r["game_date"]) for r in player_rows
         if (season_of_date(league, r["game_date"]) or 0) < test_season]
    cutoff = max(train_dates) if train_dates else f"{test_season - 1}-01-01"
    rows = []
    team = fit_team_model(league, train_games)
    if team:
        for g in test_games:
            if _num(g.get("home_score")) is None:
                continue
            p = team_prob(team, g["home_team"], g["away_team"],
                          "Moneyline", "home",
                          neutral=bool(g.get("neutral_site")))
            if p is not None and g["home_score"] != g["away_score"]:
                rows.append({
                    "league": league, "market": "Moneyline",
                    "commence_time": str(g["game_date"]),
                    "event_id": g.get("espn_event_id"),
                    "outcome": 1 if g["home_score"] > g["away_score"] else 0,
                    "challenger_prob": p,
                    "feature_cutoff": cutoff,
                })
            eh, ea = expected_scores(team, g["home_team"], g["away_team"],
                                     bool(g.get("neutral_site")))
            line = round((eh + ea) * 2) / 2
            p = team_prob(team, g["home_team"], g["away_team"],
                          "Game Total", "over", point=line,
                          neutral=bool(g.get("neutral_site")))
            total = g["home_score"] + g["away_score"]
            if p is not None and total != line:
                rows.append({
                    "league": league, "market": "Game Total",
                    "commence_time": str(g["game_date"]),
                    "event_id": g.get("espn_event_id"),
                    "outcome": 1 if total > line else 0,
                    "challenger_prob": p,
                    "feature_cutoff": cutoff,
                })
    train_players = [r for r in player_rows
                     if (season_of_date(league, r["game_date"]) or 0)
                     < test_season]
    test_players = [r for r in player_rows
                    if season_of_date(league, r["game_date"]) == test_season]
    player = fit_player_model(league, train_players)
    if len(test_players) > 20000:
        stride = len(test_players) / 20000
        test_players = [test_players[int(i * stride)]
                        for i in range(20000)]
    if player:
        for market, (stat_keys, opp_key) in \
                (PLAYER_MARKETS.get(league) or {}).items():
            for r in test_players:
                if not r.get("played"):
                    continue
                proj = (player.get(market) or {}).get("players", {}) \
                    .get(r.get("player_key"))
                if not proj:
                    continue
                # Synthetic line at the prior projection: a distribution
                # calibration test, explicitly not a market test.
                line = round(proj["mean"] * 2) / 2
                if line == proj["mean"]:
                    line += 0.5
                # Missing stat fields are not zero performances. Only
                # treat an absent component as zero when its matching
                # opportunity count is explicitly zero; otherwise exclude
                # this observation from the historical distribution grade.
                actual = _market_stat_value(r.get("stats"), stat_keys, opp_key)
                if actual is None or actual == line:
                    continue
                p = player_prob(player, market, r["player_key"],
                                "over", line, league=league)
                if p is not None:
                    rows.append({
                        "league": league, "market": market,
                        "commence_time": str(r["game_date"]),
                        "event_id": r.get("espn_event_id"),
                        "outcome": 1 if actual > line else 0,
                        "challenger_prob": p,
                        "feature_cutoff": cutoff,
                    })
    return rows


# ---------- live shadow picks ----------

def period_params(team, league, period):
    """The full-game team model scaled to one period (1H, 1Q, 1P...), or
    None when the league has no share for it."""
    share = (PERIOD_SHARE.get(league) or {}).get(period)
    if not team or not share:
        return None
    root = math.sqrt(share)
    return dict(team, league_avg=team["league_avg"] * share,
                margin_sd=max(team["margin_sd"] * root, 0.5),
                total_sd=max(team["total_sd"] * root, 0.5))


POISSON_PERIOD = ("NHL",)


def poisson_over(lam, point, side):
    """P(total over/under point) for a Poisson count; pushes (whole-number
    lines) are left out, as books refund them."""
    lam = max(1e-6, float(lam))
    k = math.floor(float(point))
    term, cdf = math.exp(-lam), 0.0
    for i in range(k + 1):
        if i:
            term *= lam / i
        cdf += term
    p_push = term if float(point) == k else 0.0
    p_over = 1.0 - cdf
    p_under = cdf - p_push
    tot = p_over + p_under
    if tot <= 0:
        return None
    p = (p_over if side == "over" else p_under) / tot
    return _clip(p)


def _split_market(market):
    """'1H Total' -> ('1H', 'Game Total'); 'Spread' -> (None, 'Spread')."""
    m = re.match(r"^([1-4][HQP])\s+(.+)$", market or "")
    if not m:
        return None, market
    return m.group(1), _PERIOD_BASE.get(m.group(2))


def shadow_prob_for_pick(league_params, pick):
    """Challenger probability for one upcoming highlighted pick row
    (props_picks shape), or None when the challenger cannot price it.
    Side conventions match core: team markets side home/away or
    over/under; props side over/under (yes/no for Anytime TD) with
    selection = player name. Period lines (1H/1Q/1P) use the full-game
    model scaled by PERIOD_SHARE."""
    if not league_params:
        return None
    market = pick.get("market") or ""
    side = str(pick.get("side") or "").lower()
    point = _num(pick.get("point"))
    team = league_params.get("team")
    period, base = _split_market(market)
    if period:
        team = period_params(team, pick.get("sport"), period)
        market = base or ""
    if market in TEAM_MARKETS and team:
        home, away = pick.get("home_team"), pick.get("away_team")
        sel = str(pick.get("selection") or "")
        if not sel and side not in ("over", "under", "home", "away"):
            sel = str(pick.get("side") or "")  # board rows: side = team
        if market in ("Moneyline", "Spread"):
            tside = "home" if sel == home else "away" if sel == away \
                else side if not sel and side in ("home", "away") else None
            if tside is None:
                return None
            return team_prob(team, home, away, market, tside, point=point)
        if market == "Game Total":
            if side not in ("over", "under"):
                return None
            if period and pick.get("sport") in POISSON_PERIOD and point is not None:
                # One hockey period averages about two goals: a normal
                # curve overrates "over 1.5" there, so count goals.
                if team_rating(team, home) is None or team_rating(team, away) is None:
                    return None
                eh, ea = expected_scores(team, home, away)
                return poisson_over(eh + ea, point, side)
            return team_prob(team, home, away, market, side, point=point)
        if market == "Team Total":
            tside = "home" if sel == home else "away" if sel == away \
                else None
            if tside is None:
                return None
            p_over = team_prob(team, home, away, market, tside, point=point)
            if p_over is None:
                return None
            return p_over if side == "over" else _clip(1 - p_over)
    if period:
        return None
    player = league_params.get("player")
    if player and market in (PLAYER_MARKETS.get(pick.get("sport")) or {}):
        key = _player_key(pick.get("selection") or "")
        if market == "Anytime TD":
            return anytime_prob(player, market, key, side)
        return player_prob(player, market, key,
                           "over" if side == "over" else "under", point,
                           league=pick.get("sport"))
    return None


# ---------- whole-board shadow pricing ----------
# Dec 17 2026: the live stream above only prices highlighted picks, and
# after a day it had 7 waiting and 0 graded, so the 200-game promotion
# check was months away. Every row on every pre-game board now gets the
# challenger's chance stamped in its saved metadata (_meta_shadow_prob)
# when the board is built, before the game. Grading copies the board into
# props_outcomes as usual, so thousands of graded shadow rows arrive each
# night with no extra table and no extra odds credits. Priced pre-game
# with the parameters in use at that moment, so nothing leaks from the
# game being graded. It never feeds the live chance.
LIVE_TTL = 1800
_LIVE = {"t": None, "params": None}


def live_params(get_setting, clock=time.monotonic):
    """The challenger parameters in use, reloaded at most every LIVE_TTL
    seconds. {} when there are none or they cannot be read."""
    t = _LIVE["t"]
    if _LIVE["params"] is not None and t is not None and clock() - t < LIVE_TTL:
        return _LIVE["params"]
    try:
        params = effective_params(_parse_state(get_setting(STATE_KEY)))
    except Exception:
        params = {}
    _LIVE.update(t=clock(), params=params if isinstance(params, dict) else {})
    return _LIVE["params"]


def board_shadow_prob(sport, row, get_setting, home=None, away=None):
    """The challenger's chance for one board row, or None. Never raises."""
    try:
        params = live_params(get_setting).get(sport)
        if not params or not isinstance(row, dict):
            return None
        pick = {"sport": sport, "market": row.get("market"),
                "selection": row.get("selection"), "side": row.get("side"),
                "point": row.get("point"),
                "home_team": home or row.get("home_team") or row.get("home"),
                "away_team": away or row.get("away_team") or row.get("away")}
        p = shadow_prob_for_pick(params, pick)
        return round(p, 4) if p is not None and 0 < p < 1 else None
    except Exception:
        return None


BOARD_SHADOW_DAYS = 21
BOARD_SHADOW_CAP = 30000


def board_shadow_rows(sb, now, deadline, clock=time.monotonic):
    """Graded board rows that carry a pre-game challenger chance, newest
    BOARD_SHADOW_DAYS days, in the history_backtest row shape."""
    since = (now - timedelta(days=BOARD_SHADOW_DAYS)).isoformat()
    rows = _paged(sb, "props_outcomes", {
        "select": "pick_key,sport,event_id,market,selection,side,point,commence_time,prob,"
                  "market_prob,result,board_pulled_at,"
                  "shadow:book_probs->>_meta_shadow_prob,"
                  "role_shift:book_probs->>_meta_role_shift",
        "book_probs->>_meta_shadow_prob": "not.is.null",
        "result": "in.(win,loss)",
        "commence_time": f"gte.{since}",
        "order": "commence_time.asc,pick_key.asc",   # tied tip times need a tie-breaker, or pages repeat and skip rows
    }, cap=BOARD_SHADOW_CAP, deadline=deadline, clock=clock)
    out = []
    for r in rows:
        ch = _num(r.get("shadow"))
        cur = _num(r.get("prob"))
        if ch is None or not 0 < ch < 1 or cur is None:
            continue
        feature = r.get("role_shift")
        if isinstance(feature, str):
            try:
                feature = json.loads(feature)
            except (TypeError, ValueError):
                feature = None
        out.append({
            "league": r.get("sport"), "market": r.get("market"),
            "pick_key": r.get("pick_key"),
            "selection": r.get("selection"), "side": r.get("side"),
            "point": r.get("point"),
            "commence_time": r.get("commence_time"),
            "event_id": r.get("event_id"),
            "outcome": 1 if r.get("result") == "win" else 0,
            "current_prob": cur if cur <= 1 else cur / 100.0,
            "market_prob": _num(r.get("market_prob")),
            "challenger_prob": ch,
            "feature_cutoff": r.get("board_pulled_at"),
            "role_shift": feature if isinstance(feature, dict) else None,
        })
    return out


ROLE_SHIFT_SHADOW_DAYS = 120
ROLE_SHIFT_SHADOW_CAP = 30000


def role_shift_board_rows(sb, now, deadline, clock=time.monotonic):
    """Point-in-time role snapshots from the existing graded outcome archive.

    Separate from the shorter general shadow report window so the role
    experiment can accumulate enough distinct games without widening every
    other challenger query. No new table or odds API request is involved.
    """
    since = (now - timedelta(days=ROLE_SHIFT_SHADOW_DAYS)).isoformat()
    rows = _paged(sb, "props_outcomes", {
        "select": "pick_key,sport,event_id,market,commence_time,prob,"
                  "market_prob,result,board_pulled_at,"
                  "shadow:book_probs->>_meta_shadow_prob,"
                  "role_shift:book_probs->>_meta_role_shift",
        "book_probs->>_meta_role_shift": "not.is.null",
        "book_probs->>_meta_shadow_prob": "not.is.null",
        "result": "in.(win,loss)",
        "commence_time": f"gte.{since}",
        "order": "commence_time.desc,pick_key.asc",
    }, cap=ROLE_SHIFT_SHADOW_CAP, deadline=deadline, clock=clock)
    out = []
    for row in rows:
        feature = row.get("role_shift")
        if isinstance(feature, str):
            try:
                feature = json.loads(feature)
            except (TypeError, ValueError):
                continue
        if not isinstance(feature, dict):
            continue
        challenger = _num(row.get("shadow"))
        current = _num(row.get("prob"))
        if challenger is None or not 0 < challenger < 1 or current is None:
            continue
        out.append({
            "league": row.get("sport"), "market": row.get("market"),
            "commence_time": row.get("commence_time"),
            "event_id": row.get("event_id"),
            "outcome": 1 if row.get("result") == "win" else 0,
            "current_prob": current if current <= 1 else current / 100.0,
            "market_prob": _num(row.get("market_prob")),
            "challenger_prob": challenger,
            "feature_cutoff": row.get("board_pulled_at"),
            "role_shift": feature,
        })
    return out


def grade_shadow_picks(shadow_rows, graded_by_key):
    """Attach results to stored shadow rows whose pick has graded.
    Pure: returns (rows, newly_graded)."""
    newly = 0
    for r in shadow_rows or []:
        if r.get("result") in ("win", "loss"):
            continue
        g = (graded_by_key or {}).get(r.get("pick_key"))
        if g and g.get("result") in ("win", "loss"):
            r["result"] = g["result"]
            r["graded_at"] = datetime.now(timezone.utc).isoformat()
            newly += 1
    return shadow_rows, newly


# ---------- pull integration ----------

def _paged(sb, table, params, cap, deadline, clock=time.monotonic):
    out, offset = [], 0
    while len(out) < cap and clock() < deadline:
        page = sb("GET", table, params={
            **params, "limit": "1000", "offset": str(offset)}) or []
        out += page
        if len(page) < 1000:
            break
        offset += 1000
    return out[:cap]


_GAME_COLS = ("league", "espn_event_id", "game_date", "season_year", "home_team",
              "away_team", "home_score", "away_score", "neutral_site", "source")
_PLAYER_COLS = ("league", "espn_event_id", "game_date", "player_id", "player_key",
                "player_name", "position", "team", "stats", "played", "starter", "source")


def _load_league(sb, league, seasons, deadline, clock=time.monotonic):
    """Old-season games and player rows for the training seasons: from the
    GitHub warehouse (warehouse_store) for the seasons it holds, Supabase for
    any it doesn't. Same columns, same filters either way."""
    try:
        import warehouse_store as ws
        have = set(ws.seasons("games", league)) if ws.available() else set()
    except Exception:
        ws, have = None, set()
    from_wh = [s for s in seasons if s in have]
    rest = [s for s in seasons if s not in have]
    games, players = [], []
    if from_wh:
        keep = set(from_wh)
        wh_games = ws.games(league, from_wh)
        wh_players = ws.players(league, from_wh)
        if wh_games is None or wh_players is None:
            # A missing/corrupt season file must not silently truncate
            # training: those seasons fall back to Supabase whole.
            rest = sorted(set(rest) | set(from_wh))
            from_wh = []
        else:
            games = [{k: r.get(k) for k in _GAME_COLS}
                     for r in wh_games
                     if str(r.get("source") or "").startswith("history")]
            players = [{k: r.get(k) for k in _PLAYER_COLS}
                       for r in wh_players
                       if str(r.get("source") or "").startswith("history")
                       and season_of_date(league, r.get("game_date")) in keep]
        players.sort(key=lambda r: str(r.get("game_date") or ""), reverse=True)
        games.sort(key=lambda r: str(r.get("game_date") or ""))
    if not rest:
        return games, players
    g2, p2 = _load_league_db(sb, league, rest, deadline, clock)
    return (sorted(games + g2, key=lambda r: str(r.get("game_date") or "")),
            sorted(players + p2, key=lambda r: str(r.get("game_date") or ""), reverse=True))


def _load_league_db(sb, league, seasons, deadline, clock=time.monotonic):
    games = _paged(sb, hw.GAMES_TABLE, {
        "select": "league,espn_event_id,game_date,season_year,home_team,"
                  "away_team,home_score,away_score,neutral_site,source",
        "league": f"eq.{league}",
        "season_year": "in.(" + ",".join(str(s) for s in seasons) + ")",
        "source": "like.history*",
        "order": "game_date.asc",
    }, cap=30000, deadline=deadline, clock=clock)
    players = _paged(sb, hw.PLAYERS_TABLE, {
        "select": "league,espn_event_id,game_date,player_id,player_key,"
                  "player_name,position,team,stats,played,starter,source",
        "league": f"eq.{league}", "source": "like.history*",
        "order": "game_date.desc",
    }, cap=300000, deadline=deadline, clock=clock)
    # Player rows carry no season_year; keep only training-grade seasons.
    keep = set(seasons)
    players = [r for r in players
               if season_of_date(league, r.get("game_date")) in keep]
    return games, players


def _parse_state(raw):
    try:
        s = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    except (ValueError, TypeError):
        s = {}
    if not isinstance(s, dict):
        s = {}
    return {
        "fingerprints": s.get("fingerprints") or {},
        "params": s.get("params") or {},
        "seasons": s.get("seasons") or {},
        "history_metrics": s.get("history_metrics") or {},
        "shadow_picks": s.get("shadow_picks") or [],
        "failures": s.get("failures") or {},
        "current": s.get("current") if isinstance(s.get("current"), dict) else {},
    }


def learned_seasons(league, grade, state):
    """Seasons the challenger should learn from: the warehouse's current
    training-grade seasons plus every season it already learned from.

    Seasons only ever get added. On Dec 17 2026 the warehouse marker
    listed fewer finished seasons than the model had already trained on,
    and a refit then shrank the NFL team model to one season. Seasons
    that passed the gate once stay in; their game results are kept in
    the database and their raw rows in the history-archive release."""
    seasons = set(grade.get(league) or [])
    seasons |= set(state["seasons"].get(league) or [])
    seasons |= set((state["history_metrics"].get(league) or {})
                   .get("seasons") or [])
    return sorted(s for s in seasons if isinstance(s, int))


def _decay(league, from_iso, to_iso):
    return _weight(league, from_iso or to_iso, to_iso)


def _hist_ref(hist):
    team = (hist or {}).get("team") or {}
    if team.get("ref_date"):
        return str(team["ref_date"])[:10]
    for mk in ((hist or {}).get("player") or {}).values():
        if isinstance(mk, dict) and mk.get("ref_date"):
            return str(mk["ref_date"])[:10]
    return None


def merge_team(league, hist, cur, today):
    """History ratings blended with this season's, per team by games."""
    if not cur:
        return hist
    if not hist:
        return cur
    w_team = HIST_TEAM_GAMES.get(league, 15) * _decay(
        league, hist.get("ref_date"), today)
    counts = cur.get("team_games") or {}
    att, dfn = dict(hist["att"]), dict(hist["def"])
    # NFL fits store each team under its abbreviation and a copy under
    # the full name: blend the abbreviation once, then copy it again.
    copies = {full: abbr for abbr, full in NFL_TEAM_NAMES.items()
              if abbr in cur["att"] and full in cur["att"]}
    for t in cur["att"]:
        if t in copies:
            continue
        n = float(counts.get(t) or 0)
        old = team_rating(hist, t)
        for absorbed in team_names(hist, t):
            att.pop(absorbed, None)
            dfn.pop(absorbed, None)
        if old is None or n <= 0:
            att[t], dfn[t] = cur["att"][t], cur["def"][t]
            continue
        w = w_team + n
        att[t] = round(math.exp((w_team * math.log(old[0])
                                 + n * math.log(cur["att"][t])) / w), 4)
        dfn[t] = round(math.exp((w_team * math.log(old[1])
                                 + n * math.log(cur["def"][t])) / w), 4)
    for full, abbr in copies.items():
        att[full], dfn[full] = att[abbr], dfn[abbr]
    n_games = float(cur.get("games") or 0)
    w_games = w_team * max(1, len(cur["att"]) - len(copies)) / 2

    def mix(k):
        return (w_games * float(hist[k]) + n_games * float(cur[k])) \
            / max(w_games + n_games, 1e-9)
    out = dict(hist, att=att, **{"def": dfn})
    for k in ("league_avg", "home_edge", "margin_sd", "total_sd",
              "margin_total_corr"):
        if k in hist and k in cur:
            out[k] = round(mix(k), 4)
    out["ref_date"] = cur.get("ref_date") or hist.get("ref_date")
    out["games"] = int(hist.get("games") or 0) + int(n_games)
    return out


def merge_player(league, hist, cur, today, hist_ref=None):
    """History projections blended with this season's, per player."""
    if not cur:
        return hist
    if not hist:
        return cur
    out = {}
    for market in set(hist) | set(cur):
        h, c = hist.get(market), cur.get(market)
        if not c:
            out[market] = h
            continue
        if not h:
            out[market] = c
            continue
        w0 = _decay(league, h.get("ref_date") or hist_ref, today)
        cap = HIST_PLAYER_GAMES.get(league, 20)
        hist_players = h.get("players") or {}
        players = dict(hist_players)
        # Names this season's ids show are two players: history under that
        # name can't say whose it is.
        amb = set(c.get("ambiguous") or [])
        for k, p in hist_players.items():
            if _name_norm((p or {}).get("name") or k) in amb:
                players.pop(k, None)
        hist_players = dict(players)
        by_norm = defaultdict(list)
        for k, p in hist_players.items():
            by_norm[_name_norm((p or {}).get("name") or k)].append(k)
        initials = _initials_index(hist_players)
        buckets = defaultdict(int)
        for key in (c.get("players") or {}):
            w_ = key.split()
            if len(w_) >= 2:
                buckets[(w_[0][0], w_[-1])] += 1
        for key, cp in (c.get("players") or {}).items():
            words = key.split()
            same = by_norm.get(_name_norm((cp or {}).get("name") or key)) or []
            if key in hist_players or same:
                # The same name under every key spelling seasons used
                # ("cmcdavid" and "c mcdavid") is one player.
                match = list(dict.fromkeys(
                    ([key] if key in hist_players else []) + same))
            elif len(words) >= 2 and buckets[(words[0][0], words[-1])] == 1:
                # Full name to one stored initial entry ("Adam Fox" to
                # "A. Fox"); two current players sharing an initial and
                # last name can't say whose it is.
                bucket = initials.get((words[0][0], words[-1])) or []
                match = bucket if len(bucket) == 1 else []
            else:
                match = []
            if not match:
                players[key] = cp
                continue
            hp = _merge_proj([hist_players[k2] for k2 in match])
            for k2 in match:
                if k2 != key:
                    players.pop(k2, None)
            wh = min(float(hp.get("eff_games") or hp.get("games") or 0), cap) * w0
            wc = float(cp.get("games") or 0)
            if wh + wc <= 0:
                players[key] = cp
                continue
            mean = (wh * hp["mean"] + wc * cp["mean"]) / (wh + wc)
            ex2 = (wh * (hp["sd"] ** 2 + hp["mean"] ** 2)
                   + wc * (cp["sd"] ** 2 + cp["mean"] ** 2)) / (wh + wc)
            players[key] = dict(cp, mean=round(mean, 3),
                                sd=round(math.sqrt(max(ex2 - mean * mean,
                                                       0.05)), 3))
        out[market] = dict(c, players=players)
    return out


def effective_params(state, today=None):
    """{league: {"team", "player"}}: the history-trained model blended with
    this season's fit where one exists. Computed when read; the saved state
    keeps the two apart so a refresh never counts a season twice."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    out = {}
    current = state.get("current") or {}
    for league in set(state.get("params") or {}) | set(current):
        hist = (state.get("params") or {}).get(league) or {}
        cur = current.get(league) or {}
        # Once the history fit itself covers this season, blending it in
        # again would count those games twice.
        if cur.get("season") in ((state.get("seasons") or {}).get(league) or []):
            cur = {}
        if not (cur.get("team") or cur.get("player")):
            out[league] = hist
            continue
        try:
            out[league] = {
                "team": merge_team(league, hist.get("team"), cur.get("team"),
                                   today),
                "player": merge_player(league, hist.get("player"),
                                       cur.get("player"), today,
                                       _hist_ref(hist)),
            }
        except Exception:
            out[league] = hist
    return out


def current_due(state, now):
    """Leagues whose this-season fit is due, oldest first."""
    due = []
    for league in CURRENT_LEAGUES:
        c = (state.get("current") or {}).get(league) or {}
        try:
            last = datetime.fromisoformat(str(
                (c.get("tried_at") if c.get("error") else None)
                or c.get("at") or c.get("tried_at")))
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            last = None
        if c.get("fit_version") != PLAYER_FIT_VERSION:
            due.append((datetime.min.replace(tzinfo=timezone.utc), league))
            continue
        wait = (CURRENT_RETRY_H if c.get("error") or c.get("fit_status") in
                ("partial", "insufficient_data") else CURRENT_EVERY_H)
        if last is None or (now - last).total_seconds() >= wait * 3600:
            due.append((last or datetime.min.replace(tzinfo=timezone.utc),
                        league))
    return [lg for _, lg in sorted(due)]


def _history_refit_deadline(deadline, state, now, remaining_s):
    """Reserve enough pull time for a due current-season fit.

    Historical warehouse refits can consume the whole shadow budget while
    loading archived seasons. When a current-season fit is due and the pull
    has enough time to do both jobs, cap the history step so it cannot
    routinely starve the versioned current-season refresh.
    """
    reserve = CURRENT_MIN_BUDGET_S + 30
    if remaining_s >= reserve + 1 and current_due(state, now):
        return deadline - reserve
    return deadline


CURRENT_FETCH_TIMEOUT_S = 45


def _bounded(fn, seconds, on_timeout):
    """fn() in a worker thread, or on_timeout once `seconds` pass, so a
    slow download can't hold up the odds pull. A late result is dropped."""
    import threading
    box = {}

    def run():
        try:
            box["v"] = fn()
        except Exception as e:  # fit_current already catches; belt and braces
            box["v"] = dict(on_timeout, error=str(e)[:200])
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(1.0, float(seconds)))
    return box.get("v", on_timeout)


def _load_current(unit):
    return hw.load_unit(unit, fetch_text_fn=lambda u: hw.fetch_text(
        u, timeout=CURRENT_FETCH_TIMEOUT_S))


def fit_current(league, now, load_unit=None, log=print):
    """Download and fit this season for one league. Returns the entry
    saved under state["current"][league]."""
    load_unit = load_unit or _load_current
    season = season_of_date(league, now.date().isoformat())
    stamp = now.isoformat()
    try:
        games, players, _notes = load_unit(f"{league}:{season}")
    except Exception as e:
        return {"tried_at": stamp, "season": season, "error": str(e)[:200]}
    today = now.date().isoformat()
    games = [g for g in games or [] if str(g.get("game_date") or "")[:10] < today
             and _num(g.get("home_score")) is not None
             and _num(g.get("away_score")) is not None]
    players = [r for r in players or [] if r.get("played")
               and str(r.get("game_date") or "")[:10] < today]
    team = fit_team_model(league, games)
    player = fit_player_model(league, players,
                              min_games=CURRENT_MIN_PLAYER_GAMES,
                              keep=CURRENT_MAX_PLAYERS, by_opportunity=True)
    log(f"shadow trainer: this season {league} {season}: {len(games)} games, "
        f"{len(players)} player rows")
    fit_status = ("ready" if team and player else
                  "partial" if team or player else "insufficient_data")
    market_coverage = {}
    for market, model in (player or {}).items():
        projections = (model or {}).get("players") or {}
        market_coverage[market] = {
            "players": len(projections),
            "player_games": sum(int(p.get("games") or 0)
                                for p in projections.values()
                                if isinstance(p, dict)),
        }
    return {"at": stamp, "season": season, "fit_version": PLAYER_FIT_VERSION,
            "fit_status": fit_status,
            "games": len(games), "player_rows": len(players),
            "player_markets": market_coverage,
            "team_markets": list(TEAM_MARKETS) if team else [],
            "team": team, "player": player}


def maybe_run(get_setting, save_setting, sb, budget_s=240,
              clock=time.monotonic, log=print, now=None):
    """One bounded shadow-trainer pass. Never raises. Returns a small
    summary dict (also saved as the plain-English status)."""
    now = now or datetime.now(timezone.utc)
    summary = {"retrained": [], "shadow_made": 0, "shadow_graded": 0,
               "skipped": None}
    try:
        deadline = clock() + budget_s
        marker = hw._parse_marker(get_setting(hw.MARKER_KEY))
        grade = training_grade_seasons(marker)
        state = _parse_state(get_setting(STATE_KEY))
        # Keep an expensive historical archive load from consuming the
        # time reserved for a due current-season fit-version refresh.
        history_deadline = _history_refit_deadline(
            deadline, state, now, deadline - clock())
        # 1. Refit at most one stale league per pull (most seasons
        #    waiting first), so chunk arrivals trigger learning without
        #    starving the odds pull.
        stale = []
        for league in LEAGUES:
            seasons = learned_seasons(league, grade, state)
            if seasons and state["fingerprints"].get(league) \
                    != fingerprint(league, seasons):
                stale.append((len(seasons), league, seasons))
        stale.sort(reverse=True)
        if stale and clock() < history_deadline:
            _, league, seasons = stale[0]
            games, players = _load_league(sb, league, seasons, history_deadline,
                                          clock)
            if clock() >= history_deadline:
                # Loading ate the budget; defer the refit to the next
                # pull (fingerprint unchanged, so it retries) rather
                # than letting unbounded fit CPU overrun the pull.
                log(f"shadow trainer: {league} load used the budget; "
                    "refit deferred to next pull")
                games = players = None
            team = fit_team_model(league, games) if games else None
            player = fit_player_model(league, players) if players else None
            # Never trade a trained model for an empty fit: after the
            # Dec 17 2026 cleanup the raw history rows are archived
            # outside the database, so a refit can see far less data
            # than the saved params were trained on. Keep what was
            # learned for any part the new fit couldn't produce.
            old = state["params"].get(league) or {}
            team = team or old.get("team")
            player = player or old.get("player")
            if (team or player) and (team, player) != (old.get("team"),
                                                       old.get("player")):
                state["params"][league] = {"team": team, "player": player}
                state["seasons"][league] = seasons
                state["fingerprints"][league] = fingerprint(league, seasons)
                hist_rows = (walk_forward_history(league, games, players,
                                                  seasons)
                             if clock() < history_deadline else [])
                if hist_rows:
                    rep = history_backtest.walk_forward(hist_rows)
                    state["history_metrics"][league] = {
                        "test_rows": rep.get("scored_rows", rep["test_rows"]),
                        "challenger": rep["pooled"]["challenger"],
                        "sample_strength": rep["sample_strength"],
                        "seasons": seasons,
                    }
                summary["retrained"].append(league)
                log(f"shadow trainer: refit {league} from "
                    f"{len(seasons)} season(s), {len(games)} games, "
                    f"{len(players)} player rows")
            else:
                log(f"shadow trainer: {league} history too thin to fit yet")
        # 1b. This season's games: one league per pull, about once a day.
        summary["this_season"] = None
        if clock() < deadline - CURRENT_MIN_BUDGET_S:
            due = current_due(state, now)
            if due:
                league = due[0]
                entry = _bounded(lambda: fit_current(league, now, log=log),
                                 deadline - clock() - CURRENT_MIN_BUDGET_S / 2,
                                 {"tried_at": now.isoformat(),
                                  "season": season_of_date(league, now.date().isoformat()),
                                  "error": "this season's download took too long"})
                old = state["current"].get(league) or {}
                if entry.get("error") and (old.get("team") or old.get("player")) \
                        and old.get("season") == entry.get("season"):
                    # A failed download keeps the last good fit.
                    entry = dict(old, tried_at=entry["tried_at"],
                                 error=entry["error"])
                elif old.get("season") == entry.get("season"):
                    # Keep any part this refresh couldn't fit (a short or
                    # empty file) and retry sooner.
                    missing = [k for k in ("team", "player")
                               if not entry.get(k) and old.get(k)]
                    for k in missing:
                        entry[k] = old[k]
                    if missing:
                        entry.update(tried_at=entry.get("at"),
                                     error="incomplete refresh: kept last "
                                     + " and ".join(missing) + " fit")
                        entry["at"] = old.get("at") or entry.get("at")
                state["current"][league] = entry
                summary["this_season"] = league
        eff = effective_params(state, now.date().isoformat())
        # 2. Shadow-price upcoming highlighted picks (never replacing
        #    the live probability; stored separately in settings).
        if eff and clock() < deadline:
            horizon = (now + timedelta(hours=36)).isoformat()
            picks = sb("GET", "props_picks", params={
                "select": "pick_key,sport,event_id,home_team,away_team,"
                          "commence_time,market,selection,side,point,"
                          "prob,market_prob,result",
                "result": "is.null",
                "commence_time": f"gte.{now.isoformat()}",
                "order": "commence_time.asc",
                "limit": "500",
            }) or []
            have = {r.get("pick_key") for r in state["shadow_picks"]}
            for pick in picks:
                if str(pick.get("commence_time") or "") > horizon:
                    continue
                if pick.get("pick_key") in have:
                    continue
                p = shadow_prob_for_pick(eff.get(pick.get("sport")), pick)
                if p is None:
                    continue
                state["shadow_picks"].append({
                    "pick_key": pick["pick_key"], "sport": pick.get("sport"),
                    "event_id": pick.get("event_id"),
                    "market": pick.get("market"),
                    "selection": pick.get("selection"),
                    "side": pick.get("side"), "point": pick.get("point"),
                    "commence_time": pick.get("commence_time"),
                    "challenger_prob": round(p, 4),
                    "current_prob": pick.get("prob"),
                    "market_prob": pick.get("market_prob"),
                    "made_at": now.isoformat(), "result": None,
                })
                summary["shadow_made"] += 1
        # 3. Grade shadow rows whose picks have graded.
        pending = [r for r in state["shadow_picks"]
                   if r.get("result") not in ("win", "loss")]
        if pending and clock() < deadline:
            graded = {}
            keys = [r["pick_key"] for r in pending if r.get("pick_key")]
            for i in range(0, len(keys), 40):
                chunk = ",".join('"' + k.replace('"', "") + '"'
                                 for k in keys[i:i + 40])
                for r in sb("GET", "props_picks", params={
                        "select": "pick_key,result",
                        "pick_key": f"in.({chunk})"}) or []:
                    graded[r["pick_key"]] = r
            state["shadow_picks"], summary["shadow_graded"] = \
                grade_shadow_picks(state["shadow_picks"], graded)
        # Prune: keep graded history for the gate, cap total size.
        state["shadow_picks"] = state["shadow_picks"][-MAX_SHADOW_PICKS:]
        # 4. Whole-board shadow grading: graded board bets that carried
        #    the challenger's pre-game chance (board_shadow_prob).
        board_rows = []
        if clock() < deadline:
            try:
                board_rows = board_shadow_rows(sb, now, deadline, clock=clock)
            except Exception as e:
                log(f"shadow trainer: board shadow read skipped ({e})")
        summary["board_graded"] = len(board_rows)
        role_rows = []
        status = build_status(state, grade, board_rows)
        # Independent expanding-window role-shift experiment. Every
        # correction is trained on earlier days and scored on later days.
        # The report is status-only: no learned adjustment is applied live.
        try:
            import role_shift_shadow
            old_status = get_setting(STATUS_KEY)
            if isinstance(old_status, str):
                try:
                    old_status = json.loads(old_status)
                except (TypeError, ValueError):
                    old_status = {}
            old_status = old_status if isinstance(old_status, dict) else {}
            old_report = old_status.get("role_shift_shadow")
            old_at = old_status.get("role_shift_last_at")
            cached_at = None
            try:
                cached_at = datetime.fromisoformat(
                    str(old_at).replace("Z", "+00:00"))
                if cached_at.tzinfo is None:
                    cached_at = cached_at.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                cached_at = None
            cache_age = now - cached_at if cached_at else None
            if (isinstance(old_report, dict) and cache_age is not None
                    and timedelta(0) <= cache_age < timedelta(hours=6)):
                role_report = old_report
                status["role_shift_shadow"] = role_report
                status["role_shift_last_at"] = old_at
                status["role_shift_snapshot_rows"] = old_status.get(
                    "role_shift_snapshot_rows", 0)
                summary["role_shift_shadow"] = {
                    "cached": True,
                    "snapshot_rows": old_status.get("role_shift_snapshot_rows", 0),
                    "groups": role_report.get("groups_n", 0),
                    "evaluated_rows": role_report.get("evaluated_rows", 0),
                    "promotion_ready": sum(
                        1 for x in role_report.get("groups", [])
                        if x.get("promotion_gate")),
                }
            else:
                role_rows = role_shift_board_rows(sb, now, deadline, clock=clock)
                role_report = role_shift_shadow.evaluate(role_rows)
                status["role_shift_shadow"] = role_report
                status["role_shift_last_at"] = now.isoformat()
                status["role_shift_snapshot_rows"] = len(role_rows)
                summary["role_shift_shadow"] = {
                    "cached": False, "snapshot_rows": len(role_rows),
                    "groups": role_report.get("groups_n", 0),
                    "evaluated_rows": role_report.get("evaluated_rows", 0),
                    "promotion_ready": sum(
                        1 for x in role_report.get("groups", [])
                        if x.get("promotion_gate")),
                }
        except Exception as _role_exc:
            if isinstance(status.get("role_shift_shadow"), dict):
                status["role_shift_shadow"]["last_error"] = str(_role_exc)[:180]
            else:
                status["role_shift_shadow"] = {
                    "error": str(_role_exc)[:180], "groups": []}
            log(f"shadow trainer: role-shift experiment skipped ({_role_exc})")
        if summary["retrained"] or summary["shadow_made"] \
                or summary["shadow_graded"] or summary["this_season"]:
            save_setting(STATE_KEY, json.dumps(state))
        if summary["retrained"] or summary["shadow_made"] \
                or summary["shadow_graded"] or board_rows or role_rows \
                or (summary.get("role_shift_shadow") and
                    not summary["role_shift_shadow"].get("cached")) \
                or summary["this_season"] \
                or not get_setting(STATUS_KEY):
            save_setting(STATUS_KEY, json.dumps(status))
        summary["status"] = status
    except Exception as e:
        summary["skipped"] = str(e)
        log(f"shadow trainer: skipped ({e})")
    return summary


def build_status(state, grade, board_rows=None):
    """Compact plain-English-ready status for the app banner. board_rows:
    graded whole-board shadow rows (board_shadow_rows), already in the
    history_backtest shape."""
    per_league = {}
    live_rows = [r for r in state.get("shadow_picks") or []
                 if r.get("result") in ("win", "loss")]
    board_rows = board_rows or []
    for league in LEAGUES:
        seasons = state.get("seasons", {}).get(league) or []
        graded = [{
            "league": league, "market": r.get("market"),
            "pick_key": r.get("pick_key"),
            "commence_time": r.get("commence_time"),
            "event_id": r.get("event_id"),
            "selection": r.get("selection") or r.get("player"),
            "side": r.get("side"), "point": r.get("point"),
            "outcome": 1 if r["result"] == "win" else 0,
            "current_prob": r.get("current_prob"),
            "market_prob": r.get("market_prob"),
            "challenger_prob": r.get("challenger_prob"),
            "feature_cutoff": r.get("made_at"),
        } for r in live_rows if r.get("sport") == league]
        board = [r for r in board_rows if r.get("league") == league]
        # A board row and a highlighted pick can be the same bet; the
        # board copy wins so one bet counts once. Include the actual
        # selection/side/line: several players can share an event, market,
        # timestamp, and even an identical rounded challenger probability.
        def _bet_identity(r):
            # pick_key is the canonical cross-table identity. Fall back to
            # the full prop tuple for older saved shadow rows without it.
            key = r.get("pick_key")
            if key not in (None, ""):
                return ("pick_key", str(key))
            return ("prop", r.get("event_id"), r.get("market"),
                    r.get("selection") or r.get("player"),
                    r.get("side"), r.get("point"), r.get("commence_time"))
        seen = {_bet_identity(r) for r in board}
        graded = board + [r for r in graded if _bet_identity(r) not in seen]
        entry = {
            "seasons": len(seasons),
            "seasons_loaded": len(grade.get(league) or []),
            "graded_shadow": len(graded),
            "graded_shadow_games": len({r.get("event_id") for r in graded
                                        if r.get("event_id")}),
            "history_test_rows": (state.get("history_metrics", {})
                                  .get(league) or {}).get("test_rows", 0),
        }
        cur = (state.get("current") or {}).get(league) or {}
        if cur:
            entry["this_season"] = cur.get("season")
            entry["this_season_fit_version"] = cur.get("fit_version")
            entry["this_season_fit_current"] = (
                cur.get("fit_version") == PLAYER_FIT_VERSION)
            entry["this_season_fit_status"] = cur.get("fit_status") or (
                "ready" if cur.get("team") and cur.get("player") else
                "partial" if cur.get("team") or cur.get("player") else "unknown")
            entry["this_season_games"] = int(cur.get("games") or 0)
            entry["this_season_player_rows"] = int(cur.get("player_rows") or 0)
            entry["this_season_player_markets"] = (
                cur.get("player_markets")
                if isinstance(cur.get("player_markets"), dict) else {})
            entry["this_season_team_markets"] = (
                cur.get("team_markets")
                if isinstance(cur.get("team_markets"), list) else [])
            entry["this_season_at"] = cur.get("at") or cur.get("tried_at")
            if cur.get("error"):
                entry["this_season_error"] = cur["error"]
        if graded:
            # Keep the pooled league summary for continuity, but calculate
            # promotion evidence independently for each league/market. A
            # strong Points sample must never lend its sample size to TDs.
            rep = history_backtest.walk_forward_by_group(graded)
            overall = rep["overall"]
            entry["gate_passed"] = overall["promotion_gate"]["passed"]
            entry["gate_reasons"] = overall["promotion_gate"]["reasons"]
            entry["pooled"] = overall["pooled"]
            entry["test_games"] = overall.get("test_games")
            market_reports = {}
            for group, market_rep in (rep.get("by_league_market") or {}).items():
                market_name = group.split("/", 1)[1] if "/" in group else group
                market_reports[market_name] = {
                    "test_rows": market_rep.get("test_rows", 0),
                    "test_games": market_rep.get("test_games", 0),
                    "sample_strength": market_rep.get("sample_strength"),
                    "promotion_gate": market_rep.get("promotion_gate") or {
                        "passed": False, "reasons": ["No promotion report"]},
                    "pooled": market_rep.get("pooled") or {},
                }
            entry["market_reports"] = market_reports
            entry["promotion_ready_markets"] = sorted(
                market for market, report in market_reports.items()
                if (report.get("promotion_gate") or {}).get("passed"))
        per_league[league] = entry
    return {"at": datetime.now(timezone.utc).isoformat(),
            "per_league": per_league,
            "shadow_pending": sum(
                1 for r in state.get("shadow_picks") or []
                if r.get("result") not in ("win", "loss"))}


def run_from_pull(core, log=print):
    """Wire maybe_run to the pull's Supabase access. Zero odds credits."""
    try:
        budget = float(os.environ.get("SHADOW_BUDGET_MIN") or 4) * 60
        if budget <= 0:
            raise ValueError
    except ValueError:
        log("shadow trainer: invalid SHADOW_BUDGET_MIN; using 4 min")
        budget = 240.0
    if not getattr(core, "SB_ON", False):
        log("shadow trainer: Supabase not configured; skipped")
        return {"skipped": "no supabase"}
    return maybe_run(core.setting, core.save_setting, core.sb,
                     budget_s=budget, log=log)
