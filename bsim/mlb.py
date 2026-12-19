"""MLB: a plate-appearance by plate-appearance simulator for full games.

Every run plays the whole game: each batter in the lineup comes up in order, his chance of
each outcome (strikeout, walk, hit by pitch, single, double, triple, home run, reached on an
error, out in play) comes from his own rates, the pitcher's and the league's (the odds-ratio
"log5" rule), with platoon and park adjustments; the base runners then move the way they
did in real games for that outcome, base state and number of outs (`bsim/mlb_tables.json`,
fitted from Retrosheet play-by-play by scripts/mlb_fit_tables.py: double plays, sacrifice
flies, first to third on a single). Steals, wild pitches and pickoffs happen between plate
appearances as often as they do in each base state. The starter faces batters until his
own usual number for the night, drawn from his starts, or an early hook after a rough
inning; the team's bullpen pitches the rest. Extra innings start with a runner on second.

Inputs are per-game box-score lines, the same fields the ESPN and MLB game logs carry, so the
backtest (Retrosheet) and the live app build players the same way:
  batters  PA, AB, H, 2B, 3B, HR, BB, SO, HBP (per game, with a date)
  pitchers TBF, H, 2B, 3B, HR, BB, SO, HBP, outs, started or not

Out per run: every batter's hits, total bases, home runs, runs, RBI, walks and strikeouts;
each starter's strikeouts, outs, hits, walks and runs allowed; each team's runs, runs in the
first five innings and in the first inning.
"""
import json
import math
import os
from datetime import date, timedelta

import numpy as np

VERSION = 1
OUT = ["K", "BB", "HBP", "1B", "2B", "3B", "HR", "ROE", "OUT"]
K_, BB_, HBP_, S1, S2, S3, HR_, ROE_, OUT_ = range(9)
HIT = {S1: 1, S2: 2, S3: 3, HR_: 4}
TABLES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mlb_tables.json")

DEFAULTS = {
    # plate appearances' worth of league average each player's rate is pulled toward
    "kBat": {"K": 60, "BB": 120, "HBP": 300, "1B": 400, "2B": 600, "3B": 900, "HR": 250, "OUT": 400},
    "kPit": {"K": 70, "BB": 150, "HBP": 300, "1B": 600, "2B": 900, "3B": 1500, "HR": 600, "OUT": 600},
    "kPen": 400,        # the bullpen's rates are a team aggregate, pulled hard toward the league
    "half": 240.0,      # days: a game this long ago counts half
    "prior": 0.6,       # a previous season's game counts this much on top of its age
    "spMin": 9,         # a starter faces at least this many batters, short of an injury
    "hookRuns": 5,      # a starter who has given up this many is usually lifted that inning
    "hookP": 0.4,
    "tbfSd": 3.2,       # spread of a starter's batters faced around his usual
    "tbfPrior": (22.0, 4),   # (batters faced, starts' worth) a starter with few starts begins from
    "extras": 12,       # innings played; a game still tied after these is decided on a coin flip
    "park": True,
    "plat": True,
    "subP": 0.20,       # chance a starting batter is replaced late (pinch hitter, defence, rest)
    "subInn": (6, 9),   # innings in which he goes (uniform)
    "hfa": 0.035,       # home batters' lift on reaching base and extra-base hits, away the same down
    "earlyP": 0.07,     # a start that ends early whatever the score (injury, rain, a long first inning)
    "early": (5, 15),   # batters faced in such a start (uniform)
    "envK": 30000,      # plate appearances of this season's league play the run environment needs to count fully
    # Starters' strikeout rates differ more than the plain odds ratio carries (slope 1.4 of
    # actual on predicted strikeouts per start); a power of 1.6 on his rate against the
    # league's takes it to about 1.0. Small level fixes from the 2025 and 2026 walk-forwards.
    "pPow": {"K": 1.6},
    # Home runs carry further in warm air: within the same park, 2024-26 home runs per plate
    # appearance ran 0.79x in the 50s and 1.20x in the 90s against the 70s. Per degree away
    # from the park's own average game temperature (its park factor already has that in it).
    "tempHR": 0.0,      # off: 0.008 helped 2025 game totals (CRPS 2.461 to 2.456) and hurt 2026 (2.528 to 2.536)
    "lvl": {"K": 1.015},
    "spLvl": {"BB": 0.965},
}

_TABLES = {}


