"""Sim CAL refit from graded outcomes, holdout-gated.

bsim.dfs.CAL was fitted offline on 2022-26 stat lines. Since PR #26 every
graded board row saves the sim probability + cal_key in book_probs _meta_,
so the curve can be refit on what actually happened -- but carefully:

- The saved sim prob for full-roster rows is POST-CAL (engine prices with
  dfs.calibrate). So the refit learns a residual logit correction
  logit(p') = alpha + beta*logit(p_post), shrunk hard toward identity
  (alpha=0, beta=1), then composes it into new CAL coefficients
  a' = alpha + beta*a, b' = beta*b (exact outside the alt-tail taper).
  Rows saved after this change also carry the true pre-CAL raw prob;
  those fit the same residual family via their post-CAL value, so old
  and new rows pool cleanly.
- Direct over-space refit: rows carrying the true pre-CAL raw OVER prob
  (_meta_sim_raw_over, stamped by bsim.engine.prop_checks) fit CAL
  directly -- logit(p_over) = a + b_over*max(x,0) + b_under*min(x,0),
  x = logit(raw_over) -- with a prior toward the current CAL. Same
  event-blocked holdout gate and sample minimums as the residual path;
  it activates automatically once enough raw rows accumulate and is
  preferred over the residual correction for its bucket. Deep tails
  (raw_over outside 5%-95%) are excluded from the direct fit, matching
  the alt-tail taper in dfs.calibrate. NOTE: before the engine stamp
  existed, _meta_cal_bucket/_meta_sim_raw_true were always None, so no
  usable raw (or residual) rows accumulated -- readiness starts now.
- Adoption is holdout-gated per bucket: fit on the oldest 70%, adopt
  only if log-loss on the newest 30% beats current CAL by a margin,
  with minimum effective samples (group-weighted by game, so one game's
  alt lines count once) on both sides. Thin sample -> current CAL stays.
- Hierarchy: (sport, market-bucket) -> sport -> global. A bucket that
  cannot adopt on its own may inherit a sport/global correction that
  passed its own gate, shrunk further.
- Adopted CAL is stored in props_settings (sim_cal_v1) by the scheduled
  pull/grade job and loaded into bsim.dfs.CAL_OVERRIDE by core.learn(),
  so app, pull and DFS pricing all read the same curve. No schema change.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import learn as learn_mod
from pricing import instant, time_key

SETTING_KEY = "sim_cal_v1"
MIN_TRAIN_EFF = 250.0     # effective (group-weighted) rows to fit a bucket
MIN_HOLDOUT_EFF = 100.0   # effective rows to judge it
MIN_TRAIN_GAMES = 30      # independent games in the fit slice
MIN_HOLDOUT_GAMES = 12    # independent games in the adoption slice
ADOPT_MARGIN = 0.002      # holdout log-loss must improve by at least this much
ADOPT_Z = 2.2             # ...and by this many paired holdout SEs (see _adopt_margin)
PRIOR_STRENGTH = 120.0    # pseudo-rows of identity prior (alpha=0, beta=1)
SHRINK_K = 400.0          # composition shrink toward current CAL: n/(n+K)
DIRECT_TAIL = 0.05        # direct fit uses raw_over in [5%, 95%] only

# Mirrors bsim.dfs.MARKET_KEY (sim_cal must stay import-light: dfs pulls numpy).
MARKET_KEY = {
    "NFL": {"Pass Yds": "pyds", "Pass TDs": "ptd", "Rush Yds": "ryds", "Receptions": "rec",
            "Rec Yds": "recyds", "Anytime TD": "td", "Rush+Rec Yds": "ryds+recyds",
            "Completions": "cmp"},
    "NBA": {"Points": "pts", "Rebounds": "reb", "Assists": "ast", "3PM": "fg3m",
            "Pts+Reb+Ast": "pts+reb+ast", "Pts+Reb": "pts+reb", "Pts+Ast": "pts+ast",
            "Reb+Ast": "reb+ast", "Steals": "stl", "Blocks": "blk", "Turnovers": "tov"},
    "NHL": {"Shots on Goal": "hsog", "Points": "hpts", "Goals": "hg", "Assists": "ha",
            "Saves": "hsv", "Blocked Shots": "hblk"},
}
# Mirrors bsim.dfs.CAL defaults, used only when dfs is not importable.
DEFAULT_CAL = {"pyds": [0.2, 0.681, 0.681], "ryds": [-0.08, 0.49, 0.623], "rec": [0.08, 0.445, 0.746],
               "recyds": [0.04, 0.436, 0.661], "ptd": [0.012, 0.885, 0.631], "td": [-0.3, 0.745, 0.718],
               "ryds+recyds": [0.013, 0.532, 0.614], "pyds+ryds": [0.028, 0.837, 0.837],
               "ast": [0.034, 0.841, 0.893], "blk": [-0.072, 1.0, 1.005], "fg3m": [0.087, 0.965, 1.0],
               "pts": [0.011, 0.631, 0.601], "pts+ast": [0.037, 0.621, 0.65], "pts+reb": [0.015, 0.645, 0.616],
               "pts+reb+ast": [0.055, 0.619, 0.632], "reb": [0.002, 0.923, 0.754],
               "reb+ast": [0.006, 0.825, 0.792], "stl": [0.076, 0.885, 1.008], "stl+blk": [0.001, 0.89, 0.916],
               "tov": [0.057, 1.0, 0.995], "ha": [-0.017, 0.947, 0.964], "hblk": [0.1, 0.836, 1.11],
               "hg": [-0.127, 1, 1], "hhit": [-0.107, 0.681, 0.728], "hpts": [0.015, 0.994, 1.144],
               "hsog": [-0.048, 1.129, 1.173], "hsv": [0.088, 1.294, 1.528]}


def _prob(v):
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    v = v / 100.0 if v > 1 else v
    return v if 0 < v < 1 else None


def _clean_xs(xs, width=3):
    out = []
    for x in xs or []:
        if not isinstance(x, (tuple, list)) or len(x) < width:
            continue
        p, y, w = _prob(x[0]), learn_mod._outcome(x[1]), learn_mod._weight(x[2])
        if None in (p, y, w):
            continue
        out.append((p, y, w, str(x[3])) if width > 3 and len(x) > 3 and x[3] not in (None, "")
                   else (p, y, w, "") if width > 3 else (p, y, w))
    return out


def _clean_cal(cal):
    if not isinstance(cal, (list, tuple)) or len(cal) != 3:
        return None
    vals = [learn_mod._finite(v) for v in cal]
    if None in vals:
        return None
    return [max(-1.0, min(1.0, vals[0])),
            max(0.2, min(1.6, vals[1])), max(0.2, min(1.6, vals[2]))]


def _logit(p):
    p = _prob(p)
    p = min(0.999, max(0.001, p if p is not None else 0.5))
    return math.log(p / (1 - p))


def _sigmoid(z):
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


# Boards pulled from this day on save _meta_raw_sim_prob for full-roster
# sims only (light-sim rows carry sim_prob but no raw; the graded data shows
# the split from Dec 14 2026). Their bucket was not stamped until Dec 16,
# so for these rows it is read from the market (MARKET_KEY), which is how
# the engine picks it. Older rows stay out: there the raw stamp may hold a
# light-sim number.
FULL_RAW_SINCE = "2026-12-14T00:00:00+00:00"


def _full_raw_row(row, bp):
    if _prob(bp.get("_meta_raw_sim_prob")) is None:
        return False
    pulled = row.get("board_pulled_at")
    if not pulled:
        return False
    try:
        return time_key(pulled) >= time_key(FULL_RAW_SINCE)
    except Exception:
        return False


# The NBA and NHL sims' level changed in Dec 2026 (bsim.nba / bsim.nhl VERSION 2: both
# had been low on the Over, NBA by 4-5 points). Results graded on the old numbers would
# teach the curve to lift Overs that no longer need lifting, so they stay out. A row priced by
# the new sim is stamped (_meta_sim_v); the old one never stamped, and its rows all
# fall in OLD_SIM_WINDOW (first saved raw numbers to the last pulls before the stamp).
# Mirrors the bsim VERSIONs (sim_cal stays import-light).
MIN_SIM_V = {"NBA": 3, "NHL": 6, "NFL": 9}
OLD_SIM_WINDOW = ("2026-12-12T00:00:00+00:00", "2027-01-05T00:00:00+00:00")


def _old_generation(row, bp):
    need = MIN_SIM_V.get(str(row.get("sport") or ""))
    if not need:
        return False
    v = learn_mod._finite(bp.get("_meta_sim_v"))
    if v is not None:
        return v < need
    pulled = row.get("board_pulled_at")
    if not pulled:
        return False
    try:
        return time_key(OLD_SIM_WINDOW[0]) <= time_key(pulled) < time_key(OLD_SIM_WINDOW[1])
    except Exception:
        return False


# Markets the light sim read low until its VERSION 2 (Dec 24 2026): 4-5 points on NBA
# points with a 3PM line listed, 8 on MLB hits with a Total Bases line. Only these moved.
LIGHT_FIXED = {("NBA", m) for m in ("Points", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast")}
LIGHT_FIXED |= {("NCAAB", m) for _s, m in LIGHT_FIXED} | {("MLB", "Hits")}
LIGHT_MIN_V = 2


def keep_for_sim_lean(row):
    """False for a sim row priced by an older generation of the sim that priced it.

    learn.fit_sim_lean learns how far the sim's own Over chance runs from what happened and
    moves the next sim number by that much. Learned on the old NBA/NHL sims (which ran a few
    points Under) it would lift the fixed sims' Overs that no longer need lifting. The light
    sim is a different simulator: its rows stay, except the markets in LIGHT_FIXED."""
    if not isinstance(row, dict):
        return False
    bp = row.get("book_probs") if isinstance(row.get("book_probs"), dict) else {}
    if learn_mod._finite(bp.get("_meta_raw_sim_prob")) is None:
        if (row.get("sport"), row.get("market")) not in LIGHT_FIXED:
            return True
        return (learn_mod._finite(bp.get("_meta_sim_lv")) or 0) >= LIGHT_MIN_V
    return not _old_generation(row, bp)


def current_generation(rows):
    """rows without the ones priced by an older generation of a sport's simulator.
    Applied to the real graded record (refit_from_core); refit() itself takes what
    it is given."""
    out = []
    for r in rows or []:
        if isinstance(r, dict):
            bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
            if _old_generation(r, bp):
                continue
        out.append(r)
    return out


def bucket_of(row):
    """dfs CAL bucket for a graded row, or None if the sim doesn't price it."""
    if not isinstance(row, dict):
        return None
    bp = row.get("book_probs") if isinstance(row.get("book_probs"), dict) else {}
    b = bp.get("_meta_cal_bucket") or row.get("cal_bucket")
    if b:
        return str(b)
    # No saved bucket: infer it from the market only for rows known to hold
    # the full-roster sim's number (see FULL_RAW_SINCE). Light-sim rows are a
    # different simulator and must never train the bsim curve.
    if _full_raw_row(row, bp):
        b = (MARKET_KEY.get(str(row.get("sport") or "")) or {}).get(str(row.get("market") or ""))
        return str(b) if b else None
    return None


