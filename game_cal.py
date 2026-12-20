"""Game-script calibration from the history warehouse (props_game_results).

The team model (teams.py) and the light simulator (sim.py) draw every game
script from a projected margin and total with a fixed spread of results per
sport: `teams.SPORT[sport]["sd"]` / `["tsd"]`, the home edge `"hca"` and the
recency half-life `"half"`. Those were priors. The warehouse holds three
seasons of final scores for every league, so this module replays the team
model's own rating formula over that history, one game at a time with only
earlier games in hand, and measures:

- how wide the model's margin and total misses really are (`sd`, `tsd`),
- the home edge the ratings leave over (`hca`),
- whether its totals read high or low season after season (`total_bias`),
- which recency half-life predicts the next game best (`half`).

Everything is walk-forward (a game is predicted from games before it) and
scored per season, so a number is adopted only when the newest season agrees
with the older ones. Fits are shrunk toward the shipped priors by
n / (n + K) games. The result is stored in props_settings (`game_cal_v1`)
and applied to `teams.SPORT` and `sim.SPORT` by `apply()`; `fit_defaults()`
is what shipped in this file from the Dec 2026 warehouse.

Nothing here reads a market line: this is the model's own spread of results.
The market blend of the game script lives in `sim.game_params`.
"""
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone

SETTING_KEY = "game_cal_v1"
REFIT_DAYS = 7
MIN_GAMES = 5                 # both teams need this many prior games to be scored
MIN_SEASON = 150              # scored games a season needs to count
JUDGE_MIN = 400               # ...and to be the held-out season that decides a half-life
SEASON_OVER_DAYS = 45         # no game this long: the newest season is over, the next starts from it
SHRINK_K = 300.0              # games' worth of the prior
HALF_GRID = (5, 8, 12, 16, 20, 30, 45)
BIAS_CAP = {"NBA": 4.0, "NCAAB": 4.0, "NFL": 3.0, "NCAAF": 4.0, "NHL": 0.5, "MLB": 0.6}
PRIOR = {  # mirrors teams.SPORT before this module existed
    "NBA":   {"hca": 2.3, "sd": 12.5, "tsd": 19.0, "half": 20, "regress": 5},
    "NCAAB": {"hca": 3.0, "sd": 11.0, "tsd": 17.0, "half": 15, "regress": 3},
    "NFL":   {"hca": 1.5, "sd": 13.5, "tsd": 13.5, "half": 6,  "regress": 5},
    "NCAAF": {"hca": 2.5, "sd": 16.0, "tsd": 16.0, "half": 5,  "regress": 2},
    "NHL":   {"hca": 0.2, "sd": 2.4,  "tsd": 2.3,  "half": 25, "regress": 20},
    "MLB":   {"hca": 0.15, "sd": 4.2, "tsd": 4.4,  "half": 20, "regress": 35},
}
LEAGUES = tuple(PRIOR)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _nhl_counting(row):
    """Regulation + overtime goals: ESPN's displayed NHL score adds the shootout
    winner's goal, which books do not count for totals and puck lines."""
    ls = row.get("linescores") if isinstance(row.get("linescores"), dict) else {}
    h, a = ls.get("home"), ls.get("away")
    hs, as_ = _num(row.get("home_score")), _num(row.get("away_score"))
    if isinstance(h, list) and isinstance(a, list) and len(h) >= 3 and len(h) == len(a):
        try:
            hr, ar = sum(float(x) for x in h), sum(float(x) for x in a)
        except (TypeError, ValueError):
            return hs, as_, False
        # A shootout shows as an extra "period" of 0-0 (or 1-0 to the winner)
        # after OT; the displayed score is one more than the counting score.
        if hs is not None and as_ is not None and abs(hs - as_) == 1 and \
                (hs + as_) - (hr + ar) == 1:
            return hr, ar, True
        if hs is not None and as_ is not None and hr + ar == hs + as_:
            return hs, as_, False
    return hs, as_, False


class _Team:
    __slots__ = ("sm", "sw", "sw2", "spf", "spa", "games")

    def __init__(self):
        self.sm = self.sw = self.sw2 = self.spf = self.spa = 0.0
        self.games = []   # (weight-at-add index, opp, margin)

    def add(self, d, margin, pf, pa, opp):
        self.sm = margin + d * self.sm
        self.spf = pf + d * self.spf
        self.spa = pa + d * self.spa
        self.sw = 1.0 + d * self.sw
        self.sw2 = 1.0 + d * d * self.sw2
        self.games.append(opp)
        if len(self.games) > 60:
            del self.games[0]

    @property
    def n(self):
        return len(self.games)

    @property
    def margin(self):
        return self.sm / self.sw if self.sw else 0.0

    @property
    def n_eff(self):
        return self.sw * self.sw / self.sw2 if self.sw2 else 0.0


