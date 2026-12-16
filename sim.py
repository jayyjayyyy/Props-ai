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

import numpy as np

import core
import sim_dist
from core import N, pkey, split_market, tkey
from bsim.common import DEEP_RUNS, close_call

RUNS = 10000
SPORT = {  # margin SD, total SD (fallbacks when the team model has no projection)
    "NBA": (12.5, 19.0), "NCAAB": (11.0, 17.0), "NFL": (13.5, 13.5), "NCAAF": (16.0, 16.0),
    "NHL": (2.4, 2.3), "MLB": (4.2, 4.4),
}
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
# Questionable tag: same idea, bigger mixture. The model already cut his mean
# for the tag (TAG_SCALE), so this is variance/correlation only, mean 1.
QUESTIONABLE_P, QUESTIONABLE_CUT = 0.30, 0.70
# NFL script shock: one draw per team, pass and rush load with opposite signs,
# so a pass-heavy script is a run-light script in the same runs.
SCRIPT_SD = 0.10
# NHL score state: trailing teams shoot more, leading teams block/sit on it.
# Per goal of (own) margin; sample-centred, so only the conditional tilt bites.
NHL_STATE = {"Shots on Goal": -0.06, "Goals": -0.03, "Assists": -0.03, "Points": -0.03,
             "PP Points": -0.03, "Blocked Shots": 0.04, "Hits": 0.02, "Saves": 0.04}
PERIOD_F = {"1H": 0.5, "1Q": 0.25, "1P": 1 / 3}
PERIOD_SD = {"1H": 0.66, "1Q": 0.45, "1P": 0.55}
PERIOD_RHO = {"1H": 0.75, "1Q": 0.5, "1P": 0.55}   # how much the period tracks the full game


def game_seed(*parts):
    """Stable per-game seed: same game reproduces, different games differ."""
    src = "|".join(str(x) for x in parts if x is not None)
    return int(hashlib.sha256(src.encode()).hexdigest()[:8], 16)