def _pre_tip_row(row):
    """True only when both source timestamps parse and the pull predates tip.

    post_tip() intentionally returns False for missing/unreadable timestamps
    for legacy callers. A training pipeline must not interpret that as proof
    that a row is pregame: unknown timing is excluded from calibration.
    """
    pulled = instant(row.get("board_pulled_at"))
    start = instant(row.get("commence_time"))
    return pulled is not None and start is not None and pulled < start


def samples(rows):
    """Eligible current-sim rows in Over space, oldest first.

    Group weights are calculated only after filtering to rows that can
    actually train this curve. Ineligible rows (missing raw sim, bucket,
    side, or pre-tip timestamp) must not dilute the effective sample weight
    of otherwise usable rows from the same player/market/game.
    """
    candidates = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss", "hit"):
            continue
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        side = r.get("side")
        if side in ("Over", "Yes"):
            over_side = True
        elif side in ("Under", "No"):
            over_side = False
        else:
            continue
        p = _prob(bp.get("_meta_raw_sim_prob"))
        if p is None:
            p = _prob(r.get("raw_sim_prob"))
        if p is None:
            p = _prob(r.get("sim_prob"))
        b = bucket_of(r)
        start = r.get("commence_time")
        if p is None or not b or not _pre_tip_row(r):
            continue
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        candidates.append((r, b, over_side, p, start, y))
    weights = learn_mod.group_weights([x[0] for x in candidates])
    out = [(b, str(r.get("sport") or ""), p if over_side else 1.0 - p,
            y if over_side else 1.0 - y, str(start or ""), gw,
            str(r.get("event_id") or ""))
           for (r, b, over_side, p, start, y), gw in zip(candidates, weights)]
    out.sort(key=lambda s: time_key(s[4]))
    return out