def _rate(teams, t, k, prior=0.0):
    """Rating of a team state: own recency-weighted margin plus its opponents'
    raw margins (schedule), shrunk toward `prior` by n_eff / (n_eff + k) --
    the same formula as teams.rating."""
    opps = [teams[o] for o in t.games if o in teams and teams[o].n]
    sos = sum(o.margin for o in opps) / len(opps) if opps else 0.0
    shrink = t.n_eff / (t.n_eff + k)
    return (t.margin + sos) * shrink + (1 - shrink) * prior


def _replay(games, half, cfg, priors=None, end_ratings=None):
    """Walk one league's games (sorted by date) and return per-season
    residual rows: (season, actual_margin, pred_margin_no_hca, neutral,
    actual_total, pred_total, se2). priors: {season: {team: rating}} the
    early-season shrink pulls toward (0 = league average). end_ratings, when
    a dict is passed, is filled with {season: {team: rating at season end}}."""
    d = 0.5 ** (1.0 / half)
    k = cfg["regress"]
    out = []
    teams = {}
    season_env = defaultdict(lambda: [0.0, 0])
    cur_season = None
    priors = priors or {}

    def _close(season):
        if end_ratings is not None and season is not None and teams:
            pr = priors.get(season) or {}
            end_ratings[season] = {tid: _rate(teams, t, k, pr.get(tid, 0.0))
                                   for tid, t in teams.items() if t.n >= MIN_GAMES}
    for g in games:
        s = g.get("season_year")
        if s != cur_season:
            _close(cur_season)
            teams, cur_season = {}, s
        h = teams.get(g["home_team_id"]) or teams.setdefault(g["home_team_id"], _Team())
        a = teams.get(g["away_team_id"]) or teams.setdefault(g["away_team_id"], _Team())
        hs, as_ = g["hs"], g["as"]
        if h.n >= MIN_GAMES and a.n >= MIN_GAMES:
            pr = priors.get(s) or {}
            def rate(t, tid):
                return _rate(teams, t, k, pr.get(tid, 0.0)), cfg["sd"] ** 2 / (t.n_eff + k)
            rh, seh = rate(h, g["home_team_id"])
            ra, sea = rate(a, g["away_team_id"])
            env = season_env[s]
            L = env[0] / env[1] if env[1] else (h.spf + h.spa) / h.sw
            def tot_of(t):
                pf, pa = t.spf / t.sw, t.spa / t.sw
                shrink = t.n_eff / (t.n_eff + k)
                return shrink * (pf + pa) + (1 - shrink) * L, shrink * pf + (1 - shrink) * L / 2, \
                    shrink * pa + (1 - shrink) * L / 2
            _th, hpf, hpa = tot_of(h)
            _ta, apf, apa = tot_of(a)
            pred_total = (hpf + apa + apf + hpa) / 2
            out.append((s, hs - as_, rh - ra, bool(g.get("neutral_site")), hs + as_, pred_total,
                        seh + sea))
        env = season_env[s]
        env[0] += hs + as_
        env[1] += 1
        h.add(d, hs - as_, hs, as_, g["away_team_id"])
        a.add(d, as_ - hs, as_, hs, g["home_team_id"])
    _close(cur_season)
    return out


def carryover(end_ratings):
    """Slope of a season's end rating on the previous season's, over every team
    in both (least squares through the origin), and the pairs it used."""
    seasons = sorted(end_ratings)
    xs, ys = [], []
    for prev, cur in zip(seasons, seasons[1:]):
        a, b = end_ratings[prev], end_ratings[cur]
        for tid, r0 in a.items():
            if tid in b:
                xs.append(r0)
                ys.append(b[tid])
    sxx = sum(x * x for x in xs)
    if len(xs) < 12 or sxx <= 0:
        return None, len(xs)
    return sum(x * y for x, y in zip(xs, ys)) / sxx, len(xs)


def priors_from(end_ratings, carry):
    """{season: {team: carry x last season's end rating}} for every season that
    has a season before it on record."""
    seasons = sorted(end_ratings)
    return {cur: {tid: carry * r for tid, r in end_ratings[prev].items()}
            for prev, cur in zip(seasons, seasons[1:])}


def prepare(rows, league):
    """Warehouse rows for one league -> sorted game dicts the replay reads."""
    games = []
    for r in rows:
        if r.get("league") != league:
            continue
        if r.get("season_type") not in (None, 2, "2"):
            continue  # regular season only: preseason and playoffs are a different game
        if not r.get("home_team_id") or not r.get("away_team_id"):
            continue
        if league == "NHL":
            hs, as_, _so = _nhl_counting(r)
        else:
            hs, as_ = _num(r.get("home_score")), _num(r.get("away_score"))
        if hs is None or as_ is None or hs + as_ <= 0:
            continue
        games.append({**r, "hs": hs, "as": as_})
    games.sort(key=lambda g: str(g.get("game_date") or ""))
    return games


