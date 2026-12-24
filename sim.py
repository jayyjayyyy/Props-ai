"""Game simulator — Dimers-style: play each game 10,000 times and read every bet off the same runs.
Close calls at the price (bsim.common.close_call) get their game re-played 100,000 times.

Each run draws one game script from the team model (home margin and total, with the usual spread
of results for the sport), so the final score, both team totals, the first half / quarter and every
player's stat line come from the same game. That is what keeps them consistent with each other:
in a run where a team scores a lot, its scorers tend to have big nights; in a blowout the starters
sit late; in an NFL game a team that is way ahead runs the ball more and passes less.

Player stat lines:
  stat = base × (his team's points / projected)^elasticity × shared pace (both teams)
         × blowout minutes scenario (teammates together, bench opposite) × game-script tilt
         (NFL pass/run branching, NHL score state) × his own form, minutes draw and
         foul/questionable mixture that night × his team's passing game (passers/receivers).
  Every new multiplier is mean-1 (sample-centred or centred on the old deterministic
  cut), so the correlations move joint prices without moving each leg's own mean;
  their variance is spent out of the model's phi/sd budget in stat(), not added to it.
  The stacked multipliers can overshoot that budget on their own (Pass Yds: sim sd
  87 vs model 55 before this fix), so the combined log-multiplier is scaled down
  to a capped share of the budget and the residual draw takes the rest -- marginal
  mean/sd/P-at-line then match the model curve, with the shared factors still
  shared, just at loadings the model's own dispersion can afford.
  Combo stats are derived from their components drawn once per player
  (Pts+Reb+Ast = Points + Rebounds + Assists in every run, goals are a binomial
  slice of shots on goal, points are 3*3PM plus a residual), and every latent
  draw comes from a substream seeded by game+player+market, so leg order does
  not move a leg's price and a 0.01 margin nudge is a common-random-numbers
  nudge, not a new simulation.
then a normal draw (yards, points) or Poisson draw (counts) around that. The base is solved so the
simulator agrees with the stats model's chance at the line before the game-script effects, so the
sim only moves a prop where the game script itself says it should.

The same runs price same-game parlays: each leg is a number per run (his stat minus the line, the
margin plus the spread...), and a leg "hits" in the runs where that number clears the level that
matches the leg's own chance. So the legs keep their own probabilities and the simulated game
decides how often they land together.
"""
import hashlib
import math
import re

import numpy as np

import core
from bsim import periods
import sim_dist
from core import N, is_home_side, pkey, split_market, tkey
from bsim.common import DEEP_RUNS, close_call

RUNS = 10000
# This simulator's generation, saved with every result (_meta_sim_lv). 2: Dec 24 2026,
# NBA points and MLB hits stopped reading low next to a 3PM / Total Bases line.
# sim_cal.LIGHT_FIXED keeps results priced before that out of the learned lean.
VERSION = 2
SPORT = {  # margin SD, total SD (fallbacks when the team model has no projection)
    "NBA": (12.5, 19.0), "NCAAB": (11.0, 17.0), "NFL": (13.5, 13.5), "NCAAF": (16.0, 16.0),
    "NHL": (2.4, 2.3), "MLB": (4.2, 4.4),
}
try:  # history-fitted spreads of results (game_cal via teams.SPORT), same numbers the team model uses
    import teams as _teams
    for _lg, _cfg in _teams.SPORT.items():
        if _cfg.get("sd") and _cfg.get("tsd"):
            SPORT[_lg] = (float(_cfg["sd"]), float(_cfg["tsd"]))
except Exception:
    pass
# Market anchor for the game script. The team model's margin and total are
# blended toward what the books say (sharp-weighted no-vig consensus; Pinnacle
# and the exchanges first when they price the line, Kalshi's de-vigged quote
# when one is attached). Weight per (sport, market) is bsim.engine's BLEND:
# learned from graded bets by learn.pick_blend, prior 0.8 toward the market,
# the same prior the full-roster sim already used. Before this the light sim
# played every game from the pure rating model, whose margin misses run
# ~14 points in the NBA; the market's run ~12.
MARKET_PRIOR_W = 0.8
MARKET_SRC = "team model + market"
# How a stat rises with his team's scoring that night (1 = one for one).
ELAST = {
    "Points": 0.9, "Pts+Reb+Ast": 0.7, "Pts+Reb": 0.7, "Pts+Ast": 0.8, "Assists": 0.6, "3PM": 0.7,
    "Rebounds": 0.2, "Reb+Ast": 0.4, "Steals": 0.1, "Blocks": 0.1, "Turnovers": 0.2,
    "Pass Yds": 0.6, "Pass TDs": 1.0, "Completions": 0.4, "Rush Yds": 0.4, "Rec Yds": 0.6,
    "Receptions": 0.4, "Rush+Rec Yds": 0.5, "Anytime TD": 1.0,
    "Goals": 0.9, "Shots on Goal": 0.3, "PP Points": 0.8, "Blocked Shots": 0.0,
    "Hits": 0.5, "Total Bases": 0.6,
}
OPP_DRIVEN = {"Saves": 0.6, "Strikeouts": -0.4}   # driven by the OTHER team's scoring
BLOWOUT_AT = {"NBA": 15, "NCAAB": 17, "NFL": 17, "NCAAF": 21}
PASSING = {"Pass Yds", "Pass TDs", "Completions", "Rec Yds", "Receptions"}
RUSHING = {"Rush Yds"}
# Stats that move together when a team has a good or bad night. The shock is shared
# by teammates (and by sim.joint, which replays the same Game), mean 1 so each leg's
# own probability stays put.
TEAM_SHOCK = {"Points", "Assists", "3PM", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast", "Reb+Ast",
              "Goals", "Shots on Goal", "PP Points", "Pass Yds", "Pass TDs", "Rec Yds",
              "Receptions", "Rush Yds", "Anytime TD", "Rush+Rec Yds"}
TEAM_SD = 0.08
# Shared pace: one tempo draw for BOTH teams (a fast game lifts both sides'
# counting stats together, which team scoring alone only partly captures).
# Mean-1 lognormal, applied with a per-market loading, sample-centred so each
# leg's marginal mean is preserved.
PACE_SD = {"NBA": 0.05, "NCAAB": 0.05, "NHL": 0.04, "NFL": 0.04, "NCAAF": 0.04, "MLB": 0.03}
# Pace is part of why the total lands high or low, not an independent draw
# on top of it: the pace z loads on the game-total z (prior rho, not fitted)
# so player overs cohere with the Game Total leg in the same runs instead
# of only through team-score elasticity.
PACE_TOTAL_RHO = 0.5
PACE_LOADING = {
    "Points": 0.8, "Assists": 0.9, "Rebounds": 0.7, "3PM": 0.8, "Pts+Reb+Ast": 0.8,
    "Pts+Reb": 0.8, "Pts+Ast": 0.8, "Reb+Ast": 0.8, "Steals": 0.6, "Blocks": 0.6,
    "Turnovers": 0.8, "Shots on Goal": 0.9, "Goals": 0.7, "Saves": 0.8,
    "Blocked Shots": 0.6, "Hits": 0.5, "PP Points": 0.6,
    "Pass Yds": 0.5, "Pass TDs": 0.5, "Completions": 0.7, "Rush Yds": 0.6,
    "Rec Yds": 0.6, "Receptions": 0.7, "Rush+Rec Yds": 0.6, "Anytime TD": 0.5,
    "Total Bases": 0.6, "Strikeouts": 0.5,
}
# Foul trouble / early benching: a per-player mixture for NBA starters, shared
# across that player's legs. Mean-renormalised (his log already contains his
# usual rate of short nights; this only adds the joint downside scenario).
FOUL_P, FOUL_CUT = 0.08, 0.72
# Bench rotation bimodality: a non-starter's night is often either his usual
# run or a short/DNP-coach's-decision stint, not a smooth lognormal around
# the mean. Mean-1 mixture shared across his legs, spent from the same
# variance budget as every other multiplier.
BENCH_P, BENCH_CUT = 0.10, 0.50
# Teammate allocation: usage/targets/carries/rebounds/shots are a fixed-ish
# pie on a given night. Each registered player's latent allocation draw is
# centred on his team's mu-weighted average draw, so when the star's share
# spikes his teammates' shares dip in the same runs (and bench players rise
# together when the star sits). Mean-1 per player and spent from the model
# variance budget, so marginals stay the model's; only the joint moves.
# A lone registered player gets factor 1 exactly (his draw minus itself).
ALLOC_SD = {"scoring": 0.16, "rebounds": 0.14, "assists": 0.10,
            "targets": 0.18, "carries": 0.20, "shots": 0.14}
ALLOC_FAMILY = {  # market -> (family, mu scale to a common share unit)
    "Points": ("scoring", 1.0), "3PM": ("scoring", 3.0),
    "Rebounds": ("rebounds", 1.0), "Assists": ("assists", 1.0),
    "Rec Yds": ("targets", 1.0), "Receptions": ("targets", 12.0),
    "Rush Yds": ("carries", 1.0),
    "Shots on Goal": ("shots", 1.0), "Goals": ("shots", 8.0),
}
# Injury tag: same idea, graded by tag. The model already cut his mean
# for the tag (TAG_SCALE: doubtful 0.85, pending/questionable 0.95), so
# this is variance/correlation only, mean 1 -- but a doubtful player who
# suits up has a much wider minutes range than a probable one, and the
# old single 30%x0.70 mixture priced them identically. Priors, not fitted:
# (short-night probability, minutes cut in that scenario), renormalised
# to mean 1 by _mixture so marginals stay the model's.
INJURY_MIX = {"probable": (0.10, 0.85), "pending": (0.20, 0.80),
              "questionable": (0.30, 0.70), "day-to-day": (0.30, 0.70),
              "game-time": (0.30, 0.70), "gtd": (0.30, 0.70),
              "doubtful": (0.45, 0.60)}
QUESTIONABLE_P, QUESTIONABLE_CUT = INJURY_MIX["questionable"]
# Discrete injury event (priors, not fitted): on top of the short-night
# mixture, a tagged player has a small chance of a zero night in that run
# (early exit / late scratch after pricing) instead of only a constant
# expected-value deduction, which understates tail risk. The non-zero
# branch is renormalised on surviving runs so the mean stays the model's; only
# the shape gains its atom at zero. Pregame sits void the prop -- this
# prices the in-game/after-pricing tail the mixture cannot.
INJURY_ZERO = {"probable": 0.005, "pending": 0.02, "questionable": 0.03,
               "day-to-day": 0.03, "game-time": 0.03, "gtd": 0.03,
               "doubtful": 0.04}
# Parameter uncertainty: efficiency is sampled, not fixed. For rate
# markets the per-player form factor is a Beta draw around the typical
# rate (market: (rate, concentration kappa); priors, not fitted),
# normalised to mean 1 and spent from the variance budget like the
# lognormal form factor it replaces for these markets. Beta shape is
# bounded and skewed the way a shooting/conversion rate is; kappa sets
# how much estimation uncertainty the spread carries.
BETA_EFF = {"3PM": (0.36, 250.0), "Goals": (0.10, 600.0),
            "Receptions": (0.65, 150.0), "Points": (0.55, 300.0)}