def over_samples(rows):
    """Eligible rows carrying true pre-CAL raw Over probabilities, oldest first.

    As in samples(), group weights are assigned only among rows that really
    contain a usable raw probability, bucket, side, and pre-tip timestamp.
    """
    candidates = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss", "hit"):
            continue
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        b = bucket_of(r)
        side = r.get("side")
        if side in ("Over", "Yes"):
            over_side = True
        elif side in ("Under", "No"):
            over_side = False
        else:
            continue
        raw_over = _prob(bp.get("_meta_sim_raw_over"))
        if raw_over is None:
            raw_side = _prob(bp.get("_meta_sim_raw_true"))
            if raw_side is not None:
                raw_over = raw_side if over_side else 1.0 - raw_side
        start = r.get("commence_time")
        if raw_over is None or not b or not _pre_tip_row(r):
            continue
        y_side = 1.0 if r["result"] in ("win", "hit") else 0.0
        candidates.append((r, b, over_side, raw_over, start, y_side))
    weights = learn_mod.group_weights([x[0] for x in candidates])
    out = [(b, str(r.get("sport") or ""), raw_over,
            y_side if over_side else 1.0 - y_side, str(start or ""), gw,
            str(r.get("event_id") or ""))
           for (r, b, over_side, raw_over, start, y_side), gw in zip(candidates, weights)]
    out.sort(key=lambda s: time_key(s[4]))
    return out

def _cal_z(cal, x):
    return cal[0] + (cal[1] if x >= 0 else cal[2]) * x


def fit_direct(xs, prior_cal, prior_strength=PRIOR_STRENGTH):
    """Weighted direct CAL fit. xs: [(raw_over, y_over, w)] (tails already
    excluded). Newton with a ridge prior toward prior_cal. Returns
    [a, b_over, b_under] clamped to the same ranges compose() uses."""
    theta = _clean_cal(prior_cal) or [0.0, 1.0, 1.0]
    prior = list(theta)
    prior_strength = learn_mod._finite(prior_strength)
    prior_strength = max(0.0, prior_strength) if prior_strength is not None else PRIOR_STRENGTH
    xs = _clean_xs(xs)
    x_max = _logit(1.0 - DIRECT_TAIL)
    feats = []
    for raw, y, w in xs:
        x = max(-x_max, min(x_max, _logit(raw)))
        feats.append(((1.0, max(x, 0.0), min(x, 0.0)), y, w))
    for _ in range(60):
        g = [prior_strength * (theta[i] - prior[i]) for i in range(3)]
        h = [[prior_strength if i == j else 0.0 for j in range(3)] for i in range(3)]
        for f, y, w in feats:
            q = _sigmoid(sum(theta[i] * f[i] for i in range(3)))
            d = w * (q - y)
            v = w * q * (1 - q)
            for i in range(3):
                g[i] += d * f[i]
                for j in range(3):
                    h[i][j] += v * f[i] * f[j]
        # Solve h * step = g (3x3, Gauss-Jordan with partial pivot).
        m = [row[:] + [g[i]] for i, row in enumerate(h)]
        ok = True
        for col in range(3):
            piv = max(range(col, 3), key=lambda rr: abs(m[rr][col]))
            if abs(m[piv][col]) < 1e-12:
                ok = False
                break
            m[col], m[piv] = m[piv], m[col]
            for rr in range(3):
                if rr != col:
                    factor = m[rr][col] / m[col][col]
                    for cc in range(col, 4):
                        m[rr][cc] -= factor * m[col][cc]
        if not ok:
            break
        step = [m[i][3] / m[i][i] for i in range(3)]
        theta = [theta[i] - max(-0.5, min(0.5, step[i])) for i in range(3)]
        if max(abs(s) for s in step) < 1e-9:
            break
    return [round(max(-1.0, min(1.0, theta[0])), 4),
            round(max(0.2, min(1.6, theta[1])), 4),
            round(max(0.2, min(1.6, theta[2])), 4)]