def _sd(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def _season_stats(res, hca):
    """Per-season (n, margin rmse, sd of margin residual, total bias, total sd, mean se2)."""
    by = defaultdict(list)
    for row in res:
        by[row[0]].append(row)
    out = {}
    for s, rows in by.items():
        if len(rows) < MIN_SEASON:
            continue
        mres = [am - (pm + (0 if neu else hca)) for _s, am, pm, neu, _at, _pt, _se in rows]
        tres = [at - pt for _s, _am, _pm, _neu, at, pt, _se in rows]
        out[s] = {"n": len(rows), "msd": _sd(mres), "tsd": _sd(tres),
                  "tbias": sum(tres) / len(tres), "se2": sum(r[6] for r in rows) / len(rows),
                  "mse": sum(x * x for x in mres) / len(mres)}
    return out


def _days_since(iso, today=None):
    try:
        d = datetime.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return 0
    now = today or datetime.now(timezone.utc)
    return (now.replace(tzinfo=None) - d).days


def fit_league(games, league, prior=None, today=None):
    """Walk-forward fit for one league. Returns the spec dict or None."""
    cfg = dict(prior or PRIOR[league])
    if len(games) < 2 * MIN_SEASON:
        return None
    # 1. Half-life: the grid value with the lowest margin MSE on all seasons
    #    but the newest, adopted only if the newest season agrees it beats
    #    the shipped half-life.
    # The judge is the newest season with enough games; a season a few weeks
    # old (the current one) still counts in the fit but cannot decide alone.
    counts = defaultdict(int)
    for g in games:
        if g.get("season_year") is not None:
            counts[g["season_year"]] += 1
    full = sorted(s for s, c in counts.items() if c >= JUDGE_MIN)
    newest = full[-1] if full else (max(counts) if counts else None)
    best_half, best_mse, prior_mse_new, best_mse_new = cfg["half"], None, None, None
    cand = {}
    for hl in sorted(set(HALF_GRID) | {cfg["half"]}):
        res = _replay(games, hl, cfg)
        hca0 = _hca(res)
        st = _season_stats(res, hca0)
        old = [v for s, v in st.items() if s != newest]
        new = st.get(newest)
        if not old:
            continue
        mse_old = sum(v["mse"] * v["n"] for v in old) / sum(v["n"] for v in old)
        cand[hl] = (mse_old, new["mse"] if new else None, res, hca0, st)
    if not cand:
        return None
    prior_old, prior_new = cand.get(cfg["half"], (None, None))[:2]
    pick = min(cand, key=lambda hl: cand[hl][0])
    if pick != cfg["half"]:
        new_pick, new_prior = cand[pick][1], prior_new
        if new_pick is None or new_prior is None or new_pick > new_prior:
            pick = cfg["half"] if cfg["half"] in cand else pick   # newest season disagrees: keep
    half = pick
    _mse_old, _mse_new, res, hca_fit, st = cand[half]
    # 1b. Last season as the regression target. End ratings per season from the
    #     chosen replay; the carryover slope from consecutive seasons; replay
    #     again shrinking toward carry x last season instead of the league
    #     average, adopted only if the judge season's margin MSE improves.
    ends = {}
    _replay(games, half, cfg, end_ratings=ends)
    carry, n_pairs = carryover(ends)
    prior_spec = {"carry": None, "n_pairs": n_pairs, "adopted": False}
    team_priors = {}
    if carry is not None and 0.1 <= carry <= 1.0:
        pri = priors_from(ends, carry)
        res2 = _replay(games, half, cfg, priors=pri)
        hca2 = _hca(res2)
        st2 = _season_stats(res2, hca2)
        j0, j1 = st.get(newest), st2.get(newest)
        if j0 and j1 and j1["mse"] < j0["mse"]:
            res, hca_fit, st = res2, hca2, st2
            prior_spec.update(carry=round(carry, 3), adopted=True,
                              mse_judge=(round(j0["mse"], 2), round(j1["mse"], 2)))
            # Priors for the season the app is pricing: carry x the end ratings
            # of the season before it. If the newest season on record is still
            # being played, that is the one before the newest; if it ended more
            # than SEASON_OVER_DAYS ago, the next season starts from it.
            seasons_all = sorted(ends)
            last_date = max(str(g.get("game_date") or "") for g in games)
            over = _days_since(last_date, today) > SEASON_OVER_DAYS
            src_season = seasons_all[-1] if over or len(seasons_all) < 2 else seasons_all[-2]
            team_priors = {str(tid): round(carry * r, 3) for tid, r in ends[src_season].items()}
            prior_spec["from_season"] = src_season
    n = sum(v["n"] for v in st.values())
    if n < MIN_SEASON:
        return None
    w = n / (n + SHRINK_K)
    # 2. Spread of results. The replay's residual includes the ratings' own
    #    uncertainty, which teams.evaluate adds back as se, so take it out.
    msd_all = math.sqrt(sum(v["msd"] ** 2 * v["n"] for v in st.values()) / n)
    se2 = sum(v["se2"] * v["n"] for v in st.values()) / n
    sd_core = math.sqrt(max(msd_all ** 2 - se2, 0.5 * msd_all ** 2))
    tsd_all = math.sqrt(sum(v["tsd"] ** 2 * v["n"] for v in st.values()) / n)
    # 3. Total level: only if every season leans the same way.
    biases = [v["tbias"] for v in st.values()]
    tbias = sum(v["tbias"] * v["n"] for v in st.values()) / n
    agree = len(biases) >= 2 and (all(b > 0 for b in biases) or all(b < 0 for b in biases))
    cap = BIAS_CAP.get(league, 2.0)
    tbias_adopt = max(-cap, min(cap, w * tbias)) if agree else 0.0
    return {
        "league": league, "n": n, "seasons": {str(s): {k: round(v, 4) if isinstance(v, float) else v
                                                        for k, v in st[s].items()} for s in st},
        "half": half, "half_prior": cfg["half"],
        "hca": round((1 - w) * cfg["hca"] + w * hca_fit, 3), "hca_fit": round(hca_fit, 3),
        "sd": round((1 - w) * cfg["sd"] + w * sd_core, 3), "sd_fit": round(sd_core, 3),
        "msd_raw": round(msd_all, 3),
        "tsd": round((1 - w) * cfg["tsd"] + w * tsd_all, 3), "tsd_fit": round(tsd_all, 3),
        "total_bias": round(tbias_adopt, 3), "total_bias_fit": round(tbias, 3),
        "bias_agrees": agree, "shrink": round(w, 3),
        "prior": prior_spec, "team_priors": team_priors,
    }


def _hca(res):
    xs = [am - pm for _s, am, pm, neu, _at, _pt, _se in res if not neu]
    return sum(xs) / len(xs) if xs else 0.0


def fit(rows, leagues=LEAGUES, prior=None, today=None):
    """Fit every league present in the warehouse rows. Returns {league: spec}."""
    out = {}
    for lg in leagues:
        try:
            spec = fit_league(prepare(rows, lg), lg, (prior or PRIOR).get(lg), today=today)
        except Exception:
            spec = None
        if spec:
            out[lg] = spec
    return out


# ---------- applying a fit ----------
APPLIED = {}
TEAM_PRIORS = {}   # league -> {espn team id: carry x last season's end rating}


def prior_rating(sport, team_id):
    """What a team's rating regresses toward before this season says much: carry
    x last season's end rating from the warehouse, else 0 (league average)."""
    try:
        return float(TEAM_PRIORS.get(sport, {}).get(str(team_id), 0.0))
    except (TypeError, ValueError):
        return 0.0


def apply(specs, teams_mod=None, sim_mod=None):
    """Write a fit into teams.SPORT (hca, sd, tsd, half, total_bias) and sim.SPORT.
    Returns the leagues it changed."""
    if not isinstance(specs, dict):
        return []
    if teams_mod is None:
        import teams as teams_mod
    if sim_mod is None:
        import sim as sim_mod
    changed = []
    for lg, spec in specs.items():
        if not isinstance(spec, dict) or lg not in teams_mod.SPORT:
            continue
        cfg = teams_mod.SPORT[lg]
        vals = {}
        for key in ("hca", "sd", "tsd"):
            v = _num(spec.get(key))
            if v is not None and v > 0:
                vals[key] = v
        hl = spec.get("half")
        if isinstance(hl, (int, float)) and hl > 0:
            vals["half"] = int(hl)
        tb = _num(spec.get("total_bias"))
        if tb is not None:
            vals["total_bias"] = tb
        tp = spec.get("team_priors")
        if isinstance(tp, dict):
            TEAM_PRIORS[lg] = {str(k): v for k, v in tp.items() if _num(v) is not None}
            vals["team_priors"] = len(TEAM_PRIORS[lg])
        if not vals:
            continue
        cfg.update({k: v for k, v in vals.items() if k != "team_priors"})
        if "sd" in vals or "tsd" in vals:
            old = sim_mod.SPORT.get(lg, (12.0, 15.0))
            sim_mod.SPORT[lg] = (vals.get("sd", old[0]), vals.get("tsd", old[1]))
        APPLIED[lg] = dict(vals)
        changed.append(lg)
    return changed


def fit_defaults():
    """The fit shipped with this file (Dec 2026 warehouse, three seasons). Used at
    import so the live numbers are history-based before the first scheduled refit."""
    return dict(SHIPPED)


SHIPPED = {  # Dec 17 2026 warehouse fit: 2023-24 .. 2026-27 regular seasons, walk-forward
    'NBA': {"n": 3616, "half": 20, "half_prior": 20, "hca": 1.923, "hca_fit": 1.892, "sd": 13.821, "sd_fit": 13.931, "tsd": 18.893, "tsd_fit": 18.884, "total_bias": 0.0, "total_bias_fit": -0.318, "bias_agrees": False, "shrink": 0.923, "prior": {"carry": 0.375, "n_pairs": 90, "adopted": True, "mse_judge": [211.6, 210.82], "from_season": 2026}, "team_priors": {"25": 3.655, "10": 1.884, "13": 1.065, "9": -0.986, "30": 2.801, "17": -4.372, "19": 0.009, "14": 0.452, "18": 2.533, "5": 1.452, "2": 2.946, "20": -0.171, "1": 1.766, "28": 1.625, "29": -3.848, "3": -1.224, "15": -2.822, "27": -4.415, "4": -2.3, "8": 3.168, "26": -3.18, "12": 0.669, "6": -2.316, "24": 3.714, "21": 0.616, "23": -3.128, "22": 0.651, "16": 0.694, "11": -2.28, "7": 2.156}},
    'NCAAB': {"n": 15056, "half": 45, "half_prior": 15, "hca": 3.212, "hca_fit": 3.216, "sd": 11.054, "sd_fit": 11.055, "tsd": 17.26, "tsd_fit": 17.265, "total_bias": -1.25, "total_bias_fit": -1.275, "bias_agrees": True, "shrink": 0.98, "prior": {"carry": 0.832, "n_pairs": 1099, "adopted": True, "mse_judge": [188.38, 169.35], "from_season": 2026}, "team_priors": {"2737": 3.689, "2511": 1.645, "179": 1.89, "71": 3.5, "2837": -5.034, "2320": -1.881, "2504": -3.953, "128256": -36.12, "93": 3.474, "2437": -1.771, "2617": 5.871, "2181": -0.638, "2464": -5.721, "284": -4.468, "2678": -10.33, "2182": 0.258, "2199": -1.866, "2247": -4.275, "46": 2.149, "2415": -6.853, "120": -3.002, "2154": -11.701, "194": 7.631, "85": -5.613, "2084": 0.998, "2572": 0.307, "2272": 10.441, "231": 3.172, "2619": -0.565, "2599": 10.724, "2514": 1.108, "232": 2.471, "2083": -5.372, "48": -3.266, "87": 1.038, "112358": 1.775, "258": 10.868, "2520": -9.714, "2115": -2.244, "228": 6.739, "160": -6.471, "2168": 5.807, "2099": -6.462, "2184": 1.931, "315": -5.399, "227": 2.484, "56": -4.86, "2226": 1.835, "103": -0.958, "152": 7.338, "2428": -6.738, "221": 1.053, "2754": 0.352, "183": 2.513, "2066": -8.044, "259": 5.018, "2127": -0.087, "2132": 6.302, "2717": 0.517, "2006": 8.887, "256": 1.59, "2561": 3.101, "2803": -6.51, "2050": -3.401, "309": -4.2, "2603": 2.009, "322": -4.362, "2670": 9.783, "2681": -2.729, "2309": 3.124, "2653": 3.394, "213": -2.75, "2217": 0.165, "526": -0.46, "94": 1.941, "2750": 3.832, "189": 3.368, "326": -0.584, "2117": -3.02, "2026": 1.829, "2649": 4.512, "6": 1.197, "350": 5.382, "2515": -0.642, "2710": -10.609, "2244": 4.989, "2747": -0.547, "2349": -3.598, "261": 1.394, "2330": -2.077, "2344": -1.046, "113": 1.874, "276": 2.535, "2229": 0.357, "195": -0.648, "2032": 4.065, "2711": -2.76, "324": -0.795, "47": 3.459, "142": 4.79, "236": -1.765, "2643": -6.383, "193": 6.69, "295": -1.317, "153": 9.088, "2110": 2.642, "127": 10.427, "2142": 0.176, "2633": 10.027, "2382": 1.996, "8": 10.751, "2582": -2.951, "41": 11.096, "2441": -4.486, "12": 15.941, "57": 14.817, "2729": 2.428, "55": 1.042, "338": 2.488, "2335": 3.39, "2413": -1.72, "2166": 2.849, "2450": -3.329, "2507": 2.418, "107": -5.038, "2752": 0.426, "2368": 2.405, "61": 8.958, "91": -2.605, "2534": 3.8, "98": 2.756, "2635": -3.348, "111": -3.59, "104": -0.042, "5": 3.692, "2400": -15.816, "2550": 4.701, "2612": -0.211, "2755": -2.617, "2057": 7.153, "2005": -11.485, "2377": 8.124, "3134": -29.365, "2506": -0.888, "2426": 4.399, "59": -1.958, "2379": -6.863, "135": 1.94, "2241": -11.257, "2628": 5.872, "2443": -1.165, "145": 1.877, "2545": -4.349, "2390": 8.597, "294": -3.182, "45": 6.595, "311": -5.112, "2350": -4.64, "325": -5.955, "139": 11.835, "2546": 1.671, "2567": 7.488, "2627": -1.401, "154": 4.027, "44": -0.064, "239": 5.007, "292": 3.626, "77": 2.78, "2385": -1.458, "2429": 0.326, "282": -1.259, "270": -2.894, "2261": -2.259, "305": 0.765, "2130": -6.86, "269": 1.365, "399": -4.192, "82": 4.054, "2174": -1.041, "2459": -8.452, "2433": -9.586, "250": 1.053, "238": 10.994, "288": 1.411, "158": 10.15, "2698": -3.518, "302": 0.277, "349": -5.67, "2010": -3.725, "202": 8.061, "2277": -4.694, "79": 3.132, "2634": 3.265, "245": 6.977, "2466": -4.36, "140": -10.992, "275": 7.963, "2097": 0.268, "2": 5.756, "2065": -2.143, "2305": 8.226, "2739": 0.461, "66": 13.836, "161": -5.098, "333": 9.917, "155": -2.6, "248": 12.856, "2329": -1.23, "357": -0.337, "2655": -1.53, "2535": 1.567, "249": 1.615, "2046": 2.838, "356": 13.15, "2296": -9.209, "130": 16.023, "2473": 1.491, "201": 5.456, "2598": -8.0, "2751": 3.258, "233": -3.225, "3101": -0.513, "2116": 4.316, "2275": 5.619, "58": 9.936, "50": -4.113, "149": -0.136, "2638": -2.105, "2771": 2.717, "2571": 0.617, "97": 11.171, "2569": -9.224, "2250": 15.024, "2640": -4.61, "38": 1.915, "147": 2.416, "254": -1.881, "23": -4.747, "2352": -4.176, "119": 2.341, "2253": 6.079, "2870": -2.8, "2000": -3.221, "36": 3.203, "2916": -2.473, "68": 5.308, "2492": -5.883, "2692": -0.035, "328": 9.8, "30": 0.234, "13": -1.308, "265": 0.305, "70": 2.558, "204": -0.182, "2449": 5.434, "2458": 1.822, "252": 8.571, "222": 6.19, "300": 5.44, "3246": -31.661, "25": 3.655, "2934": -8.448, "2239": -0.279, "2463": 0.665, "130201": -21.762, "2351": 0.862, "124946": -28.015, "2501": -2.959, "2547": 1.496, "2172": -1.193, "27": -3.694, "2539": 0.978, "28": 2.825, "2608": 11.332, "2900": 6.345, "2856": 4.872, "2908": -2.385, "278": 0.057, "26": 6.95, "331": 0.641, "264": 3.928, "2029": -5.271, "2378": 4.446, "2509": 11.555, "339": -6.981, "2405": 1.633, "2193": 4.731, "52": 4.341, "2016": -10.05, "2579": 0.281, "2448": -3.402, "2565": 0.014, "96": 8.454, "2447": -2.501, "277": 3.857, "116": -2.418, "151": -3.121, "290": -0.471, "2230": 1.212, "2885": -4.704, "2529": -2.957, "2363": -5.676, "2724": 6.521, "2427": -0.012, "2641": 9.777, "2815": -0.597, "197": 3.132, "198": -4.083, "2306": -0.263, "2430": -2.482, "2674": 0.366, "2197": -3.679, "2623": 0.83, "2031": -2.114, "242": -2.284, "3084": 5.613, "2294": 7.709, "2523": 2.911, "150": 17.72, "251": 6.292, "2540": 2.028, "166": 1.124, "9": 1.27, "253": -4.705, "301": -3.957, "304": -1.837, "2541": 9.401, "16": -3.338, "2440": 4.703, "2348": 0.204, "24": 4.455, "2502": 1.069, "2439": 1.189, "2630": 1.767, "21": 6.853, "299": -3.282, "2483": -0.153, "62": 5.023, "2393": 1.385, "164": -1.883, "2325": -3.189, "257": 1.216, "2086": 1.889, "88": -4.93, "218": 0.872, "2169": -8.589, "2210": -1.509, "2636": -10.11, "84": 5.764, "99": 3.22, "156": 1.897, "167": 7.237, "344": -1.562, "2453": -7.083, "279": 1.338, "2287": 4.677, "108806": -24.574, "2460": 7.352, "2198": -2.215, "2454": -6.932, "171": 2.097, "108": 2.444, "219": 2.456, "225": -3.014, "172": 2.66, "314": -0.18, "2011": -6.405, "3229": -44.866, "43": 8.498, "163": -1.757, "235": 0.625, "159": -2.671, "3120": -24.486}},
    'NFL': {"n": 570, "half": 6, "half_prior": 6, "hca": 2.118, "hca_fit": 2.443, "sd": 12.346, "sd_fit": 11.738, "tsd": 13.636, "tsd_fit": 13.708, "total_bias": 0.0, "total_bias_fit": 0.052, "bias_agrees": False, "shrink": 0.655, "prior": {"carry": None, "n_pairs": 64, "adopted": False}, "team_priors": {}},
    'NCAAF': {"n": 1394, "half": 16, "half_prior": 5, "hca": 3.244, "hca_fit": 3.404, "sd": 14.618, "sd_fit": 14.32, "tsd": 16.048, "tsd_fit": 16.058, "total_bias": -0.22, "total_bias_fit": -0.267, "bias_agrees": True, "shrink": 0.823, "prior": {"carry": 0.62, "n_pairs": 271, "adopted": True, "mse_judge": [250.26, 245.61], "from_season": 2025}, "team_priors": {"2306": 3.32, "66": 2.481, "2439": 2.259, "2305": 0.99, "278": 0.001, "98": 0.149, "2534": -10.385, "62": 0.309, "24": -2.194, "58": 9.557, "68": 5.765, "189": -3.278, "164": -1.369, "195": 0.406, "2116": -2.545, "55": -0.755, "2006": -6.081, "2751": -3.976, "2433": -9.443, "48": -3.048, "152": 2.392, "151": 3.852, "150": 3.301, "197": -7.689, "142": 5.125, "135": -2.543, "2084": -2.999, "248": 0.941, "5": -4.953, "275": 0.414, "193": 1.05, "2132": 1.099, "158": 0.325, "21": 3.159, "349": 0.642, "154": 2.264, "338": 2.982, "2429": -10.103, "2026": -4.831, "127": -1.295, "2711": 2.131, "356": 3.41, "239": -0.895, "2": 3.433, "38": -3.375, "59": 1.929, "2229": -0.479, "23": -5.799, "2117": -1.55, "2572": -0.871, "344": -0.308, "2633": 3.739, "183": -6.668, "194": 12.387, "251": 6.218, "2449": -1.082, "2309": -5.494, "2426": 1.39, "221": 3.452, "2655": 5.03, "77": -0.424, "2509": -4.691, "2050": -7.118, "120": -3.613, "2226": -4.485, "96": 0.62, "2649": 7.678, "277": -3.892, "41": 0.574, "103": -4.718, "84": 15.786, "295": 4.67, "97": 5.398, "61": 10.382, "276": -0.906, "2459": -4.42, "113": -14.668, "218": -3.685, "2005": -1.221, "52": 3.818, "333": 7.683, "213": 5.676, "2440": -3.175, "2335": -0.329, "2483": 11.113, "8": 1.144, "235": 3.261, "201": 8.055, "256": 9.934, "258": 3.88, "324": -6.832, "2294": 7.396, "16": -5.896, "2653": -0.462, "6": -4.282, "2032": -3.004, "2393": -5.542, "238": 8.67, "245": 8.235, "2636": 2.45, "57": 2.155, "30": 8.065, "2623": -1.262, "328": 1.943, "2638": -6.255, "2348": 0.482, "228": 3.849, "99": 3.523, "2641": 14.248, "130": 6.062, "167": 1.817, "145": 7.571, "2247": -7.914, "252": 8.139, "202": -5.291, "249": 7.728, "326": 2.018, "2199": -3.902, "309": -2.774, "242": -7.078, "166": -4.32, "2567": 4.515, "290": -3.14, "265": 5.013, "9": 2.677, "12": 5.717, "204": -4.96, "25": -2.739, "26": -3.228, "254": 10.754, "264": 5.947, "36": -4.58, "2579": 1.588, "259": -2.368, "2390": 11.205, "87": 14.412, "153": -5.333, "2628": 2.043}},
    'NHL': {"n": 3857, "half": 25, "half_prior": 25, "hca": 0.236, "hca_fit": 0.239, "sd": 2.523, "sd_fit": 2.533, "tsd": 2.301, "tsd_fit": 2.301, "total_bias": 0.0, "total_bias_fit": -0.011, "bias_agrees": False, "shrink": 0.928, "prior": {"carry": 0.271, "n_pairs": 89, "adopted": True, "mse_judge": [6.5, 6.49], "from_season": 2026}, "team_priors": {"3": 0.021, "5": 0.078, "26": -0.066, "21": 0.186, "13": -0.053, "16": -0.201, "15": 0.042, "6": 0.073, "54": 0.04, "22": 0.039, "20": -0.116, "10": -0.178, "8": 0.12, "7": 0.162, "52": -0.105, "25": 0.119, "18": -0.015, "29": 0.018, "19": 0.046, "30": 0.065, "4": 0.071, "14": 0.117, "9": 0.135, "55": -0.143, "24": -0.078, "28": -0.12, "23": -0.298, "68": 0.054, "12": 0.158, "1": -0.045, "2": -0.069, "17": -0.066}},
    'MLB': {"n": 5885, "half": 45, "half_prior": 20, "hca": 0.077, "hca_fit": 0.073, "sd": 4.421, "sd_fit": 4.432, "tsd": 4.476, "tsd_fit": 4.48, "total_bias": 0.0, "total_bias_fit": 0.037, "bias_agrees": False, "shrink": 0.951, "prior": {"carry": 0.52, "n_pairs": 60, "adopted": True, "mse_judge": [20.72, 20.67], "from_season": 2026}, "team_priors": {"mlb:137": -0.174, "mlb:147": 0.332, "mlb:121": 0.148, "mlb:134": 0.119, "mlb:158": 0.512, "mlb:145": 0.201, "mlb:112": 0.45, "mlb:120": -0.031, "mlb:110": 0.055, "mlb:142": -0.186, "mlb:117": -0.057, "mlb:108": -0.288, "mlb:135": 0.239, "mlb:116": 0.141, "mlb:113": -0.408, "mlb:111": 0.137, "mlb:143": 0.095, "mlb:140": -0.199, "mlb:138": -0.17, "mlb:139": 0.255, "mlb:119": 0.397, "mlb:109": 0.067, "mlb:136": -0.282, "mlb:114": 0.049, "mlb:141": -0.076, "mlb:133": -0.773, "mlb:146": 0.048, "mlb:115": -0.469, "mlb:144": 0.181, "mlb:118": -0.312}},
}


# ---------- storage + scheduling ----------
_COLS = ("league", "espn_event_id", "game_date", "season_year", "season_type", "home_team_id",
         "away_team_id", "home_score", "away_score", "neutral_site", "linescores")


def load_rows(core, limit=60000):
    """All completed games, oldest first: old seasons from the GitHub
    warehouse (warehouse_store) when it can be read, the current season from
    Supabase. Without the warehouse, everything from Supabase as before."""
    select = ",".join(_COLS)
    try:
        import warehouse_store as ws
        old = []
        if not ws.available():
            raise RuntimeError("warehouse not available")
        for league in LEAGUES:
            got = ws.games(league)
            if got is None:
                raise RuntimeError("warehouse read failed")
            old += [{k: r.get(k) for k in _COLS} for r in got if r.get("completed") is True]
    except Exception:
        old = None
    if old is None:
        return core._paged("props_game_results", {
            "select": select, "completed": "is.true", "order": "game_date.asc"}, cap=limit) or []
    seen = {(r["league"], str(r["espn_event_id"])) for r in old}
    # Rows still in Supabase for a season the warehouse also holds are the
    # same games: keep one copy (the warehouse's).
    cur = core._paged("props_game_results", {
        "select": select, "completed": "is.true", "order": "game_date.asc"}, cap=limit) or []
    rows = old + [r for r in cur if (r.get("league"), str(r.get("espn_event_id"))) not in seen]
    rows.sort(key=lambda r: str(r.get("game_date") or ""))
    return rows[-limit:] if len(rows) > limit else rows


def maybe_refit(core, force=False, now=None, allow_refit=True):
    """Refit from the warehouse at most every REFIT_DAYS; otherwise apply the
    stored fit. allow_refit=False (the app) only applies what is stored or
    shipped. Never raises. Returns ('refit'|'stored'|'shipped', specs)."""
    now = now or datetime.now(timezone.utc)
    stored = None
    try:
        raw = core.setting(SETTING_KEY)
        stored = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        stored = None
    fresh = isinstance(stored, dict) and isinstance(stored.get("at"), str)
    if fresh:
        try:
            age = (now - datetime.fromisoformat(stored["at"].replace("Z", "+00:00"))).total_seconds()
            fresh = age < REFIT_DAYS * 86400
        except Exception:
            fresh = False
    if fresh and not force:
        apply(stored.get("specs") or {})
        return "stored", stored.get("specs") or {}
    if not allow_refit and not force:
        specs = (stored or {}).get("specs") if isinstance(stored, dict) else None
        if isinstance(specs, dict) and specs:
            apply(specs)
            return "stored", specs
        apply(fit_defaults())
        return "shipped", fit_defaults()
    if not getattr(core, "SB_ON", False):
        apply(fit_defaults())
        return "shipped", fit_defaults()
    try:
        t0 = time.time()
        rows = load_rows(core)
        specs = fit(rows)
        if specs:
            core.save_setting(SETTING_KEY, json.dumps({"at": now.isoformat(), "specs": specs,
                                                       "rows": len(rows), "secs": round(time.time() - t0, 1)}))
            apply(specs)
            return "refit", specs
    except Exception as exc:
        try:
            core.log_fail("game_cal", exc)
        except Exception:
            pass
    specs = (stored or {}).get("specs") if isinstance(stored, dict) else None
    if isinstance(specs, dict) and specs:
        apply(specs)
        return "stored", specs
    apply(fit_defaults())
    return "shipped", fit_defaults()