def game_params(sport, rows):
    """Projected home margin / total and their SDs: the team model if it has one, else the market."""
    for r in rows:
        g = (r.get("model") or {}).get("game")
        if g:
            return {"sport": sport, **g, "src": "team model",
                    "event_id": r.get("event_id"), "home": r.get("home"), "away": r.get("away"),
                    "commence": r.get("commence"),
                    "goalie_uncertain": any(r.get("goalie_uncertain") for r in rows)}
    sd, tsd = SPORT.get(sport, (12.0, 15.0))
    tot = next((r["point"] for r in rows if r["market"] == "Game Total" and not r.get("alt")
                and r.get("point") is not None), None)
    sp = next((r for r in rows if r["market"] == "Spread" and not r.get("alt") and r.get("point") is not None
               and tkey(r["side"]) == tkey(r.get("home", ""))), None)
    if tot is None:
        return None
    r0 = rows[0] if rows else {}
    return {"sport": sport, "margin": -(sp["point"]) if sp else 0.0, "total": float(tot), "sd": sd,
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
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if cond_over(mid) < p_over else (lo, mid)
    return (lo + hi) / 2


def leg_params(r, gp, team_key=None):
    """What the simulator needs for one bet (small, so it can be saved with the board)."""
    period, bm = split_market(r["market"])
    if r["market"] in core.TEAM_MARKETS:
        if r.get("point") is None and bm != "Moneyline":
            return None
        who = r["selection"] if bm == "Team Total" else r["side"]
        return {"kind": "team", "base": bm, "period": period, "home": tkey(who) == tkey(r.get("home", "")),
                "side": r["side"], "point": r.get("point")}
    m = r.get("model")
    if not m or m.get("kind") == "team" or r.get("point") is None or "dist" not in m:
        return None
    if not team_key:
        return None
    team_home = team_key == tkey(r.get("home", ""))
    side = r["side"]
    phi, shift = (m.get("phi") or 0.0), m.get("skew_shift")
    mu = _solve_mu(m["dist"], float(r["point"]), side, m["prob"] / 100, m.get("sd", 1.0), phi, shift)
    return {"kind": "prop", "market": r["market"], "dist": m["dist"], "mu": round(max(mu, 0.01), 3),
            "sd": m.get("sd", 1.0), "phi": phi, "skew_shift": shift,
            "home": team_home, "starter": m.get("starter", True),
            "minutes_cv": min(float(m.get("minutes_cv") or 0.0), 0.35),
            "status": m.get("status") or r.get("status"),
            "phi_source": m.get("phi_source"), "phi_n": m.get("phi_n"),
            "player": pkey(r["selection"]), "side": side, "point": float(r["point"]),
            "had_blowout": any(c.get("key") == "blowout" for c in m.get("checks", []))}


class Game:
    """One game played RUNS times. Draws are shared, so every bet reads the same game scripts."""

    def __init__(self, gp, runs=RUNS, seed=None):
        self.gp, self.runs = gp, runs
        if seed is None:
            seed = game_seed(gp.get("sport"), gp.get("event_id"), gp.get("home"),
                             gp.get("away"), gp.get("commence"), gp.get("margin"), gp.get("total"))
        self.seed = seed
        self.rng = np.random.default_rng(seed)
        z_m, z_t = self.rng.standard_normal(runs), self.rng.standard_normal(runs)
        self.z_m, self.z_t = z_m, z_t
        self.M = gp["margin"] + gp["sd"] * z_m           # home margin
        self.T = np.maximum(gp["total"] + gp["tsd"] * z_t, 0)
        # A huge margin used to push one side below zero. Clip, then the other side keeps the points.
        self.H = np.maximum((self.T + self.M) / 2, 0)
        self.A = np.maximum((self.T - self.M) / 2, 0)
        if gp.get("sport") in ("NHL", "MLB"):
            self._counts(gp, z_m, z_t)
        self._period, self._form, self._passing, self._team = {}, {}, {}, {}
        self._pace, self._blow_z, self._script_z = None, {}, {}
        self._player_z, self._player_u, self._player_uq = {}, {}, {}
        self._stat_cache = {}  # (player, market, mu, ...) -> draw; nested legs share it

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
            mh = mh * np.exp(self.rng.normal(-0.01 / 2, 0.1, runs))
            ma = ma * np.exp(self.rng.normal(-0.01 / 2, 0.1, runs))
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
        hw = self.rng.random(runs) < (np.asarray(mh) / (np.asarray(mh) + np.asarray(ma)))
        if sport == "NHL":
            # Counting score excludes shootout goal; final score includes it.
            shootout = tie & (self.rng.random(runs) < teams.NHL_SHOOTOUT_SHARE)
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
            f, k, rho = PERIOD_F[p], PERIOD_SD[p], PERIOD_RHO[p]
            e1, e2 = self.rng.standard_normal(self.runs), self.rng.standard_normal(self.runs)
            m = f * self.gp["margin"] + k * self.gp["sd"] * (rho * self.z_m + math.sqrt(1 - rho ** 2) * e1)
            t = np.maximum(f * self.gp["total"] + k * self.gp["tsd"] * (rho * self.z_t + math.sqrt(1 - rho ** 2) * e2), 0)
            self._period[p] = (m, t)
        return self._period[p]

    def _shared(self, store, key, sd):
        if key not in store:
            store[key] = np.exp(self.rng.normal(-sd ** 2 / 2, sd, self.runs))
        return store[key]

    def _pace_factor(self, market):
        """Shared both-teams tempo multiplier for this market (mean 1)."""
        if self._pace is None:
            sd = PACE_SD.get(self.gp.get("sport"), 0.04)
            self._pace = np.exp(self.rng.normal(-sd ** 2 / 2, sd, self.runs))
        load = PACE_LOADING.get(market, 0.4)
        f = self._pace ** load
        return f / max(float(np.mean(f)), 1e-9)

    def _player_draws(self, player):
        """Per-player latent draws, shared across all of his legs: a minutes
        z, a foul/bench uniform and a questionable uniform."""
        if player not in self._player_z:
            self._player_z[player] = self.rng.standard_normal(self.runs)
            self._player_u[player] = self.rng.random(self.runs)
            self._player_uq[player] = self.rng.random(self.runs)
        return self._player_z[player], self._player_u[player], self._player_uq[player]

    @staticmethod
    def _mixture(u, p, cut):
        """Mean-1 two-point multiplier: cut with prob p, else the offset."""
        f = np.where(u < p, cut, 1.0)
        return f / max(float(np.mean(f)), 1e-9)

    def score(self, lp):
        """A number per run; the bet wins where it's above 0 (at the posted line)."""
        if lp["kind"] == "team":
            if lp["period"]:
                m, t = self.period(lp["period"])
            elif self.gp.get("sport") == "NHL" and lp["base"] != "Moneyline":
                m, t = self.M_count, self.T_count
            else:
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

    def stat(self, lp):
        # Cache per player+market+inputs: two legs on the same stat
        # (Over 20.5 + Over 25.5) must read the SAME simulated stat, or
        # joint pricing understates nested parlays.
        key = (lp.get("player"), lp.get("market"), lp.get("mu"), lp.get("sd"),
               lp.get("phi"), lp.get("dist"), lp.get("home"), lp.get("starter"),
               lp.get("status"), lp.get("minutes_cv"), lp.get("skew_shift"))
        if key not in self._stat_cache:
            self._stat_cache[key] = self._stat_draw(lp)
        return self._stat_cache[key]

    def _stat_draw(self, lp):
        g, mk, sport = self.gp, lp["market"], self.gp["sport"]
        own, opp = (self.H, self.A) if lp["home"] else (self.A, self.H)
        own0 = max((g["total"] + (g["margin"] if lp["home"] else -g["margin"])) / 2, 0.5)
        opp0 = max(g["total"] - own0, 0.5)
        mult = np.ones(self.runs)
        if mk in OPP_DRIVEN:
            elast_f = np.clip(opp / opp0, 0.4, 1.8) ** OPP_DRIVEN[mk]
        elif sport in ("NFL", "NCAAF") and mk in PASSING:
            # Passing volume follows the game total and the script tilt below,
            # not own points: a trailing team throws more while scoring less,
            # so own-points elasticity would fight the script effect.
            elast_f = np.clip(self.T / max(g["total"], 1.0), 0.4, 1.8) ** ELAST.get(mk, 0.5)
        else:
            elast_f = np.clip(own / own0, 0.4, 1.8) ** ELAST.get(mk, 0.5)
        mult *= elast_f
        mine = self.M if lp["home"] else -self.M
        # Shared pace: both teams' counting stats rise/fall with tempo.
        mult *= self._pace_factor(mk)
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
                self._blow_z[lp["home"]] = self.rng.standard_normal(self.runs)
            bz = self._blow_z[lp["home"]]
            sig = np.clip(0.02 + 0.006 * np.maximum(np.abs(mine) - thr, 0.0), 0.02, 0.12)
            if lp.get("starter", True):
                mean_cut = cut(mine) / max(float(np.mean(cut(even))), 1e-6)
                mult *= mean_cut * np.exp(sig * bz - sig ** 2 / 2)
            else:
                bench = lambda mm: 1 + 0.6 * (1 - cut(mm))
                mean_bench = bench(mine) / max(float(np.mean(bench(even))), 1e-6)
                mult *= mean_bench * np.exp(-0.6 * sig * bz - (0.6 * sig) ** 2 / 2)
        if sport in ("NFL", "NCAAF"):
            # Script branching: the pass/run tilt is nonlinear in the margin
            # (garbage time is not just a bigger lead), sample-centred so the
            # marginal mean stays the model's, plus a shared script shock that
            # loads pass and rush with opposite signs.
            quad = mine * np.abs(mine)
            if mk in PASSING:
                tilt = np.clip(1 - 0.006 * mine - 0.00035 * quad, 0.72, 1.35)
                mult *= tilt / max(float(np.mean(tilt)), 1e-9)
                mult *= self._shared(self._passing, lp["home"], 0.12)
                load = SCRIPT_SD
            elif mk in RUSHING:
                tilt = np.clip(1 + 0.006 * mine + 0.00030 * quad, 0.75, 1.32)
                mult *= tilt / max(float(np.mean(tilt)), 1e-9)
                load = -SCRIPT_SD
            elif mk == "Rush+Rec Yds":
                load = -0.3 * SCRIPT_SD
            else:
                load = 0.0
            if load:
                if lp["home"] not in self._script_z:
                    self._script_z[lp["home"]] = self.rng.standard_normal(self.runs)
                f = np.exp(load * self._script_z[lp["home"]] - load ** 2 / 2)
                mult *= f / max(float(np.mean(f)), 1e-9)
        if sport == "NHL" and mk in NHL_STATE:
            # Score state on top of the scoring elasticity (Saves already load
            # on opponent scoring above; a leading goalie also faces the push).
            f = np.clip(1 + NHL_STATE[mk] * mine, 0.8, 1.3)
            mult *= f / max(float(np.mean(f)), 1e-9)
        if mk in TEAM_SHOCK:
            mult *= self._shared(self._team, lp["home"], TEAM_SD)
        mult *= self._shared(self._form, lp["player"], 0.10)
        # Per-player minutes distribution, shared across his legs: lognormal
        # with his usage CV (capped in leg_params), mean 1. The model already
        # put minutes_cv^2 into phi / (minutes_cv*mu)^2 into sd, and the
        # residual-variance budget below subtracts var(mult) -- which now
        # includes this factor -- so the minutes variance is spent once, as
        # correlation, not added on top of the marginal spread.
        pz, pu, puq = self._player_draws(lp["player"])
        cv = min(float(lp.get("minutes_cv") or 0.0), 0.35)
        if cv > 0:
            f = np.exp(cv * pz - cv ** 2 / 2)
            mult *= f / max(float(np.mean(f)), 1e-9)
        if sport in ("NBA", "NCAAB") and lp.get("starter", True):
            mult *= self._mixture(pu, FOUL_P, FOUL_CUT)   # foul trouble / benching
        status = str(lp.get("status") or "").lower()
        if any(t in status for t in ("questionable", "doubtful", "pending")):
            mult *= self._mixture(puq, QUESTIONABLE_P, QUESTIONABLE_CUT)
        # Center the game-script effects so the sim starts from the stats model's own number.
        base = elast_f if mk not in OPP_DRIVEN else np.ones(self.runs)
        mult /= max(float(np.mean(base)), 1e-6)
        lam = lp["mu"] * mult
        if lp["dist"] == "poisson":
            # The stats model's curve is a negative binomial: a Poisson whose rate swings from game
            # to game. The game script above already swings it some; the rest is drawn here.
            m_ = float(np.mean(mult)) or 1.0
            phi_r = max((lp.get("phi") or 0.0) - float(np.var(mult)) / m_ ** 2, 0.0)
            if phi_r > 1e-6:
                lam = lam * self.rng.gamma(1 / phi_r, phi_r, self.runs)
            return self.rng.poisson(np.maximum(lam, 0)).astype(float)
        extra = float(np.var(mult)) * lp["mu"] ** 2
        resid = math.sqrt(max(lp["sd"] ** 2 - extra, (0.5 * lp["sd"]) ** 2))
        sh = lp.get("skew_shift")
        if sh:
            # Lopsided curve: a shifted gamma with the same average and spread, long right tail.
            k = ((lp["mu"] + sh) / resid) ** 2
            if 0 < k < 5000:
                z = (self.rng.gamma(k, 1.0, self.runs) - k) / math.sqrt(k)
                return lam + resid * z
        return lam + resid * self.rng.standard_normal(self.runs)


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
        g = Game(gp)
        close = []
        for r in rs:
            try:
                lp = leg_params(r, gp, team_of(r))
            except Exception:
                lp = None
            if not lp:
                continue
            r["sim_game"], r["sim_leg"] = gp, lp
            _price(r, g, gp, lp)
            p_sim = r["sim"]["prob"] / 100
            if close_call(p_sim, r.get("price")) or p_sim < 0.05 or p_sim > 0.95:
                close.append(r)
        if close:   # close calls at the price: play this game DEEP_RUNS times and re-price them
            g = Game(gp, runs=DEEP_RUNS)
            for r in close:
                _price(r, g, gp, r["sim_leg"])
        _enforce_alt_monotone(rs)


def _enforce_alt_monotone(rows):
    """Alt ladders must be monotone in the line: a higher Over line cannot be
    likelier than a lower one. Legs are priced off shared runs but solved to
    their own model chance, so MC noise can invert neighbouring alts; fix the
    ladder (same player/market/side) with a cumulative min/max in line order."""
    groups = {}
    for r in rows:
        lp = r.get("sim_leg") or {}
        if lp.get("kind") == "prop" and r.get("sim"):
            groups.setdefault((lp["player"], lp["market"], lp["side"]), []).append(r)
    for rs in groups.values():
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: r["sim_leg"]["point"])
        probs = [r["sim"]["prob"] / 100 for r in rs]
        fixed = sim_dist.enforce_monotone(probs, decreasing=rs[0]["sim_leg"]["side"] in ("Over", "Yes"))
        for r, p in zip(rs, fixed):
            r["sim"]["prob"] = round(p * 100, 1)