def _direct_logloss(xs, cal):
    cal = _clean_cal(cal)
    if cal is None:
        return None
    err = den = 0.0
    for raw, y, w in _clean_xs(xs):
        q = min(0.999, max(0.001, _sigmoid(_cal_z(cal, _logit(raw)))))
        err += w * (-(y * math.log(q) + (1 - y) * math.log(1 - q)))
        den += w
    return err / den if den else None


def _row_logloss(q, y):
    q, y = _prob(q), learn_mod._outcome(y)
    if q is None or y is None:
        return 0.0
    q = min(0.999, max(0.001, q))
    return -(y * math.log(q) + (1 - y) * math.log(1 - q))


def _adopt_margin(diffs):
    """Required holdout improvement using game-clustered paired standard error.

    Accepts (base_loss - new_loss, weight[, event_id]) per holdout row. Multiple
    players and markets from one game share the same game outcome environment;
    counting them as independent understates uncertainty. learn.game_se keeps
    the weighted row-level SE as a floor and raises it when game clustering
    shows wider between-game variation.
    """
    clean = []
    for item in diffs or []:
        if not isinstance(item, (tuple, list)) or len(item) < 2:
            continue
        d, w = learn_mod._finite(item[0]), learn_mod._weight(item[1])
        if d is not None and w is not None:
            clean.append((d, w, item[2] if len(item) > 2 else None))
    if len(clean) < 2:
        return ADOPT_MARGIN, 0.0
    _mean, se, _games = learn_mod.game_se(
        [x[0] for x in clean], [x[1] for x in clean], [x[2] for x in clean])
    if not math.isfinite(se):
        return float("inf"), se
    return max(ADOPT_MARGIN, ADOPT_Z * se), se


def _partition(xs):
    """(train, holdout) event-blocked even when one event's rows are
    interleaved with another's (same tip time): a contiguous cut leaked
    the later rows of a train event into holdout."""
    xs = _clean_xs(xs, width=4)
    tr_i, ho_i = learn_mod.blocked_split([x[3] or None for x in xs])
    return [xs[i] for i in tr_i], [xs[i] for i in ho_i]



def _gate_direct(xs, current):
    """Direct-fit gate for one bucket. xs: [(raw_over, y_over, w, event)].
    Returns (cal_or_None, info). Adoption needs the same effective
    samples and holdout margin as the residual gate; the adopted curve
    is shrunk toward current by total effective sample."""
    xs = _clean_xs(xs, width=4)
    current = _clean_cal(current)
    if current is None:
        return None, {"n": len(xs), "n_used": 0, "tails_excluded": len(xs),
                      "adopted": False, "ready": False,
                      "reason": "current CAL corrupt; not adopted"}
    kept = [x for x in xs if DIRECT_TAIL <= x[0] <= 1.0 - DIRECT_TAIL]
    info = {"n": len(xs), "n_used": len(kept),
            "tails_excluded": len(xs) - len(kept), "adopted": False,
            "ready": False}
    train4, hold4 = _partition(kept)
    train = [(x[0], x[1], x[2]) for x in train4]
    hold = [(x[0], x[1], x[2]) for x in hold4]
    n_tr = learn_mod.n_eff([x[2] for x in train])
    n_ho = learn_mod.n_eff([x[2] for x in hold])
    n_eff = learn_mod.n_eff([x[2] for x in kept])
    train_games = learn_mod.n_games([x[3] for x in train4])
    hold_games = learn_mod.n_games([x[3] for x in hold4])
    info.update({"n_eff": round(n_eff, 1), "train_eff": round(n_tr, 1),
                 "holdout_eff": round(n_ho, 1), "train_games": train_games,
                 "holdout_games": hold_games})
    if train_games < MIN_TRAIN_GAMES or hold_games < MIN_HOLDOUT_GAMES:
        info["reason"] = (f"direct refit needs {MIN_TRAIN_GAMES} distinct training games / "
                          f"{MIN_HOLDOUT_GAMES} held-out games, have "
                          f"{train_games}/{hold_games}")
        return None, info
    if n_tr < MIN_TRAIN_EFF or n_ho < MIN_HOLDOUT_EFF:
        info["reason"] = (f"direct refit needs {MIN_TRAIN_EFF:.0f} eff. train / "
                          f"{MIN_HOLDOUT_EFF:.0f} holdout raw rows, have "
                          f"{n_tr:.0f}/{n_ho:.0f}")
        return None, info
    info["ready"] = True
    fitted = fit_direct(train, current)
    base = _direct_logloss(hold, current)
    new = _direct_logloss(hold, fitted)
    diffs = [(_row_logloss(_sigmoid(_cal_z(current, _logit(raw))), y)
              - _row_logloss(_sigmoid(_cal_z(fitted, _logit(raw))), y), w, event)
             for raw, y, w, event in hold4]
    margin, se = _adopt_margin(diffs)
    info.update({"fitted": fitted,
                 "holdout_logloss": round(new, 5) if new is not None else None,
                 "base_logloss": round(base, 5) if base is not None else None,
                 "adopt_margin": round(margin, 5), "holdout_se": round(se, 5)})
    if new is None or base is None or new >= base - margin:
        info["reason"] = (f"direct holdout log-loss {new:.5f} vs current "
                          f"{base:.5f} (needs {margin:.5f} = max({ADOPT_MARGIN}, "
                          f"{ADOPT_Z:.0f} paired SE)); not adopted")
        return None, info
    w = n_eff / (n_eff + SHRINK_K)
    cal = [round(max(-1.0, min(1.0, current[i] + w * (fitted[i] - current[i]))), 4)
           if i == 0 else
           round(max(0.2, min(1.6, current[i] + w * (fitted[i] - current[i]))), 4)
           for i in range(3)]
    info.update({"adopted": True, "cal": cal, "was": list(current),
                 "reason": f"direct holdout log-loss {new:.5f} beats current {base:.5f}"})
    return cal, info