def tables(path=None):
    path = path or TABLES_PATH
    if path not in _TABLES:
        with open(path) as f:
            _TABLES[path] = _compile(json.load(f))
    return _TABLES[path]


def _compile(T):
    """Pattern tables as padded arrays: key = (outcome * 8 + bases) * 3 + outs."""
    nk = 9 * 8 * 3
    M = max([len(v) for v in T["pat"].values()] + [1])
    cdf = np.ones((nk, M), dtype=np.float64)
    dst = np.zeros((nk, M, 5), dtype=np.int8)
    for o in range(9):
        for b in range(8):
            for outs in range(3):
                k = (o * 8 + b) * 3 + outs
                rows = T["pat"].get(f"{OUT[o]}|{b}|{outs}") or _fallback(o, b)
                p = np.array([r[0] for r in rows], dtype=float)
                p = np.cumsum(p / p.sum())
                cdf[k, :len(p)] = p
                cdf[k, len(p):] = 1.0
                dst[k, :len(rows)] = np.array([r[1:6] for r in rows], dtype=np.int8)
                dst[k, len(rows):] = dst[k, len(rows) - 1]
    nb_p = np.zeros(8 * 3)
    NM = max([len(v["pat"]) for v in T["nb"].values()] + [1])
    nb_cdf = np.ones((8 * 3, NM))
    nb_dst = np.zeros((8 * 3, NM, 3), dtype=np.int8)
    for b in range(1, 8):
        for outs in range(3):
            k = b * 3 + outs
            e = T["nb"].get(f"{b}|{outs}")
            if not e:
                continue
            nb_p[k] = e["p"]
            rows = e["pat"]
            p = np.cumsum(np.array([r[0] for r in rows]) / sum(r[0] for r in rows))
            nb_cdf[k, :len(p)] = p
            nb_dst[k, :len(rows)] = np.array([r[1:4] for r in rows], dtype=np.int8)
            nb_dst[k, len(rows):] = nb_dst[k, len(rows) - 1]
    lg = np.array([T["lg"][o] for o in OUT])
    plat = {s: np.array([T["plat"][s][o] for o in OUT]) for s in T["plat"]}
    park = {t: np.array([v.get(o, 1.0) for o in OUT]) for t, v in (T.get("park") or {}).items()}
    return {"parkTemp": T.get("parkTemp") or {}, "raw": T, "cdf": cdf, "dst": dst, "nb_p": nb_p, "nb_cdf": nb_cdf, "nb_dst": nb_dst,
            "lg": lg, "plat": plat, "park": park}


def _fallback(o, b):
    """Plain advance when a base/out state never came up: walks force, hits push everyone up."""
    r1, r2, r3 = b & 1, (b >> 1) & 1, (b >> 2) & 1
    if o in (K_, OUT_):
        return [[1.0, 0, r1 and 1, r2 and 2, r3 and 3, 0]]
    if o in (BB_, HBP_):
        d1 = 2 if r1 else 0
        d2 = (3 if r1 else 2) if r2 else 0
        d3 = (4 if (r1 and r2) else 3) if r3 else 0
        return [[1.0, 1, d1, d2, d3, int(d3 == 4)]]
    n = {S1: 1, ROE_: 1, S2: 2, S3: 3, HR_: 4}[o]
    d = [min(4, base + n) if on else 0 for base, on in ((1, r1), (2, r2), (3, r3))]
    rbi = sum(x == 4 for x in d) + (n == 4)
    return [[1.0, n, d[0], d[1], d[2], rbi if o != ROE_ else 0]]


# ---------------------------------------------------------------- building players

def _w(day, today, half, prior, season_start):
    age = (today - day).days
    w = 0.5 ** (age / half)
    return w * (prior if day < season_start else 1.0)


def bat_counts(g):
    """Outcome counts for one game's batting line (ROE sits inside OUT: box scores count it as an out)."""
    pa, ab, h = g.get("PA", 0), g.get("AB", 0), g.get("H", 0)
    d2, d3, hr = g.get("2B", 0), g.get("3B", 0), g.get("HR", 0)
    bb, so, hbp = g.get("BB", 0), g.get("SO", 0), g.get("HBP", 0)
    s1 = max(0, h - d2 - d3 - hr)
    out = max(0, pa - so - bb - hbp - h)
    return np.array([so, bb, hbp, s1, d2, d3, hr, 0, out], dtype=float), pa