def _price(r, g, gp, lp):
    if lp["kind"] == "prop":
        x = g.stat(lp)
        sc = (x - lp["point"]) * (1 if lp["side"] in ("Over", "Yes") else -1)
        med = float(np.median(x))
    else:
        sc, med = g.score(lp), None
    ties = float(np.mean(sc == 0))
    # Push-conditional like the stats model it blends into: a push refunds,
    # it is not a loss. Unconditional here dragged whole-line probs down.
    p = float(np.mean(sc > 0)) / (1 - ties) if ties < 1 else 0.5
    r["sim"] = {"prob": round(p * 100, 1), "median": None if med is None else round(med, 1),
                "runs": g.runs, "src": gp["src"], "push": round(ties * 100, 1)}


def joint(legs, runs=RUNS):
    """Chance every leg hits, priced from component stat/score events.

    Each leg hits when its simulated component clears its posted line. The
    component distribution is centred on the leg's canonical probability
    (sim_leg mu was solved from model prob; canonical shift is applied as a
    quantile-preserving threshold only when canonical differs materially).
    Small joint/small-p tails deepen to 100k runs.
    """
    if not legs or any(not l.get("sim_leg") or not l.get("sim_game") for l in legs):
        return None
    probs = []
    for l in legs:
        p = core.canonical_prob(l)
        probs.append(min(max(p if p is not None else l["prob"] / 100, 0.001), 0.999))
    if min(probs) < 0.05 or float(np.prod(probs)) < 0.02:
        runs = max(runs, DEEP_RUNS)
    g = Game(legs[0]["sim_game"], runs=runs)
    jitter = np.random.default_rng(game_seed("joint", *[l.get("event_id") for l in legs]))
    ok = np.ones(runs, dtype=bool)
    for l, p in zip(legs, probs):
        sc = g.score(l["sim_leg"]) + jitter.uniform(-1e-6, 1e-6, runs)
        raw_hit = sc > 0
        raw_p = float(raw_hit.mean())
        # Component event is primary. If canonical calibration moved the leg
        # materially from the component hit rate, threshold the same component
        # scores at the canonical quantile so calibration is not discarded.
        if abs(raw_p - p) > 0.01:   # >2 MC sd at 10k runs: calibration wins
            ok &= sc > np.quantile(sc, 1 - p)
        else:
            ok &= raw_hit
    return float(ok.mean())