def fit_residual(xs, prior_strength=PRIOR_STRENGTH):
    """Weighted logit fit alpha+beta*logit(p) with identity prior.
    xs: [(p, y, w)]. Returns (alpha, beta)."""
    a, b = 0.0, 1.0
    prior_strength = learn_mod._finite(prior_strength)
    prior_strength = max(0.0, prior_strength) if prior_strength is not None else PRIOR_STRENGTH
    xs = _clean_xs(xs)
    for _ in range(60):
        ga = prior_strength * a
        gb = prior_strength * (b - 1.0)
        haa, hab, hbb = prior_strength, 0.0, prior_strength
        for p, y, w in xs:
            x = _logit(p)
            q = _sigmoid(a + b * x)
            d = w * (q - y)
            ga += d
            gb += d * x
            v = w * q * (1 - q)
            haa += v
            hab += v * x
            hbb += v * x * x
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (ga * hbb - gb * hab) / det
        db = (gb * haa - ga * hab) / det
        a -= max(-0.5, min(0.5, da))
        b -= max(-0.5, min(0.5, db))
        if abs(da) < 1e-9 and abs(db) < 1e-9:
            break
    return max(-1.0, min(1.0, a)), max(0.3, min(1.7, b))


def _logloss(xs, alpha, beta):
    alpha, beta = learn_mod._finite(alpha), learn_mod._finite(beta)
    if alpha is None or beta is None:
        return None
    err = den = 0.0
    for p, y, w in _clean_xs(xs):
        q = min(0.999, max(0.001, _sigmoid(alpha + beta * _logit(p))))
        err += w * (-(y * math.log(q) + (1 - y) * math.log(1 - q)))
        den += w
    return err / den if den else None


def _gate(xs):
    """Fit on oldest 70%, judge on newest 30%. Returns (alpha, beta, info)
    with alpha/beta None when the gate does not pass."""
    xs = _clean_xs(xs, width=4)
    n_eff = learn_mod.n_eff([x[2] for x in xs])
    train4, hold4 = _partition(xs)
    train = [(x[0], x[1], x[2]) for x in train4]
    hold = [(x[0], x[1], x[2]) for x in hold4]
    n_tr = learn_mod.n_eff([x[2] for x in train])
    n_ho = learn_mod.n_eff([x[2] for x in hold])
    train_games = learn_mod.n_games([x[3] for x in train4])
    hold_games = learn_mod.n_games([x[3] for x in hold4])
    info = {"n": len(xs), "n_eff": round(n_eff, 1), "train_eff": round(n_tr, 1),
            "holdout_eff": round(n_ho, 1), "train_games": train_games,
            "holdout_games": hold_games, "adopted": False}
    if train_games < MIN_TRAIN_GAMES or hold_games < MIN_HOLDOUT_GAMES:
        info["reason"] = (f"need {MIN_TRAIN_GAMES} distinct training games / "
                          f"{MIN_HOLDOUT_GAMES} held-out games, have "
                          f"{train_games}/{hold_games}")
        return None, None, info
    if n_tr < MIN_TRAIN_EFF or n_ho < MIN_HOLDOUT_EFF:
        info["reason"] = (f"need {MIN_TRAIN_EFF:.0f} eff. train / {MIN_HOLDOUT_EFF:.0f} "
                          f"holdout, have {n_tr:.0f}/{n_ho:.0f}")
        return None, None, info
    alpha, beta = fit_residual(train)
    base = _logloss(hold, 0.0, 1.0)
    new = _logloss(hold, alpha, beta)
    diffs = [(_row_logloss(p, y)
              - _row_logloss(_sigmoid(alpha + beta * _logit(p)), y), w, event)
             for p, y, w, event in hold4]
    margin, se = _adopt_margin(diffs)
    info.update({"alpha": round(alpha, 4), "beta": round(beta, 4),
                 "holdout_logloss": round(new, 5), "base_logloss": round(base, 5),
                 "adopt_margin": round(margin, 5), "holdout_se": round(se, 5)})
    if new is None or base is None or new >= base - margin:
        info["reason"] = (f"holdout log-loss {new:.5f} vs current {base:.5f} "
                          f"(needs {margin:.5f} = max({ADOPT_MARGIN}, "
                          f"{ADOPT_Z:.0f} paired SE)); not adopted")
        return None, None, info
    info["adopted"] = True
    info["reason"] = f"holdout log-loss {new:.5f} beats current {base:.5f}"
    return alpha, beta, info