def pit_counts(g):
    tbf, h = g.get("TBF", 0), g.get("H", 0)
    d2, d3, hr = g.get("2B", 0), g.get("3B", 0), g.get("HR", 0)
    bb, so, hbp = g.get("BB", 0), g.get("SO", 0), g.get("HBP", 0)
    s1 = max(0, h - d2 - d3 - hr)
    out = max(0, tbf - so - bb - hbp - h)
    return np.array([so, bb, hbp, s1, d2, d3, hr, 0, out], dtype=float), tbf


def _rate(c, n, k, lg):
    kk = np.array([k.get(o, 400) for o in OUT], dtype=float)
    kk[ROE_] = 1e9                     # nobody's own errors: league rate
    r = (c + kk * lg) / (n + kk)
    return r / r.sum()


def build(bat_logs, pit_logs, hands, today, season_start, T=None, **kw):
    """Players from their game lines before `today`.

    bat_logs / pit_logs: {player id: [(date, team, line dict), ...]}; hands: {id: (bats, throws)}.
    Returns D: {"bat": {id: {...}}, "pit": {id: {...}}, "pen": {team: rates}, "T": tables}."""
    o = {**DEFAULTS, **kw}
    T = T or tables()
    lg = T["lg"]
    today = today if isinstance(today, date) else date.fromisoformat(str(today)[:10])
    ss = season_start if isinstance(season_start, date) else date.fromisoformat(str(season_start)[:10])
    # This season's run environment (the ball, the zone): league outcome rates so far, as a
    # multiplier on the tables', counting fully once envK plate appearances are in. Last
    # season's games and the league prior are put on this season's footing with it; this
    # season's games already are.
    ec, en = np.zeros(9), 0.0
    for games in bat_logs.values():
        for d, t, g in games:
            if ss <= d < today:
                cc, pa = bat_counts(g)
                ec += cc
                en += pa
    env = np.ones(9)
    if en > 0:
        cur = ec / en
        cur[OUT_] = max(1e-6, cur[OUT_] - lg[ROE_])
        cur[ROE_] = lg[ROE_]
        wgt = en / (en + o["envK"])
        env = 1 + wgt * (cur / lg - 1)
    lg = lg * env
    lg = lg / lg.sum()
    T = {**T, "lg": lg}
    bat, pit, pen_c, pen_n = {}, {}, {}, {}
    for pid, games in bat_logs.items():
        c, n, team, last = np.zeros(9), 0.0, None, None
        for d, t, g in games:
            if d >= today:
                continue
            w = _w(d, today, o["half"], o["prior"], ss)
            cc, pa = bat_counts(g)
            if d < ss:
                cc = cc * env
                cc = cc * (pa / cc.sum()) if cc.sum() else cc
            c += w * cc
            n += w * pa
            if last is None or d > last:
                last, team = d, t
        if n <= 0:
            continue
        bat[pid] = {"id": pid, "t": team, "h": (hands.get(pid) or ("R", "R"))[0], "r": _rate(c, n, o["kBat"], lg),
                    "pa": n, "last": last}
    for pid, games in pit_logs.items():
        c, n, team, last, starts = np.zeros(9), 0.0, None, None, []
        for d, t, g in games:
            if d >= today:
                continue
            w = _w(d, today, o["half"], o["prior"], ss)
            cc, tbf = pit_counts(g)
            if d < ss:
                cc = cc * env
                cc = cc * (tbf / cc.sum()) if cc.sum() else cc
            c += w * cc
            n += w * tbf
            if g.get("GS"):
                starts.append((w, tbf))
            elif d >= today - timedelta(days=45) and d >= ss:
                pen_c[t] = pen_c.get(t, np.zeros(9)) + w * cc
                pen_n[t] = pen_n.get(t, 0.0) + w * tbf
            if last is None or d > last:
                last, team = d, t
        if n <= 0:
            continue
        m0, k0 = o["tbfPrior"]
        sw = sum(w for w, _ in starts)
        tbf_mu = (sum(w * x for w, x in starts) + m0 * k0) / (sw + k0)
        pit[pid] = {"id": pid, "t": team, "h": (hands.get(pid) or ("R", "R"))[1], "r": _rate(c, n, o["kPit"], lg),
                    "tbf": n, "tbfMu": tbf_mu, "starts": len(starts), "last": last}
    pen = {t: _rate(pen_c[t], pen_n[t], {x: o["kPen"] for x in OUT}, lg) for t in pen_c}
    return {"bat": bat, "pit": pit, "pen": pen, "T": T, "today": today, "env": env, "lg": lg}