# Score-state tempo (basketball priors, not fitted): pace drops when a
# team leads big (clock management / garbage time) and rises in a
# dead-even script (late fouling). Shared by both teams, mean-1, loaded
# like pace; blowout minutes remain the separate starter/bench effect.
STATE_TEMPO = {"NBA": (15.0, 0.05, 0.02), "NCAAB": (17.0, 0.05, 0.02)}


_STATUS_TAGS = ("out", "inactive", "doubtful", "questionable", "day-to-day",
                "game-time", "gtd", "pending", "probable")
# Cross-check severity: an "out" read from either source must win and
# flag the conflict, even though upstream gates normally void the leg
# before it reaches the sim. Zero/mixture priors for out/inactive are
# the doubtful values -- if such a leg is still priced, it gets at
# least the doubtful tail, never a clean read.
_STATUS_SEVERITY = {"out": 5, "inactive": 5, "doubtful": 4,
                    "questionable": 3, "day-to-day": 3, "game-time": 3,
                    "gtd": 3, "pending": 2, "probable": 1}


def _status_tag(status):
    s = str(status or "").lower()
    # "out" needs word boundaries ("without", "workout" are not outs).
    if re.search(r"\b(out|inactive|sidelined|will not play)\b", s):
        return "out"
    return next((t for t in _STATUS_TAGS[2:] if t in s), None)


def injury_mixture(status):
    """(p, cut) short-night mixture for an injury status, or None."""
    tag = _status_tag(status)
    if tag in ("out", "inactive"):
        tag = "doubtful"
    return INJURY_MIX[tag] if tag else None


def injury_zero_prob(status):
    """Discrete zero-night probability for an injury status (prior)."""
    tag = _status_tag(status)
    if tag in ("out", "inactive"):
        tag = "doubtful"
    return INJURY_ZERO[tag] if tag else 0.0


def crosscheck_status(*statuses):
    """Most severe injury tag across sources, plus a conflict flag.

    Single-source injury data is unreliable: when the model and the row
    disagree, price the more severe read and surface the disagreement
    instead of silently taking whichever came first."""
    tags = [t for t in (_status_tag(s) for s in statuses) if t]
    if not tags:
        return next((s for s in statuses if s), None), False
    worst = max(tags, key=lambda t: _STATUS_SEVERITY[t])
    return worst, len(set(tags)) > 1
# NFL script shock: one draw per team, pass and rush load with opposite signs,
# so a pass-heavy script is a run-light script in the same runs.
SCRIPT_SD = 0.10
# NHL score state: trailing teams shoot more, leading teams block/sit on it.
# Per goal of (own) margin; sample-centred, so only the conditional tilt bites.
NHL_STATE = {"Shots on Goal": -0.06, "Goals": -0.03, "Assists": -0.03, "Points": -0.03,
             "PP Points": -0.03, "Blocked Shots": 0.04, "Hits": 0.02, "Saves": 0.04}
# Empty-net / goalie-pull script: concentrated at a one-goal margin (half
# at two), not linear in the margin -- a 4-goal lead has no pull. Leading
# skaters get the empty-net look, trailing skaters shoot more, the leading
# goalie faces the push, the trailing goalie is on the bench for the pull
# so his saves stop. Priors, not fitted; sample-centred like NHL_STATE.
NHL_EMPTY_NET = {"Goals": 0.06, "Assists": 0.03, "Points": 0.04,
                 "Shots on Goal": -0.05, "Blocked Shots": 0.04, "Saves": 0.07}
# Sport-specific coherence factors (priors, not fitted; every factor is
# mean-1 / sample-centred and spent from the variance budget, so only
# joint prices move, never a leg's own marginal).
# MLB: one pitching-night factor per team. The starter's strikeouts load
# positive on his own team's factor; opposing batters' Hits/Total Bases
# load negative on it -- a dominant start is the same runs where the
# other lineup goes quiet, instead of the two legs only meeting through
# the score. Priors, not fitted.
MLB_PITCH_SD = 0.10
MLB_BATTER_LOAD = -0.8    # x MLB_PITCH_SD on the opposing pitching factor
# NHL shot volume: saves are shots against minus goals against, so the
# goalie must ride the SAME shot-volume draw as the opposing skaters'
# Shots on Goal (previously saves only met SOG through pace/score, and
# a saves over + opponent SOG over parlay priced too independent).
# Blocked shots also rise with shots against. Priors, not fitted.
NHL_SHOT_SD = 0.12
NHL_SHOT_LOAD = {"Shots on Goal": 1.0, "Goals": 0.6, "Assists": 0.5,
                 "Points": 0.5, "PP Points": 0.4}
NHL_AGAINST_LOAD = {"Saves": 1.3, "Blocked Shots": 0.8}
# NFL QB-receiver link: one passing-game factor per team with per-market
# loadings (replaces the flat shared factor). Anytime TD joins at a
# partial loading -- a receiver TD is usually a QB pass TD, a rushing TD
# is not, and the leg does not say which. Priors, not fitted.
PASS_LINK = {"Pass Yds": 1.0, "Completions": 0.85, "Rec Yds": 0.9,
             "Receptions": 0.85, "Pass TDs": 0.9, "Anytime TD": 0.65}
PASS_LINK_SD = 0.12
# Basketball overtime: close regulation games go to OT, and the extra
# period lifts BOTH teams' closers together (cross-team correlation the
# blowout factor cannot make). P(OT) decays with the simulated margin;
# starters gain roughly an OT's minutes share, bench players lose a
# little rotation. College: 5 OT minutes on a 40-minute game is a
# bigger share than 5 on 48, and 5-foul disqualification makes foul
# trouble and bench short-stints bite harder. Priors, not fitted.
OT_P0 = {"NBA": 0.20, "NCAAB": 0.18}        # P(OT) at a dead-even margin
OT_DECAY = {"NBA": 4.0, "NCAAB": 3.5}       # margin points per e-fold
OT_STARTER = {"NBA": 1.08, "NCAAB": 1.10}
OT_BENCH = {"NBA": 0.97, "NCAAB": 0.96}
FOUL_MIX = {"NBA": (FOUL_P, FOUL_CUT), "NCAAB": (0.11, 0.68)}
BENCH_MIX = {"NBA": (BENCH_P, BENCH_CUT), "NCAAB": (0.13, 0.45)}
PERIOD_F = {"1H": 0.5, "1Q": 0.25, "1P": 1 / 3}
PERIOD_SD = {"1H": 0.66, "1Q": 0.45, "1P": 0.55}
PERIOD_RHO = {"1H": 0.75, "1Q": 0.5, "1P": 0.55}   # how much the period tracks the full game
# Cap on the share of a leg's model variance budget (phi, or (sd/mu)^2) that
# the stacked game-script multipliers may spend. The rest stays in the
# residual draw: if the multipliers spent it all, the marginal would be a
# skewed lognormal with the right sd but P(over at the mean) ~4pp low.
MULT_BUDGET_SHARE = 0.40
# Combo markets derived from components drawn once per player per game.
COMBO_COMPONENTS = {
    "Pts+Reb+Ast": ("Points", "Rebounds", "Assists"),
    "Pts+Reb": ("Points", "Rebounds"),
    "Pts+Ast": ("Points", "Assists"),
    "Reb+Ast": ("Rebounds", "Assists"),
    "Rush+Rec Yds": ("Rush Yds", "Rec Yds"),
}
# Typical component shares of the combo mean, used only for components with
# no leg of their own on the board / in the parlay (known components keep
# their own mu and the unknown ones fill the remainder of the combo mean).
COMBO_SHARES = {
    "Pts+Reb+Ast": (0.60, 0.24, 0.16), "Pts+Reb": (0.71, 0.29),
    "Pts+Ast": (0.76, 0.24), "Reb+Ast": (0.60, 0.40),
    "Rush+Rec Yds": (0.55, 0.45),
}
NHL_POINTS_COMPONENTS = ("Goals", "Assists")   # NHL "Points" = goals + assists
NHL_POINTS_SHARES = (0.38, 0.62)
# Synthetic component legs (no leg of their own): typical dispersion.
_COMPONENT_CV = {"Points": 0.34, "Rush Yds": 0.45, "Rec Yds": 0.50}
_COMPONENT_PHI = {"Rebounds": 0.087, "Assists": 0.086, "Goals": 1.33}
# Physical floors for smooth stats (a normal draw can go below zero;
# flooring does not move P(over) at any posted line above the floor).
STAT_FLOOR = {"Points": 0.0, "Pts+Reb+Ast": 0.0, "Pts+Reb": 0.0, "Pts+Ast": 0.0,
              "Reb+Ast": 0.0, "Completions": 0.0, "Saves": 0.0,
              "Rush Yds": -10.0, "Rec Yds": -10.0, "Rush+Rec Yds": -10.0,
              "Pass Yds": -20.0}


def game_seed(*parts):
    """Stable per-game seed: same game reproduces, different games differ."""
    src = "|".join(str(x) for x in parts if x is not None)
    return int(hashlib.sha256(src.encode()).hexdigest()[:8], 16)


def _fin(v, default=None):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def market_weight(sport, market):
    """Weight on the market for the game script: learned BLEND when there is one, else the prior."""
    try:
        from bsim.engine import market_weight as _mw
        w = _fin(_mw(sport, market))
    except Exception:
        w = None
    w = MARKET_PRIOR_W if w is None else w
    return min(1.0, max(0.0, w))


def _row_prob(r):
    """The market's chance for this row (0-1): the sharp-book consensus when any
    sharp book or exchange priced the line, else the full no-vig consensus."""
    sharp = _fin(r.get("prob_sharp"))
    try:
        n_sharp = int(r.get("sharp_books") or 0)
    except (TypeError, ValueError):
        n_sharp = 0
    p = sharp if (sharp is not None and n_sharp >= 1) else None
    if p is None:
        p = _fin(r.get("prob_market"))
    if p is None:
        p = _fin(r.get("market_prob"))
    if p is None:
        return None
    p = p / 100.0 if p > 1 else p
    kq = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else None
    kf = _fin((kq or {}).get("fair"))
    if kf is not None and 0 < kf < 1 and r.get("sharp_books") in (None, 0):
        # No sharp sportsbook on the line: Kalshi's de-vigged quote shares the
        # anchor with the soft consensus instead of being ignored.
        p = 0.5 * p + 0.5 * kf
    return p if 0 < p < 1 else None