def compose(current, alpha, beta, n_eff, shrink_k=SHRINK_K):
    """Residual correction composed into CAL coefficients, shrunk toward
    current by sample size and clamped to sane ranges."""
    current = _clean_cal(current) or [0.0, 1.0, 1.0]
    alpha = learn_mod._finite(alpha) or 0.0
    beta = learn_mod._finite(beta)
    beta = max(0.3, min(1.7, beta)) if beta is not None else 1.0
    n_eff = max(0.0, learn_mod._finite(n_eff) or 0.0)
    shrink_k = learn_mod._finite(shrink_k)
    shrink_k = shrink_k if shrink_k is not None and shrink_k > 0 else SHRINK_K
    w = n_eff / (n_eff + shrink_k)
    a = current[0] + w * (alpha + (beta - 1.0) * current[0])
    b_over = current[1] * (1.0 + w * (beta - 1.0))
    b_under = current[2] * (1.0 + w * (beta - 1.0))
    return [round(max(-1.0, min(1.0, a)), 4),
            round(max(0.2, min(1.6, b_over)), 4),
            round(max(0.2, min(1.6, b_under)), 4)]


def refit(rows, current_cal=None):
    """Full refit over graded rows. Returns (adopted_cal, report) where
    adopted_cal maps bucket -> [a, b_over, b_under] for buckets whose
    correction passed its gate (own, sport, or global)."""
    current = {k: list(v) for k, v in DEFAULT_CAL.items()}
    if isinstance(current_cal, dict):
        for k, v in current_cal.items():
            clean = _clean_cal(v)
            if clean is not None:
                current[str(k)] = clean
    xs_all = samples(rows)
    raw_all = over_samples(rows)
    by_bucket, by_sport, raw_by_bucket = defaultdict(list), defaultdict(list), defaultdict(list)
    for b, sport, p, y, _t, gw, _e in xs_all:
        by_bucket[b].append((p, y, gw, _e))
        by_sport[sport].append((p, y, gw, _e))
    for b, sport, raw, y, _t, gw, _e in raw_all:
        raw_by_bucket[b].append((raw, y, gw, _e))
    sport_fit = {}
    for sport, xs in by_sport.items():
        sport_fit[sport] = _gate(xs)
    global_fit = _gate([(p, y, gw, e) for _b, _s, p, y, _t, gw, e in xs_all])
    bucket_sport = {}
    for b, sport, _p, _y, _t, _gw, _e in xs_all:
        bucket_sport.setdefault(b, sport)
    for b, sport, _p, _y, _t, _gw, _e in raw_all:
        bucket_sport.setdefault(b, sport)
    adopted, report = {}, {"samples": len(xs_all),
                           "raw_samples": len(raw_all), "buckets": {},
                           "sport": {s: i for s, (_a, _b, i) in sport_fit.items()},
                           "global": global_fit[2]}
    report["reliability"] = reliability_report(xs_all)
    for b in sorted(set(by_bucket) | set(raw_by_bucket)):
        xs = by_bucket.get(b, [])
        # Direct over-space fit first: when raw rows suffice and its
        # holdout beats current CAL, it is the bucket's curve.
        dcal, dinfo = _gate_direct(raw_by_bucket.get(b, []), current[b]) \
            if b in current else (None, {"adopted": False, "ready": False,
                                         "reason": "unknown CAL bucket"})
        alpha, beta, info = _gate(xs)
        info = {**info, "direct": dinfo}
        if dcal is not None:
            adopted[b] = dcal
            info.update({"adopted": True, "source": "direct",
                         "cal": dcal, "was": current[b],
                         "reason": dinfo["reason"]})
            report["buckets"][b] = info
            continue
        source = "bucket"
        if alpha is None:
            # No inheritance into a bucket whose own holdout worsened
            # (residual or direct: either judged change made it worse).
            worsened = (info.get("holdout_logloss") is not None
                        and info.get("base_logloss") is not None
                        and info["holdout_logloss"] > info["base_logloss"]) or \
                       (dinfo.get("ready") and dinfo.get("holdout_logloss") is not None
                        and dinfo.get("base_logloss") is not None
                        and dinfo["holdout_logloss"] > dinfo["base_logloss"])
            sa, sb, _si = (None, None, {}) if worsened else \
                sport_fit.get(bucket_sport.get(b, ""), (None, None, {}))
            if sa is not None:
                alpha, beta, source = sa, sb, "sport"
            elif global_fit[0] is not None and not worsened:
                alpha, beta, source = global_fit[0], global_fit[1], "global"
        info = {**info, "source": source if alpha is not None else None}
        if alpha is not None and b in current:
            adopted[b] = compose(current[b], alpha, beta, info["n_eff"])
            info["cal"] = adopted[b]
            info["was"] = current[b]
        report["buckets"][b] = info
    report["adopted_buckets"] = sorted(adopted)
    report["direct_ready_buckets"] = sorted(
        b for b, i in report["buckets"].items()
        if (i.get("direct") or {}).get("ready"))
    return adopted, report