# ---------------------------------------------------------------- the game

def _side_of(bh, ph):
    if bh == "B":
        bh = "L" if ph == "R" else "R"
    return "same" if bh == ph else "opp"


def matchup(b, p, T, park=None, plat=None, pw=None):
    """Chance of each outcome for this batter against this pitcher (odds-ratio rule). pw: power
    on the pitcher's rate relative to the league, per outcome (1 = plain odds ratio)."""
    lg = T["lg"]
    rel = p / lg
    if pw is not None:
        rel = rel ** pw
    x = b * rel
    if plat is not None:
        x = x * plat
    if park is not None:
        x = x * park
    return x / x.sum()


def _lg_bat(T):
    return T["lg"].copy()


def simulate(D, g, n=10000, seed=None, out=None, **kw):
    """g: {"home", "away", "lineups": {team: [9 batter ids]}, "sp": {team: pitcher id}, "park": team code}."""
    o = {**DEFAULTS, **kw}
    T = D["T"]
    rng = np.random.default_rng(seed)
    teams = [g["away"], g["home"]]
    N = n
    lg = T["lg"]
    sides = []
    for k, t in enumerate(teams):
        opp = teams[1 - k]
        ids = list(g["lineups"][t])[:9]
        bats = [D["bat"].get(i) or {"id": i, "t": t, "h": "R", "r": lg.copy(), "pa": 0} for i in ids]
        sp_id = (g.get("sp") or {}).get(opp)
        sp = D["pit"].get(sp_id) or {"id": sp_id, "t": opp, "h": "R", "r": lg.copy(), "tbfMu": DEFAULTS["tbfPrior"][0]}
        pen = D["pen"].get(opp, lg)
        park = T["park"].get(g.get("park") or g["home"]) if o["park"] else None
        temp = g.get("temp")
        if temp and o.get("tempHR"):
            base_t = T.get("parkTemp", {}).get(g.get("park") or g["home"], 72.0)
            tf = np.ones(9)
            tf[HR_] = math.exp(o["tempHR"] * (float(temp) - base_t))
            park = tf if park is None else park * tf
        P = np.zeros((9, 2, 9))
        pw = np.array([float((o.get("pPow") or {}).get(x, 1.0)) for x in OUT])
        lvl = np.array([float((o.get("lvl") or {}).get(x, 1.0)) for x in OUT])
        sp_lvl = np.array([float((o.get("spLvl") or {}).get(x, 1.0)) for x in OUT])
        hf = np.ones(9)
        up = 1 + o["hfa"] * (1 if k == 1 else -1)
        hf[[BB_, HBP_, S1, S2, S3, HR_]] = up
        for j, b in enumerate(bats):
            P[j, 0] = matchup(b["r"], sp["r"], T, park, T["plat"].get(_side_of(b["h"], sp["h"])) if o["plat"] else None, pw) * hf * lvl * sp_lvl
            P[j, 1] = matchup(b["r"], pen, T, park, None) * hf * lvl
            P[j] /= P[j].sum(axis=1, keepdims=True)
        sides.append({"t": t, "bats": bats, "sp": sp, "cP": np.cumsum(P, axis=2)})
    # ---- state per run
    runs = np.zeros((2, N), dtype=np.int16)
    idx = np.zeros((2, N), dtype=np.int16)
    sp_tbf = np.zeros((2, N), dtype=np.int16)      # batters faced by the starter pitching TO side k
    sp_runs = np.zeros((2, N), dtype=np.int16)
    sp_in = np.ones((2, N), dtype=bool)
    lim = np.zeros((2, N))
    hook = np.zeros((2, N), dtype=bool)
    for k in range(2):
        # index k = the team in the field: its own starter is the one facing the other side
        mu = float(sides[1 - k]["sp"].get("tbfMu") or DEFAULTS["tbfPrior"][0])
        # His usual night is a little above his average: the early exits pull the average down.
        base = mu / (1 - o["earlyP"] * (1 - (sum(o["early"]) / 2) / max(mu, 1)))
        lim[k] = np.maximum(o["spMin"], np.round(base + o["tbfSd"] * rng.standard_normal(N)))
        early = rng.random(N) < o["earlyP"]
        lim[k] = np.where(early, rng.integers(o["early"][0], o["early"][1] + 1, N), lim[k])
        hook[k] = rng.random(N) < o["hookP"]
    st = {k: {s: np.zeros((9, N), dtype=np.int16) for s in ("PA", "H", "TB", "HR", "R", "RBI", "BB", "K", "1B", "2B")}
          for k in range(2)}
    ps = {k: {s: np.zeros(N, dtype=np.int16) for s in ("K", "OUTS", "H", "BB", "R", "HR", "TBF")} for k in range(2)}
    lo, hi = o["subInn"]
    sub_at = np.where(rng.random((2, 9, N)) < o["subP"], rng.integers(lo, hi + 1, (2, 9, N)), 99)
    f5 = np.zeros((2, N), dtype=np.int16)
    i1 = np.zeros((2, N), dtype=np.int16)
    done = np.zeros(N, dtype=bool)
    cdf, dst = T["cdf"], T["dst"]
    nb_p, nb_cdf, nb_dst = T["nb_p"], T["nb_cdf"], T["nb_dst"]
    inn = 0
    while inn < o["extras"] and not done.all():
        inn += 1
        for k in (0, 1):
            if k == 1 and inn >= 9:
                skip = runs[1] > runs[0]           # home team ahead: bottom half not played
            else:
                skip = np.zeros(N, dtype=bool)
            act = ~done & ~skip
            if not act.any():
                continue
            S = sides[k]
            outs = np.zeros(N, dtype=np.int8)
            occ = np.full((3, N), -1, dtype=np.int16)    # lineup slot on 1st, 2nd, 3rd
            if inn >= 10:
                occ[1] = np.where(act, (idx[k] - 1) % 9, -1)
            while act.any():
                a = np.flatnonzero(act)
                bases = ((occ[0, a] >= 0).astype(np.int16) | ((occ[1, a] >= 0) << 1) | ((occ[2, a] >= 0) << 2))
                # ---- between plate appearances: steals, wild pitches, pickoffs
                kk = bases * 3 + outs[a]
                ev = rng.random(len(a)) < nb_p[kk]
                if ev.any():
                    e = a[ev]
                    ke = kk[ev]
                    m = (nb_cdf[ke] < rng.random(len(e))[:, None]).sum(1)
                    dd = nb_dst[ke, m]
                    _move(occ, e, dd, None, None, runs[k], st[k], outs, ps[1 - k], sp_in[1 - k], sp_runs[1 - k], inn, sub_at[k])
                    a_live = outs[a] < 3
                    a = a[a_live]
                    if not len(a):
                        act = act & (outs < 3)
                        break
                    bases = ((occ[0, a] >= 0).astype(np.int16) | ((occ[1, a] >= 0) << 1) | ((occ[2, a] >= 0) << 2))
                # ---- the plate appearance
                slot = idx[k, a] % 9
                pk = np.where(sp_in[1 - k, a], 0, 1)
                u = rng.random(len(a))
                oc = (S["cP"][slot, pk] < u[:, None]).sum(1).astype(np.int16)
                oc = np.minimum(oc, 8)
                key = (oc * 8 + bases) * 3 + outs[a]
                m = (cdf[key] < rng.random(len(a))[:, None]).sum(1)
                m = np.minimum(m, cdf.shape[1] - 1)
                dd = dst[key, m]
                # batter's line (a late substitute's plate appearances are not his)
                b = st[k]
                own = (inn < sub_at[k, slot, a]).astype(np.int16)
                np.add.at(b["PA"], (slot, a), own)
                hit = (oc >= S1) & (oc <= HR_)
                tb = np.select([oc == S1, oc == S2, oc == S3, oc == HR_], [1, 2, 3, 4], 0)
                np.add.at(b["H"], (slot, a), hit.astype(np.int16) * own)
                np.add.at(b["TB"], (slot, a), tb.astype(np.int16) * own)
                np.add.at(b["HR"], (slot, a), (oc == HR_).astype(np.int16) * own)
                np.add.at(b["BB"], (slot, a), (oc == BB_).astype(np.int16) * own)
                np.add.at(b["K"], (slot, a), (oc == K_).astype(np.int16) * own)
                np.add.at(b["1B"], (slot, a), (oc == S1).astype(np.int16) * own)
                np.add.at(b["2B"], (slot, a), (oc == S2).astype(np.int16) * own)
                np.add.at(b["RBI"], (slot, a), dd[:, 4].astype(np.int16) * own)
                # pitcher's line (the starter's, while he is in)
                p = ps[1 - k]
                sp_now = sp_in[1 - k, a]
                for name, val in (("K", oc == K_), ("H", hit), ("BB", oc == BB_), ("HR", oc == HR_)):
                    p[name][a] += (val & sp_now).astype(np.int16)
                p["TBF"][a] += sp_now.astype(np.int16)
                sp_tbf[1 - k, a] += sp_now.astype(np.int16)
                _move(occ, a, dd[:, 1:4], slot, dd[:, 0], runs[k], st[k], outs, p, sp_in[1 - k], sp_runs[1 - k], inn, sub_at[k])
                idx[k, a] += 1
                # starter out?
                tired = sp_in[1 - k, a] & ((sp_tbf[1 - k, a] >= lim[1 - k, a])
                                          | (hook[1 - k, a] & (sp_runs[1 - k, a] >= o["hookRuns"])))
                sp_in[1 - k, a[tired]] = False
                # walk-off
                if k == 1 and inn >= 9:
                    wo = runs[1, a] > runs[0, a]
                    done[a[wo]] = True
                act = act & (outs < 3) & ~done
            if inn <= 5:
                f5[k] = runs[k]
            if inn == 1:
                i1[k] = runs[k]
        if inn >= 9:
            done |= runs[0] != runs[1]
    tie = runs[0] == runs[1]
    if tie.any():
        hw = rng.random(N) < 0.5
        runs[1] = runs[1] + (tie & hw)
        runs[0] = runs[0] + (tie & ~hw)
    out_sides = []
    for k in range(2):
        b = st[k]
        stats = []
        for j in range(9):
            d = {s: b[s][j] for s in b}
            d["HRR"] = (d["H"] + d["R"] + d["RBI"]).astype(np.int16)
            stats.append(d)
        out_sides.append({"t": sides[k]["t"], "act": sides[k]["bats"], "stats": stats})
    # pitcher lines: ps[k] is team k's starter's (team k in the field); he is the one facing side 1-k
    for k in range(2):
        out_sides[k]["gStats"] = ps[k]
        out_sides[k]["goalie"] = sides[1 - k]["sp"]
    return {"N": N, "sides": out_sides, "runs": runs, "margin": (runs[1] - runs[0]).astype(np.int16),
            "total": (runs[0] + runs[1]).astype(np.int16), "f5": f5, "i1": i1, "teams": teams}