def market_anchor(sport, rows, sd, tsd):
    """What the books imply for the home margin and the total, read off the main
    lines: line + spread-of-results x z(market chance). Returns a dict with
    whichever of margin/total the board has, plus where each came from."""
    out = {}
    r0_ = rows[0] if rows else {}
    _home = lambda r: is_home_side(r.get("side"), r0_.get("home"), r0_.get("away"))
    sp = next((r for r in rows if r.get("market") == "Spread" and not r.get("alt")
               and _fin(r.get("point")) is not None and _home(r)), None)
    if sp is not None and _row_prob(sp) is not None and sd:
        z = N.inv_cdf(min(max(_row_prob(sp), 0.02), 0.98))
        out["margin"] = -_fin(sp["point"]) + sd * z
        out["margin_src"] = "sharp" if _fin(sp.get("prob_sharp")) is not None and sp.get("sharp_books") else "consensus"
    else:
        ml = next((r for r in rows if r.get("market") == "Moneyline" and not r.get("alt")
                   and _home(r) and _row_prob(r) is not None), None)
        if ml is not None and sd:
            z = N.inv_cdf(min(max(_row_prob(ml), 0.02), 0.98))
            out["margin"] = sd * z
            out["margin_src"] = "moneyline"
    tot = next((r for r in rows if r.get("market") == "Game Total" and not r.get("alt")
                and r.get("side") in ("Over", "Under") and _fin(r.get("point")) is not None
                and _fin(r.get("point")) > 0 and _row_prob(r) is not None), None)
    if tot is not None and tsd:
        p_over = _row_prob(tot) if tot.get("side") == "Over" else 1 - _row_prob(tot)
        z = N.inv_cdf(min(max(p_over, 0.02), 0.98))
        out["total"] = _fin(tot["point"]) + tsd * z
        out["total_src"] = "sharp" if _fin(tot.get("prob_sharp")) is not None and tot.get("sharp_books") else "consensus"
    return out


def game_params(sport, rows):
    """Projected home margin / total and their SDs: the team model blended toward the
    market's main lines when the board has them (market_anchor), the team model alone
    when it does not, else the market lines with the sport's spread of results."""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    for r in rows:
        g = (r.get("model") or {}).get("game") if isinstance(r.get("model"), dict) else None
        if g and all(_fin(g.get(k)) is not None for k in ("margin", "total", "sd", "tsd")) \
                and _fin(g.get("total")) > 0 and _fin(g.get("sd")) > 0 and _fin(g.get("tsd")) > 0:
            sd, tsd = min(_fin(g["sd"]), 100.0), min(_fin(g["tsd"]), 100.0)
            gp = {"sport": sport, "margin": _fin(g["margin"]), "total": _fin(g["total"]),
                  "sd": sd, "tsd": tsd, "src": "team model",
                  "model_margin": _fin(g["margin"]), "model_total": _fin(g["total"]),
                  "event_id": r.get("event_id"), "home": r.get("home"), "away": r.get("away"),
                  "commence": r.get("commence"),
                  "goalie_uncertain": any(r.get("goalie_uncertain") for r in rows)}
            try:
                mk = market_anchor(sport, rows, sd, tsd)
            except Exception:
                mk = {}
            if _fin(mk.get("margin")) is not None:
                w = market_weight(sport, "Spread")
                gp.update(mkt_margin=round(mk["margin"], 3), w_margin=w, margin_src=mk.get("margin_src"),
                          margin=(1 - w) * gp["margin"] + w * mk["margin"])
            if _fin(mk.get("total")) is not None and mk["total"] > 0:
                w = market_weight(sport, "Game Total")
                gp.update(mkt_total=round(mk["total"], 3), w_total=w, total_src=mk.get("total_src"),
                          total=(1 - w) * gp["total"] + w * mk["total"])
            if "mkt_margin" in gp or "mkt_total" in gp:
                gp["src"] = MARKET_SRC
            gp["margin"], gp["total"] = round(gp["margin"], 4), round(max(gp["total"], 0.5), 4)
            return gp
    sd, tsd = SPORT.get(sport, (12.0, 15.0))
    tot = next((_fin(r.get("point")) for r in rows if isinstance(r, dict)
                and r.get("market") == "Game Total" and not r.get("alt")
                and _fin(r.get("point")) is not None and _fin(r.get("point")) > 0), None)
    sp = next((r for r in rows if isinstance(r, dict) and r.get("market") == "Spread"
               and not r.get("alt") and _fin(r.get("point")) is not None
               and is_home_side(r.get("side"), r.get("home"), r.get("away"))), None)
    if tot is None:
        return None
    r0 = rows[0] if rows else {}
    return {"sport": sport, "margin": -_fin(sp["point"]) if sp else 0.0, "total": float(tot), "sd": sd,
            "tsd": tsd, "src": "market lines", "event_id": r0.get("event_id"),
            "home": r0.get("home"), "away": r0.get("away"), "commence": r0.get("commence"),
            "goalie_uncertain": any(r.get("goalie_uncertain") for r in rows)}


def _solve_mu(dist, line, side, p, sd, phi=0.0, shift=None):
    """The mean that gives chance p at this line (so the sim starts where the stats model is).

    It uses the same curve as the stats model: the wider negative binomial for counts whose
    games swing a lot (phi > 0), and the lopsided curve for yards and points where that is on."""
    import model
    p = min(max(p, 0.01), 0.99)
    p_over = p if side in ("Over", "Yes") else 1 - p
    if dist == "normal" and not shift:
        return line + sd * N.inv_cdf(p_over)
    if dist == "normal":
        lo, hi = line - 6 * sd, line + 6 * sd
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if 1 - model.skew_cdf(line, mid, sd, shift) < p_over else (lo, mid)
        return (lo + hi) / 2
    k = int(math.floor(line)) + 1  # need k or more
    whole = float(line).is_integer()
    def cond_over(mu):
        # p is push-conditional (model_prob); solve for the same quantity
        # or whole-line mus land systematically low/high.
        if whole:
            p_o = 1 - model.nb_cdf(k - 1, mu, phi or 0.0)
            p_u = model.nb_cdf(k - 2, mu, phi or 0.0)
            return p_o / (p_o + p_u) if p_o + p_u > 0 else 0.5
        return 1 - model.nb_cdf(k - 1, mu, phi or 0.0)
    lo, hi = 0.01, max(4.0, line * 4 + 4)
    # Extreme line/probability/phi can put the root past the first bracket;
    # bisection on a non-bracketing interval silently returns the cap.
    while cond_over(hi) < p_over and hi < 1e7:
        hi *= 2.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if cond_over(mid) < p_over else (lo, mid)
    return (lo + hi) / 2


def leg_params(r, gp, team_key=None):
    """What the simulator needs for one bet (small, so it can be saved with the board)."""
    if not isinstance(r, dict) or not r.get("market"):
        return None
    period, bm = split_market(r["market"])
    if period and period not in PERIOD_F:
        return None
    if r["market"] in core.TEAM_MARKETS:
        pt = _fin(r.get("point"))
        if pt is None and bm != "Moneyline":
            return None
        who = r.get("selection") if bm == "Team Total" else r.get("side")
        home_k, away_k = tkey(r.get("home", "")), tkey(r.get("away", ""))
        if bm in ("Game Total", "Team Total") and r.get("side") not in ("Over", "Under"):
            return None
        if bm == "Team Total" and tkey(who or "") not in (home_k, away_k):
            return None
        if bm in ("Spread", "Moneyline") and tkey(who or "") not in (home_k, away_k):
            return None
        return {"kind": "team", "base": bm, "period": period,
                "home": is_home_side(who, r.get("home"), r.get("away")),
                "side": r.get("side"), "point": pt}
    m = r.get("model")
    if not m or m.get("kind") == "team" or r.get("point") is None or "dist" not in m:
        return None
    if not team_key:
        return None
    team_home = team_key == tkey(r.get("home", ""))
    side = r.get("side")
    if side not in ("Over", "Under", "Yes", "No") or not r.get("selection"):
        return None
    # A NaN/inf model field must never become a saved sim_leg: NaN mu/sd
    # prices every run NaN and is invalid JSON for the board save. Reject
    # the leg (no sim) instead of simulating garbage.
    prob = _fin(m.get("prob"))
    if _fin(r.get("point")) is None or prob is None or not 0 < prob < 100:
        return None
    phi = _fin(m.get("phi"), 0.0)
    phi = min(max(phi, 0.0), 10.0)
    shift = _fin(m.get("skew_shift"))
    # DvP interaction (shape only): the model already moved his mean for
    # the matchup (dvp_scale in its stack), but a defense that allows a
    # lot to his position also lets his ceiling games happen, and a
    # stingy one compresses them. Scale dispersion by a damped prior
    # share of the DvP scale and re-solve mu at the adjusted spread, so
    # P(at the line) stays exactly the model's -- only the tails and
    # joint behaviour move. Prior, not fitted.
    dvp = _fin(m.get("dvp_scale"), 1.0)
    dvp = min(max(dvp, 0.5), 2.0)
    var_scale = min(max(1.0 + 0.5 * (dvp - 1.0), 0.90), 1.10)
    sd_raw = _fin(m.get("sd"))
    if sd_raw is None:
        return None
    sd_adj = max(sd_raw, 0.01) * math.sqrt(var_scale)
    phi_adj = phi * var_scale
    mu = _solve_mu(m["dist"], float(r["point"]), side, prob / 100, sd_adj, phi_adj, shift)
    if _fin(mu) is None:
        return None
    return {"kind": "prop", "market": r["market"], "dist": m["dist"], "mu": round(max(mu, 0.01), 3),
            "sd": round(sd_adj, 4), "phi": round(phi_adj, 4), "skew_shift": shift,
            "dvp_scale": round(dvp, 4),
            "home": team_home, "starter": m.get("starter", True),
            "minutes_cv": min(max(_fin(m.get("minutes_cv"), 0.0), 0.0), 0.35),
            "status": crosscheck_status(m.get("status"), r.get("status"))[0],
            "status_conflict": crosscheck_status(m.get("status"), r.get("status"))[1],
            "phi_source": m.get("phi_source"), "phi_n": m.get("phi_n"),
            "player": pkey(r["selection"]), "side": side, "point": float(r["point"]),
            "had_blowout": any(isinstance(c, dict) and c.get("key") == "blowout"
                               for c in m.get("checks", []) if isinstance(m.get("checks"), list))}


