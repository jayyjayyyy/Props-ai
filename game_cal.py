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


def _replay(games, half, cfg):
    """Walk one league's games (sorted by date) and return per-season
    residual rows: (season, actual_margin, pred_margin_no_hca, neutral,
    actual_total, pred_total, se2)."""
    d = 0.5 ** (1.0 / half)
    k = cfg["regress"]
    out = []
    teams = {}
    season_env = defaultdict(lambda: [0.0, 0])
    cur_season = None
    for g in games:
        s = g.get("season_year")
        if s != cur_season:
            teams, cur_season = {}, s
        h = teams.get(g["home_team_id"]) or teams.setdefault(g["home_team_id"], _Team())
        a = teams.get(g["away_team_id"]) or teams.setdefault(g["away_team_id"], _Team())
        hs, as_ = g["hs"], g["as"]
        if h.n >= MIN_GAMES and a.n >= MIN_GAMES:
            def rate(t):
                opps = [teams[o] for o in t.games if o in teams and teams[o].n]
                sos = sum(o.margin for o in opps) / len(opps) if opps else 0.0
                shrink = t.n_eff / (t.n_eff + k)
                return (t.margin + sos) * shrink, cfg["sd"] ** 2 / (t.n_eff + k)
            rh, seh = rate(h)
            ra, sea = rate(a)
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
    return out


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


def fit_league(games, league, prior=None):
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
    }


def _hca(res):
    xs = [am - pm for _s, am, pm, neu, _at, _pt, _se in res if not neu]
    return sum(xs) / len(xs) if xs else 0.0


def fit(rows, leagues=LEAGUES, prior=None):
    """Fit every league present in the warehouse rows. Returns {league: spec}."""
    out = {}
    for lg in leagues:
        try:
            spec = fit_league(prepare(rows, lg), lg, (prior or PRIOR).get(lg))
        except Exception:
            spec = None
        if spec:
            out[lg] = spec
    return out


# ---------- applying a fit ----------
APPLIED = {}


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
        if not vals:
            continue
        cfg.update(vals)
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
    'NBA': {"n": 3616, "half": 20, "half_prior": 20, "hca": 1.926, "hca_fit": 1.895, "sd": 13.835, "sd_fit": 13.946, "tsd": 18.893, "tsd_fit": 18.884, "total_bias": 0.0, "total_bias_fit": -0.318, "bias_agrees": False, "shrink": 0.923},
    'NCAAB': {"n": 15056, "half": 45, "half_prior": 15, "hca": 3.34, "hca_fit": 3.347, "sd": 11.176, "sd_fit": 11.18, "tsd": 17.26, "tsd_fit": 17.265, "total_bias": -1.25, "total_bias_fit": -1.275, "bias_agrees": True, "shrink": 0.98},
    'NFL': {"n": 570, "half": 6, "half_prior": 6, "hca": 2.118, "hca_fit": 2.443, "sd": 12.346, "sd_fit": 11.738, "tsd": 13.636, "tsd_fit": 13.708, "total_bias": 0.0, "total_bias_fit": 0.052, "bias_agrees": False, "shrink": 0.655},
    'NCAAF': {"n": 1394, "half": 16, "half_prior": 5, "hca": 3.268, "hca_fit": 3.433, "sd": 14.699, "sd_fit": 14.419, "tsd": 16.048, "tsd_fit": 16.058, "total_bias": -0.22, "total_bias_fit": -0.267, "bias_agrees": True, "shrink": 0.823},
    'NHL': {"n": 3857, "half": 25, "half_prior": 25, "hca": 0.236, "hca_fit": 0.239, "sd": 2.525, "sd_fit": 2.535, "tsd": 2.301, "tsd_fit": 2.301, "total_bias": 0.0, "total_bias_fit": -0.011, "bias_agrees": False, "shrink": 0.928},
    'MLB': {"n": 5885, "half": 45, "half_prior": 20, "hca": 0.075, "hca_fit": 0.072, "sd": 4.425, "sd_fit": 4.437, "tsd": 4.476, "tsd_fit": 4.48, "total_bias": 0.0, "total_bias_fit": 0.037, "bias_agrees": False, "shrink": 0.951},
}


# ---------- storage + scheduling ----------
def load_rows(core, limit=60000):
    """All completed regular-season games from the warehouse (paged)."""
    return core._paged("props_game_results", {
        "select": "league,espn_event_id,game_date,season_year,season_type,home_team_id,"
                  "away_team_id,home_score,away_score,neutral_site,linescores",
        "completed": "is.true", "order": "game_date.asc"}, cap=limit) or []


def maybe_refit(core, force=False, now=None):
    """Refit from the warehouse at most every REFIT_DAYS; otherwise apply the
    stored fit. Never raises. Returns ('refit'|'stored'|'shipped'|'off', specs)."""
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