def apply_to_dfs(adopted):
    """Install adopted CAL into bsim.dfs (override, defaults untouched)."""
    try:
        from bsim import dfs
    except Exception:
        return False
    clean = {}
    for k, v in (adopted or {}).items():
        if isinstance(v, (list, tuple)) and len(v) == 3:
            try:
                a, bo, bu = (float(x) for x in v)
            except (TypeError, ValueError):
                continue
            if all(math.isfinite(x) for x in (a, bo, bu)) \
                    and abs(a) <= 1.0 and 0.2 <= bo <= 1.6 and 0.2 <= bu <= 1.6:
                clean[k] = [a, bo, bu]
    if adopted and not clean:
        return False  # corrupt saved CAL: keep last-known override
    dfs.CAL_OVERRIDE.clear()
    dfs.CAL_OVERRIDE.update(clean)
    return True


def load_from_setting(setting_fn):
    """Read sim_cal_v1 from props_settings and install it. Returns report."""
    try:
        saved = setting_fn(SETTING_KEY)
    except Exception:
        # Transient read failure must not flip pricing to default.
        return {"adopted_buckets": [], "reason": "saved sim CAL unreadable; keeping last-known"}
    if saved is None:
        apply_to_dfs({})
        return {"adopted_buckets": [], "reason": "no saved sim CAL refit yet"}
    if not isinstance(saved, dict):
        return {"adopted_buckets": [], "reason": "saved sim CAL corrupt; keeping last-known"}
    apply_to_dfs(saved.get("cal") or {})
    return saved.get("report") or {"adopted_buckets": sorted(saved.get("cal") or {})}


SEEN_KEY = "sim_cal_seen_v1"
SEEN_MAX_AGE_H = 12       # refit at least this often: the rows it keeps depend on the date too
SEEN_VERSION = 1          # raise when the fit itself changes, so the next run refits


def _seen_key(core):
    """What the graded tables look like now, as a saveable list, or None when unknown."""
    try:
        fp = core._graded_fingerprint()
    except Exception:
        return None
    if not fp or not any(fp):
        return None
    return [SEEN_VERSION, *fp]


def _unchanged(core, fp):
    try:
        seen = core.setting(SEEN_KEY)
        if not isinstance(seen, dict) or seen.get("fp") != fp:
            return False
        age = datetime.now(timezone.utc) - datetime.fromisoformat(str(seen.get("at")))
        return timedelta(0) <= age < timedelta(hours=SEEN_MAX_AGE_H)
    except Exception:
        return False


def refit_from_core(core):
    """Scheduled-job entry: refit from graded rows, save adopted CAL +
    report to props_settings, install locally. Never raises."""
    try:
        # Nothing graded since the last refit means the same rows and the same answer. Every
        # pull used to read the whole graded table here anyway: its 17,830 page reads were the
        # largest load on the database (pg_stat_statements, Dec 30 2026).
        fp = _seen_key(core)
        if fp and _unchanged(core, fp):
            print("sim CAL refit: no new grades since the last one; keeping saved CAL")
            return load_from_setting(core.setting)
        rows = core.graded_rows(
            "sport,market,side,result,book_probs,event_id,commence_time,selection,point",
            optional=("sim_prob", "board_pulled_at"))
        if fp and rows:
            try:
                core.save_setting(SEEN_KEY, {"fp": fp, "at": datetime.now(timezone.utc).isoformat()})
            except Exception:
                pass
        try:
            prev = core.setting(SETTING_KEY)
        except Exception:
            prev = None
        prev_cal = prev.get("cal") if isinstance(prev, dict) else None
        n_all = len(rows or [])
        rows = current_generation(rows)
        adopted, report = refit(rows, current_cal=prev_cal)
        report["old_generation_rows"] = n_all - len(rows)
        if adopted and isinstance(prev_cal, dict):
            # Merge per-bucket: buckets that merely fail today's margin
            # keep their previously adopted curve instead of reverting.
            clean_prev = {str(k): _clean_cal(v) for k, v in prev_cal.items()}
            adopted = {**{k: v for k, v in clean_prev.items() if v}, **adopted}
            report["adopted_buckets"] = sorted(adopted)
        if not adopted:
            # Never wipe a previously adopted CAL on a partial/truncated
            # read or a thin-sample refit: keep the saved curve.
            try:
                saved = core.setting(SETTING_KEY)
            except Exception:
                saved = None
            if isinstance(saved, dict) and saved.get("cal"):
                print("sim CAL refit: no new adoption; keeping saved CAL")
                apply_to_dfs(saved["cal"])
                return saved
        payload = {"cal": adopted, "report": report,
                   "at": datetime.now(timezone.utc).isoformat()}
        core.save_setting(SETTING_KEY, payload)
        apply_to_dfs(adopted)
        print(f"sim CAL refit: {report['samples']} samples "
              f"({report.get('raw_samples', 0)} raw), "
              f"adopted {report['adopted_buckets'] or 'none (gates closed)'}")
        return payload
    except Exception as e:
        print("sim CAL refit failed (current CAL kept):", e)
        return None