class Game:
    """One game played RUNS times. Draws are shared, so every bet reads the same game scripts."""

    def __init__(self, gp, runs=RUNS, seed=None):
        self.gp, self.runs = gp, runs
        if seed is None:
            # Seed excludes the continuous margin/total: they are inputs the
            # same latent game script is read at, so nudging the projection
            # by 0.01 moves prices by ~0.01 worth (common random numbers),
            # instead of reseeding the whole simulation.
            seed = game_seed(gp.get("sport"), gp.get("event_id"), gp.get("home"),
                             gp.get("away"), gp.get("commence"))
        self.seed = seed
        gp = dict(gp or {})
        gp["total"] = max(_fin(gp.get("total"), 0.0) or 0.0, 0.0)
        gp["margin"] = _fin(gp.get("margin"), 0.0) or 0.0
        gp["sd"] = min(max(_fin(gp.get("sd"), 12.0) or 12.0, 0.01), 100.0)
        gp["tsd"] = min(max(_fin(gp.get("tsd"), 15.0) or 15.0, 0.01), 100.0)
        self.gp = gp
        self.rng = self._rng("game")
        z_m, z_t = self.rng.standard_normal(runs), self.rng.standard_normal(runs)
        self.z_m, self.z_t = z_m, z_t
        self.M = gp["margin"] + gp["sd"] * z_m           # home margin
        self.T = np.maximum(gp["total"] + gp["tsd"] * z_t, 0)
        # A huge margin used to push one side below zero. Clip, then the other side keeps the points.
        self.H = np.maximum((self.T + self.M) / 2, 0)
        self.A = np.maximum((self.T - self.M) / 2, 0)
        # Keep margin/total coherent with the clipped scores: otherwise an
        # extreme-margin run has a negative implied team total on the
        # Spread/Team Total/Game Total legs while elasticity reads the
        # clipped H/A. Only the tail where a side would go below zero moves.
        self.T, self.M = self.H + self.A, self.H - self.A
        if gp.get("sport") in ("NHL", "MLB"):
            self._counts(gp, z_m, z_t)
        self._period, self._form, self._passing, self._team = {}, {}, {}, {}
        self._pace, self._blow_z, self._script_z = None, {}, {}
        self._pitch_z, self._shot_z, self._pass_z, self._ot_u = {}, {}, {}, None
        self._player_z, self._player_u, self._player_uq = {}, {}, {}
        self._beta_cache, self._state_tempo = {}, None
        self._alloc_groups = {}   # (home, family) -> {player: share weight}
        self._alloc_cache = {}    # (home, family, player) -> factor array
        # Component coherence: one canonical draw per (player, market),
        # registered up front by run()/joint() so combo legs derive from
        # the actual component legs regardless of pricing order. Alt legs
        # on the same stat are monotone transforms of the canonical draw.
        self._registered = {}   # (player, market) -> [lp, ...]
        self._canon_lp = {}     # (player, market) -> canonical lp
        self._draws = {}        # (player, market) -> (lp, array)
        self._alt_cache = {}    # (player, market, mu, sd, phi, dist) -> array
        self._draw_lam = {}     # (player, market) -> canonical Poisson rate or None
        self._team_f = {}       # (home, market, starter, had_blowout) -> shared multiplier
        self._sport_f = {}      # (home, market, starter) -> sport multiplier
        self._medians = {}      # id(draw) -> (draw, median); Over and Under read one draw

    def _rng(self, *parts):
        """Per-stream RNG seeded by game + stream identity (player, market,
        team...), never by draw order: permuting legs cannot move a price."""
        return np.random.default_rng(game_seed(self.seed, *parts))

    def register(self, lps):
        """Declare every prop leg that will be priced in this game, so the
        canonical draw for each (player, market) and the component legs a
        combo derives from are chosen from the whole set, deterministically,
        not from whichever leg happens to be priced first."""
        for lp in lps or []:
            if lp and lp.get("kind") == "prop":
                self._registered.setdefault((lp.get("player"), lp.get("market")), []).append(lp)
        for key, lst in self._registered.items():
            if key not in self._canon_lp:
                # Median-mu leg as canonical (alt ladders bracket it);
                # tie-breaks make the choice order-independent.
                ordered = sorted(lst, key=lambda l: (l.get("mu") or 0, l.get("sd") or 0,
                                                     l.get("phi") or 0, l.get("point") or 0))
                self._canon_lp[key] = ordered[len(ordered) // 2]
        # Allocation groups from the canonical legs (combo legs register
        # their components, so a PRA-only player still competes for share).
        # Rebuilt from scratch each register() call: deterministic in the
        # registered set, never in pricing order. A player with both Points
        # and 3PM legs counts once, at his larger share weight.
        groups = {}
        def _add(home, player, market, mu):
            fam = ALLOC_FAMILY.get(market)
            if not fam or not player or not mu or mu <= 0:
                return
            g = groups.setdefault((home, fam[0]), {})
            g[player] = max(g.get(player, 0.0), float(mu) * fam[1])
        for (player, market), lp in self._canon_lp.items():
            combo = self._combo_parts(lp)
            if combo:
                parts, shares = combo
                for m, sh in zip(parts, shares):
                    _add(lp.get("home"), player, m, float(lp.get("mu") or 0) * sh)
            else:
                _add(lp.get("home"), player, market, lp.get("mu"))
        self._alloc_groups = groups
        self._alloc_cache = {}

    def _counts(self, gp, z_m, z_t):
        """Hockey and baseball: each team scores a whole number of goals or runs, from the same
        curve as the team model (teams.score_grid), and a tie ends with one more for the winner.
        The draws follow the same game script (z_m, z_t), so periods and player stats still move
        with the final score. The team model's totals come from final scores, so empty-net goals
        are already in them."""
        import teams
        sport, runs = gp["sport"], self.runs
        tot, mar = max(gp["total"], 0.5), gp["margin"]
        mh, ma = max((tot + mar) / 2, 0.1), max((tot - mar) / 2, 0.1)
        # Regulation averages a little lower, so that with the tie goal they land on the projection.
        first = teams._grid(sport, mh, ma, 0.0)
        extra = sum((h + a) * v for (h, a), v in first.items()) - (mh + ma)
        f = max(0.5, (mh + ma - extra) / (mh + ma))
        mh, ma = mh * f, ma * f
        if gp.get("goalie_uncertain"):
            # Two plausible starters, neither named: same average, wider spread of goals.
            grng = self._rng("goalie-mix")
            mh = mh * np.exp(grng.normal(-0.01 / 2, 0.1, runs))
            ma = ma * np.exp(grng.normal(-0.01 / 2, 0.1, runs))
        s = math.sqrt(gp["sd"] ** 2 + gp["tsd"] ** 2) or 1.0
        erf = np.vectorize(math.erf)
        u_h = 0.5 * (1 + erf((gp["tsd"] * z_t + gp["sd"] * z_m) / s / math.sqrt(2)))
        u_a = 0.5 * (1 + erf((gp["tsd"] * z_t - gp["sd"] * z_m) / s / math.sqrt(2)))
        phi_, kmax = teams.SCORE_PHI[sport], (20 if sport == "NHL" else 30)

        def draw(mu, u):
            mus = np.broadcast_to(np.asarray(mu, dtype=float), u.shape)
            out = np.empty(u.shape)
            # A handful of rounded means covers every run; one cumulative table for each.
            keys = np.round(mus, 2)
            for m_ in np.unique(keys):
                sel = keys == m_
                cdf = np.cumsum(teams._nb_pmf(float(m_), phi_, kmax))
                out[sel] = np.minimum(np.searchsorted(cdf, u[sel]), kmax)
            return out
        H, A = draw(mh, u_h), draw(ma, u_a)
        tie = H == A
        hw = self._rng("tie").random(runs) < (np.asarray(mh) / (np.asarray(mh) + np.asarray(ma)))
        if sport == "NHL":
            # Final score includes the shootout winner's goal (what every full-game market
            # settles on); the counting score leaves it out, for player stats and game state.
            shootout = tie & (self._rng("shootout").random(runs) < teams.NHL_SHOOTOUT_SHARE)
            ot = tie & ~shootout
            self.H_count = H + (ot & hw)
            self.A_count = A + (ot & ~hw)
            H, A = H + (tie & hw), A + (tie & ~hw)
        else:
            H, A = H + (tie & hw), A + (tie & ~hw)
            self.H_count, self.A_count = H, A
        self.H, self.A = H, A
        self.T, self.M = H + A, H - A
        self.T_count = self.H_count + self.A_count
        self.M_count = self.H_count - self.A_count

    def period(self, p):
        if p not in self._period:
            sport = self.gp.get("sport")
            sh = periods.shape(sport, p)
            prng = self._rng("period", p)
            e1, e2 = prng.standard_normal(self.runs), prng.standard_normal(self.runs)
            zm = sh["rm"] * self.z_m + math.sqrt(1 - sh["rm"] ** 2) * e1
            zt = sh["rt"] * self.z_t + math.sqrt(1 - sh["rt"] ** 2) * e2
            m = sh["fm"] * self.gp["margin"] + sh["km"] * self.gp["sd"] * zm
            if periods.is_count(sport, p):
                # Goals are a count: the same draw, read off a Poisson curve instead of a bell.
                mu = max(sh["f"] * self.gp["total"], 1e-6)
                t = np.searchsorted(periods.count_cuts(mu), zt, side="left").astype(float)
            else:
                t = np.maximum(sh["f"] * self.gp["total"] + sh["k"] * self.gp["tsd"] * zt, 0)
            self._period[p] = (m, t)
        return self._period[p]

    def _shared(self, store, key, sd, name):
        if key not in store:
            store[key] = np.exp(self._rng(name, key).normal(-sd ** 2 / 2, sd, self.runs))
        return store[key]

    def _pace_factor(self, market):
        """Shared both-teams tempo multiplier for this market (mean 1)."""
        if self._pace is None:
            sd = PACE_SD.get(self.gp.get("sport"), 0.04)
            e = self._rng("pace").standard_normal(self.runs)
            z = PACE_TOTAL_RHO * self.z_t + math.sqrt(1 - PACE_TOTAL_RHO ** 2) * e
            self._pace = np.exp(sd * z - sd ** 2 / 2)
        load = PACE_LOADING.get(market, 0.4)
        f = self._pace ** load
        return f / max(float(np.mean(f)), 1e-9)

    def _beta_factor(self, lp):
        """Mean-1 Beta efficiency draw for rate markets, else None.

        One draw per player (shared across his legs in that market):
        his true rate tonight is uncertain, so the sim samples it
        instead of fixing it at the prior mean."""
        spec = BETA_EFF.get(lp.get("market"))
        if not spec:
            return None
        # Basketball Points only: NHL Points is goals+assists derived.
        if lp["market"] == "Points" and self.gp.get("sport") not in ("NBA", "NCAAB"):
            return None
        key = (lp.get("player"), lp["market"])
        if key not in self._beta_cache:
            rate, kappa = spec
            draw = self._rng("beta-eff", *key).beta(rate * kappa,
                                                     (1 - rate) * kappa,
                                                     self.runs)
            f = draw / rate
            self._beta_cache[key] = f / max(float(np.mean(f)), 1e-9)
        return self._beta_cache[key]

    def _state_tempo_factor(self, market):
        """Mean-1 score-state tempo multiplier (basketball), else 1."""
        spec = STATE_TEMPO.get(self.gp.get("sport"))
        if not spec:
            return 1.0
        if self._state_tempo is None:
            at, drop, foul = spec
            margin = np.abs(self.M)
            tempo = (1.0 - drop / (1.0 + np.exp(-(margin - at) / 4.0))
                     + foul * np.exp(-margin / 4.0))
            self._state_tempo = tempo / max(float(np.mean(tempo)), 1e-9)
        load = PACE_LOADING.get(market, 0.4)
        f = self._state_tempo ** load
        return f / max(float(np.mean(f)), 1e-9)

    def _player_draws(self, player):
        """Per-player latent draws, shared across all of his legs: a minutes
        z, a foul/bench uniform and a questionable uniform."""
        if player not in self._player_z:
            prng = self._rng("player", player)
            self._player_z[player] = prng.standard_normal(self.runs)
            self._player_u[player] = prng.random(self.runs)
            self._player_uq[player] = prng.random(self.runs)
        return self._player_z[player], self._player_u[player], self._player_uq[player]

    @staticmethod
    def _mixture(u, p, cut):
        """Mean-1 two-point multiplier: cut with prob p, else the offset."""
        f = np.where(u < p, cut, 1.0)
        return f / max(float(np.mean(f)), 1e-9)

    def _alloc_factor(self, lp):
        """Mean-1 teammate-allocation multiplier for this leg (1.0 when the
        player is alone in his family group or the market has no pie)."""
        fam = ALLOC_FAMILY.get(lp.get("market"))
        if not fam:
            return 1.0
        key = (lp.get("home"), fam[0])
        group = self._alloc_groups.get(key) or {}
        player = lp.get("player")
        if len(group) < 2 or player not in group:
            return 1.0
        ckey = (key[0], key[1], player)
        if ckey not in self._alloc_cache:
            tot = sum(group.values()) or 1.0
            wmean = None
            draws = {}
            for pl in sorted(group):
                e = self._rng("alloc", key[0], key[1], pl).standard_normal(self.runs)
                draws[pl] = e
                wmean = group[pl] / tot * e if wmean is None else wmean + group[pl] / tot * e
            for pl, e in draws.items():
                d = ALLOC_SD[key[1]] * (e - wmean)
                f = np.exp(d - 0.5 * float(np.var(d)))
                self._alloc_cache[(key[0], key[1], pl)] = f / max(float(np.mean(f)), 1e-9)
        return self._alloc_cache[ckey]

    def _factor_z(self, store, key, name):
        if key not in store:
            store[key] = self._rng(name, key).standard_normal(self.runs)
        return store[key]

    @staticmethod
    def _mean1(f):
        return f / max(float(np.mean(f)), 1e-9)

    def _sport_factor(self, lp):
        """Mean-1 sport-coherence multiplier for this leg (1.0 if none).

        MLB pitching night, NHL shot volume (own shots / shots against),
        NFL QB-receiver passing link, basketball overtime scenario.
        All priors, not fitted; spent from the variance budget in
        _raw_draw like every other multiplier."""
        sport, mk, home = self.gp.get("sport"), lp["market"], lp["home"]
        if sport == "MLB":
            if mk == "Strikeouts":
                z = self._factor_z(self._pitch_z, home, "pitching")
                return self._mean1(np.exp(MLB_PITCH_SD * z - MLB_PITCH_SD ** 2 / 2))
            if mk in ("Hits", "Total Bases"):
                z = self._factor_z(self._pitch_z, not home, "pitching")
                sd = MLB_BATTER_LOAD * MLB_PITCH_SD
                return self._mean1(np.exp(sd * z - sd ** 2 / 2))
            return 1.0
        if sport == "NHL":
            if mk in NHL_SHOT_LOAD:
                z = self._factor_z(self._shot_z, home, "shots")
                sd = NHL_SHOT_LOAD[mk] * NHL_SHOT_SD
                return self._mean1(np.exp(sd * z - sd ** 2 / 2))
            if mk in NHL_AGAINST_LOAD:
                z = self._factor_z(self._shot_z, not home, "shots")
                sd = NHL_AGAINST_LOAD[mk] * NHL_SHOT_SD
                return self._mean1(np.exp(sd * z - sd ** 2 / 2))
            return 1.0
        if sport in ("NFL", "NCAAF") and mk in PASS_LINK:
            z = self._factor_z(self._pass_z, home, "passing-link")
            sd = PASS_LINK[mk] * PASS_LINK_SD
            return self._mean1(np.exp(sd * z - sd ** 2 / 2))
        if sport in ("NBA", "NCAAB"):
            if self._ot_u is None:
                self._ot_u = self._rng("overtime").random(self.runs)
            p_ot = OT_P0[sport] * np.exp(-np.abs(self.M) / OT_DECAY[sport])
            bump = OT_STARTER[sport] if lp.get("starter", True) else OT_BENCH[sport]
            return self._mean1(np.where(self._ot_u < p_ot, bump, 1.0))
        return 1.0

    def median(self, x):
        """Median of a stat() array, worked out once per array."""
        if id(x) not in self._medians:
            self._medians[id(x)] = (x, float(np.median(x)))   # holding x keeps its id its own
        return self._medians[id(x)][1]

    def score(self, lp):
        """A number per run; the bet wins where it's above 0 (at the posted line)."""
        if lp["kind"] == "team":
            if lp["period"]:
                m, t = self.period(lp["period"])
            else:
                # Full-game team markets settle on the final score; for the NHL that includes
                # the shootout winner's goal (the counting score is for player stats only).
                m, t = self.M, self.T
            mine = m if lp["home"] else -m
            if lp["base"] == "Game Total":
                return (t - lp["point"]) * (1 if lp["side"] == "Over" else -1)
            if lp["base"] == "Team Total":
                pts = (t + mine) / 2
                return (pts - lp["point"]) * (1 if lp["side"] == "Over" else -1)
            if lp["base"] == "Spread":
                return mine + lp["point"]
            return mine
        return (self.stat(lp) - lp["point"]) * (1 if lp["side"] in ("Over", "Yes") else -1)

    # ---- component coherence -------------------------------------------
    def _combo_parts(self, lp):
        """(component markets, shares) if lp is a combo stat, else None."""
        mk = lp["market"]
        if mk in COMBO_COMPONENTS:
            return COMBO_COMPONENTS[mk], COMBO_SHARES[mk]
        if mk == "Points" and self.gp.get("sport") == "NHL":
            return NHL_POINTS_COMPONENTS, NHL_POINTS_SHARES
        return None

    def _known_lp(self, player, market):
        """Canonical lp for a component if a leg for it is registered or
        already drawn, else None."""
        key = (player, market)
        if key in self._draws:
            return self._draws[key][0]
        return self._canon_lp.get(key)

    def _synthetic_lp(self, base_lp, market, mu):
        lp = dict(base_lp)
        lp.update({"market": market, "mu": max(float(mu), 0.01),
                   "point": max(float(mu), 0.01) - 0.5, "skew_shift": None})
        if market in _COMPONENT_CV:
            lp.update({"dist": "normal", "sd": max(_COMPONENT_CV[market] * mu, 0.5),
                       "phi": 0.0})
        else:
            phi = _COMPONENT_PHI.get(market, 0.09)
            if market == "Assists" and self.gp.get("sport") == "NHL":
                phi = 0.67
            lp.update({"dist": "poisson", "phi": phi,
                       "sd": math.sqrt(max(mu, 0.01) + phi * mu * mu)})
        return lp

    def stat(self, lp):
        """Simulated stat per run. One canonical draw per (player, market):
        alt legs on the same stat are monotone transforms of it (nested,
        never independent), and combo legs derive from their components."""
        key = (lp.get("player"), lp.get("market"))
        if key not in self._draws:
            canon = self._canon_lp.get(key) or lp
            self._draws[key] = (canon, self._canonical_draw(canon))
        canon, x = self._draws[key]
        if self._same_params(canon, lp):
            return x
        return self._alt_transform(canon, x, lp)

    @staticmethod
    def _same_params(a, b):
        return (a.get("dist") == b.get("dist")
                and abs((a.get("mu") or 0) - (b.get("mu") or 0)) < 1e-9
                and abs((a.get("sd") or 0) - (b.get("sd") or 0)) < 1e-9
                and abs((a.get("phi") or 0) - (b.get("phi") or 0)) < 1e-9
                and a.get("home") == b.get("home")
                and a.get("starter", True) == b.get("starter", True)
                and a.get("status") == b.get("status")
                and abs((a.get("minutes_cv") or 0) - (b.get("minutes_cv") or 0)) < 1e-9)

    def _eff_sd(self, lp):
        if lp.get("dist") == "poisson":
            mu = max(float(lp.get("mu") or 0.01), 0.01)
            return math.sqrt(mu + (lp.get("phi") or 0.0) * mu * mu)
        return max(float(lp.get("sd") or 1.0), 1e-6)

    def _alt_transform(self, canon, x, lp):
        """Same underlying draw at a different mu/sd/phi: affine in the
        standardised draw for smooth stats, binomial thinning / Poisson
        increment for counts. Either way monotone, so Over 25.5 and
        Under 20.5 on the same stat cannot both land."""
        akey = (lp.get("player"), lp.get("market"), round(float(lp["mu"]), 4),
                round(float(lp.get("sd") or 0), 4), round(float(lp.get("phi") or 0), 5),
                lp.get("dist"))
        if akey in self._alt_cache:
            return self._alt_cache[akey]
        mu_c, mu_a = float(canon["mu"]), float(lp["mu"])
        lam_c = self._draw_lam.get((lp.get("player"), lp.get("market")))
        if (canon.get("dist") == "poisson" and lp.get("dist") == "poisson"
                and mu_c > 0 and lam_c is not None):
            # Same shared uniform at the scaled rate: x(mu) is nondecreasing
            # in mu run by run, so nested alt legs cannot both land.
            u = self._rng("resid", lp.get("player"), lp.get("market")).random(self.runs)
            out = self._poisson_ppf(u, np.maximum(lam_c * mu_a / mu_c, 0.0))
        elif canon.get("dist") == "poisson" and lp.get("dist") == "poisson" and mu_c > 0:
            rng = self._rng("alt", lp.get("player"), lp.get("market"),
                            round(mu_a, 4), round(float(lp.get("phi") or 0), 5))
            if mu_a >= mu_c:
                # Increment rate proportional to the canonical draw's own
                # level is unknowable; use the canonical mean rate scaled
                # by the run's relative draw so big nights stay big.
                lam_inc = max(mu_a - mu_c, 0.0) * np.maximum(x, 0.0) / mu_c \
                    if mu_c > 0 else np.zeros(self.runs)
                # E[lam_inc] = mu_a - mu_c when E[x] = mu_c; but x/mu_c
                # noise double-counts. Blend toward the flat rate: the
                # increment is a fresh Poisson slice of the same night.
                lam_inc = 0.5 * lam_inc + 0.5 * max(mu_a - mu_c, 0.0)
                out = x + rng.poisson(np.maximum(lam_inc, 0.0)).astype(float)
            else:
                out = rng.binomial(np.maximum(np.round(x), 0).astype(int),
                                   min(max(mu_a / mu_c, 0.0), 1.0)).astype(float)
        else:
            out = mu_a + self._eff_sd(lp) * (x - mu_c) / self._eff_sd(canon)
            if lp.get("dist") == "poisson":
                out = np.maximum(np.round(out), 0.0)
            elif lp["market"] in STAT_FLOOR:
                out = np.maximum(out, STAT_FLOOR[lp["market"]])
        self._alt_cache[akey] = out
        return out

    def _canonical_draw(self, lp):
        """Draw the canonical stat, deriving combos / constrained pairs
        from their components when those are known."""
        player, mk = lp.get("player"), lp["market"]
        combo = self._combo_parts(lp)
        if combo:
            parts, shares = combo
            known = {m: self._known_lp(player, m) for m in parts}
            known_mu = sum(float(k["mu"]) for k in known.values() if k)
            unknown = [m for m in parts if not known[m]]
            share_tot = sum(shares[parts.index(m)] for m in unknown) or 1.0
            remainder = max(float(lp["mu"]) - known_mu, 0.0) if unknown else 0.0
            total = np.zeros(self.runs)
            for m, sh in zip(parts, shares):
                if known[m]:
                    total = total + self.stat(known[m])
                else:
                    mu_m = remainder * sh / share_tot if remainder > 0 \
                        else float(lp["mu"]) * sh
                    sub = self._synthetic_lp(lp, m, mu_m)
                    # Cache as that component's canonical draw, so a later
                    # leg on the component reads the same runs.
                    self._draws.setdefault((player, m), (sub, self._canonical_draw(sub)))
                    total = total + self._draws[(player, m)][1]
            self._draw_lam[(player, mk)] = None
            return total
        # Points = 3*3PM + residual, when a 3PM leg is known.
        if mk == "Points" and self.gp.get("sport") in ("NBA", "NCAAB"):
            fg_lp = self._known_lp(player, "3PM")
            if fg_lp is not None:
                fg = self.stat(fg_lp)
                resid_mu = float(lp["mu"]) - 3.0 * float(fg_lp["mu"])
                if resid_mu > 0.5:
                    var_fg = self._eff_sd(fg_lp) ** 2
                    rho = 0.15   # shared form/team/minutes factors, after budget scaling
                    disc = 9 * rho ** 2 * var_fg + float(lp["sd"]) ** 2 - 9 * var_fg
                    resid_sd = -3 * rho * math.sqrt(var_fg) + math.sqrt(
                        max(disc, (0.3 * float(lp["sd"])) ** 2))
                    resid_sd = min(max(resid_sd, 0.3 * float(lp["sd"])), float(lp["sd"]))
                    sub = dict(lp, mu=resid_mu, sd=resid_sd)
                    x = 3.0 * fg + np.maximum(self._raw_draw(sub), 0.0)
                    return np.maximum(self._own_curve(lp, x), 3.0 * fg)
                return np.maximum(self._raw_draw(lp), 3.0 * fg)
        # 3PM drawn after Points (unregistered order): cap at floor(pts/3).
        if mk == "3PM" and (player, "Points") in self._draws:
            pts = self._draws[(player, "Points")][1]
            return np.minimum(self._raw_draw(lp), np.floor(np.maximum(pts, 0) / 3.0))
        # Total Bases >= Hits in every run (TB = Hits + extra bases):
        # derive whichever leg is drawn second from the known one, the
        # same constrained-pair treatment as Goals/Shots on Goal.
        if mk == "Hits":
            tb_lp = self._known_lp(player, "Total Bases")
            if tb_lp is not None:
                return self._hits_from_tb(lp, tb_lp)
        if mk == "Total Bases" and (player, "Hits") in self._draws:
            h_lp, hits = self._draws[(player, "Hits")]
            extra_mu = float(lp["mu"]) - float(h_lp["mu"])
            if extra_mu > 0.05:
                sub = self._synthetic_lp(lp, "Total Bases", extra_mu)
                sub["phi"] = lp.get("phi") or 0.0
                return hits + self._raw_draw(sub)
            return np.maximum(self._raw_draw(lp), hits)
        # Goals are a binomial slice of shots on goal, when SOG is known.
        if mk == "Goals":
            sog_lp = self._known_lp(player, "Shots on Goal")
            if sog_lp is not None:
                return self._goals_from_sog(lp, sog_lp)
        # SOG drawn after Goals: shots = goals + residual shots.
        if mk == "Shots on Goal" and (player, "Goals") in self._draws:
            g_lp, goals = self._draws[(player, "Goals")]
            extra_mu = float(lp["mu"]) - float(g_lp["mu"])
            if extra_mu > 0.05:
                sub = self._synthetic_lp(lp, "Shots on Goal", extra_mu)
                sub["phi"] = lp.get("phi") or 0.0
                return goals + self._raw_draw(sub)
            return np.maximum(self._raw_draw(lp), goals)
        return self._raw_draw(lp, record_key=(player, mk))

    def _own_curve(self, lp, x, tie=None):
        """x's nights in the same order, but with this leg's own spread of results.

        A stat built from another (points on top of threes, hits out of total
        bases) keeps its link to that stat through the order of the nights, but
        building it also bent its curve: with a 3PM line on the board a player's
        Points Over read 4-5 points lower than without one, and Hits Over 0.5
        read 8 lower next to a Total Bases line (Dec 24 2026 review). tie orders
        equal nights (more total bases first in line for a hit)."""
        own = self._raw_draw(lp)
        order = np.argsort(x) if tie is None else np.lexsort((own, tie, x))
        out = np.empty_like(own)
        out[order] = np.sort(own)
        return out

    def _hits_from_tb(self, lp, tb_lp):
        """Hits ~ Binomial(Total Bases, p_run): p centred on
        mu_hits/mu_tb with beta heterogeneity sized toward the model's
        hits variance (a flat binomial is too narrow), so Hits <= TB
        in every run and the marginal stays close to the model's."""
        tb = np.maximum(np.round(self.stat(tb_lp)), 0).astype(int)
        mu_h, mu_t = float(lp["mu"]), max(float(tb_lp["mu"]), 0.01)
        p = min(max(mu_h / mu_t, 0.005), 0.98)
        var_t = self._eff_sd(tb_lp) ** 2
        target = mu_h + (lp.get("phi") or 0.0) * mu_h * mu_h
        const = mu_t * (p - p * p) + var_t * p * p
        coef = -mu_t + var_t + mu_t * mu_t
        v_p = (target - const) / coef if coef > 0 else 0.0
        v_p = min(max(v_p, 0.0), 0.9 * p * (1 - p))
        rng = self._rng("hits-binom", lp.get("player"))
        if v_p > 1e-7:
            k = p * (1 - p) / v_p - 1.0
            p_run = rng.beta(max(p * k, 0.05), max((1 - p) * k, 0.05), self.runs)
        else:
            p_run = np.full(self.runs, p)
        x = rng.binomial(tb, np.clip(p_run, 0.0, 1.0)).astype(float)
        return np.minimum(self._own_curve(lp, x, tb), tb)

    def _goals_from_sog(self, lp, sog_lp):
        """Goals ~ Binomial(SOG, p_run): p centred on mu_goals/mu_sog, with
        beta heterogeneity sized so the goals marginal variance matches the
        model's NB target (a flat binomial is too narrow for phi ~ 1.33)."""
        sog = np.maximum(np.round(self.stat(sog_lp)), 0).astype(int)
        mu_g, mu_s = float(lp["mu"]), max(float(sog_lp["mu"]), 0.01)
        p = min(max(mu_g / mu_s, 0.005), 0.9)
        var_s = self._eff_sd(sog_lp) ** 2
        target = mu_g + (lp.get("phi") or 0.0) * mu_g * mu_g
        const = mu_s * (p - p * p) + var_s * p * p
        coef = -mu_s + var_s + mu_s * mu_s
        v_p = (target - const) / coef if coef > 0 else 0.0
        v_p = min(max(v_p, 0.0), 0.9 * p * (1 - p))
        rng = self._rng("goals-binom", lp.get("player"))
        if v_p > 1e-7:
            k = p * (1 - p) / v_p - 1.0
            p_run = rng.beta(max(p * k, 0.05), max((1 - p) * k, 0.05), self.runs)
        else:
            p_run = np.full(self.runs, p)
        return rng.binomial(sog, np.clip(p_run, 0.0, 1.0)).astype(float)

    @staticmethod
    def _var_budget(lp):
        """Relative-variance budget the multipliers may spend in total.
        Counts get a small floor: phi=0 (pure Poisson in the model) used
        to zero the budget, which silently deleted every shared factor
        and priced teammate/same-player count legs as independent. The
        floor bounds marginal sd inflation to ~1-2% at typical mus."""
        if lp.get("dist") == "poisson":
            return max(float(lp.get("phi") or 0.0), 0.015)
        mu = max(float(lp.get("mu") or 0.01), 0.01)
        return (max(float(lp.get("sd") or 1.0), 1e-6) / mu) ** 2

    def _cap_mixture(self, mult, mix, lp):
        """Shrink the bimodal mixture toward 1 only as far as the total
        variance budget requires. Mixtures sit outside _budget_scale to
        keep their second mode, but uncapped they overshoot small
        budgets on their own (tiny-sd leg: sim sd 2.07 vs model 1.0;
        doubtful+bench rebounds: sd +5%). Scaling the deviation keeps
        the short-night scenario, at a size the budget can afford."""
        if not isinstance(mix, np.ndarray):
            return mix
        budget = self._var_budget(lp)
        d = mix - 1.0
        # var(mult * (1 + t d)) is quadratic in t; solve for the largest
        # t in [0, 1] with relative variance <= budget.
        a = mult * d
        va, cov, vm = float(np.var(a)), float(np.cov(mult, a)[0, 1]), float(np.var(mult))
        mean = float(np.mean(mult)) or 1.0
        # Cap at 65% of budget, not 100%: at 100% the two-point shape
        # alone can move P(at the line) far off the model's curve even
        # with the right sd (tiny-sd leg priced 80% vs model 69%).
        cap = 0.65 * budget * mean ** 2
        if vm + 2 * cov + va <= cap:
            return mix
        if va <= 1e-18:
            return np.ones_like(mix)
        disc = max(cov * cov - va * (vm - cap), 0.0)
        t = (-cov + math.sqrt(disc)) / va
        t = min(max(t, 0.0), 1.0)
        return 1.0 + t * d

    def _budget_scale(self, mult, lp):
        """Scale the stacked multiplier's log-variance into its share of
        the model's variance budget, preserving its mean exactly (the mean
        carries intentional conditional shifts: blowout minutes, etc.)."""
        budget = self._var_budget(lp)
        mbar = float(np.mean(mult)) or 1.0
        cap = MULT_BUDGET_SHARE * budget
        rel_var = float(np.var(mult)) / mbar ** 2
        if rel_var <= cap:
            return mult
        if cap <= 0:
            return np.full(self.runs, mbar)
        d = np.log(np.maximum(mult, 1e-12))
        d = d - float(np.mean(d))
        s = math.sqrt(cap / rel_var)
        out = mult
        for _ in range(3):
            out = np.exp(s * d)
            out *= mbar / max(float(np.mean(out)), 1e-12)
            rel = float(np.var(out)) / mbar ** 2
            if rel <= cap * 1.02:
                break
            s *= math.sqrt(cap / rel)
        return out

    def _team_factors(self, lp):
        """(multiplier, intentional mean): everything about the night that is the
        same for all of a team's players in one market (scoring, pace, score
        state, blowout minutes, script, team night). Every random draw in here
        has its own named stream, so building it once per (team, market, role)
        and sharing it gives the same numbers as rebuilding it for each player."""
        key = (lp["home"], lp["market"], bool(lp.get("starter", True)), bool(lp.get("had_blowout")))
        if key not in self._team_f:
            self._team_f[key] = self._build_team_factors(lp)
        return self._team_f[key]

    def _build_team_factors(self, lp):
        g, mk, sport = self.gp, lp["market"], self.gp["sport"]
        if sport == "NHL":
            # Player stats count regulation+OT, not the shootout winner:
            # elasticity/state read the counting score, so a Goals leg does
            # not ride the shootout coin flip that settles the moneyline.
            own, opp = (self.H_count, self.A_count) if lp["home"] else (self.A_count, self.H_count)
        else:
            own, opp = (self.H, self.A) if lp["home"] else (self.A, self.H)
        own0 = max((g["total"] + (g["margin"] if lp["home"] else -g["margin"])) / 2, 0.5)
        opp0 = max(g["total"] - own0, 0.5)
        if mk in OPP_DRIVEN:
            elast_f = np.clip(opp / opp0, 0.4, 1.8) ** OPP_DRIVEN[mk]
        elif sport in ("NFL", "NCAAF") and mk in PASSING:
            # Passing volume follows the game total and the script tilt below,
            # not own points: a trailing team throws more while scoring less,
            # so own-points elasticity would fight the script effect.
            elast_f = np.clip(self.T / max(g["total"], 1.0), 0.4, 1.8) ** ELAST.get(mk, 0.5)
        else:
            elast_f = np.clip(own / own0, 0.4, 1.8) ** ELAST.get(mk, 0.5)
        # Centre the elasticity on its own mean for every market, including
        # opponent-driven ones (Saves/Strikeouts): the model's mu already
        # prices the matchup, so the script factor must not move the mean.
        # (Uncentred, Saves averaged 26.6 against a mu of 28.)
        mult = elast_f / max(float(np.mean(elast_f)), 1e-9)
        intentional = 1.0   # mean shift the script means to keep (blowout)
        mine = self.M if lp["home"] else -self.M
        # Shared pace: both teams' counting stats rise/fall with tempo.
        mult = mult * self._pace_factor(mk)
        mult = mult * self._state_tempo_factor(mk)
        thr = BLOWOUT_AT.get(sport)
        if thr and not lp.get("had_blowout"):
            # Blowout minutes as a shared team scenario, not just a deterministic
            # cut: one draw per team decides how hard the coach empties the bench
            # tonight, so starters' minutes fall together and bench minutes rise
            # in the same runs (opposite sign, smaller). The scenario is centred
            # on the old deterministic cut, so conditional means are unchanged:
            # starters sit late in blowouts, and only the EXTRA risk vs an even
            # matchup counts (his log already has his usual share of blowouts).
            cut = lambda mm: np.clip(1 - 0.015 * (np.abs(mm) - thr), 0.7, 1.0)
            even = g["sd"] * self.z_m
            if lp["home"] not in self._blow_z:
                self._blow_z[lp["home"]] = self._rng("blow", lp["home"]).standard_normal(self.runs)
            bz = self._blow_z[lp["home"]]
            sig = np.clip(0.02 + 0.006 * np.maximum(np.abs(mine) - thr, 0.0), 0.02, 0.12)
            if lp.get("starter", True):
                mean_cut = cut(mine) / max(float(np.mean(cut(even))), 1e-6)
                factor = mean_cut * np.exp(sig * bz - sig ** 2 / 2)
            else:
                bench = lambda mm: 1 + 0.6 * (1 - cut(mm))
                mean_bench = bench(mine) / max(float(np.mean(bench(even))), 1e-6)
                factor = mean_bench * np.exp(-0.6 * sig * bz - (0.6 * sig) ** 2 / 2)
            intentional = float(np.mean(factor))
            mult = mult * factor
        if sport in ("NFL", "NCAAF"):
            # Script branching: the pass/run tilt is nonlinear in the margin
            # (garbage time is not just a bigger lead), sample-centred so the
            # marginal mean stays the model's, plus a shared script shock that
            # loads pass and rush with opposite signs.
            quad = mine * np.abs(mine)
            if mk in PASSING:
                tilt = np.clip(1 - 0.006 * mine - 0.00035 * quad, 0.72, 1.35)
                mult = mult * (tilt / max(float(np.mean(tilt)), 1e-9))
                load = SCRIPT_SD
            elif mk in RUSHING:
                tilt = np.clip(1 + 0.006 * mine + 0.00030 * quad, 0.75, 1.32)
                mult = mult * (tilt / max(float(np.mean(tilt)), 1e-9))
                load = -SCRIPT_SD
            elif mk == "Rush+Rec Yds":
                load = -0.3 * SCRIPT_SD
            else:
                load = 0.0
            if load:
                if lp["home"] not in self._script_z:
                    self._script_z[lp["home"]] = self._rng("script", lp["home"]).standard_normal(self.runs)
                f = np.exp(load * self._script_z[lp["home"]] - load ** 2 / 2)
                mult = mult * (f / max(float(np.mean(f)), 1e-9))
        if sport == "NHL" and (mk in NHL_STATE or mk in NHL_EMPTY_NET):
            # Score state on top of the scoring elasticity (Saves already load
            # on opponent scoring above; a leading goalie also faces the push).
            mine_c = self.M_count if lp["home"] else -self.M_count
            f = np.clip(1 + NHL_STATE.get(mk, 0.0) * mine_c, 0.8, 1.3)
            pull = np.where(np.abs(mine_c) == 1, np.sign(mine_c),
                            np.where(np.abs(mine_c) == 2, 0.5 * np.sign(mine_c), 0.0))
            f = f * np.clip(1 + NHL_EMPTY_NET.get(mk, 0.0) * pull, 0.8, 1.3)
            mult = mult * (f / max(float(np.mean(f)), 1e-9))
        # Team shock is the generic shared team-night factor. Where a
        # sport link already supplies that same team draw (NFL passing
        # link, NHL shot volume), stacking both double-counts one team
        # night and the budget scale then shrinks every factor to fit.
        sport_link = ((sport in ("NFL", "NCAAF") and mk in PASS_LINK)
                      or (sport == "NHL" and mk in NHL_SHOT_LOAD))
        if mk in TEAM_SHOCK and not sport_link:
            mult = mult * self._shared(self._team, lp["home"], TEAM_SD, "team")
        return mult, intentional

    def _raw_draw(self, lp, record_key=None):
        mk, sport = lp["market"], self.gp["sport"]
        mult, intentional = self._team_factors(lp)
        # Teammate allocation (usage/target/carry/rebound/shot share): the
        # negative-correlation counterpart to the positive team shock above.
        mult = mult * self._alloc_factor(lp)
        # Sport coherence: MLB pitching night / NHL shot volume /
        # NFL QB-receiver link / basketball overtime (priors, mean-1).
        skey = (lp["home"], mk, bool(lp.get("starter", True)))
        if skey not in self._sport_f:
            self._sport_f[skey] = self._sport_factor(lp)
        mult *= self._sport_f[skey]
        beta_f = self._beta_factor(lp)
        if beta_f is not None:
            mult *= beta_f
        else:
            mult *= self._shared(self._form, lp["player"], 0.10, "form")
        # Per-player minutes distribution, shared across his legs: lognormal
        # with his usage CV (capped in leg_params), mean 1. The model's
        # phi/sd is the TOTAL dispersion (per-game totals already include
        # the minutes swing; outcome_spread no longer adds cv^2 on top), and
        # the budget scaling below spends this factor as correlation out of
        # that total -- total dispersion stays the model's, not less.
        pz, pu, puq = self._player_draws(lp["player"])
        cv = min(float(lp.get("minutes_cv") or 0.0), 0.35)
        if cv > 0:
            f = np.exp(cv * pz - cv ** 2 / 2)
            mult *= (f / max(float(np.mean(f)), 1e-9))
        # Bimodal mixtures (foul trouble / bench short-stint / questionable)
        # are kept OUT of the budget scaling below: log-scaling a two-point
        # mixture turns it back into a smooth lognormal and the short-night
        # scenario disappears (measured: bench P(<half mu) identical with
        # and without). They are applied after, and the residual draw still
        # subtracts the final multiplier variance, so total dispersion
        # stays the model's -- only the shape gains its second mode.
        mix = 1.0
        if sport in ("NBA", "NCAAB") and lp.get("starter", True):
            # NBA reads the live FOUL_P/FOUL_CUT constants; college is
            # stronger (5-foul disqualification), see FOUL_MIX.
            foul = (FOUL_P, FOUL_CUT) if sport == "NBA" else FOUL_MIX[sport]
            mix = mix * self._mixture(pu, *foul)   # foul trouble / benching
        elif sport in ("NBA", "NCAAB"):
            bench = (BENCH_P, BENCH_CUT) if sport == "NBA" else BENCH_MIX[sport]
            mix = mix * self._mixture(pu, *bench)  # short-stint/DNP night
        inj = injury_mixture(lp.get("status"))
        if inj:
            mix = mix * self._mixture(puq, inj[0], inj[1])
        # Renormalise to the intentional mean: individually centred factors
        # still covary (opponent scoring vs NHL score state for a goalie),
        # and that covariance was dragging marginal means off the model's mu.
        mult *= (intentional / max(float(np.mean(mult)), 1e-12))
        # Spend the stacked multipliers out of the model budget, not on top
        # of it: scale their combined log-variance to the capped share and
        # let the residual draw carry the rest of the model's dispersion.
        mult = self._budget_scale(mult, lp)
        mult = mult * self._cap_mixture(mult, mix, lp)
        mult *= (intentional / max(float(np.mean(mult)), 1e-12))
        # Discrete injury zero-event: applied after the mixture cap so
        # the atom at zero survives (cap-scaling would lift it off zero).
        # Non-zero runs scale up so the mean stays the model's.
        pz = injury_zero_prob(lp.get("status"))
        zero = puq < pz if pz > 0 else None
        if zero is not None and bool(np.any(zero)):
            # Zero runs are nested inside the short-night mixture (same
            # uniform), so they carry below-average mult: scaling the
            # rest by 1/(1-pz) overshoots the mean (+0.3-1.2% measured
            # across tags/markets). Renormalise on the surviving runs
            # so the mean stays exactly the intentional mean.
            kept = np.where(zero, 0.0, mult)
            mult = kept * (intentional / max(float(np.mean(kept)), 1e-12))
        lam = lp["mu"] * mult
        rng = self._rng("resid", lp["player"], mk)
        if lp["dist"] == "poisson":
            # The stats model's curve is a negative binomial: a Poisson whose rate swings from game
            # to game. The game script above already swings it some; the rest is drawn here.
            mbar = float(np.mean(mult)) or 1.0
            var_m = float(np.var(mult))
            phi = float(lp.get("phi") or 0.0)
            phi_r = max((phi * mbar ** 2 - var_m) / (mbar ** 2 + var_m), 0.0)
            u = rng.random(self.runs)
            if phi_r > 1e-6:
                lam = lam * rng.gamma(1 / phi_r, phi_r, self.runs)
            if record_key is not None:
                self._draw_lam[record_key] = np.maximum(lam, 0.0)
            out = self._poisson_ppf(u, np.maximum(lam, 0.0))
            return np.where(zero, 0.0, out) if zero is not None else out
        extra = float(np.var(mult)) * lp["mu"] ** 2
        resid = math.sqrt(max(lp["sd"] ** 2 - extra, (0.05 * lp["sd"]) ** 2))
        sh = lp.get("skew_shift")
        if sh:
            # Lopsided curve: a shifted gamma with the same average and
            # spread, long right tail. The shape k comes from the TOTAL
            # sd (the model's curve), not the residual sd: the game
            # multipliers already spent part of the variance, and
            # k from resid alone shrank the skew, lifting P(over) near
            # the mean ~3pp above the model's own chance.
            k = ((lp["mu"] + sh) / lp["sd"]) ** 2
            if 0 < k < 5000:
                z = (rng.gamma(k, 1.0, self.runs) - k) / math.sqrt(k)
                x = lam + resid * z
            else:
                x = lam + resid * rng.standard_normal(self.runs)
        else:
            x = lam + resid * rng.standard_normal(self.runs)
        if mk in STAT_FLOOR:
            x = np.maximum(x, STAT_FLOOR[mk])
        if zero is not None:
            x = np.where(zero, 0.0, x)
        return x

    @staticmethod
    def _poisson_ppf(u, lam):
        """Poisson quantile at shared uniform u: the same u at a higher rate
        never draws fewer, so alt legs nest and component slices cohere."""
        lam = np.asarray(lam, dtype=float)
        out = np.zeros(lam.shape, dtype=float)
        if not np.any(lam > 0):
            return out
        if float(np.max(lam)) > 120.0:
            # Recurrence pmf exp(-lam) underflows for lam > ~745 (every
            # run returned kmax) and costs O(lam) vector passes well
            # before that. At lam > 120 a continuity-corrected normal
            # quantile (Acklam inverse CDF, vectorised) matches mean/sd
            # and stays monotone in u and lam, which is what nesting
            # needs. Extreme alt/synthetic rates only; posted count
            # markets sit far below this.
            a = [-3.969683028665376e+01, 2.209460984245205e+02,
                 -2.759285104469687e+02, 1.383577518672690e+02,
                 -3.066479806614716e+01, 2.506628277459239e+00]
            b = [-5.447609879822406e+01, 1.615858368580409e+02,
                 -1.556989798598866e+02, 6.680131188771972e+01,
                 -1.328068155288572e+01]
            c = [-7.784894002430293e-03, -3.223964580411365e-01,
                 -2.400758277161838e+00, -2.549732539343734e+00,
                 4.374664141464968e+00, 2.938163982698783e+00]
            d = [7.784695709041462e-03, 3.224671290700398e-01,
                 2.445134137142996e+00, 3.754408661907416e+00]
            uu = np.clip(np.asarray(u, dtype=float), 1e-12, 1 - 1e-12)
            z = np.empty(uu.shape)
            lo, hi = uu < 0.02425, uu > 1 - 0.02425
            mid = ~(lo | hi)
            q = np.sqrt(-2 * np.log(uu[lo]))
            z[lo] = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
                    ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
            q = np.sqrt(-2 * np.log(1 - uu[hi]))
            z[hi] = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
                     ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
            q = uu[mid] - 0.5
            r = q * q
            z[mid] = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
                     (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
            return np.maximum(np.round(lam + np.sqrt(np.maximum(lam, 0.0)) * z), 0.0)
        # pmf recurrence; k up to a generous tail. The running total only climbs,
        # so the quantile is the number of steps u is still above it. Worked in
        # blocks that fit the CPU cache, dropping settled runs as k climbs.
        kmax = int(np.max(lam) + 12 * math.sqrt(np.max(lam)) + 30)
        shape = lam.shape
        lam, u = lam.ravel(), np.broadcast_to(np.asarray(u, dtype=float), shape).ravel()
        out = np.zeros(lam.shape)
        for s in range(0, lam.size, 8192):
            l_, u_, o_ = lam[s:s + 8192], u[s:s + 8192], out[s:s + 8192]
            pmf = np.exp(-l_)
            cdf = pmf.copy()
            live = None                      # None: the whole block is still in play
            for k in range(1, kmax + 2):
                over = u_ > cdf
                n = int(np.count_nonzero(over))
                if n < 0.7 * over.size:
                    live = np.flatnonzero(over) if live is None else live[over]
                    l_, u_, pmf, cdf = l_[over], u_[over], pmf[over], cdf[over]
                    o_[live] += 1.0
                elif live is None:
                    o_ += over
                else:
                    o_[live] += over
                if not n:
                    break
                pmf *= l_
                pmf /= k
                cdf += pmf
        return np.minimum(out, float(kmax)).reshape(shape)


def run(sport, rows, team_of=lambda r: None):
    """Simulate every game in rows. Adds r['sim'] (chance, median) and saves the small inputs
    (r['sim_game'], r['sim_leg']) so parlays can replay the same game later.
    team_of(row) -> team key of a prop's player."""
    by = {}
    for r in rows:
        by.setdefault(r["event_id"], []).append(r)
    for eid, rs in by.items():
        gp = game_params(sport, rs)
        if not gp:
            continue
        # Leg params for the whole board first, registered with the game,
        # so combo legs derive from the actual component legs and alt
        # ladders share one canonical draw whatever order rows price in.
        priced = []
        for r in rs:
            try:
                lp = leg_params(r, gp, team_of(r))
            except Exception:
                lp = None
            if lp:
                r["sim_game"], r["sim_leg"] = gp, lp
                priced.append((r, lp))
        g = Game(gp)
        g.register([lp for _r, lp in priced])
        close = []
        for r, lp in priced:
            _price(r, g, gp, lp)
            p_sim = r["sim"]["prob"] / 100
            if close_call(p_sim, r.get("price")) or p_sim < 0.05 or p_sim > 0.95:
                close.append(r)
        if close:   # close calls at the price: play this game DEEP_RUNS times and re-price them
            g = Game(gp, runs=DEEP_RUNS)
            g.register([lp for _r, lp in priced])
            for r in close:
                _price(r, g, gp, r["sim_leg"])
        _enforce_alt_monotone(rs)


def _enforce_alt_monotone(rows):
    """Alt ladders must be coherent in the line, across sides too: a higher
    Over line cannot be likelier than a lower one, and an Under at a line
    implies an Over chance at that same line (push-conditional, so
    Over ~= 1 - Under). Legs are priced off shared runs but solved to their
    own model chance, so MC noise can invert neighbouring alts -- and the
    combined-card headline picks across books/lines, so cross-side
    incoherence would surface as a 'most likely' leg that contradicts its
    own ladder. Convert every leg to implied Over chance, average legs at
    the same line, enforce decreasing in line order, convert back."""
    groups = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        lp = r.get("sim_leg") or {}
        if lp.get("kind") == "prop" and isinstance(r.get("sim"), dict) \
                and _fin(lp.get("point")) is not None and _fin(r["sim"].get("prob")) is not None:
            groups.setdefault((lp["player"], lp["market"]), []).append(r)
    for rs in groups.values():
        if len(rs) < 2:
            continue
        by_line = {}
        for r in rs:
            lp = r["sim_leg"]
            p = r["sim"]["prob"] / 100
            over = p if lp["side"] in ("Over", "Yes") else 1 - p
            by_line.setdefault(lp["point"], []).append(over)
        lines = sorted(by_line)
        avg = [sum(by_line[l]) / len(by_line[l]) for l in lines]
        fixed = sim_dist.enforce_monotone(avg, decreasing=True)
        over_at = dict(zip(lines, fixed))
        for r in rs:
            lp = r["sim_leg"]
            over = over_at[lp["point"]]
            p = over if lp["side"] in ("Over", "Yes") else 1 - over
            r["sim"]["prob"] = round(min(max(p, 0.0), 1.0) * 100, 1)

def _price(r, g, gp, lp):
    if lp["kind"] == "prop":
        x = g.stat(lp)
        sc = (x - lp["point"]) * (1 if lp["side"] in ("Over", "Yes") else -1)
        med = g.median(x)
    else:
        sc, med = g.score(lp), None
    ties = float(np.mean(sc == 0))
    # Push-conditional like the stats model it blends into: a push refunds,
    # it is not a loss. Unconditional here dragged whole-line probs down.
    p = float(np.mean(sc > 0)) / (1 - ties) if ties < 1 else 0.5
    # Monte Carlo standard error (pts): at 10k runs a 50% leg carries
    # ~0.5pt of noise, a 5% tail ~0.22pt; deep 100k runs cut it ~3x.
    # Saved so close-call/deep decisions and Record can tell sim noise
    # from a real move instead of treating the rounded % as exact.
    if not math.isfinite(p):
        p = 0.5
    if med is not None and not math.isfinite(med):
        med = None
    mc_se = math.sqrt(max(p * (1 - p), 0.0) / max(g.runs, 1)) * 100
    r["sim"] = {"prob": round(p * 100, 1), "median": None if med is None else round(med, 1),
                "runs": g.runs, "lv": VERSION, "src": gp["src"], "push": round(ties * 100, 1),
                "mc_se": round(mc_se, 2)}


def joint(legs, runs=RUNS):
    """Chance every leg hits, priced from component stat/score events.

    Each leg hits when its simulated component clears its posted line. The
    component distribution is centred on the leg's canonical probability
    (sim_leg mu was solved from model prob; canonical shift is applied as a
    quantile-preserving threshold only when canonical differs materially).
    Small joint/small-p tails deepen to 100k runs.
    """
    if not legs or any(not isinstance(l, dict) or not isinstance(l.get("sim_leg"), dict)
                       or not isinstance(l.get("sim_game"), dict) for l in legs):
        return None
    probs = []
    for l in legs:
        p = core.canonical_prob(l)
        if p is None:
            pv = _fin(l.get("prob"))
            p = pv / 100 if pv is not None else None
        if p is None or not math.isfinite(p):
            return None
        probs.append(min(max(p, 0.001), 0.999))
    if min(probs) < 0.05 or float(np.prod(probs)) < 0.02:
        runs = max(runs, DEEP_RUNS)
    g = Game(legs[0]["sim_game"], runs=runs)
    g.register([l["sim_leg"] for l in legs])
    ok = np.ones(runs, dtype=bool)
    for l, p in zip(legs, probs):
        lp = l["sim_leg"]
        # Per-leg jitter substream: leg order cannot move the joint price.
        jitter = g._rng("jitter", lp.get("player"), lp.get("market") or lp.get("base"),
                        lp.get("point"), lp.get("side"))
        sc = g.score(lp) + jitter.uniform(-1e-6, 1e-6, runs)
        raw_hit = sc > 0
        raw_p = float(raw_hit.mean())
        # Component event is primary. If canonical calibration moved the leg
        # materially from the component hit rate, threshold the same component
        # scores at the canonical quantile so calibration is not discarded.
        if abs(raw_p - p) > 0.01:   # >2 MC sd at 10k runs: calibration wins
            # Rank threshold, not a quantile cut: discrete scores (counts,
            # whole-line pushes) make a quantile threshold land a whole
            # probability step away from p. Ranking the same scores (jitter
            # breaks ties) hits exactly p of runs, monotone in the score, so
            # correlation structure and nested/opposite legs stay coherent.
            order = np.argsort(np.argsort(sc))
            ok &= order >= runs - int(round(p * runs))
        else:
            ok &= raw_hit
    return float(ok.mean())
