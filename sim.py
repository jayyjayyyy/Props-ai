"""Game simulator — Dimers-style: play each game 10,000 times and read every bet off the same runs.
Close calls at the price (bsim.common.close_call) get their game re-played 100,000 times.

Each run draws one game script from the team model (home margin and total, with the usual spread
of results for the sport), so the final score, both team totals, the first half / quarter and every
player's stat line come from the same game. That is what keeps them consistent with each other:
in a run where a team scores a lot, its scorers tend to have big nights; in a blowout the starters
sit late; in an NFL game a team that is way ahead runs the ball more and passes less.

Player stat lines:
  stat = base × (his team's points / projected)^elasticity × blowout cut × game-script tilt
         × his own form that night × his team's passing game that night (passers and receivers)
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
    lo, hi = 0.01, max(4.0, line * 4 + 4)
    for _ in range(40):
        mid = (lo + hi) / 2
        cdf = model.nb_cdf(k - 1, mid, phi or 0.0)
        lo, hi = (mid, hi) if 1 - cdf < p_over else (lo, mid)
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
        g, mk, sport = self.gp, lp["market"], self.gp["sport"]
        own, opp = (self.H, self.A) if lp["home"] else (self.A, self.H)
        own0 = max((g["total"] + (g["margin"] if lp["home"] else -g["margin"])) / 2, 0.5)
        opp0 = max(g["total"] - own0, 0.5)
        mult = np.ones(self.runs)
        if mk in OPP_DRIVEN:
            mult *= np.clip(opp / opp0, 0.4, 1.8) ** OPP_DRIVEN[mk]
        else:
            mult *= np.clip(own / own0, 0.4, 1.8) ** ELAST.get(mk, 0.5)
        mine = self.M if lp["home"] else -self.M
        thr = BLOWOUT_AT.get(sport)
        if thr and lp.get("starter") and not lp.get("had_blowout"):
            # Starters sit late in blowouts. His game log already has his usual share of blowouts,
            # so only the EXTRA risk vs an even matchup counts (a big favourite gets cut, a pick'em doesn't).
            cut = lambda mm: np.clip(1 - 0.015 * (np.abs(mm) - thr), 0.7, 1.0)
            mult *= cut(mine) / max(float(np.mean(cut(g["sd"] * self.z_m))), 1e-6)
        if sport in ("NFL", "NCAAF"):
            if mk in PASSING:
                mult *= np.clip(1 - 0.006 * mine, 0.85, 1.15)          # trailing teams throw more
            elif mk in RUSHING:
                mult *= np.clip(1 + 0.006 * mine, 0.85, 1.15)          # leading teams run the clock
            if mk in PASSING:
                mult *= self._shared(self._passing, lp["home"], 0.12)
        if mk in TEAM_SHOCK:
            mult *= self._shared(self._team, lp["home"], TEAM_SD)
        mult *= self._shared(self._form, lp["player"], 0.10)
        # Center the game-script effects so the sim starts from the stats model's own number.
        base = np.ones(self.runs)
        base *= np.clip(own / own0, 0.4, 1.8) ** ELAST.get(mk, 0.5) if mk not in OPP_DRIVEN else 1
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


def _price(r, g, gp, lp):
    if lp["kind"] == "prop":
        x = g.stat(lp)
        sc = (x - lp["point"]) * (1 if lp["side"] in ("Over", "Yes") else -1)
        med = float(np.median(x))
    else:
        sc, med = g.score(lp), None
    p = float(np.mean(sc > 0))          # a push counts as no win, like the books
    ties = float(np.mean(sc == 0))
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
        if abs(raw_p - p) > 0.02:
            ok &= sc > np.quantile(sc, 1 - p)
        else:
            ok &= raw_hit
    return float(ok.mean())