def reliability_report(xs, width=0.10):
    """Observed calibration by sport, market bucket and probability band."""
    groups = defaultdict(list)
    for item in xs or []:
        if not isinstance(item, (tuple, list)) or len(item) < 7:
            continue
        bucket, sport, p, y, _when, weight, event = item[:7]
        p, y, weight = _prob(p), learn_mod._outcome(y), learn_mod._weight(weight)
        if p is None or y is None or weight is None:
            continue
        groups[(str(sport or "UNK"), str(bucket or "unknown"))].append(
            (p, y, weight, str(event or "")))
    result = {}
    for (sport, bucket), rows in sorted(groups.items()):
        bins = []
        for lower_i in range(10):
            lower = lower_i * width
            upper = 1.0 if lower_i == 9 else (lower_i + 1) * width
            selected = [r for r in rows
                        if lower <= r[0] < upper or (lower_i == 9 and r[0] == 1.0)]
            if not selected:
                continue
            den = sum(r[2] for r in selected)
            avg_p = sum(r[0] * r[2] for r in selected) / den
            observed = sum(r[1] * r[2] for r in selected) / den
            brier = sum((r[0] - r[1]) ** 2 * r[2] for r in selected) / den
            loss = sum(_row_logloss(r[0], r[1]) * r[2] for r in selected) / den
            _mean, residual_se, games = learn_mod.game_se(
                [r[1] - r[0] for r in selected],
                [r[2] for r in selected],
                [r[3] or None for r in selected])
            bins.append({
                "range": f"{int(lower * 100)}-{int(upper * 100)}%",
                "n": len(selected), "n_eff": round(learn_mod.n_eff([r[2] for r in selected]), 1),
                "games": games, "predicted": round(avg_p, 4),
                "observed": round(observed, 4), "gap": round(observed - avg_p, 4),
                "brier": round(brier, 5), "log_loss": round(loss, 5),
                "residual_se": round(residual_se, 5) if math.isfinite(residual_se) else None,
                "thin": games < 5,
            })
        result[f"{sport}:{bucket}"] = bins
    return result

def report_lines(report):
    if not report:
        return ["Sim CAL refit: not run yet."]
    lines = [f"Sim CAL refit: {report.get('samples', 0)} graded sim samples "
             f"({report.get('raw_samples', 0)} with true pre-CAL raw for the "
             f"direct over-space fit); "
             f"adopted buckets: {', '.join(report.get('adopted_buckets') or []) or 'none'} "
             f"(holdout-gated; min {MIN_TRAIN_GAMES} train / {MIN_HOLDOUT_GAMES} "
             f"holdout games plus {MIN_TRAIN_EFF:.0f}/{MIN_HOLDOUT_EFF:.0f} "
             f"effective rows per bucket)."]
    reliability = report.get("reliability") if isinstance(report.get("reliability"), dict) else {}
    for key, bins in sorted(reliability.items()):
        if not isinstance(bins, list):
            continue
        lines.append(f"  reliability {key}: predicted vs observed Over hit rate")
        for item in bins:
            if not isinstance(item, dict):
                continue
            thin = " · thin (<5 games)" if item.get("thin") else ""
            lines.append(
                f"    {item.get('range')}: {item.get('predicted', 0):.1%} predicted / "
                f"{item.get('observed', 0):.1%} observed "
                f"(gap {item.get('gap', 0):+.1%}); {item.get('games', 0)} games, "
                f"n_eff {item.get('n_eff', 0)}; Brier {item.get('brier')}, "
                f"log-loss {item.get('log_loss')}, residual SE {item.get('residual_se')}{thin}")
    buckets = report.get("buckets") if isinstance(report.get("buckets"), dict) else {}
    for b, info in sorted(buckets.items(), key=lambda kv: str(kv[0])):
        info = info if isinstance(info, dict) else {}
        tr = max(0.0, learn_mod._finite(info.get("train_eff")) or 0.0)
        ho = max(0.0, learn_mod._finite(info.get("holdout_eff")) or 0.0)
        train_games = learn_mod._finite(info.get("train_games"))
        hold_games = learn_mod._finite(info.get("holdout_games"))
        row_ready = tr >= MIN_TRAIN_EFF and ho >= MIN_HOLDOUT_EFF
        game_ready = (train_games is not None and hold_games is not None
                      and train_games >= MIN_TRAIN_GAMES
                      and hold_games >= MIN_HOLDOUT_GAMES)
        need = max(MIN_TRAIN_EFF / 0.7, MIN_HOLDOUT_EFF / 0.3)
        have = tr + ho
        if train_games is None or hold_games is None:
            game_bit = "game counts pending next refit"
        else:
            game_bit = (f"games {int(train_games)}/{MIN_TRAIN_GAMES} train, "
                        f"{int(hold_games)}/{MIN_HOLDOUT_GAMES} holdout")
        if row_ready and game_ready:
            ready_bit = "gate can judge now"
        else:
            gaps = []
            if not row_ready:
                gaps.append(f"~{max(need - have, 0):.0f} more eff. rows to judge")
            if not game_ready:
                gaps.append("game minimum not met")
            ready_bit = "; ".join(gaps)
        lines.append(f"  {b}: n_eff {info.get('n_eff')} ({ready_bit}; {game_bit}) — "
                     f"{info.get('reason') or ''}"
                     + (f" via {info['source']}" if info.get("source") else ""))
        dinfo = info.get("direct") if isinstance(info.get("direct"), dict) else {}
        if dinfo and info.get("source") != "direct":
            dtr = learn_mod._finite(dinfo.get("train_games"))
            dho = learn_mod._finite(dinfo.get("holdout_games"))
            dgame = (f"direct games {int(dtr)}/{MIN_TRAIN_GAMES} train, "
                     f"{int(dho)}/{MIN_HOLDOUT_GAMES} holdout"
                     if dtr is not None and dho is not None else
                     "direct game counts pending next refit")
            lines.append(f"    direct: {dgame} — {dinfo.get('reason') or ''}")
    return lines