def _move(occ, a, d3, slot, bdest, runs_k, bst, outs, p, sp_in_def, sp_runs_def, inn=0, sub_k=None):
    """Apply runner destinations (0 out, 1-3 a base, 4 home) for runs `a`; the batter too when slot is given."""
    old = occ[:, a].copy()
    new = np.full_like(old, -1)
    scored = np.zeros(len(a), dtype=np.int16)
    outs_add = np.zeros(len(a), dtype=np.int8)
    for i in range(3):
        present = old[i] >= 0
        dd = d3[:, i]
        for base in (1, 2, 3):
            mv = present & (dd == base)
            new[base - 1, mv] = old[i, mv]
        home = present & (dd == 4)
        if home.any():
            who, wa = old[i, home], a[home]
            mine = (inn < sub_k[who, wa]).astype(np.int16) if sub_k is not None else 1
            np.add.at(bst["R"], (who, wa), mine)
        scored += home
        outs_add += (present & (dd == 0)).astype(np.int8)
    if slot is not None:
        for base in (1, 2, 3):
            mv = bdest == base
            new[base - 1, mv] = slot[mv]
        home = bdest == 4
        if home.any():
            who, wa = slot[home], a[home]
            mine = (inn < sub_k[who, wa]).astype(np.int16) if sub_k is not None else 1
            np.add.at(bst["R"], (who, wa), mine)
        scored += home
        outs_add += (bdest == 0).astype(np.int8)
    occ[:, a] = new
    outs_add = np.minimum(outs_add, 3 - outs[a])
    outs[a] = outs[a] + outs_add
    runs_k[a] += scored
    sp = sp_in_def[a]
    p["R"][a] += (scored * sp).astype(np.int16)
    p["OUTS"][a] += (outs_add * sp).astype(np.int16)
    sp_runs_def[a] += (scored * sp).astype(np.int16)
