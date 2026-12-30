"""Calibration, walk-forward check weights, Kelly sizing, CLV, and the picks CSV.

Probabilities are calibrated per sport and per market. With 200+ graded bets in
that bucket, isotonic regression. With 15–199, Platt scaling (isotonic on fewer
bets snaps to steps of 0% and 100%). Either way the result is blended with the
market price. The model's share of that blend is picked on a held-out slice once
there are enough bets with both prices; until then it grows with the sample but
never passes half, because a bigger sample shows how sure we are, not that the
model beats the market. Even with zero graded bets the model is shrunk toward
the pure market anchor (20% model / 80% market by default): no track record is
not evidence the raw model should be trusted at face value.

Check weights are chosen on the first part of the record and kept only when they
improve the held-out part. Under 80 training picks, the weights stay at 1.
"""
import csv
import io
import math
from datetime import datetime
from collections import defaultdict

MIN_PLATT = 15
# Market blend: only replace the 0.8 prior when a held-out slice says so.
MIN_BLEND = 80
MIN_ISO = 200
MAX_MODEL_W = 0.5  # kept for older callers; the shipped share is DEFAULT_MODEL_W (see _shrink)
SHRINK_K = 30
MIN_TRAIN = 80

STATE = {"models": {}, "sport_models": {}, "global_model": None, "global_models": {}}
LAST_WF = {"adopted": False, "reason": "not run"}
LAST_BLEND = {"ran": False, "adopted": [], "waiting": [], "kept": []}


def _finite(v):
    # Fast path for plain numbers (called tens of millions of times per learn
    # run): same result as the general path below. bool is its own type, so
    # True/False still fall through to None.
    t = type(v)
    if t is float:
        return v if v - v == 0.0 else None
    if t is int:
        return float(v)
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _weight(v):
    v = _finite(v)
    return v if v is not None and v > 0 else None


def _outcome(v):
    v = _finite(v)
    return v if v in (0.0, 1.0) else None


def _key(v):
    return "" if v is None else str(v)


def _night(value):
    """The Eastern-time date a game starts on ("YYYY-MM-DD"), or "".

    A slate is one Eastern evening. The first ten characters of a UTC
    stamp split it: a 6 PM tip is 23:00Z on one date and a 7 PM tip is
    00:00Z on the next, and Sunday night football lands on Monday."""
    from pricing import instant
    from zoneinfo import ZoneInfo
    dt = instant(value)
    if dt is None:
        return ""
    return dt.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def _prob(v):
    if type(v) is float and 0.0 <= v <= 1.0:   # fast path, same result
        return v
    v = _finite(v)
    if v is None:
        return None
    v = v / 100.0 if v > 1 else v
    return v if 0 <= v <= 1 else None


def _logit(p):
    p = _prob(p)
    p = min(max(p if p is not None else 0.5, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _sigmoid(z):
    z = _finite(z)
    if z is None:
        return 0.5
    z = max(-30.0, min(30.0, z))
    if z >= 0:
        ez = math.exp(-z)
        return 1 / (1 + ez)
    ez = math.exp(z)
    return ez / (1 + ez)


def fit_platt(ps, ys, steps=30, weights=None, prior_strength=8.0, lean=True):
    """Regularized Platt: logit(p_hat)=a+b·logit(p), shrunk toward identity.

    The L2 prior (a=0, b=1) keeps small/separable buckets from producing
    extreme slopes. prior_strength is in effective bets. lean=False holds a at 0
    and fits the slope alone: how far to trust the model's distance from 50%,
    with no tilt toward Overs or Unders.
    """
    a, b = 0.0, 1.0
    ps, ys = list(ps or []), list(ys or [])
    prior_strength = _finite(prior_strength)
    prior_strength = max(0.0, prior_strength) if prior_strength is not None else 8.0
    steps = int(steps) if _finite(steps) is not None else 30
    steps = max(0, min(200, steps))
    pairs = [(_prob(p), _outcome(y), _weight(w)) for p, y, w in
             zip(ps, ys, weights or [1.0] * len(ps))]
    pairs = [x for x in pairs if None not in x]
    ps = [x[0] for x in pairs]; ys = [x[1] for x in pairs]
    xs = [_logit(p) for p in ps]
    ws = [x[2] for x in pairs]
    for _ in range(steps):
        ga = gb = haa = hab = hbb = 0.0
        for x, y, c in zip(xs, ys, ws):
            pr = _sigmoid(a + b * x)
            w = max(pr * (1 - pr), 1e-6) * c
            ga += (pr - y) * c
            gb += (pr - y) * x * c
            haa += w
            hab += w * x
            hbb += w * x * x
        # Prior toward identity calibration.
        ga += prior_strength * a
        gb += prior_strength * (b - 1.0)
        haa += prior_strength
        hbb += prior_strength
        if not lean:
            if hbb < 1e-8:
                break
            b = min(max(b - gb / hbb, 0.15), 3.0)
            continue
        det = haa * hbb - hab * hab
        if det < 1e-8:
            break
        a -= (hbb * ga - hab * gb) / det
        b -= (haa * gb - hab * ga) / det
        b = min(max(b, 0.15), 3.0)
    return a, b


def isotonic_from(tops, vals):
    """The step curve fit_isotonic found: p up to tops[i] reads vals[i]. Its two lists ride on
    the function as .steps, so a fitted curve can be saved and rebuilt (learned_state.py)."""
    tops, vals = [float(x) for x in tops], [float(x) for x in vals]

    def predict(p):
        p = _prob(p)
        if p is None:
            return 0.5
        for hi, v in zip(tops, vals):
            if p <= hi + 1e-12:
                return min(0.995, max(0.005, v))
        return min(0.995, max(0.005, vals[-1])) if vals else p
    predict.steps = (tops, vals)
    return predict


def fit_isotonic(ps, ys, weights=None):
    """Pool-adjacent-violators on (probability, hit). Returns a function p → calibrated p.
    weights: optional weight per bet (the counts below become sums of weights)."""
    ps, ys = list(ps or []), list(ys or [])
    pairs = [(_prob(p), _outcome(y), _weight(w)) for p, y, w in
             zip(ps, ys, weights or [1.0] * len(ps))]
    pairs = [x for x in pairs if None not in x]
    ps = [x[0] for x in pairs]; ys = [x[1] for x in pairs]
    order = sorted(range(len(ps)), key=lambda i: float(ps[i]))
    ws = [x[2] for x in pairs]
    # Aggregate identical probabilities first so smoothing neighbours are
    # distinct probability levels, not individual bets.
    agg = {}
    for i in order:
        x = float(ps[i])
        a = agg.setdefault(x, [0.0, 0.0, x])
        a[0] += float(ys[i]) * ws[i]; a[1] += ws[i]
    blocks = []
    for x in sorted(agg):
        blocks.append(list(agg[x]))
        while len(blocks) >= 2 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1] + 1e-12:
            a, b = blocks[-2], blocks[-1]
            blocks[-2] = [a[0] + b[0], a[1] + b[1], b[2]]
            blocks.pop()

    # Smoothed block values: Beta(1,1)-style shrink, so a step does not jump
    # to near-0/near-1 on one boundary. (Neighbour pooling was tried and made
    # recency half-life selection false-positive on steady histories.)
    vals = [(s + 1.0) / (n + 2.0) for s, n, _ in blocks]
    smooth = list(vals)
    # Re-monotonize after smoothing.
    for i in range(1, len(smooth)):
        smooth[i] = max(smooth[i], smooth[i - 1])

    return isotonic_from([b[2] for b in blocks], smooth)



# 20% model, 80% pure market anchor, until a held-out slice says otherwise. Rechecked Dec 20
# 2026 by replaying this step day by day on the graded boards (each day priced from earlier
# days only; 83 games of player props, 105 of team lines): 10% and 20% scored the same within
# game-to-game noise (20% a hair better on NBA props, 10% on NHL), so it stays.
DEFAULT_MODEL_W = 0.20


def _shrink(p_model, p_market, n, k=SHRINK_K, market_w=None):
    """The stats model's number mixed with the books': DEFAULT_MODEL_W of the model unless a
    held-out slice picked another weight (market_w, from pick_blend).

    The model's share used to climb from 20% toward 50% as graded bets piled up (35% at 30
    bets, 46% at 200) whether or not the model had beaten the books on them. A bigger sample
    makes the calibration curve more reliable; it does not make the model better than the
    market. On the graded NBA, NHL and NFL boards of Dec 12-17 2026 (69 games, about 2,800
    player and team lines) the books alone scored at least as well as any mix with 20% or
    more of the raw model, for props and for team lines in each sport, and keeping 40% of
    the app's move away from the books scored better than keeping all of it in each sport.
    So the share now stays at 20% for any sample size, and only pick_blend's holdout can
    raise or lower it. n and k are accepted for older callers."""
    p_model, p_market = _prob(p_model), _prob(p_market)
    if p_model is None:
        return p_market
    if p_market is None:
        return p_model
    market_w = _prob(market_w) if market_w is not None else None
    w = DEFAULT_MODEL_W if market_w is None else 1 - market_w
    return w * p_model + (1 - w) * p_market


# ---------- one game counts once, and the Over is the side that is learned ----------
UNDER_SIDES = ("Under", "No")
OU_SIDES = ("Over", "Under", "Yes", "No")


def _ou_family(market, side=None):
    """True for Over/Under/Yes/No markets (props, totals), False for
    team-side markets (moneyline/spread, incl. period lines). The side
    settles it when present; the market name settles rows saved without
    one. Calibration parents pool within a family only."""
    if side in OU_SIDES:
        return True
    mk = _key(market).lower()
    return not (mk in ("moneyline", "spread")
                or mk.endswith(" moneyline") or mk.endswith(" spread"))


FLAGGED_MIN_EV = 2.0       # percent: a line shown at this much EV or more counts as flagged
FLAGGED_MIN_GAMES = 60     # games before the record is allowed to mark a shown EV down


def flagged_record(rows, books=None):
    """How the lines the app showed as value actually paid.

    rows: graded rows with prob (the shipped chance), price and result. books: book names to
    count, or None for all. A line is flagged when its chance at its price showed
    FLAGGED_MIN_EV or more. Stale quotes are left out: nobody could have bet them.

    Returns {"lines", "games", "shown", "real", "se", "keep"}: average EV shown and average
    return per $1, both as fractions, the return's standard error with games as the unit, and
    keep, the share of a shown EV the record supports: the top of the return's 95% range over
    the EV shown, held between 0 and 1. keep is None until FLAGGED_MIN_GAMES games are in, so
    a thin record changes nothing."""
    picked, shown, paid = [], [], []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss"):
            continue
        if books is not None and r.get("book") not in books:
            continue
        p, price = _prob(r.get("prob")), _finite(r.get("price"))
        if p is None or not price or abs(price) < 100:
            continue
        bp = r.get("book_probs")
        if isinstance(bp, dict) and bp.get("_meta_stale"):
            continue
        win = price / 100.0 if price > 0 else 100.0 / -price
        ev = p * (1 + win) - 1
        if ev * 100 < FLAGGED_MIN_EV:
            continue
        picked.append(r)
        shown.append(ev)
        paid.append(win if r["result"] == "win" else -1.0)
    out = {"lines": len(picked), "games": 0, "shown": None, "real": None, "se": None, "keep": None}
    if not picked:
        return out
    gw = group_weights(picked)            # twenty alternate lines for one player count once
    groups = [r.get("event_id") or None for r in picked]
    real, se, games = game_se(paid, gw, groups)
    tot = sum(gw)
    avg_shown = sum(e * w for e, w in zip(shown, gw)) / tot if tot > 0 else 0.0
    out.update(games=games, shown=round(avg_shown, 4), real=round(real, 4),
               se=round(se, 4) if se != float("inf") else None)
    if games >= FLAGGED_MIN_GAMES and avg_shown > 0 and se != float("inf"):
        out["keep"] = round(min(1.0, max(0.0, (real + 1.96 * se) / avg_shown)), 3)
    return out


def group_weights(rows):
    """A weight per row so that one player's (or team's) bet in one game counts once in learning.

    A saved board grades every side at every alternate line, so one points line for one player
    can show up as twenty rows that all won or lost together. Counted one by one, those rows make
    every sample look bigger than it is. Rows of one (game, market, player) share a weight of 1.
    Rows without a game id count on their own."""
    rows = list(rows or [])
    keys = []
    for i, r in enumerate(rows):
        event_id = str(r.get("event_id") or "").strip() if isinstance(r, dict) else ""
        # Blank/whitespace IDs are not evidence that two rows share a game.
        # Keep such rows independent rather than collapsing them into one
        # synthetic event.
        if not isinstance(r, dict) or not event_id:
            keys.append(("row", i))
            continue
        sport = str(r.get("sport") or r.get("league") or "").strip().casefold()
        market = str(r.get("market") or "").strip().casefold()
        side = str(r.get("side") or "").strip().casefold()
        selection = str(r.get("selection") or "").strip().casefold()
        who = selection if side in {s.casefold() for s in OU_SIDES} else ""
        # Event IDs are only unique within a sport; scope every group to the
        # league to avoid cross-sport collisions in mixed training archives.
        keys.append((sport, event_id.casefold(), market, who))
    size = defaultdict(int)
    for k in keys:
        size[k] += 1
    return [1.0 / size[k] for k in keys]


def over_space(p, y, m, side):
    """(chance, hit, market chance) for the Over / Yes side. An Under at 60% is an Over at 40% that
    lost when the Under won, so a model that rates Overs too high shows up as one lean that a
    calibrator can fix, instead of two mirror-image errors that cancel out."""
    if side in UNDER_SIDES:
        return 1 - p, 1 - y, (None if m is None else 1 - m)
    return p, y, m


def _wbrier(sample, fn, ws=None):
    """Weighted Brier score of fn(x) against x's hit, where sample rows end with (hit)."""
    sample = sample if isinstance(sample, list) else list(sample or [])
    if ws is None:
        ws = [1.0] * len(sample)
    tot = acc = 0.0
    for x, w in zip(sample, ws):
        w = _weight(w)
        if w is None or not (isinstance(x, (tuple, list)) and x):
            continue
        y = _outcome(x[-1])
        if y is None:
            continue
        p = _prob(fn(x))
        if p is not None:
            tot += w
            acc += w * (p - y) ** 2
    return acc / tot if tot else 0.0


def n_eff(ws):
    """How many independent bets the weighted rows are worth: the total weight (so twenty rows of
    one game at 1/20 each count as one), and never more than the spread of the weights allows."""
    ws = [w for w in (_weight(w) for w in (ws or [])) if w is not None]
    tot = sum(ws)
    if not tot:
        return 0.0
    return min(tot, tot * tot / sum(w * w for w in ws))


# Honest adoption: every gate below chooses on an older slice and is kept
# only when a newer slice it never saw beats the shipped default by a small
# margin. The slices are EVENT-BLOCKED -- all rows from one game land on the
# same side -- because alt lines / same-game legs share one outcome, so a
# row-wise 70/30 cut leaks the answer into the holdout and flatters every
# candidate. Thresholds are in n_eff units (group_weights), not raw rows.
ADOPT_MARGIN_BRIER = 0.0005   # min held-out Brier gain to adopt anything
ADOPT_MARGIN_LOGLOSS = 0.0005  # min held-out log-loss gain where that is the metric
LOGLOSS_GUARD = 0.002         # Brier winners may not lose log-loss by more than this


def blocked_split(groups, frac=0.7):
    """(train_idx, hold_idx) splitting ~frac/1-frac with no group on both sides.

    groups: one hashable event id per row, oldest first (None = every row its
    own group, the old row-wise cut). Groups are assigned in first-appearance
    order; the cut is the group boundary closest to frac of the rows, so a
    huge game straddling the target moves whole to one side. Rows without a
    group (None/"") are their own group and never block anyone."""
    groups = list(groups or [])
    n = len(groups)
    if not n:
        return [], []
    frac = _finite(frac)
    frac = min(0.95, max(0.05, frac)) if frac is not None else 0.7
    keys = [_key(g) if g not in (None, "") else ("__row__", i) for i, g in enumerate(groups)]
    order, size = [], {}
    for k in keys:
        if k not in size:
            size[k] = 0
            order.append(k)
        size[k] += 1
    target = frac * n
    # With 2+ groups both slices must be non-empty: an all-train or
    # all-holdout "gate" cannot judge anything.
    lo_cut, hi_cut = (1, len(order) - 1) if len(order) >= 2 else (0, len(order))
    best_cut, best_dist, run = lo_cut, None, sum(size[order[i]] for i in range(lo_cut))
    for cut in range(lo_cut, hi_cut + 1):
        dist = abs(run - target)
        if best_dist is None or dist < best_dist:
            best_cut, best_dist = cut, dist
        if cut < len(order):
            run += size[order[cut]]
    train_groups = set(order[:best_cut])
    train = [i for i, k in enumerate(keys) if k in train_groups]
    hold = [i for i, k in enumerate(keys) if k not in train_groups]
    return train, hold


# ---------- games are the unit of evidence ----------
# One player's ladder counts once (group_weights), but the players in one game
# do not win and lose on their own: a shootout sends every passer and receiver
# Over together, an overtime lifts every counting stat, and a game's total,
# team totals and half lines are one result seen five ways. On the graded
# boards through Dec 19 2026 the spread of the average miss, worked out game by
# game, was 1.3x (NBA, NHL and NFL player props) to 2x (team markets) what the
# ladder count says. Every gate below that can move a chance away from the
# books therefore also has to (1) span enough different games on both sides of
# the cut and (2) beat the default by GAME_Z standard errors measured across
# games. Before this an NFL "Overs run 3 points high" nudge and a "line moves
# carry on in full" rule were switched on by one or two held-out games.
MIN_GAMES_TRAIN = 30   # different games in the training slice
MIN_GAMES_HOLD = 12    # ...and in the held-out slice
GAME_Z = 2.0           # held-out gain needed, in game-level standard errors


def n_games(groups):
    """How many different games the rows come from (a row with no game id is its own)."""
    seen, n = set(), 0
    for g in groups or []:
        if g in (None, ""):
            n += 1
            continue
        k = _key(g)
        if k not in seen:
            seen.add(k)
            n += 1
    return n


def game_se(vals, ws=None, groups=None):
    """(weighted mean, its standard error with games as the unit, games).

    Rows of one game are summed before the spread is taken, so twenty props that
    hit together count as one swing instead of twenty agreeing votes."""
    vals = list(vals or [])
    ws = list(ws) if ws is not None else [1.0] * len(vals)
    groups = list(groups) if groups is not None else [None] * len(vals)
    rows = [(float(v), float(w), g) for v, w, g in zip(vals, ws, groups)
            if _finite(v) is not None and _weight(w) is not None]
    tot = sum(w for _, w, _ in rows)
    if not rows or tot <= 0:
        return 0.0, 0.0, 0
    mean = sum(v * w for v, w, _ in rows) / tot
    by = {}
    for i, (v, w, g) in enumerate(rows):
        k = ("__row__", i) if g in (None, "") else _key(g)
        by[k] = by.get(k, 0.0) + w * (v - mean)
    G = len(by)
    if G < 2:
        return mean, float("inf"), G
    se = math.sqrt(G / (G - 1.0) * sum(d * d for d in by.values())) / tot
    # Never tighter than the row-by-row figure: with few games the game-level
    # spread is itself a noisy estimate and can come out too small by luck.
    ne = n_eff([w for _, w, _ in rows])
    if ne > 1:
        se = max(se, math.sqrt(sum(w * (v - mean) ** 2 for v, w, _ in rows) / tot / ne))
    return mean, se, G


def game_gate(gains, ws=None, groups=None, train_groups=None, z=None, min_hold=None, min_train=None,
              need_gain=True, moves=None):
    """Did the candidate really beat the default on the held-out games?

    gains: one per held-out row, the default's squared error minus the candidate's (above zero
    = the candidate did better). moves: the candidate's chance minus the default's on the same
    rows. Passes when the rows span min_hold games, the training slice spanned min_train, and
    (need_gain) the candidate scored better on average AND its moves pointed the right way by z
    game-level standard errors: with miss = result - default, gain = 2 x move x miss - move^2,
    so (gain + move^2) / 2 is move x miss, which averages zero when the moves carry no
    information. Testing that directly needs a quarter of the games that testing the gain
    itself would. Without moves the gain itself has to clear z standard errors.
    need_gain=False is for changes that only pull a chance back toward the books: they need
    the games, not the proof. Returns (ok, info); info["reason"] starts with "need" when it is
    a matter of more games."""
    z = GAME_Z if z is None else z
    # Pulling back toward the books is the safe direction: half the games will do.
    min_hold = (MIN_GAMES_HOLD if need_gain else MIN_GAMES_HOLD // 2) if min_hold is None else min_hold
    min_train = (MIN_GAMES_TRAIN if need_gain else MIN_GAMES_TRAIN // 2) if min_train is None else min_train
    mean, se, G = game_se(gains, ws, groups)
    info = {"games_holdout": G, "gain": round(mean, 6), "gain_se": None if se == float("inf") else round(se, 6)}
    if train_groups is not None:
        gt = n_games(train_groups)
        info["games_train"] = gt
        if gt < min_train:
            return False, {**info, "reason": f"need {min_train} different games in the training slice, have {gt}"}
    if G < min_hold:
        return False, {**info, "reason": f"need {min_hold} different held-out games, have {G}"}
    if need_gain:
        if moves is not None:
            gains, moves = list(gains), list(moves)
            sm, sse, _g = game_se([(g_ + d * d) / 2.0 for g_, d in zip(gains, moves)], ws, groups)
            # no spread at all (every row agrees) is as clear as it gets, not a zero
            zz = (float("inf") if sm > 0 else 0.0) if sse == 0.0 else (0.0 if sse == float("inf") else sm / sse)
            info["z"] = zz if zz == float("inf") else round(zz, 2)
            if not (mean > 0 and zz >= z):
                return False, {**info, "reason": "the held-out gain is inside the game-to-game noise"}
        elif not (mean > 0 and mean >= z * se):
            return False, {**info, "reason": "the held-out gain is inside the game-to-game noise"}
    return True, info


def lean_gate(train, hold, z=None, z_hold=1.0):
    """For a plain Over/Under lean (the shipped or sim chance runs high or low by a few points).

    A lean gains very little Brier even when it is real, so asking the held-out Brier gain to
    clear two standard errors would need thousands of games. The lean is tested directly instead:
    train and hold are (misses, weights, games) with miss = result minus chance. It passes when
    the training lean is z game-level standard errors from zero, the held-out games lean the
    same way by at least z_hold of theirs, and both slices span enough games.
    Returns (ok, info)."""
    z = GAME_Z if z is None else z
    m_tr, se_tr, g_tr = game_se(*train)
    m_ho, se_ho, g_ho = game_se(*hold)
    def zof(m, se):
        if se == float("inf"):
            return 0.0
        if se == 0.0:     # every game leaned the same way by the same amount
            return 0.0 if m == 0 else math.copysign(99.0, m)
        return m / se
    z_tr, z_ho = zof(m_tr, se_tr), zof(m_ho, se_ho)
    info = {"games_train": g_tr, "games_holdout": g_ho, "z": round(z_tr, 2), "z_holdout": round(z_ho, 2)}
    if g_tr < MIN_GAMES_TRAIN or g_ho < MIN_GAMES_HOLD:
        return False, {**info, "reason": f"need {MIN_GAMES_TRAIN} games to learn from and {MIN_GAMES_HOLD} to check, "
                                         f"have {g_tr} and {g_ho}"}
    if abs(z_tr) < z or m_tr * m_ho <= 0 or abs(z_ho) < z_hold:
        return False, {**info, "reason": "no steady lean on the newest games"}
    return True, info


def _wlogloss(sample, fn, ws=None):
    """Weighted log-loss of fn(x) against x's hit (rows end with hit)."""
    sample = list(sample or [])
    ws = list(ws) if ws is not None else [1.0] * len(sample)
    tot = out = 0.0
    for x, w in zip(sample, ws):
        w, y = _weight(w), _outcome(x[-1]) if isinstance(x, (tuple, list)) and x else None
        p = _prob(fn(x)) if w is not None and y is not None else None
        if p is None:
            continue
        p = min(0.995, max(0.005, p))
        out += w * -(y * math.log(p) + (1 - y) * math.log(1 - p))
        tot += w
    return out / tot if tot else 0.0


def _event_groups(rows):
    """Event id per row (None where unknown, so those rows split freely)."""
    return [(r.get("event_id") or None) if isinstance(r, dict) else None for r in rows]



def pick_blend(pairs, prior=0.8, min_n=MIN_BLEND, weights=None, groups=None):
    """Weight on the market in `w * p_market + (1-w) * p_model`.

    pairs are (p_market, p_model, hit) in time order. The weight is chosen on the
    older ~70% and kept only when the newer ~30% beats the prior's Brier by a
    margin without losing log-loss. groups (event id per pair) makes the split
    event-blocked; weights (group_weights) make min_n an n_eff threshold.
    Otherwise None.
    """
    pairs = [x for x in (pairs or []) if isinstance(x, (tuple, list)) and len(x) >= 3]
    prior = _prob(prior)
    prior = 0.8 if prior is None else prior
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_BLEND
    ws_all = list(weights) if weights is not None else [1.0] * len(pairs)
    gs_all = list(groups) if groups is not None else [None] * len(pairs)
    keep = [(_prob(a), _prob(b), _outcome(h), _weight(w), g)
            for (a, b, h), w, g in zip(pairs, ws_all, gs_all)]
    keep = [x for x in keep if None not in x[:4]]
    usable = [x[:3] for x in keep]
    ws = [x[3] for x in keep]
    gs = [x[4] for x in keep]
    tr_i, ho_i = blocked_split(gs)
    n_tr, n_ho = n_eff([ws[i] for i in tr_i]), n_eff([ws[i] for i in ho_i])
    info0 = {"n": round(n_eff(ws)), "n_train": round(n_tr), "n_holdout": round(n_ho),
             "split": "event-blocked" if groups is not None else "row"}
    if n_tr < min_n or n_ho < 25:
        return None, {"adopted": False, **info0,
                      "reason": f"need {min_n} in the training slice"}

    def brier(w, idx):
        return _wbrier([usable[i] for i in idx],
                       lambda x: min(0.99, max(0.01, w * x[0] + (1 - w) * x[1])),
                       [ws[i] for i in idx])

    def logloss(w, idx):
        return _wlogloss([usable[i] for i in idx],
                         lambda x: min(0.99, max(0.01, w * x[0] + (1 - w) * x[1])),
                         [ws[i] for i in idx])

    grid = [i / 10 for i in range(11)]
    best = min(grid, key=lambda w: brier(w, tr_i))
    base, new = brier(prior, ho_i), brier(best, ho_i)
    base_ll, new_ll = logloss(prior, ho_i), logloss(best, ho_i)
    info = {**info0, "w": best, "holdout": new, "prior": base,
            "holdout_logloss": new_ll, "prior_logloss": base_ll}
    mix = lambda w, x: min(0.99, max(0.01, w * x[0] + (1 - w) * x[1]))
    # More weight on the first number (the books, or the number already shipped) is the safe
    # direction and needs the games, not the proof; less weight on it has to clear the bar.
    ok, ginfo = game_gate([(mix(prior, usable[i]) - usable[i][2]) ** 2 - (mix(best, usable[i]) - usable[i][2]) ** 2
                           for i in ho_i], [ws[i] for i in ho_i], [gs[i] for i in ho_i], [gs[i] for i in tr_i],
                          need_gain=best < prior, moves=[mix(best, usable[i]) - mix(prior, usable[i]) for i in ho_i])
    info.update({k: v for k, v in ginfo.items() if k != "reason"})
    if new < base - 0.001 and new_ll <= base_ll + LOGLOSS_GUARD:
        if ok:
            return best, {**info, "adopted": True}
        return None, {**info, "adopted": False, "reason": ginfo["reason"]}
    return None, {**info, "adopted": False,
                  "reason": "held-out Brier did not beat the prior by the adoption margin"}


SHARP_PRIOR_W = 0.5   # anchor = (1-w) x full consensus + w x sharp consensus
SHARP_W = {}          # sport -> learned tilt (fit_sharp_anchor)
LAST_SHARP = {}


# Mirrors core.BOOK_WEIGHT / EXCHANGES for the sharp set (learn cannot import core).
SHARP_BOOKS = {"pinnacle": 3.0, "betonlineag": 1.5, "lowvig": 1.5, "kalshi": 2.0,
               "betopenly": 1.5, "limitless": 1.5, "polymarket": 1.0}
LIGHT_BOOKS = {"underdog": 0.5, "novig": 0.5, "prophetx": 0.5}  # count half, never sharp


def sharp_from_books(book_probs):
    """Weighted sharp-book consensus rebuilt from a saved book_probs dict, or None."""
    if not isinstance(book_probs, dict):
        return None
    num = den = 0.0
    for b, w in SHARP_BOOKS.items():
        p = _prob(book_probs.get(b))
        if p is not None:
            num += p * w
            den += w
    return num / den if den else None


def consensus_from_books(book_probs, min_books=3):
    """Weighted all-book consensus rebuilt from a saved book_probs dict (the
    per-book no-vig chances; _meta_* keys and kalshi helper keys skipped), or
    None with fewer than min_books books. Mirrors core.BOOK_WEIGHT; every
    other book weighs 1. Used to recover market_prob on graded rows that
    saved the books but not the anchor (one Dec 12 build shipped the raw
    model as canonical with no market number)."""
    if not isinstance(book_probs, dict):
        return None
    num = den = 0.0
    n = 0
    for b, v in book_probs.items():
        if not isinstance(b, str) or b.startswith("_meta") or b.startswith("kalshi_"):
            continue
        p = _prob(v)
        if p is None:
            continue
        w = SHARP_BOOKS.get(b, LIGHT_BOOKS.get(b, 1.0))
        num += p * w
        den += w
        n += 0 if b == "underdog" else 1
    return num / den if den and n >= min_books else None


def best_book_prob(book_probs):
    """The highest per-book chance in a saved book_probs dict, or None."""
    if not isinstance(book_probs, dict):
        return None
    vals = [_prob(v) for b, v in book_probs.items()
            if isinstance(b, str) and not b.startswith("_meta") and not b.startswith("kalshi_")]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def sharp_anchor_w(sport):
    """Weight the market anchor puts on the sharp-book consensus for this sport."""
    w = _prob(SHARP_W.get(_key(sport)))
    return SHARP_PRIOR_W if w is None else w


def fit_sharp_anchor(rows, min_n=MIN_BLEND):
    """Pick the sharp tilt per sport on graded board rows that saved both the
    full consensus and the sharp consensus (book_probs _meta_ keys), held out
    like every other blend: chosen on the older 70%, kept only when the newest
    30% beats the prior. Rows oldest first. Returns {sport: w}."""
    by = {}
    for r in rows or []:
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        c, s = _prob(bp.get("_meta_consensus_prob")), _prob(bp.get("_meta_sharp_prob"))
        if c is None and bp.get("_meta_sharp_anchor_w") is None:
            # Rows graded before the sharp tilt existed: market_prob was the
            # pure consensus, and the sharp number can be rebuilt from the
            # per-book probabilities the row saved.
            c = _prob(r.get("market_prob"))
            if s is None:
                s = sharp_from_books(bp)
        res = r.get("result")
        if c is None or s is None or res not in ("win", "loss", "hit") or r.get("side") not in OU_SIDES:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        by.setdefault(_key(r.get("sport")), []).append(((c, s, y), r))
    out, report = {}, {}
    for sport, items in by.items():
        triples = [t for t, _ in items]
        gw = group_weights([r for _, r in items])
        groups = [r.get("event_id") or None for _, r in items]
        # pick_blend's "market" slot is the full consensus; its weight w is the
        # consensus share, so the sharp tilt is 1 - w.
        w, info = pick_blend(triples, prior=1 - SHARP_PRIOR_W, min_n=min_n, weights=gw, groups=groups)
        report[sport] = info
        if w is not None:
            out[sport] = round(1 - w, 2)
    SHARP_W.clear()
    SHARP_W.update(out)
    LAST_SHARP.clear()
    LAST_SHARP.update(report)
    return out


SIM_SHARE = {}        # sport -> share of the shipped chance taken by the full-roster sim
SIM_SHARE_MKT = {}    # (sport, market) -> share, when that market picked its own
SIM_SHARE_MAX = 0.6
LAST_SIM_SHARE = {}


def sim_share(sport, market=None):
    """Share of the shipped chance the full-roster sim gets: the market's own
    learned share when it has one, else the sport's (0 = off)."""
    if market is not None:
        w = _prob(SIM_SHARE_MKT.get((_key(sport), _key(market))))
        if w is not None:
            return w
    w = _prob(SIM_SHARE.get(_key(sport)))
    return 0.0 if w is None else w


def fit_sim_share(rows, min_n=MIN_BLEND):
    """How much of the shipped chance the full-roster sim should take, per
    sport, chosen held-out like every other blend (pick_blend, prior = all
    on the shipped number): on 2,662 NBA props since the Dec 14 sim stamp
    the sim alone scored a 0.2298 Brier on the newest 30% against the
    shipped number's 0.2405 and the books' 0.2411, and a 50/50 mix beat
    the shipped number on both slices. Only rows the current sim priced
    (_meta_cal_bucket) count, and the shipped number is read before any
    earlier sim share (_meta_p_pre_sim_share) so the fit never trains on
    its own output. Rows oldest first. Returns {sport: share}."""
    by, by_mkt = {}, {}
    for r in rows or []:
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        if not bp.get("_meta_cal_bucket"):
            continue
        # The sim's number after its own who's-out correction when one was
        # applied (that is what gets blended), else its raw number.
        s = _prob(bp.get("_meta_sim_adj_prob"))
        if s is None:
            s = _prob(r.get("sim_prob"))
        p = _prob(bp.get("_meta_p_pre_sim_share"))
        if p is None:
            p = _prob(r.get("prob"))
        res = r.get("result")
        if s is None or p is None or res not in ("win", "loss", "hit") or r.get("side") not in OU_SIDES:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        sk = _key(r.get("sport"))
        by.setdefault(sk, []).append(((p, s, y), r))
        by_mkt.setdefault((sk, _key(r.get("market"))), []).append(((p, s, y), r))

    def _pick(items):
        triples = [t for t, _ in items]
        gw = group_weights([r for _, r in items])
        groups = [r.get("event_id") or None for _, r in items]
        w, info = pick_blend(triples, prior=1.0, min_n=min_n, weights=gw, groups=groups)
        share = round(min(SIM_SHARE_MAX, 1 - w), 2) if w is not None else None
        return (share if share else None), info

    out, out_mkt, report = {}, {}, {}
    for sport, items in by.items():
        share, info = _pick(items)
        report[sport] = info
        if share:
            out[sport] = share
    # A market with enough of its own graded rows picks its own share (the
    # sim's edge sits in rebounds and combos, not points): held out the same
    # way, and only when it beats the shipped number on its own rows.
    for (sport, market), items in by_mkt.items():
        share, info = _pick(items)
        report[f"{sport}|{market}"] = info
        if info.get("adopted"):
            out_mkt[(sport, market)] = share or 0.0
        elif info.get("n_train", 0) >= min_n and info.get("n_holdout", 0) >= 25:
            # Enough of its own rows to test and the sim did not help: this
            # market stays on the shipped number instead of inheriting the
            # sport's share. Only thin markets inherit.
            out_mkt[(sport, market)] = 0.0
    SIM_SHARE.clear()
    SIM_SHARE.update(out)
    SIM_SHARE_MKT.clear()
    SIM_SHARE_MKT.update(out_mkt)
    LAST_SIM_SHARE.clear()
    LAST_SIM_SHARE.update(report)
    return out


# ---------- BettingPros share: their pick as one more source, only if it earns it ----------
# BettingPros publishes a chance for each prop (bettingpros.py; saved a few
# times a day by jobs/bp_pull.py). Their API has no history, so nothing could
# be backtested: the share starts at 0 and is chosen exactly like the sim's,
# on older graded props, kept only when the newest ~30% agree (pick_blend,
# prior = all on our number). Their number for a prop is the one stamped when
# we priced it (_meta_bp_prob), else the last one they published before tip.
BP_SHARE = {}        # sport -> share of the shipped chance given to BettingPros
BP_SHARE_MAX = 0.5
LAST_BP_SHARE = {}


def bp_share(sport):
    w = _prob(BP_SHARE.get(_key(sport)))
    return w if w is not None else 0.0


def fit_bp_share(rows, bp_lookup=None, min_n=MIN_BLEND):
    """Learn BP_SHARE per sport from graded rows, oldest first. bp_lookup(row)
    returns BettingPros' Over chance published before that game, or None.
    Our number is read before any earlier BettingPros share
    (_meta_p_pre_bp_share) so the fit never trains on its own output."""
    by = {}
    for r in rows or []:
        side = r.get("side")
        res = r.get("result")
        if side not in OU_SIDES or res not in ("win", "loss", "hit"):
            continue
        meta = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        b = _prob(meta.get("_meta_bp_prob"))
        if b is None and bp_lookup is not None:
            try:
                over = _prob(bp_lookup(r))
            except Exception:
                over = None
            if over is not None:
                b = over if str(side).lower() == "over" else 1 - over
        p = _prob(meta.get("_meta_p_pre_bp_share"))
        if p is None:
            p = _prob(r.get("prob"))
        if b is None or p is None:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        by.setdefault(_key(r.get("sport")), []).append(((p, b, y), r))
    out, report = {}, {}
    for sport, items in by.items():
        triples = [t for t, _ in items]
        w, info = pick_blend(triples, prior=1.0, min_n=min_n,
                             weights=group_weights([r for _, r in items]),
                             groups=[r.get("event_id") or None for _, r in items])
        share = round(min(BP_SHARE_MAX, 1 - w), 2) if w is not None else None
        report[sport] = {**info, "rows": len(items)}
        if share:
            out[sport] = share
    BP_SHARE.clear()
    BP_SHARE.update(out)
    LAST_BP_SHARE.clear()
    LAST_BP_SHARE.update(report)
    return out


# ---------- anchor calibration: the books' own number, corrected ----------
# 45 days of graded NBA props: on points, combos, assists and threes the books
# are over-confident (36% lines hit 39%, 64% lines hit 61%; n~1,700 each);
# on rebounds under-confident (35% lines hit 29%, 65% lines hit 70%; n~400).
# The app anchors to the books, so it inherits both. A logit correction
# logit(p') = a + b*logit(m) per (sport, market), learned held-out, applied
# to the anchor the model is shrunk toward. "Books say" still shows the books.
ANCHOR_CAL = {}          # key "sport|market" or "sport" -> (a, b)
ANCHOR_PRIOR = 20.0      # pseudo-rows of identity prior
ANCHOR_MIN_TRAIN = 150.0 # effective rows (game-weighted) in the training slice
LAST_ANCHOR = {}


def _logit_fit(xs, prior_strength=ANCHOR_PRIOR):
    """Weighted logit fit a + b*logit(p) with an identity prior; xs: (p, y, w)."""
    a, b = 0.0, 1.0
    pts = [(min(0.999, max(0.001, p)), y, w) for p, y, w in xs]
    for _ in range(60):
        ga, gb = prior_strength * a, prior_strength * (b - 1.0)
        haa, hab, hbb = prior_strength, 0.0, prior_strength
        for p, y, w in pts:
            x = math.log(p / (1 - p))
            z = max(-30.0, min(30.0, a + b * x))
            q = 1.0 / (1.0 + math.exp(-z))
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
    return max(-0.7, min(0.7, a)), max(0.5, min(1.8, b))


def _anchor_apply(p, ab):
    a, b = ab
    p = min(0.999, max(0.001, p))
    z = max(-30.0, min(30.0, a + b * math.log(p / (1 - p))))
    return 1.0 / (1.0 + math.exp(-z))


def anchor_cal(p, sport, market=None, side="Over"):
    """The anchor after the learned correction for this sport and market
    (market's own, else the sport's), in Over-space: an Under's chance is
    flipped, corrected and flipped back. p back when nothing is learned."""
    p = _prob(p)
    if p is None:
        return None
    spec = None
    if market is not None:
        spec = ANCHOR_CAL.get(f"{_key(sport)}|{_key(market)}")
    if spec is None:
        spec = ANCHOR_CAL.get(_key(sport))
    if not spec:
        return p
    over = side not in ("Under", "No")
    q = _anchor_apply(p if over else 1 - p, spec)
    return min(0.99, max(0.01, q if over else 1 - q))


def fit_anchor_cal(rows, min_train=ANCHOR_MIN_TRAIN):
    """Learn the anchor correction per (sport, market) and per sport from
    graded rows (market_prob + result, Over/Under sides, oldest first):
    Over-space logit fit on the oldest 70% (event-blocked), kept only when
    the newest 30% beats the raw market's Brier by 0.0005 without losing
    log-loss. A market with enough rows that shows nothing is pinned to
    identity so it does not inherit the sport's. Returns {key: (a, b)}."""
    by = {}
    for r in rows or []:
        m = _prob(r.get("market_prob"))
        res = r.get("result")
        side = r.get("side")
        if m is None or res not in ("win", "loss", "hit") or side not in OU_SIDES:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        over = side in ("Over", "Yes")
        pt = (m if over else 1 - m, y if over else 1 - y)
        sk = _key(r.get("sport"))
        by.setdefault(sk, []).append((pt, r))
        by.setdefault(f"{sk}|{_key(r.get('market'))}", []).append((pt, r))
    out, report = {}, {}
    for key, items in by.items():
        gw = group_weights([r for _, r in items])
        groups = [r.get("event_id") or None for _, r in items]
        pts = [(p, y, w) for (p, y), w in zip([t for t, _ in items], gw)]
        tr_i, ho_i = blocked_split(groups)
        n_tr, n_ho = n_eff([pts[i][2] for i in tr_i]), n_eff([pts[i][2] for i in ho_i])
        info = {"n": len(pts), "n_train": round(n_tr), "n_holdout": round(n_ho)}
        if n_tr < min_train or n_ho < 50:
            report[key] = {**info, "adopted": False, "reason": "need more graded rows"}
            continue
        ab = _logit_fit([pts[i] for i in tr_i])
        hold = [(pts[i][0], pts[i][1]) for i in ho_i]
        hw = [pts[i][2] for i in ho_i]
        base = _wbrier(hold, lambda x: x[0], hw)
        new = _wbrier(hold, lambda x: _anchor_apply(x[0], ab), hw)
        base_ll = _wlogloss(hold, lambda x: x[0], hw)
        new_ll = _wlogloss(hold, lambda x: _anchor_apply(x[0], ab), hw)
        # Paired margin: the mean per-row Brier gain must clear 2 of its own
        # standard errors (weighted, so one game's lines count once) and a
        # floor, like the sim refit. A fixed floor alone adopted noise fits.
        # ...and those standard errors are counted across games, not ladders:
        # one game's props move together (see game_gate).
        ok, ginfo = game_gate([(p - y) ** 2 - (_anchor_apply(p, ab) - y) ** 2 for p, y in hold], hw,
                              [groups[i] for i in ho_i], [groups[i] for i in tr_i],
                              moves=[_anchor_apply(p, ab) - p for p, _y in hold])
        margin = max(0.0005, GAME_Z * (ginfo.get("gain_se") or 0.0))
        info.update({"a": round(ab[0], 4), "b": round(ab[1], 4), "holdout": new, "prior": base,
                     "margin": round(margin, 5), **{k: v for k, v in ginfo.items() if k != "reason"}})
        if ok and new < base - margin and new_ll <= base_ll + LOGLOSS_GUARD:
            out[key] = (round(ab[0], 4), round(ab[1], 4))
            report[key] = {**info, "adopted": True}
        elif not ok and str(ginfo.get("reason", "")).startswith("need"):
            report[key] = {**info, "adopted": False, "reason": ginfo["reason"]}
        else:
            if "|" in key:
                out[key] = (0.0, 1.0)   # tested, nothing there: never inherit the sport's
            report[key] = {**info, "adopted": False,
                           "reason": "held-out Brier did not beat the books by the margin"}
    ANCHOR_CAL.clear()
    ANCHOR_CAL.update(out)
    LAST_ANCHOR.clear()
    LAST_ANCHOR.update(report)
    return {k: v for k, v in out.items() if v != (0.0, 1.0)}


# ---------- which blocking checks earn their place ----------
# Each graded board bet saves its blocking checks' pass/fail
# (_meta_checks). A check is worth blocking on only if bets that pass it
# beat the books by more than bets that fail it. On the one stamped NBA
# night (Dec 17) the opponent-defense check was backwards (passes -2.3 pts
# vs the books, fails +4.2) while last-10 and head-to-head worked; one
# night of correlated props proves nothing, so this is learned across
# nights and held out, never hard-coded.
CHECK_DEMOTE = {}            # sport or "*" -> set of check keys shown but not blocking
CHECK_MIN_N = 80.0           # effective rows per side (pass and fail) in the training slice
CHECK_MIN_HOLD = 40.0        # ...and in the held-out slice
CHECK_MIN_NIGHTS = 3         # distinct nights in the whole sample
CHECK_GAP_PP = 1.0           # pass must trail fail by this many points, both slices
NEVER_DEMOTE = {"staleness", "kalshi", "floor", "agree", "edge_ceiling", "timing", "books", "lean"}
LAST_CHECK_VALUE = {}


def demoted_checks(sport):
    out = set(CHECK_DEMOTE.get("*") or ())
    out |= set(CHECK_DEMOTE.get(_key(sport)) or ())
    return out


def _gap(items):
    """(pass residual - fail residual) in points, weighted, + its SE; None if thin."""
    acc = {"p": [0.0, 0.0, 0.0], "f": [0.0, 0.0, 0.0]}
    for st, resid, w in items:
        a = acc[st]
        a[0] += w
        a[1] += w * resid
        a[2] += w * resid * resid
    if acc["p"][0] <= 0 or acc["f"][0] <= 0:
        return None, None, 0.0, 0.0
    mp, mf = acc["p"][1] / acc["p"][0], acc["f"][1] / acc["f"][0]
    vp = max(1e-9, acc["p"][2] / acc["p"][0] - mp * mp)
    vf = max(1e-9, acc["f"][2] / acc["f"][0] - mf * mf)
    se = math.sqrt(vp / acc["p"][0] + vf / acc["f"][0])
    return (mp - mf) * 100, se * 100, acc["p"][0], acc["f"][0]


def fit_check_value(rows):
    """Demote a blocking check when bets that passed it did no better
    against the books than bets that failed it: the pass-minus-fail
    residual (result - books) must be below -CHECK_GAP_PP in the older 70%
    AND the newest 30% (event-blocked, game-weighted so one game's props
    count once), the held-out gap 2 SE below zero, enough rows on both
    sides of both slices, across CHECK_MIN_NIGHTS nights. Per sport and
    pooled. Rows oldest first, each with book_probs._meta_checks
    {key: "p" | "f"}, market_prob and a result. Returns {scope: set}."""
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")
            and _prob(r.get("market_prob")) is not None
            and isinstance((r.get("book_probs") or {}).get("_meta_checks"), dict)]
    out, report = {}, {}
    scopes = {"*": rows}
    for r in rows:
        scopes.setdefault(_key(r.get("sport")), []).append(r)
    for scope, rs in scopes.items():
        nights = {_night(r.get("commence_time")) for r in rs} - {""}
        gw = group_weights(rs)
        tr_i, ho_i = blocked_split([r.get("event_id") or None for r in rs])
        keys = set()
        for r in rs:
            keys |= set(r["book_probs"]["_meta_checks"])
        rep, demote = {}, set()
        for k in sorted(keys - NEVER_DEMOTE):
            def items(idx):
                out_ = []
                for i in idx:
                    st = rs[i]["book_probs"]["_meta_checks"].get(k)
                    if st in ("p", "f"):
                        y = 1.0 if rs[i]["result"] in ("win", "hit") else 0.0
                        out_.append((st, y - _prob(rs[i]["market_prob"]), gw[i]))
                return out_
            g_tr, _se_tr, ptr, ftr = _gap(items(tr_i))
            g_ho, se_ho, pho, fho = _gap(items(ho_i))
            info = {"gap_train": round(g_tr, 2) if g_tr is not None else None,
                    "gap_holdout": round(g_ho, 2) if g_ho is not None else None,
                    "se_holdout": round(se_ho, 2) if se_ho is not None else None,
                    "n_pass": round(ptr + pho), "n_fail": round(ftr + fho), "nights": len(nights)}
            ok = (g_tr is not None and g_ho is not None
                  and min(ptr, ftr) >= CHECK_MIN_N and min(pho, fho) >= CHECK_MIN_HOLD
                  and len(nights) >= CHECK_MIN_NIGHTS
                  and g_tr <= -CHECK_GAP_PP and g_ho <= -CHECK_GAP_PP and g_ho + 2 * se_ho < 0)
            info["demoted"] = ok
            if ok:
                demote.add(k)
            rep[k] = info
        report[scope] = rep
        if demote:
            out[scope] = demote
    CHECK_DEMOTE.clear()
    CHECK_DEMOTE.update(out)
    LAST_CHECK_VALUE.clear()
    LAST_CHECK_VALUE.update(report)
    return out


# ---------- the lowest-loss rule ----------
# Which bets lose least often without losing money at their price? Searched
# on the older 70% of graded nights, judged on the newest 30%. On the first
# six graded nights the in-sample winners (26-30% losses, +8% to +17% ROI)
# fell to a handful of bets or a loss on the newest two; the steadiest
# (70%+ chance, last-10 check 60%+) lost 29% then 32% at about break-even.
# So the rule is only surfaced on the board once the newest nights confirm it.
SAFE_GRID = {"minp": (0.55, 0.6, 0.65, 0.7, 0.75), "lean": (None, 0.0, 0.02, 0.04),
             "agree": (False, True), "minprice": (-1000, -250, -180), "l10": (None, 0.5, 0.6)}
SAFE_MIN_TRAIN = 60       # bets the rule must pick in the training nights
SAFE_MIN_HOLD = 30        # ...and in the held-out nights
SAFE_RULE = {}            # the adopted rule, or {} (nothing surfaced)
LAST_SAFE = {}


def _safe_ok(rule, f):
    """Does a bet with features f (p, m, mdl, sim, price, l10, be) pass the rule?"""
    if f.get("p") is None or f.get("price") is None or f["p"] < rule["minp"]:
        return False
    if f["price"] < rule["minprice"]:
        return False
    if rule.get("lean") is not None and (f.get("m") is None or f["p"] - f["m"] < rule["lean"]):
        return False
    if rule.get("agree"):
        be = f.get("be")
        if be is None or f.get("mdl") is None or f.get("sim") is None or f["mdl"] < be or f["sim"] < be:
            return False
    if rule.get("l10") is not None and (f.get("l10") is None or f["l10"] < rule["l10"]):
        return False
    return True


def safe_features_graded(r):
    """Rule features from a graded outcome row (fractions as stored)."""
    price = _finite(r.get("price"))
    if price is None or price == 0 or abs(price) < 100:
        return None
    dec = price / 100.0 if price > 0 else 100.0 / -price
    mc = r.get("model_checks") if isinstance(r.get("model_checks"), dict) else {}
    return {"p": _prob(r.get("prob")), "m": _prob(r.get("market_prob")), "mdl": _prob(r.get("model_prob")),
            "sim": _prob(r.get("sim_prob")), "price": price, "be": 1 / (1 + dec), "dec": dec,
            "l10": _prob(mc.get("l10"))}


def safe_rule_ok(features):
    """True when tonight's bet passes the adopted lowest-loss rule."""
    return bool(SAFE_RULE) and features is not None and _safe_ok(SAFE_RULE, features)


def fit_safest(rows):
    """Search SAFE_GRID for the rule with the fewest losses whose bets did not
    lose money on the older 70% of nights (by date, so no night is split),
    then judge it on the newest 30%: adopted only if it still picks
    SAFE_MIN_HOLD bets there and their ROI at their own prices is >= 0.
    Rows: graded Over/Under props, oldest first. Returns the rule or {}."""
    xs = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss") or r.get("side") not in OU_SIDES:
            continue
        f = safe_features_graded(r)
        if f is None or f["p"] is None:
            continue
        xs.append((_night(r.get("commence_time")), f, 1 if r["result"] == "win" else 0))
    nights = sorted({d for d, _, _ in xs if d})
    report = {"nights": len(nights), "rows": len(xs)}
    if len(nights) < 4:
        LAST_SAFE.clear(); LAST_SAFE.update({**report, "reason": "need 4+ graded nights"})
        SAFE_RULE.clear()
        return {}
    cut = nights[int(len(nights) * 0.7)]
    tr = [(f, y) for d, f, y in xs if d < cut]
    ho = [(f, y) for d, f, y in xs if d >= cut]

    def score(hits):
        n = len(hits)
        if not n:
            return 0, None, None
        loss = 1 - sum(y for _, y in hits) / n
        roi = sum((f["dec"] if y else -1.0) for f, y in hits) / n
        return n, loss, roi
    keys = list(SAFE_GRID)

    def rules(sample, rule, depth=0):
        """Every rule in the grid with the bets it picks. Each setting only ever
        removes bets, so a rule starts from what the settings before it kept
        instead of from the whole history."""
        if depth == len(keys):
            yield rule, sample
            return
        for v in SAFE_GRID[keys[depth]]:
            nxt = {**rule, keys[depth]: v}
            # None / False: this setting is off, nothing to remove
            kept = sample if v is None or v is False else [x for x in sample if _safe_ok(nxt, x[0])]
            yield from rules(kept, nxt, depth + 1)
    best = None
    for rule, hits in rules(tr, {"minp": 0.0, "lean": None, "agree": False, "minprice": -math.inf, "l10": None}):
        n, loss, roi = score(hits)
        if n < SAFE_MIN_TRAIN or roi < 0:
            continue
        if best is None or (loss, -roi) < (best[1], -best[2]):
            best = (rule, loss, roi, n)
    if best is None:
        LAST_SAFE.clear(); LAST_SAFE.update({**report, "reason": "no rule broke even on the older nights"})
        SAFE_RULE.clear()
        return {}
    rule, loss, roi, n = best
    n2, loss2, roi2 = score([(f, y) for f, y in ho if _safe_ok(rule, f)])
    report.update({"rule": rule, "train": {"n": n, "loss": round(loss, 4), "roi": round(roi, 4)},
                   "holdout": {"n": n2, "loss": round(loss2, 4) if loss2 is not None else None,
                               "roi": round(roi2, 4) if roi2 is not None else None}})
    ok = n2 >= SAFE_MIN_HOLD and roi2 is not None and roi2 >= 0
    report["adopted"] = ok
    if not ok:
        report["reason"] = ("too few bets on the newest nights" if n2 < SAFE_MIN_HOLD
                            else "lost money on the newest nights")
    SAFE_RULE.clear()
    if ok:
        SAFE_RULE.update(rule)
    LAST_SAFE.clear(); LAST_SAFE.update(report)
    return dict(SAFE_RULE)


def safe_rule_text(rule=None):
    rule = rule or SAFE_RULE or LAST_SAFE.get("rule") or {}
    if not rule:
        return ""
    bits = [f"{rule['minp']:.0%}+ chance"]
    if rule.get("lean") is not None:
        bits.append(f"{rule['lean'] * 100:+.0f} pts or more over the books")
    if rule.get("agree"):
        bits.append("model and sim both clear the price")
    if rule.get("minprice", -1000) > -1000:
        bits.append(f"no worse than {rule['minprice']}")
    if rule.get("l10") is not None:
        bits.append(f"last-10 check {rule['l10']:.0%}+")
    return ", ".join(bits)


MOVE_LAMBDA = {}      # sport -> share of a line move (open -> board) added to the chance
MOVE_CAP_PP = 3.0     # most a move can add, in points
LAST_MOVE = {}


def move_lambda(sport):
    w = _finite(MOVE_LAMBDA.get(_key(sport)))
    return 0.0 if w is None or w < 0 else min(1.0, w)


def move_adjust(p, move_pp, sport):
    """p plus the learned share of the move toward this side, capped at
    MOVE_CAP_PP points; p back when there is no move or no learned share."""
    p, mv = _prob(p), _finite(move_pp)
    if p is None:
        return None
    lam = move_lambda(sport)
    if mv is None or not lam:
        return p
    adj = max(-MOVE_CAP_PP, min(MOVE_CAP_PP, lam * mv)) / 100.0
    return min(0.99, max(0.01, p + adj))


def fit_move_edge(rows, min_n=MIN_BLEND):
    """How much of a line move (the no-vig chance since the opener, points,
    signed toward this side) the market has left on the table, per sport,
    chosen held-out against the market itself. On 30 days of graded NBA
    props a 3+ point move toward a side saw that side hit 53.9% against a
    50.3% market (n=245 each way): the books under-react to their own
    moves. Candidates lambda 0..1; prior 0 (no adjustment); adopted only
    when the newest 30% beats the market by the usual Brier margin without
    losing log-loss. Rows oldest first. Returns {sport: lambda}."""
    by = {}
    for r in rows or []:
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        mv = _finite(bp.get("_meta_move_pp"))
        m = _prob(r.get("market_prob"))
        res = r.get("result")
        if mv is None or m is None or res not in ("win", "loss", "hit") or r.get("side") not in OU_SIDES:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        by.setdefault(_key(r.get("sport")), []).append(((m, mv, y), r))
    out, report = {}, {}
    grid = [i / 10 for i in range(11)]
    for sport, items in by.items():
        gw = group_weights([r for _, r in items])
        groups = [r.get("event_id") or None for _, r in items]
        keep = [(t, w, g) for t, w, g in zip([t for t, _ in items], gw, groups)]
        tr_i, ho_i = blocked_split([k[2] for k in keep])
        ws = [k[1] for k in keep]
        n_tr, n_ho = n_eff([ws[i] for i in tr_i]), n_eff([ws[i] for i in ho_i])
        moved = sum(1 for k in keep if k[0][1])
        info = {"n": round(n_eff(ws)), "moved": moved, "n_train": round(n_tr), "n_holdout": round(n_ho)}
        if n_tr < min_n or n_ho < 25 or moved < 40:
            report[sport] = {**info, "adopted": False, "reason": "need more moved lines"}
            continue

        def brier(lam, idx):
            return _wbrier([keep[i][0] for i in idx],
                           lambda x: min(0.99, max(0.01, x[0] + max(-MOVE_CAP_PP, min(MOVE_CAP_PP, lam * x[1])) / 100.0)),
                           [ws[i] for i in idx])

        def logloss(lam, idx):
            return _wlogloss([keep[i][0] for i in idx],
                             lambda x: min(0.99, max(0.01, x[0] + max(-MOVE_CAP_PP, min(MOVE_CAP_PP, lam * x[1])) / 100.0)),
                             [ws[i] for i in idx])
        best = min(grid, key=lambda lam: brier(lam, tr_i))
        base, new = brier(0.0, ho_i), brier(best, ho_i)
        base_ll, new_ll = logloss(0.0, ho_i), logloss(best, ho_i)
        info.update({"lambda": best, "holdout": new, "prior": base})
        shift = lambda lam, x: min(0.99, max(0.01, x[0] + max(-MOVE_CAP_PP, min(MOVE_CAP_PP, lam * x[1])) / 100.0))
        ok, ginfo = game_gate([(keep[i][0][0] - keep[i][0][2]) ** 2 - (shift(best, keep[i][0]) - keep[i][0][2]) ** 2
                               for i in ho_i], [ws[i] for i in ho_i], [keep[i][2] for i in ho_i],
                              [keep[i][2] for i in tr_i], moves=[shift(best, keep[i][0]) - keep[i][0][0] for i in ho_i])
        info.update({k: v for k, v in ginfo.items() if k != "reason"})
        if best > 0 and new < base - 0.0003 and new_ll <= base_ll + LOGLOSS_GUARD and ok:
            out[sport] = best
            report[sport] = {**info, "adopted": True}
        elif best > 0 and new < base - 0.0003 and not ok:
            report[sport] = {**info, "adopted": False, "reason": ginfo["reason"]}
        else:
            report[sport] = {**info, "adopted": False,
                             "reason": "held-out Brier did not beat the market by the margin"}
    MOVE_LAMBDA.clear()
    MOVE_LAMBDA.update(out)
    LAST_MOVE.clear()
    LAST_MOVE.update(report)
    return out


STACK_PRIOR_OFF = {"luck", "rest", "pace"}
STACK_MEMBER_MIN = 1000      # effective (game-weighted) bets a check needs before its slope can switch it
LAST_STACK = {}


def fit_stack_members(rows, prior_off=STACK_PRIOR_OFF, min_n=STACK_MEMBER_MIN):
    """Which context checks stay in the projection stack. For every saved check
    probability, the least-squares slope of (result - books) on (check - books)
    with a 95% CI over graded prop rows. A check comes OUT when its CI sits
    below zero and goes back IN when its CI sits above zero; otherwise the
    prior holds. Returns the off-set (also written to model.STACK_OFF)."""
    xs = {}   # (sport or "*", key) -> [(check - books, result - books, weight)]
    rows = [r for r in rows or [] if isinstance(r, dict)]
    # One (game, market, player) counts once however many alt lines/sides
    # the board saved for it: counted row by row, a ladder of alt lines
    # could reach the minimum and switch a projection check on or off on
    # what is really a handful of games.
    for r, gw in zip(rows, group_weights(rows)):
        m = _prob(r.get("market_prob"))
        res = r.get("result")
        mc = r.get("model_checks") if isinstance(r.get("model_checks"), dict) else None
        if m is None or res not in ("win", "loss", "hit") or not mc or r.get("side") not in OU_SIDES:
            continue
        mk = str(r.get("market") or "")
        if mk in ("Spread", "Game Total", "Moneyline", "Team Total") or mk[:2] in ("1H", "1Q", "1P"):
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        sport = _key(r.get("sport"))
        for k, v in mc.items():
            p = _prob(v)
            if p is None:
                continue
            xs.setdefault(("*", _key(k)), []).append((p - m, y - m, gw))
            if sport:
                xs.setdefault((sport, _key(k)), []).append((p - m, y - m, gw))

    def _decide(scope):
        off = set(prior_off)
        rep = {}
        for (sc, k), pairs in xs.items():
            if sc != scope:
                continue
            n = n_eff([w for _a, _c, w in pairs])
            sxx = sum(w * a * a for a, _c, w in pairs)
            if n < min_n or sxx <= 0:
                rep[k] = {"n": round(n), "rows": len(pairs), "slope": None}
                continue
            b = sum(w * a * c for a, c, w in pairs) / sxx
            se = math.sqrt(sum(w * (c - b * a) ** 2 for a, c, w in pairs)
                           / max(n - 1, 1) / sxx)
            lo, hi = b - 1.96 * se, b + 1.96 * se
            rep[k] = {"n": round(n), "rows": len(pairs), "slope": round(b, 3), "ci95": [round(lo, 3), round(hi, 3)]}
            if hi < 0:
                off.add(k)
                rep[k]["off"] = True
            elif lo > 0 and k in off:
                off.discard(k)
                rep[k]["back_on"] = True
        return off, rep

    off, report = _decide("*")
    by_sport = {}
    sport_reports = {}
    for sc in sorted({s for s, _k in xs if s != "*"}):
        o, rep = _decide(sc)
        # A sport gets its own set only when it decided something itself.
        if any(v.get("off") or v.get("back_on") for v in rep.values()):
            by_sport[sc] = o
        sport_reports[sc] = rep
    try:
        import model as _model
        keys = set(_model.STACK_KEYS)
        off &= keys
        _model.STACK_OFF.clear()
        _model.STACK_OFF.update(off)
        _model.STACK_OFF_BY_SPORT.clear()
        _model.STACK_OFF_BY_SPORT.update({sc: (o & keys) for sc, o in by_sport.items()})
    except Exception:
        pass
    LAST_STACK.clear()
    LAST_STACK.update({"*": report, **sport_reports})
    return off


def pick_blend_close(rows, prior=0.8, min_n=60, weights=None, groups=None):
    """Like pick_blend, but scored against the closing line instead of win/loss.

    rows are (p_market, p_model, hit, p_close) in time order; p_close is the last fair price
    before the game. The close is far less noisy than one result, so a weight shows up after
    dozens of bets instead of hundreds. The chosen weight must beat the prior against the close
    on the held-out slice by a margin AND be no worse than the prior on the actual results
    there. groups (event id per row) makes the split event-blocked; weights make min_n an
    n_eff threshold. Returns (weight on the market or None, report).
    """
    rows = [x for x in (rows or []) if isinstance(x, (tuple, list)) and len(x) >= 4]
    prior = _prob(prior)
    prior = 0.8 if prior is None else prior
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else 60
    ws_all = list(weights) if weights is not None else [1.0] * len(rows)
    gs_all = list(groups) if groups is not None else [None] * len(rows)
    keep = [((_prob(m), _prob(s), _outcome(h), _prob(c)), _weight(w), g)
            for (m, s, h, c), w, g in zip(rows, ws_all, gs_all)]
    keep = [x for x in keep if None not in x[0] and x[1] is not None]
    usable, ws = [x for x, _, _ in keep], [w for _, w, _ in keep]
    gs = [g for _, _, g in keep]
    tr_i, ho_i = blocked_split(gs)
    n_tr, n_ho = n_eff([ws[i] for i in tr_i]), n_eff([ws[i] for i in ho_i])
    info0 = {"n": round(n_eff(ws)), "n_train": round(n_tr), "n_holdout": round(n_ho),
             "target": "close",
             "split": "event-blocked" if groups is not None else "row"}
    if n_tr < min_n or n_ho < 25:
        return None, {"adopted": False, **info0,
                      "reason": f"need {min_n} with a closing line in the training slice"}

    def brier(w, idx, k):
        sw = [ws[i] for i in idx]
        tot = sum(sw)
        return sum(c * (min(0.99, max(0.01, w * usable[i][0] + (1 - w) * usable[i][1]))
                        - usable[i][k]) ** 2 for i, c in zip(idx, sw)) / tot

    grid = [i / 10 for i in range(11)]
    best = min(grid, key=lambda w: brier(w, tr_i, 3))
    base_c, new_c = brier(prior, ho_i, 3), brier(best, ho_i, 3)
    base_y, new_y = brier(prior, ho_i, 2), brier(best, ho_i, 2)
    info = {**info0, "w": best, "holdout": new_c, "prior": base_c,
            "holdout_results": new_y, "prior_results": base_y}
    mix = lambda w, x: min(0.99, max(0.01, w * x[0] + (1 - w) * x[1]))
    ok, ginfo = game_gate([(mix(prior, usable[i]) - usable[i][3]) ** 2 - (mix(best, usable[i]) - usable[i][3]) ** 2
                           for i in ho_i], [ws[i] for i in ho_i], [gs[i] for i in ho_i], [gs[i] for i in tr_i],
                          need_gain=best < prior, moves=[mix(best, usable[i]) - mix(prior, usable[i]) for i in ho_i])
    info.update({k: v for k, v in ginfo.items() if k != "reason"})
    if new_c < base_c - 0.0002 and new_y <= base_y + 0.002:
        if ok:
            return best, {**info, "adopted": True}
        return None, {**info, "adopted": False, "reason": ginfo["reason"]}
    return None, {**info, "adopted": False,
                  "reason": "held-out slice did not beat the prior on the close without losing on results"}


# ---------- same-game correlation ----------
def _ncdf(x):
    """Standard normal CDF for numpy arrays (Abramowitz-Stegun 7.1.26, error under 2e-7)."""
    import numpy as np
    z = np.abs(x) / math.sqrt(2)
    t = 1 / (1 + 0.3275911 * z)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
             + 0.254829592) * t * np.exp(-z * z)
    return 0.5 * (1 + np.sign(x) * y)


def bvn_cdf(c1, c2, rho):
    """P(Z1 < c1, Z2 < c2) for standard normals with correlation rho (arrays welcome)."""
    import numpy as np
    c1, c2, rho = np.broadcast_arrays(np.asarray(c1, float), np.asarray(c2, float),
                                      np.clip(np.asarray(rho, float), -0.999, 0.999))
    t, wts = np.polynomial.legendre.leggauss(48)
    lo = -8.0
    half = (c1 - lo) / 2
    x = half[..., None] * t + (c1 + lo)[..., None] / 2          # nodes on [lo, c1]
    inner = _ncdf((c2[..., None] - rho[..., None] * x) / np.sqrt(1 - rho[..., None] ** 2))
    dens = np.exp(-x * x / 2) / math.sqrt(2 * math.pi)
    return np.clip((dens * inner * wts).sum(-1) * half, 0.0, 1.0)


CORR_GRID = [0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5]
MIN_CORR_PAIRS = 300


def fit_corr_scale(pairs, min_n=MIN_CORR_PAIRS, weights=None, groups=None):
    """Rescale one kind of same-game correlation from graded pairs.

    pairs are (p1, p2, rho, both_hit) in time order: each leg's chance, the starting
    correlation, and whether both legs won. The scale is chosen on the older ~70% by
    weighted log-likelihood of 'both won' and kept only when the newer ~30% beats a
    scale of 1 by a log-loss margin. groups (event id per pair) makes the split
    event-blocked -- pairs from one game share legs and outcomes, so they must not
    straddle the cut -- and weights (one game counts once) make min_n an n_eff
    threshold in game units; core passes both with a game-unit min_n.
    Returns (scale or None, report).
    """
    import numpy as np
    from statistics import NormalDist
    pairs = [x for x in (pairs or []) if isinstance(x, (tuple, list)) and len(x) >= 4]
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_CORR_PAIRS
    ws_all = list(weights) if weights is not None else [1.0] * len(pairs)
    gs_all = list(groups) if groups is not None else [None] * len(pairs)
    keep = []
    for (a, b, r, y), w, g in zip(pairs, ws_all, gs_all):
        a, b, r, y, w = _prob(a), _prob(b), _finite(r), _outcome(y), _weight(w)
        if None not in (a, b, r, y, w):
            keep.append(((a, b, max(-0.95, min(0.95, r)), y), w, g))
    usable, ws = [x for x, _, _ in keep], [w for _, w, _ in keep]
    tr_i, ho_i = blocked_split([g for _, _, g in keep])
    n_tr, n_ho = n_eff([ws[i] for i in tr_i]), n_eff([ws[i] for i in ho_i])
    info0 = {"n": round(n_eff(ws)), "pairs": len(usable),
             "n_train": round(n_tr), "n_holdout": round(n_ho),
             "split": "event-blocked" if groups is not None else "row"}
    if n_tr < min_n or n_ho < max(25, min_n // 3):
        return None, {"adopted": False, **info0, "reason": f"need {min_n} graded pairs"}
    inv = NormalDist().inv_cdf
    arr = np.array([(inv(min(max(a, 0.01), 0.99)), inv(min(max(b, 0.01), 0.99)), r, y)
                    for a, b, r, y in usable])
    warr = np.array(ws, float)

    def ll(scale, idx):
        sl, sw = arr[idx], warr[idx]
        p = np.clip(bvn_cdf(sl[:, 0], sl[:, 1], np.clip(sl[:, 2] * scale, -0.95, 0.95)), 1e-4, 1 - 1e-4)
        y = sl[:, 3]
        return float((sw * (y * np.log(p) + (1 - y) * np.log(1 - p))).sum() / sw.sum())

    best = max(CORR_GRID, key=lambda sc: ll(sc, tr_i))
    base, new = ll(1.0, ho_i), ll(best, ho_i)
    info = {**info0, "scale": best, "holdout": new, "prior": base}
    if best != 1.0 and new > base + ADOPT_MARGIN_LOGLOSS:
        return best, {**info, "adopted": True}
    return None, {**info, "adopted": False, "reason": "held-out pairs did not beat the starting guess"}


# ---------- line movement ----------
MOMENTUM_MAX = 0.5   # never assume more than half of a move continues
MIN_MOMENTUM = 150


def fit_momentum(samples, min_n=MIN_MOMENTUM, weights=None, groups=None, shrink_k=200):
    """How much of an early line move keeps going before the game.

    samples are (earlier move, later move) in fair-probability points, in time order: the
    move from the first look to a middle look, and the move from that middle look to the
    close. lambda = weighted least squares through zero on the older ~70%, shrunk toward 0
    with the effective sample size, clipped to [0, MOMENTUM_MAX], and kept only when it
    cuts the weighted error on the newer ~30% by a margin. groups (event id per line)
    makes the split event-blocked -- every line in a game moves on the same news -- and
    weights (one game counts once) make min_n an n_eff threshold in game units; core
    passes both with a game-unit min_n/shrink_k. Returns (lambda or None, report).
    """
    samples = [x for x in (samples or []) if isinstance(x, (tuple, list)) and len(x) >= 2]
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_MOMENTUM
    shrink_k = _finite(shrink_k)
    shrink_k = max(0.0, shrink_k) if shrink_k is not None else 200.0
    ws_all = list(weights) if weights is not None else [1.0] * len(samples)
    gs_all = list(groups) if groups is not None else [None] * len(samples)
    keep = []
    for (x, y), w, g in zip(samples, ws_all, gs_all):
        x, y, w = _finite(x), _finite(y), _weight(w)
        # Moves are probability points: |move| > 1 is corrupt, not signal.
        if None not in (x, y, w) and abs(x) <= 1 and abs(y) <= 1:
            keep.append(((x, y), w, g))
    usable, ws = [x for x, _, _ in keep], [w for _, w, _ in keep]
    tr_i, ho_i = blocked_split([g for _, _, g in keep])
    n_tr, n_ho = n_eff([ws[i] for i in tr_i]), n_eff([ws[i] for i in ho_i])
    info0 = {"n": round(n_eff(ws)), "lines": len(usable),
             "n_train": round(n_tr), "n_holdout": round(n_ho),
             "split": "event-blocked" if groups is not None else "row"}
    if n_tr < min_n or n_ho < max(20, min_n // 3):
        return None, {"adopted": False, **info0,
                      "reason": f"need {min_n} lines with 3+ looks"}
    sxx = sum(ws[i] * usable[i][0] ** 2 for i in tr_i)
    if sxx <= 0:
        return None, {"adopted": False, **info0, "reason": "no early moves to learn from"}
    lam = sum(ws[i] * usable[i][0] * usable[i][1] for i in tr_i) / sxx
    lam *= n_tr / (n_tr + shrink_k)
    lam = min(MOMENTUM_MAX, max(0.0, lam))
    w_ho = sum(ws[i] for i in ho_i)
    base = sum(ws[i] * usable[i][1] ** 2 for i in ho_i) / w_ho
    new = sum(ws[i] * (usable[i][1] - lam * usable[i][0]) ** 2 for i in ho_i) / w_ho
    info = {**info0, "lambda": round(lam, 3), "holdout": new, "prior": base}
    if lam > 0 and new < base * 0.995:
        return lam, {**info, "adopted": True}
    return None, {**info, "adopted": False, "reason": "held-out lines did not move the way early moves pointed"}


MIN_BOOK_N = 150   # shared bets a book needs before its weight can move off 1
BOOK_SHRINK = 300  # pulls a book's score toward 0 (no better or worse than the others)


def _book_probs(row):
    out = {}
    bp = row.get("book_probs") if isinstance(row, dict) else None
    for b, q in (bp.items() if isinstance(bp, dict) else []):
        if str(b).startswith(("kalshi", "_")):
            continue
        q = _prob(q)
        if q is not None and 0 < q < 1:
            out[_key(b)] = q
    return out


def _book_scores(rows, weights=None):
    """Paired score per book: its Brier minus the Brier of the other books on the same bet.

    Below 0 means the book was closer than the rest. Only bets priced by 3+ books count,
    so every book is judged against the same games as the others, not against easier ones.
    weights (group_weights): alt lines of one player/market in one game share a weight of
    1, and the returned n is that book's n_eff, not its raw row count.
    """
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    ws = list(weights) if weights is not None else [1.0] * len(rows)
    diffs = defaultdict(list)
    for r, gw in zip(rows, ws):
        gw = _weight(gw)
        if gw is None or r.get("result") not in ("win", "loss", "hit"):
            continue
        y = 1.0 if r.get("result") in ("win", "hit") else 0.0
        bp = _book_probs(r)
        if len(bp) < 3:
            continue
        total = sum(bp.values())
        for b, q in bp.items():
            rest = (total - q) / (len(bp) - 1)
            diffs[b].append(((q - y) ** 2 - (rest - y) ** 2, gw))
    out = {}
    for b, v in diffs.items():
        tw = sum(gw for _, gw in v)
        out[b] = (sum(d * gw for d, gw in v) / tw if tw else 0.0,
                  n_eff([gw for _, gw in v]))
    return out


def _weights_from(scores, base=0.24):
    base = _finite(base)
    base = base if base is not None and base > 0 else 0.24
    w = {}
    for b, dn in (scores.items() if isinstance(scores, dict) else []):
        if not isinstance(dn, (tuple, list)) or len(dn) < 2:
            continue
        d, n = _finite(dn[0]), _finite(dn[1])
        if d is None or n is None or n < MIN_BOOK_N:
            continue
        d *= n / (n + BOOK_SHRINK)
        w[b] = round(min(2.0, max(0.5, 1 - 20 * d / base)), 3)
    return w


def _consensus_scores(rows, weights, row_weights=None):
    """(weighted Brier, weighted log-loss) of the book consensus, or (None, None)."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    weights = weights if isinstance(weights, dict) else {}
    ws = list(row_weights) if row_weights is not None else [1.0] * len(rows)
    err = ll = tot = 0.0
    for r, gw in zip(rows, ws):
        gw = _weight(gw)
        if gw is None or r.get("result") not in ("win", "loss", "hit"):
            continue
        bp = _book_probs(r)
        if len(bp) < 2:
            continue
        y = 1.0 if r.get("result") in ("win", "hit") else 0.0
        bw = {b: (_weight(weights.get(b, 1.0)) or 1.0) for b in bp}
        tw = sum(bw.values())
        p = min(0.995, max(0.005, sum(bw[b] * q for b, q in bp.items()) / tw))
        err += gw * (p - y) ** 2
        ll += gw * -(y * math.log(p) + (1 - y) * math.log(1 - p))
        tot += gw
    return (err / tot, ll / tot) if tot else (None, None)



def book_weights(rows):
    """Learned weight per book from graded bets in time order (oldest first).

    Weights come from paired scores on the older ~70% and are kept only when the
    weighted consensus beats equal weights on the newer ~30% by a Brier margin
    without losing log-loss. The split is event-blocked and every count is n_eff
    under group_weights (one player/market/game counts once, alt lines or not),
    so a board full of alternate lines cannot manufacture a sample.
    """
    rows = [r for r in (rows or []) if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")]
    gw = group_weights(rows)
    tr_i, ho_i = blocked_split(_event_groups(rows))
    train = [rows[i] for i in tr_i]
    hold = [rows[i] for i in ho_i]
    w = _weights_from(_book_scores(train, [gw[i] for i in tr_i]))
    n_ho = n_eff([gw[i] for i in ho_i])
    info0 = {"n": round(n_eff(gw)), "rows": len(rows),
             "n_train": round(n_eff([gw[i] for i in tr_i])),
             "n_holdout": round(n_ho), "split": "event-blocked"}
    if len(w) < 3 or n_ho < 100:
        return {}, {"adopted": False, **info0,
                    "reason": f"need {MIN_BOOK_N} shared bets for 3 books"}
    g_tr, g_ho = n_games(_event_groups(train)), n_games(_event_groups(hold))
    info0.update(games_train=g_tr, games_holdout=g_ho)
    if g_tr < MIN_GAMES_TRAIN or g_ho < MIN_GAMES_HOLD:
        return {}, {"adopted": False, **info0,
                    "reason": f"need {MIN_GAMES_TRAIN} games to learn from and {MIN_GAMES_HOLD} to check, "
                              f"have {g_tr} and {g_ho}"}
    base, base_ll = _consensus_scores(hold, {}, [gw[i] for i in ho_i])
    new, new_ll = _consensus_scores(hold, w, [gw[i] for i in ho_i])
    info = {**info0, "holdout": new, "equal": base,
            "holdout_logloss": new_ll, "equal_logloss": base_ll}
    if base is None or new is None or new >= base - ADOPT_MARGIN_BRIER \
            or new_ll > base_ll + LOGLOSS_GUARD:
        return {}, {"adopted": False, **info,
                    "reason": "held-out bets did not improve by the adoption margin"}
    return w, {"adopted": True, **info}


def blend_line():
    """One line for the sidebar. The 0.8 prior stays until a held-out slice beats it."""
    b = LAST_BLEND
    if not b.get("ran"):
        return ("Game script leans 0.80 on the books' spread and total (Pinnacle and the exchanges first). "
                "A learned weight switches on by itself once a sport and market has 80 graded bets and a "
                "held-out slice beats that 0.80.")
    bits = []
    for sport, market, w, n in b.get("adopted") or []:
        bits.append(f"{sport} {market} is {w:.2f} on the market ({n} graded)")
    waiting = b.get("waiting") or []
    kept = b.get("kept") or []
    if bits:
        head = "Game-script blend learned: " + "; ".join(bits) + "."
    else:
        head = "Game script leans 0.80 on the books' spread and total (Pinnacle and the exchanges first)."
    if waiting:
        head += f" {len(waiting)} bucket{'s' if len(waiting) != 1 else ''} still under 80 graded bets."
    if kept:
        head += f" {len(kept)} bucket{'s' if len(kept) != 1 else ''} had 80+ and the held-out slice did not beat 0.80, so they stayed."
    return head


# Recent bets can count for more when calibrating: each half-life (in days) is tried on the
# older 70% of a bucket and kept only when it beats equal weights on the newest 30%.
HALF_LIVES = (None, 180, 90)
MIN_RECENCY = 60
RECENCY = {}  # (sport, market) -> what the half-life check found, for the report


def _ts(s):
    if not s:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def age_weights(times, half_life, now=None):
    """0.5 ** (age in days / half_life) per bet; all 1 without a half-life or a time."""
    if _finite(half_life) is None or _finite(half_life) <= 0:
        return [1.0] * len(times)
    times = [_finite(t) for t in (times or [])]
    known = [t for t in times if t is not None]
    now = _finite(now)
    now = now if now is not None else (max(known) if known else 0)
    return [0.5 ** (max(0.0, now - t) / 86400 / half_life) if t is not None else 1.0 for t in times]


def _fit_cal(ps, ys, ws, lean=True):
    """A calibrator for one bucket. Weighted bets count by their effective sample size.
    lean=False (too few different games to say which way the bucket leans): a slope-only
    curve, which can pull the model's chance toward 50% but cannot favour a side."""
    ne = n_eff(ws) if ws else 0
    if not lean:
        if ne >= MIN_PLATT:
            _a, b = fit_platt(ps, ys, weights=ws, lean=False)
            return {"kind": "platt", "a": 0.0, "b": b}
        return {"kind": "shrink"}
    if ne >= MIN_ISO:
        return {"kind": "isotonic", "fn": fit_isotonic(ps, ys, ws)}
    if ne >= MIN_PLATT:
        a, b = fit_platt(ps, ys, weights=ws)
        return {"kind": "platt", "a": a, "b": b}
    return {"kind": "shrink"}


def _apply_cal(spec, p):
    p = _prob(p)
    if p is None or not isinstance(spec, dict):
        return p
    try:
        if spec.get("kind") == "isotonic" and callable(spec.get("fn")):
            out = _prob(spec["fn"](p))
            return p if out is None else out
        if spec.get("kind") == "platt":
            a, b = _finite(spec.get("a")), _finite(spec.get("b"))
            if a is not None and b is not None:
                return _sigmoid(a + max(0.15, min(3.0, b)) * _logit(p))
    except Exception:
        return p
    return p


def pick_half_life(xs, min_n=MIN_RECENCY, weights=None, groups=None):
    """xs: (p, hit, time) oldest first. The half-life whose calibrator scores best on the newest
    ~30% after fitting on the oldest ~70%, or None when equal weights do as well.
    weights: how much each bet counts (see group_weights). groups: event id per bet,
    making the split event-blocked so one game's alt lines cannot straddle the cut."""
    xs = [(_prob(x[0]), _outcome(x[1]), _finite(x[2]) if len(x) > 2 else None)
          for x in (xs or []) if isinstance(x, (tuple, list)) and len(x) >= 2]
    xs = [x for x in xs if x[0] is not None and x[1] is not None]
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_RECENCY
    gw = [_weight(w) or 0.0 for w in (list(weights) if weights is not None else [1.0] * len(xs))]
    gw = (gw + [1.0] * len(xs))[:len(xs)]
    if n_eff(gw) < min_n or sum(1 for x in xs if x[2] is not None) < 0.8 * len(xs):
        return None, {"adopted": False, "n": round(n_eff(gw)), "reason": f"need {min_n} dated bets"}
    tr_i, ho_i = blocked_split(groups if groups is not None else [None] * len(xs))
    if n_eff([gw[i] for i in tr_i]) < min_n * 0.7 or n_eff([gw[i] for i in ho_i]) < 15:
        return None, {"adopted": False, "n": round(n_eff(gw)),
                      "reason": f"need {min_n} dated bets across enough games"}
    train = [xs[i] for i in tr_i]
    hold = [xs[i] for i in ho_i]
    gw_tr = [gw[i] for i in tr_i]
    gw_ho = [gw[i] for i in ho_i]
    now = max((t for _, _, t in train if t is not None), default=None)
    scores, half_scores = {}, {}
    mid = len(hold) // 2
    for h in HALF_LIVES:
        aw = age_weights([t for _, _, t in train], h, now)
        spec = _fit_cal([p for p, _, _ in train], [y for _, y, _ in train],
                        [a * g for a, g in zip(aw, gw_tr)])
        scores[h] = _wbrier([(p, y) for p, y, _ in hold], lambda x: _apply_cal(spec, x[0]), gw_ho)
        half_scores[h] = [
            _wbrier([(p, y) for p, y, _ in part], lambda x: _apply_cal(spec, x[0]), wpart)
            for part, wpart in ((hold[:mid], gw_ho[:mid]), (hold[mid:], gw_ho[mid:])) if part]
    best = min(HALF_LIVES, key=lambda h: (scores[h], h is not None))
    info = {"n": round(n_eff(gw)), "scores": {str(h): round(v, 5) for h, v in scores.items()},
            "split": "event-blocked" if groups is not None else "row"}
    # Require consistency across both holdout halves: one lucky half is not
    # evidence the regime changed.
    consistent = best is not None and all(
        b <= a + ADOPT_MARGIN_BRIER for b, a in zip(half_scores[best], half_scores[None]))
    if best is not None and consistent and scores[best] < scores[None] - ADOPT_MARGIN_BRIER:
        return best, {**info, "adopted": True, "half_life": best}
    return None, {**info, "adopted": False, "reason": "recent-weighted fit did not beat equal weights consistently"}


def fit(rows):
    """Learn one calibrator per (sport, market) from graded rows. `prob` is the model's probability."""
    buckets = defaultdict(list)
    # model_prob only. The old fallback trained on `prob`, which since the
    # unified-probability change IS the calibrated/shrunk output -- the
    # calibrator was learning from its own answer and double-shrinking
    # buckets whose rows lack a stats model (team markets, model failures).
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")
            and _prob(r.get("model_prob")) is not None]
    for r, gw in zip(rows, group_weights(rows)):
        p = _prob(r.get("model_prob"))
        # Learned on the Over's chance, so a lean toward one side can be corrected.
        p, y, m = over_space(p, 1.0 if r["result"] in ("win", "hit") else 0.0, _market_p(r), r.get("side"))
        buckets[(_key(r.get("sport")), _key(r.get("market")))].append(
            (p, y, m, _ts(r.get("commence_time")), gw,
             _ou_family(r.get("market"), r.get("side")),
             r.get("event_id") or None))
    models = {}
    RECENCY.clear()
    for key, xs in buckets.items():
        ps = [x[0] for x in xs]
        ys = [x[1] for x in xs]
        gws = [x[4] for x in xs]
        n = n_eff(gws)
        games = n_games([x[6] for x in xs])
        spec = {"n": round(n), "rows": len(xs), "kind": "shrink", "over_space": any(x[5] for x in xs),
                "games": games}
        # A curve fitted to a handful of games mostly learns which way those games
        # went (six NFL games of Overs made every NFL Over read 3-5 points higher):
        # under MIN_GAMES_TRAIN different games the bucket's curve may only say how
        # far to trust the model's distance from 50%, never which side to favour.
        # The lean (intercept) is an Over/Under tilt: it only exists for
        # Over/Under/Yes/No markets. A moneyline/spread bucket's sides are
        # team names, so an intercept there would push BOTH teams' chances
        # the same way; those buckets get slope only.
        spec.update(_fit_cal(ps, ys, gws,
                             lean=games >= MIN_GAMES_TRAIN and spec["over_space"]))
        if n >= MIN_PLATT and games >= MIN_GAMES_TRAIN:
            # Rows come oldest first. Refit with recent bets counting more only when that
            # beat equal weights on the newest 30%.
            hl, rinfo = pick_half_life([(x[0], x[1], x[3]) for x in xs], weights=gws,
                                       groups=[x[6] for x in xs])
            RECENCY[key] = rinfo
            if hl:
                spec.pop("fn", None)
                spec.update(_fit_cal(ps, ys, [a * g for a, g in zip(age_weights([x[3] for x in xs], hl), gws)],
                                     lean=spec["over_space"]))
                spec["half_life"] = hl
        # Let a held-out slice say how far to trust the model over the market.
        with_m = [x for x in xs if x[2] is not None]
        # Judged against what ships without it: DEFAULT_MODEL_W of the model.
        mw, info = pick_blend([(x[2], x[0], x[1]) for x in with_m], prior=1 - DEFAULT_MODEL_W,
                              weights=[x[4] for x in with_m],
                              groups=[x[6] for x in with_m])
        if mw is not None:
            spec["market_w"] = mw
        models[key] = spec
    # Hierarchical pooling parents: sport-level and global calibrators. A thin
    # (sport, market) bucket borrows these instead of pretending independence.
    def parent_spec(xs, ou):
        if not xs:
            return None
        ps = [x[0] for x in xs]; ys = [x[1] for x in xs]; gws = [x[4] for x in xs]
        games = n_games([x[6] for x in xs])
        spec = {"n": round(n_eff(gws)), "rows": len(xs), "kind": "shrink",
                "over_space": bool(ou), "games": games}
        spec.update(_fit_cal(ps, ys, gws, lean=ou and games >= MIN_GAMES_TRAIN))
        return spec
    # Parents are split by family: Over/Under/Yes/No rows pool together,
    # team-side rows (moneyline/spread) pool together. Pooling them mixed
    # the props' Over lean into team markets -- a 50/50 NHL moneyline
    # could read 53-54% purely from how Overs had been running.
    sport_buckets = defaultdict(list)
    all_xs = defaultdict(list)
    for (sport, _market), xs in buckets.items():
        for x in xs:
            sport_buckets[(sport, bool(x[5]))].append(x)
            all_xs[bool(x[5])].append(x)
    STATE["models"] = models
    STATE["sport_models"] = {key: parent_spec(xs, key[1])
                             for key, xs in sport_buckets.items()}
    # Plain sport/global keys keep a parent for older readers (the
    # Over/Under one when there is one); calibrated() itself only ever
    # borrows the matching family's parent.
    for (sport, ou), spec in list(STATE["sport_models"].items()):
        if ou or sport not in STATE["sport_models"]:
            STATE["sport_models"][sport] = spec
    STATE["global_models"] = {ou: parent_spec(xs, ou) for ou, xs in all_xs.items()}
    STATE["global_model"] = (STATE["global_models"].get(True)
                             or STATE["global_models"].get(False))
    return models


# ---------- curve shape and trial checks, scored on graded picks ----------
MIN_SHAPE = 150
MIN_TRIAL = 150
SHAPE_MARGIN = 0.0005
TRIAL_MARGIN = 0.0003


def _y(r):
    return 1.0 if r.get("result") in ("win", "hit") else 0.0


def fit_skew(rows, skew_markets):
    """Markets where the lopsided curve beat the bell curve on graded picks.

    Each pick saved both curves' chance: the one in use as "proj", the other as "skew_trial"
    (bell in use) or "bell" (lopsided in use). The lopsided curve is kept for a market only when
    it beats the bell by a Brier margin on all of its picks AND on the newest ~30%, with that
    holdout event-blocked (one game's picks never straddle the cut) and big enough in n_eff
    under group_weights. Rows oldest first."""
    per = defaultdict(list)
    skew_markets = {_key(m) for m in (skew_markets or [])}
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    for r, gw in zip(rows, group_weights(rows)):
        if r.get("result") not in ("win", "loss", "hit") or _key(r.get("market")) not in skew_markets:
            continue
        c = r.get("model_checks") if isinstance(r.get("model_checks"), dict) else {}
        if _prob(c.get("proj")) is None:
            continue
        if _prob(c.get("skew_trial")) is not None:
            bell, skew = _prob(c["proj"]), _prob(c["skew_trial"])
        elif _prob(c.get("bell")) is not None:
            bell, skew = _prob(c["bell"]), _prob(c["proj"])
        else:
            continue
        per[_key(r.get("market"))].append((bell, skew, _y(r), gw, r.get("event_id") or None))
    on, report = set(), {}
    for mk, xs in per.items():
        ws = [x[3] for x in xs]
        n = round(n_eff(ws))
        if n < MIN_SHAPE:
            report[mk] = {"adopted": False, "n": n, "reason": f"need {MIN_SHAPE} graded picks"}
            continue
        _tr_i, ho_i = blocked_split([x[4] for x in xs])
        hold, wh = [xs[i] for i in ho_i], [ws[i] for i in ho_i]
        b_all = _wbrier([(x[0], x[2]) for x in xs], lambda x: x[0], ws)
        s_all = _wbrier([(x[1], x[2]) for x in xs], lambda x: x[0], ws)
        b_h = _wbrier([(x[0], x[2]) for x in hold], lambda x: x[0], wh)
        s_h = _wbrier([(x[1], x[2]) for x in hold], lambda x: x[0], wh)
        ok = (n_eff(wh) >= 30 and s_all < b_all - SHAPE_MARGIN
              and s_h < b_h - SHAPE_MARGIN)
        gok, ginfo = game_gate([(x[0] - x[2]) ** 2 - (x[1] - x[2]) ** 2 for x in hold], wh, [x[4] for x in hold],
                               [xs[i][4] for i in _tr_i], moves=[x[1] - x[0] for x in hold])
        report[mk] = {"adopted": ok and gok, "n": n, "n_holdout": round(n_eff(wh)),
                      "bell": round(b_all, 5), "skew": round(s_all, 5),
                      "bell_holdout": round(b_h, 5), "skew_holdout": round(s_h, 5),
                      "split": "event-blocked", **{k: v for k, v in ginfo.items() if k != "reason"}}
        if ok and not gok:
            report[mk]["reason"] = ginfo["reason"]
        ok = ok and gok
        if ok:
            on.add(mk)
    return on, report


def fit_trials(rows, keys, share):
    """Trial checks that improve the final number. A pick logged while a check was off has it
    as key_trial and its final number without it; one logged while it was on has it as key and
    the number with it. The base number (no trial checks) is worked back out from the share, so
    each check is scored as on vs off from the same base. Kept only when it beats both the
    off number and the pull-to-50 by a Brier margin on all picks AND on the newest ~30%,
    with that holdout event-blocked and big enough in n_eff under group_weights.
    Rows oldest first."""
    share = _finite(share)
    share = min(0.9, max(0.0, share)) if share is not None else TRIAL_SHARE
    keys = [_key(k) for k in (keys or [])]
    per = defaultdict(list)
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    for r, gw in zip(rows, group_weights(rows)):
        if r.get("result") not in ("win", "loss", "hit") or _prob(r.get("model_prob")) is None:
            continue
        c = r.get("model_checks") if isinstance(r.get("model_checks"), dict) else {}
        p = _prob(r["model_prob"])
        on_q = [_prob(c[k]) for k in keys if _prob(c.get(k)) is not None]
        if len(on_q) * share >= 1:
            continue
        base = (p - share * sum(on_q)) / (1 - share * len(on_q))
        base = min(0.99, max(0.01, base))
        for k in keys:
            q = c.get(k, c.get(f"{k}_trial"))
            if _prob(q) is None:
                continue
            with_ = min(0.99, max(0.01, (1 - share) * base + share * _prob(q)))
            # Mixing in anything pulls an overconfident number toward 50%, which can score
            # better by itself. So the check also has to beat the same pull toward 50%.
            plain = (1 - share) * base + share * 0.5
            per[k].append((base, with_, _y(r), plain, gw, r.get("event_id") or None))
    on, report = set(), {}
    for k in keys:
        xs = per.get(k, [])
        ws = [x[4] for x in xs]
        n = round(n_eff(ws)) if xs else 0
        if n < MIN_TRIAL:
            report[k] = {"adopted": False, "n": n, "reason": f"need {MIN_TRIAL} graded picks"}
            continue
        _tr_i, ho_i = blocked_split([x[5] for x in xs])
        hold, wh = [xs[i] for i in ho_i], [ws[i] for i in ho_i]
        br = lambda sample, sw, i: _wbrier([(x[i], x[2]) for x in sample], lambda q: q[0], sw)
        off_a, on_a, flat_a = br(xs, ws, 0), br(xs, ws, 1), br(xs, ws, 3)
        off_h, on_h, flat_h = br(hold, wh, 0), br(hold, wh, 1), br(hold, wh, 3)
        ok = (n_eff(wh) >= 30 and on_a < min(off_a, flat_a) - TRIAL_MARGIN
              and on_h < min(off_h, flat_h) - TRIAL_MARGIN)
        _b = 0 if off_h <= flat_h else 3     # the better of "off" and "pull to 50" on the held-out slice
        gok, ginfo = game_gate([(x[_b] - x[2]) ** 2 - (x[1] - x[2]) ** 2 for x in hold], wh,
                               [x[5] for x in hold], [xs[i][5] for i in _tr_i], moves=[x[1] - x[_b] for x in hold])
        why = ginfo.get("reason") if ok and not gok else None
        ok = ok and gok
        report[k] = {"adopted": ok, "n": n, "n_holdout": round(n_eff(wh)),
                     **({"reason": why} if why else {}),
                     **{kk: vv for kk, vv in ginfo.items() if kk != "reason"},
                     "off": round(off_a, 5), "on": round(on_a, 5),
                     "pull_to_50": round(flat_a, 5),
                     "off_holdout": round(off_h, 5), "on_holdout": round(on_h, 5),
                     "split": "event-blocked"}
        if ok:
            on.add(k)
    return on, report


# ---------- per-market scorecard against the closing line ----------
MIN_CLV_PLAYS = 40
MAX_EV_BUMP = 5.0


def _close_age_bucket(age):
    a = _finite(age)
    if a is None:
        return "unknown"
    return "<=15m" if a <= 15 else "15-45m" if a <= 45 else "45-90m" if a <= 90 else ">90m"


def market_clv(plays):
    """plays: (sport, market, close fair chance, chance the price implied[, close age min]).
    Per market: the average gap in percentage points, its standard error, and how much to
    raise the EV bar. The bar only goes up for a market with MIN_CLV_PLAYS plays whose
    prices lost to the close by more than one standard error.

    Markets with eligible plays but ZERO closes are included (n=0, clv=None,
    coverage=0) so missing closing capture is visible instead of silently
    absent. close_age buckets show whether the closes we do get are fresh
    (<=15m) or stale (45-90m) — a market can look fine on old closes."""
    per = defaultdict(list)
    eligible = defaultdict(int)
    ages = defaultdict(lambda: defaultdict(list))
    for play in plays or []:
        if not isinstance(play, (tuple, list)) or len(play) < 4:
            continue
        sport, mk, close, imp = _key(play[0]), _key(play[1]), _prob(play[2]), _prob(play[3])
        age = play[4] if len(play) > 4 else None
        eligible[(sport, mk)] += 1
        if close is None or imp is None:
            continue
        gap = (close - imp) * 100
        per[(sport, mk)].append(gap)
        ages[(sport, mk)][_close_age_bucket(age)].append(gap)
    out = {}
    for key in sorted(set(eligible) | set(per)):
        xs = per.get(key, [])
        n = len(xs)
        mean = sum(xs) / n if n else None
        se = (sum((x - mean) ** 2 for x in xs) / (n - 1)) ** 0.5 / n ** 0.5 if n > 1 else None
        bump = 0.0
        if n >= MIN_CLV_PLAYS and se is not None and mean + se < 0:
            bump = round(min(MAX_EV_BUMP, max(1.0, -2 * mean)), 1)
        elig = eligible.get(key, n)
        buckets = {}
        for b in ("<=15m", "15-45m", "45-90m", ">90m", "unknown"):
            bx = ages.get(key, {}).get(b, [])
            if bx:
                buckets[b] = {"n": len(bx), "clv": round(sum(bx) / len(bx), 2)}
        out[key] = {"n": n, "eligible": elig, "coverage": (n / elig if elig else None),
                    "clv": round(mean, 2) if mean is not None else None,
                    "se": round(se, 2) if se is not None else None,
                    "bump": bump, "close_age": buckets}
    return out

def _market_p(r):
    for k in ("market_prob", "prob_market"):
        v = _prob(r.get(k))
        if v is not None:
            return v
    return None


def calibrated(model_p, market_p, sport, market, side=None):
    """The probability the gates and the stake both use. side: the bet's side; an Under is
    calibrated as its Over and turned back, since that is how the bucket was learned."""
    model_p, market_p = _prob(model_p), _prob(market_p)
    if model_p is None:
        # NaN model (pandas NULL) must not become a 1% "calibration":
        # fall back to the market anchor, or nothing.
        return None if market_p is None else min(0.99, max(0.01, market_p))
    sport, market = _key(sport), _key(market)
    models = STATE.get("models") if isinstance(STATE.get("models"), dict) else {}
    sport_models = STATE.get("sport_models") if isinstance(STATE.get("sport_models"), dict) else {}
    spec = models.get((sport, market))
    spec = spec if isinstance(spec, dict) else None
    # Borrow only from the same family: an Over/Under parent carries the
    # Over lean, which must never tilt a moneyline/spread (and the reverse).
    ou = _ou_family(market, side)
    global_models = STATE.get("global_models") if isinstance(STATE.get("global_models"), dict) else {}
    parent = sport_models.get((sport, ou)) or global_models.get(ou)
    if parent is None and ou:
        # Older state (pre family split) only ever pooled the Over parent;
        # never borrow a parent that is marked as the other family.
        for cand in (sport_models.get(sport), STATE.get("global_model")):
            if isinstance(cand, dict) and cand.get("over_space", True):
                parent = cand
                break
    parent = parent if isinstance(parent, dict) else None
    if not spec and not parent:
        out = _shrink(model_p, market_p, 0)
        return min(0.99, max(0.01, out))
    flip = side in UNDER_SIDES and bool((spec or parent or {}).get("over_space"))
    if flip:
        model_p, market_p = 1 - model_p, (None if market_p is None else 1 - market_p)
    if spec:
        raw = _apply_cal(spec, model_p)
        n = max(0.0, _finite(spec.get("n")) or 0.0)
        if parent and n < 80:
            # Pool thin buckets toward sport/global: weight grows with bucket n.
            w_bucket = n / (n + 40.0)
            raw = w_bucket * raw + (1 - w_bucket) * _apply_cal(parent, model_p)
        out = _shrink(raw, market_p, n, market_w=spec.get("market_w"))
    else:
        raw = _apply_cal(parent, model_p)
        out = _shrink(raw, market_p, min(max(0.0, _finite(parent.get("n")) or 0.0), 40))
    return min(0.99, max(0.01, 1 - out if flip else out))


# Shipped-blend constants, mirrored from model.py/core.py (learn cannot
# import model: model -> core -> learn). Keep in sync:
#   model.STACK_KEYS / TRIAL_KEYS / TRIAL_SHARE, core.SIM_W.
STACK_KEYS = {"blowout", "rest", "return", "mateback", "luck", "nhlrole", "targets",
              "defout", "defense", "mates", "role", "weather", "starter", "env", "pace"}
TRIAL_KEYS = ("permin", "oppadj", "fresh", "stack")
TRIAL_SHARE = 0.12
SIM_W = 0.5


_NORM_KEYS_MEMO = {}


def _norm_keys(stack_keys, trial_keys):
    """({stack keys as str}, [trial keys as str]), memoized on their contents."""
    if stack_keys is STACK_KEYS and trial_keys is TRIAL_KEYS:
        got = _NORM_KEYS_MEMO.get("default")
        if got is not None and got[2] == len(STACK_KEYS):
            return got[0], got[1]
        got = ({_key(k) for k in STACK_KEYS}, [_key(k) for k in TRIAL_KEYS], len(STACK_KEYS))
        _NORM_KEYS_MEMO["default"] = got
        return got[0], got[1]
    try:
        memo_key = (frozenset(stack_keys or ()), tuple(trial_keys or ()))
    except TypeError:   # unhashable members: no memo, same result
        return {_key(k) for k in (stack_keys or [])}, [_key(k) for k in (trial_keys or [])]
    got = _NORM_KEYS_MEMO.get(memo_key)
    if got is None:
        if len(_NORM_KEYS_MEMO) > 64:
            _NORM_KEYS_MEMO.clear()   # (the default entry is rebuilt on its next use)
        got = ({_key(k) for k in (stack_keys or [])}, [_key(k) for k in (trial_keys or [])])
        _NORM_KEYS_MEMO[memo_key] = got
    return got


def reconstruct_prob(checks, base_weights, multipliers=None, user_weights=None,
                     stack_keys=STACK_KEYS, trial_keys=TRIAL_KEYS,
                     trial_share=TRIAL_SHARE, sim_w=SIM_W):
    """Rebuild the shipped model probability from saved model_checks.

    Matches model.evaluate + core.apply_checks as shipped:
    - context checks in STACK_KEYS are NOT averaged individually when the
      single-mu "stack" check is present (they are already inside it);
      stack enters once with weight proj_base*mult(proj)*user(proj) + 0.25.
    - trial checks saved under their plain key were ON and mixed in at
      TRIAL_SHARE each; *_trial / bell / skew_trial never counted.
    - sim mixes last: (1-w)*prob + w*sim, w = SIM_W*mult(sim)*user(sim).
    Slice shrink factors (n/(n+k)) are not saved, so slices rebuild at
    full BASE_W -- the one known approximation, same for every candidate.
    Returns None when no usable core check is present.
    """
    mult = multipliers if isinstance(multipliers, dict) else {}
    user = user_weights if isinstance(user_weights, dict) else {}
    base_weights = base_weights if isinstance(base_weights, dict) else {}
    # The key sets are the same module constants on almost every call
    # (~190k calls per learn run): normalize them once per distinct value.
    stack_keys, trial_keys = _norm_keys(stack_keys, trial_keys)
    trial_share = _finite(trial_share)
    trial_share = min(0.9, max(0.0, trial_share)) if trial_share is not None else TRIAL_SHARE
    sim_w = _finite(sim_w)
    sim_w = min(0.95, max(0.0, sim_w)) if sim_w is not None else SIM_W
    def _mult(d, k):
        v = _finite(d.get(k, 1.0))
        return max(0.0, v) if v is not None else 1.0
    q = {}
    for k, v in (checks.items() if isinstance(checks, dict) else []):
        k = _key(k)
        pv = _prob(v)
        if pv is not None:
            q[k] = pv
    has_stack = "stack" in q
    parts = []
    for k, v in q.items():
        if k not in base_weights:
            continue
        if has_stack and k in stack_keys:
            continue
        bw = _finite(base_weights.get(k))
        if bw is None or bw <= 0:
            continue
        w = bw * _mult(mult, k) * _mult(user, k)
        if w > 0:
            parts.append((v, w))
    if has_stack:
        bw = _finite(base_weights.get("proj", 0.30))
        w_stack = (bw if bw is not None and bw > 0 else 0.30) * _mult(mult, "proj") \
            * _mult(user, "proj") + 0.25
        parts.append((q["stack"], w_stack))
    if not parts:
        return None
    prob = sum(v * w for v, w in parts) / sum(w for _v, w in parts)
    trial_on = [q[k] for k in trial_keys if k in q and k != "stack"]
    if trial_on and len(trial_on) * trial_share < 1:
        prob = (1 - trial_share * len(trial_on)) * prob + trial_share * sum(trial_on)
    if "sim" in q:
        w = min(0.95, max(0.0, sim_w * _mult(mult, "sim") * _mult(user, "sim")))
        prob = (1 - w) * prob + w * q["sim"]
    return min(0.99, max(0.01, prob))


def effective_check_keys(base_weights, stack_keys=STACK_KEYS):
    """Keys whose learned multiplier actually moves the shipped number.

    Stack-context keys are excluded: once context is applied once via the
    single-mu stack, CHECK_W[defense] etc. change nothing in evaluate(),
    so adopting learned values for them would optimize a model that is
    not shipped. sim is included (CHECK_W[sim] scales the sim mix).
    """
    base_weights = base_weights if isinstance(base_weights, dict) else {}
    stack_keys = {_key(k) for k in (stack_keys or [])}
    return [_key(k) for k in base_weights if _key(k) not in stack_keys] + ["sim"]


def walk_forward(rows, base_weights, min_train=MIN_TRAIN, user_weights=None):
    """Re-weight checks on the older picks; keep the weights only if the newer picks get better.

    `rows` must be oldest first. Each row needs model_checks and a win/loss.
    Candidate weights are scored by reconstruct_prob -- the shipped blend
    (stack once, trials at share, sim mixed last) -- and adoption is
    constrained to effective_check_keys. The train/holdout split is
    event-blocked and thresholds are n_eff under group_weights, so one
    game's alt lines cannot leak into the holdout or inflate the sample;
    adoption needs a held-out Brier margin without losing log-loss.
    Returns (weights or None, report).
    """
    global LAST_WF
    min_train = _finite(min_train)
    min_train = max(0.0, min_train) if min_train is not None else MIN_TRAIN
    base_weights = base_weights if isinstance(base_weights, dict) else {}
    usable = []
    rows = [r for r in rows or [] if isinstance(r, dict)
            and isinstance(r.get("model_checks"), dict)
            and r.get("result") in ("win", "loss", "hit")]
    mkts = []
    for r, gw in zip(rows, group_weights(rows)):
        checks = {_key(k): _prob(v) for k, v in r["model_checks"].items()
                  if _prob(v) is not None}
        if reconstruct_prob(checks, base_weights, user_weights=user_weights) is None:
            continue
        usable.append((checks, 1.0 if r["result"] in ("win", "hit") else 0.0, gw,
                       r.get("event_id") or None))
        mkts.append(_market_p(r))
    n_all = round(n_eff([u[2] for u in usable])) if usable else 0
    report = {"n": n_all, "adopted": False, "reason": "", "holdout_brier": None,
              "base_brier": None,
              "effective_keys": effective_check_keys(base_weights),
              "constrained_keys": sorted({_key(k) for k in base_weights} & STACK_KEYS)}
    tr_i, ho_i = blocked_split([u[3] for u in usable])
    n_tr = n_eff([usable[i][2] for i in tr_i])
    n_ho = n_eff([usable[i][2] for i in ho_i])
    report.update(n_train=round(n_tr), n_holdout=round(n_ho), split="event-blocked")
    if n_tr < min_train or n_ho < 20:
        report["reason"] = f"{n_all} graded picks with check numbers; need {min_train} in the training slice and 20 held out"
        LAST_WF = report
        return None, report
    train = [usable[i] for i in tr_i]
    hold = [usable[i] for i in ho_i]

    def scores_of(weights, sample):
        """(weighted Brier, weighted log-loss) of the reconstructed blend."""
        err = ll = den = 0.0
        for checks, y, c, _eid in sample:
            p = reconstruct_prob(checks, base_weights, multipliers=weights,
                                 user_weights=user_weights)
            if p is None:
                continue
            p = min(0.995, max(0.005, p))
            err += c * (p - y) ** 2
            ll += c * -(y * math.log(p) + (1 - y) * math.log(1 - p))
            den += c
        return (err / den, ll / den) if den else (0.0, 0.0)

    # Per-check scores on the training slice, effective keys only.
    per = defaultdict(list)
    for checks, y, c, _eid in train:
        for k in report["effective_keys"]:
            if k in checks:
                per[k].append(((checks[k] - y) ** 2, c))
    scores = {k: sum(e * c for e, c in v) / sum(c for _, c in v) for k, v in per.items()
              if n_eff([c for _, c in v]) >= 25}
    weights = {k: 1.0 for k in report["effective_keys"]}
    if len(scores) >= 3:
        med = sorted(scores.values())[len(scores) // 2]
        for k, v in scores.items():
            weights[k] = min(2.0, max(0.4, 1 + 15 * (med - v) / med)) if med else 1.0
    # Second candidate: weight each check by how much of its lean away from
    # the books has been real on the training slice (slope of result - books
    # on check - books), the measure that separates checks the books already
    # price from ones that add information. Needs the market chance per row.
    slope_w = None
    mk_by_i = {i: mkts[i] for i in tr_i if i < len(mkts) and mkts[i] is not None}
    if len(mk_by_i) >= 0.8 * len(tr_i) and len(tr_i) >= 60:
        slope_w = {}
        for k in report["effective_keys"]:
            pts = [(usable[i][0][k] - mk_by_i[i], usable[i][1] - mk_by_i[i], usable[i][2])
                   for i in tr_i if i in mk_by_i and k in usable[i][0]]
            if n_eff([c for _, _, c in pts]) < 25:
                slope_w[k] = 1.0
                continue
            sxx = sum(c * a * a for a, _, c in pts)
            b = sum(c * a * y for a, y, c in pts) / sxx if sxx > 0 else 0.0
            slope_w[k] = min(2.0, max(0.4, 1.0 + 3.0 * b))
        if all(abs(v - 1.0) < 1e-9 for v in slope_w.values()):
            slope_w = None
    report["candidates"] = {"brier": dict(weights), **({"slope": dict(slope_w)} if slope_w else {})}
    if slope_w:
        tb_b, _ = scores_of(weights, train)
        tb_s, _ = scores_of(slope_w, train)
        if tb_s < tb_b:
            weights = slope_w
            report["candidate"] = "slope"
        else:
            report["candidate"] = "brier"
    base_b, base_ll = scores_of({k: 1.0 for k in weights}, hold)
    new_b, new_ll = scores_of(weights, hold)
    report["holdout_brier"] = new_b
    report["base_brier"] = base_b
    report["holdout_logloss"] = new_ll
    report["base_logloss"] = base_ll
    report["train"] = len(train)
    report["holdout"] = len(hold)
    def _p(wts, checks):
        q = reconstruct_prob(checks, base_weights, multipliers=wts, user_weights=user_weights)
        return None if q is None else min(0.995, max(0.005, q))
    _ones = {k: 1.0 for k in weights}
    _g = [(_p(_ones, ch), _p(weights, ch), y, c, eid) for ch, y, c, eid in hold]
    _g = [x for x in _g if x[0] is not None and x[1] is not None]
    gok, ginfo = game_gate([(a - y) ** 2 - (b - y) ** 2 for a, b, y, _c, _e in _g], [x[3] for x in _g],
                           [x[4] for x in _g], [x[3] for x in train], moves=[b - a for a, b, _y, _c, _e in _g])
    report.update({k: v for k, v in ginfo.items() if k != "reason"})
    if new_b < base_b - 0.001 and new_ll <= base_ll + LOGLOSS_GUARD and not gok:
        report["reason"] = ginfo["reason"] + "; weights left at 1"
        LAST_WF = report
        return None, report
    if new_b < base_b - 0.001 and new_ll <= base_ll + LOGLOSS_GUARD:
        report["adopted"] = True
        report["reason"] = (f"held-out Brier {new_b:.4f} vs {base_b:.4f} at equal weights "
                            f"(shipped-blend reconstruction; stack-context weights constrained)")
        LAST_WF = report
        return weights, report
    report["reason"] = f"held-out Brier did not improve ({new_b:.4f} vs {base_b:.4f}); weights left at 1"
    LAST_WF = report
    return None, report

def quarter_kelly_units(model_p, ask, frac=0.25, max_units=2.0, contracts=1.0, margin=0.0):
    """Quarter-Kelly units from fee-adjusted cost at the actual contract count."""
    if _prob(model_p) is None or _finite(ask) is None:
        return 0.0
    model_p = _prob(model_p)
    from pricing import cost_per_contract
    cost = cost_per_contract(ask, contracts)
    if float(model_p) <= cost + float(margin or 0.0):
        return 0.0
    if cost <= 0 or cost >= 1:
        return 0.0
    dd = 1.0 / cost  # decimal odds including the fee
    kelly = (model_p * dd - 1) / (dd - 1)
    if kelly <= 0:
        return 0.0
    return min(max_units, frac * kelly * 100)


def depth_units(ask, depth, fraction, unit_dollars):
    """Units that stay inside `fraction` of the contracts sitting at the ask."""
    vals = [_finite(v) for v in (ask, depth, fraction, unit_dollars)]
    if any(v is None for v in vals) or vals[3] <= 0 or vals[1] < 0 or vals[2] < 0:
        return None
    return vals[2] * vals[1] * vals[0] / vals[3]


def size_rows(rows, profile, headline_keys=None):
    """Stake every PLAY together: one Kelly budget per game, split by edge, then a day cap.

    Correlated legs (same game) share the single best leg's Kelly instead of adding up.
    Depth clips each leg. A PLAY that sizes to 0 is no longer a play.

    headline_keys (core.pk of each combined card's headline option):
    only headlines are staked. The other lines of the same prop are
    options on its card, not separate bets -- staking them too split
    one prop's budget across its own alt lines and could flip the
    headline to NO. Non-headline PLAYs keep their verdict (they are the
    card's best-value option) with 0 units.
    """
    def _pf(key, default):
        v = _finite(profile.get(key))
        return v if v is not None and v > 0 else default
    frac = _pf("kelly_frac", 0.25)
    max_u = _pf("max_units", 2)
    game_cap = _pf("game_cap", 3)
    day_cap = _pf("day_cap", 8)
    depth_f = _pf("depth_fraction", 0.25)
    unit = _pf("unit_dollars", 10)
    unknown_cap = _finite(profile.get("depth_unknown_max_units"))
    margin = (_finite(profile.get("ev_margin")) or 0.0) \
        if profile.get("id") == "justin" else 0.0
    groups = defaultdict(list)
    for r in rows:
        ask = (r.get("kalshi") or {}).get("ask")
        from pricing import canonical_prob as _canonical_prob
        p_can = _canonical_prob(r)
        from pricing import contracts_for_stake
        contracts = contracts_for_stake(unit * max_u, ask) if ask else 1.0
        _pk = (f"{r.get('event_id')}|{r.get('market')}|{r.get('selection')}"
               f"|{r.get('side')}|{r.get('point')}")
        raw = quarter_kelly_units(p_can, ask, frac, max_u, contracts=contracts, margin=margin) \
            if r.get("verdict") == "PLAY" \
            and (headline_keys is None or _pk in headline_keys) else 0.0
        depth = (r.get("kalshi") or {}).get("depth")
        cap = depth_units(ask, depth, depth_f, unit)
        if cap is not None:
            raw = min(raw, cap)
        elif depth is None and unknown_cap is not None:
            # Unknown depth is not unlimited depth.
            raw = min(raw, unknown_cap)
        r["_raw_u"] = raw
        groups[r.get("event_id")].append(r)
    day_left = day_cap
    for legs in groups.values():
        plays = [r for r in legs if r["_raw_u"] > 0]
        budget = min(game_cap, max((r["_raw_u"] for r in plays), default=0.0), day_left)
        total = sum(r["_raw_u"] for r in plays) or 1.0
        used = 0.0
        for r in legs:
            if r not in plays or budget <= 0:
                r["units"] = 0.0
                continue
            share = budget * r["_raw_u"] / total
            units = math.floor(share * 4 + 1e-9) / 4
            r["units"] = units
            used += units
        day_left -= used
        for r in plays:
            if r.get("verdict") == "PLAY" and r["units"] <= 0:
                r["verdict"] = "NO"
                r.setdefault("profile_checks", []).append({
                    "key": "size", "label": "Stake", "status": "fail", "blocks": True,
                    "detail": "Sized at 0u after fees, depth, and the per-game / per-day caps"})
            elif r["units"] > 0:
                r.setdefault("profile_checks", []).append({
                    "key": "size", "label": "Stake", "status": "pass", "blocks": True,
                    "detail": f"{r['units']:g}u · same-game legs share one Kelly budget "
                              f"(max {game_cap:g}u/game, {day_cap:g}u/day)"})


def day_limits(plays, cap, now):
    """{pick_key: units} once one day's PLAYs share a single day cap.

    size_rows runs one game at a time, so its day cap restarted with each game
    and never bit. plays: the day's saved PLAY picks from every league
    (pick_key, units, ev, commence_time). Games already started keep their
    stake first (that money is committed), then the largest Kelly sizes."""
    from pricing import instant
    cap = _finite(cap)
    if cap is None or cap < 0:
        return {}
    best = {}
    for p in plays or []:
        if isinstance(p, dict) and p.get("pick_key") and (_finite(p.get("units")) or 0) > 0:
            best[p["pick_key"]] = p

    def order(p):
        at = instant(p.get("commence_time"))
        return (at is None or at > now, -_finite(p["units"]), -(_finite(p.get("ev")) or 0.0), str(p["pick_key"]))
    left, out = cap, {}
    for p in sorted(best.values(), key=order):
        u = math.floor(min(_finite(p["units"]), max(0.0, left)) * 4 + 1e-9) / 4
        out[p["pick_key"]] = u
        left -= u
    return out


def _cents(v):
    """A Kalshi price in whole cents 1-99, or None. 0/100+ cannot be a
    traded ask, and a fractional/string-float cent is corrupt data."""
    if isinstance(v, bool):
        return None
    v = _finite(v)
    if v is None or abs(v - round(v)) > 1e-9 or not 1 <= v <= 99:
        return None
    return int(round(v))


def clv_cents(paid_cents, close_cents):
    """Closing-line value in cents. Positive means the contract closed higher than the price paid."""
    paid, close = _cents(paid_cents), _cents(close_cents)
    if paid is None or close is None:
        return None
    return close - paid


def clv_summary(pairs, eligible=None):
    """pairs: (paid_cents, close_cents). Average, beat rate, n and coverage."""
    vals = []
    for pair in pairs or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        v = clv_cents(pair[0], pair[1])
        if v is not None:
            vals.append(v)
    elig = _finite(eligible)
    elig = int(elig) if elig is not None and elig >= 0 else len(vals)
    elig = max(elig, len(vals))  # coverage can never exceed 100%
    if not vals:
        return {"avg": None, "beat": None, "n": 0, "eligible": elig,
                "coverage": 0.0 if elig else None} if eligible is not None else None
    return {"avg": sum(vals) / len(vals), "beat": sum(v > 0 for v in vals) / len(vals),
            "n": len(vals), "eligible": elig, "coverage": len(vals) / elig if elig else None}


# ---------- historical picks CSV (Justin's log) ----------
_PROP = {
    "points": "Points", "points (g+a)": "Points", "assists": "Assists", "rebounds": "Rebounds",
    "threes": "3PM", "made threes": "3PM", "3pm": "3PM", "pra": "Pts+Reb+Ast",
    "p+a": "Pts+Ast", "points + assists": "Pts+Ast", "p+r": "Pts+Reb",
    "points + rebounds": "Pts+Reb", "r+a": "Reb+Ast", "sog": "Shots on Goal",
    "shots on goal": "Shots on Goal", "saves": "Saves", "moneyline": "Moneyline", "ml": "Moneyline",
    "total": "Game Total", "game total": "Game Total", "spread": "Spread", "puck line": "Spread",
    "passing tds": "Pass TDs", "passing yards": "Pass Yds", "rushing yards": "Rush Yds",
    "rushing yds": "Rush Yds", "receiving yards": "Rec Yds", "receptions": "Receptions",
    "anytime td": "Anytime TD", "steals": "Steals", "blocks": "Blocks",
}
_WIN = {"win", "hit", "won"}
_LOSS = {"loss", "lost", "lose"}
_SKIP = {"void", "push", "dnp", "dnp/void"}


def _clean_prop(raw):
    text = (raw or "").strip()
    if ":" in text:
        text = text.split(":")[-1].strip()
    # "Assists (4+ / Over 3.5)" → the stat name
    text = text.split("(")[0].strip().lower()
    return _PROP.get(text, (raw or "").split(":")[-1].strip())


def parse_picks_csv(text):
    """Rows from a picks log. Columns: date, league, game, player, prop, side, line, odds, book, result, actual_stat.

    `result` may be win, hit, loss, or void. Parlay labels ('Parlay15: Points') keep the stat after the colon.
    """
    f = io.StringIO(text.lstrip("\ufeff"))
    out = []
    for row in csv.DictReader(f):
        if not row:
            continue
        key = { (k or "").strip().lower(): v for k, v in row.items() }
        result = (key.get("result") or "").strip().lower()
        if result in _WIN:
            result = "win"
        elif result in _LOSS:
            result = "loss"
        elif result in _SKIP or result.startswith("dnp"):
            result = "void"
        try:
            odds = int(float(str(key.get("odds") or "").replace("+", "")))
        except ValueError:
            odds = None
        try:
            line = float(key.get("line"))
        except (TypeError, ValueError):
            line = None
        side = (key.get("side") or "").strip()
        if side.upper() == "ML":
            side = "Moneyline"
        out.append({
            "date": (key.get("date") or "").strip(),
            "sport": (key.get("league") or key.get("sport") or "").strip().upper(),
            "game": (key.get("game") or "").strip(),
            "selection": (key.get("player") or key.get("selection") or "").strip(),
            "market": _clean_prop(key.get("prop") or key.get("market") or ""),
            "side": side,
            "point": line,
            "price": odds,
            "book": (key.get("book") or "").strip(),
            "result": result,
            "actual": (key.get("actual_stat") or key.get("actual") or "").strip(),
            "best_bet": (key.get("best_bet") or "").strip().lower(),
        })
    return out


def roi_table(rows, stake=1.0):
    """Profit at 1 unit per settled bet, by sport and by market. Voids are left out."""
    from pricing import decimal, valid_american
    stake = _finite(stake)
    stake = stake if stake is not None and stake > 0 else 1.0
    buckets = defaultdict(lambda: {"n": 0, "wins": 0, "staked": 0.0, "profit": 0.0})
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss"):
            continue
        if not valid_american(r.get("price")):
            continue
        profit = stake * (decimal(r["price"]) - 1) if r["result"] == "win" else -stake
        for key in ((_key(r.get("sport")) or "?", _key(r.get("market")) or "?"), ("All", "All")):
            b = buckets[key]
            b["n"] += 1
            b["wins"] += r["result"] == "win"
            b["staked"] += stake
            b["profit"] += profit
    table = []
    for (sport, market), b in buckets.items():
        table.append({
            "sport": sport, "market": market, "bets": b["n"],
            "wins": b["wins"],
            "hit": b["wins"] / b["n"] if b["n"] else None,
            "profit": round(b["profit"], 2),
            "roi": b["profit"] / b["staked"] if b["staked"] else None,
        })
    table.sort(key=lambda r: (r["sport"] != "All", r["sport"], -r["bets"]))
    return table


# ---------- market guard: how far the shipped chance may stray from the books ----------
# Graded boards (Dec 13-16 2026, ~7,600 bets over 45 games) showed the app's
# number losing to the plain no-vig market, worst where the two disagreed
# most: rated 5+ points above the books, bets hit 43% against a 48% market.
# Every cap from 2 to 5 points beat no cap at every temper, so the 5-point cap
# is on by default; a tighter cap or a pull toward the books is learned per
# sport and adopted only when the newest games agree.
# The pull goes toward the books' number, never toward 50%: pulling an 85%
# favorite toward 50% moved NBA chances AWAY from the books (Dec 16 board:
# 70% of rows, 300 past the 5-point cap) and made long shots look like value.
GUARD_CAP = 0.05        # default: never more than 5 points from the market
# NHL and NFL game lines are held 1 point from the books by default. On the graded boards
# since mid-November the books alone beat the app on NHL moneyline and puck line and on every
# NFL game line (moneyline 0.1055 vs 0.1219, spread 0.2446 vs 0.2613, team total 0.2357 vs
# 0.2715), and each wider cap scored worse than the one below it. Six NFL seasons (2021-2026,
# 1,070 games, walk-forward team ratings vs the closing line) agree: any share of the team
# model's own number hurt spread, total and moneyline Brier. NHL game totals and team totals
# keep the 5-point default (the app scored level with or better than the books there). The
# learner can still loosen a market's cap, judged against this tighter default.
GUARD_CAP_MARKET = {("NHL", "Moneyline"): 0.01, ("NHL", "Spread"): 0.01,
                    ("NFL", "Moneyline"): 0.01, ("NFL", "Spread"): 0.01,
                    ("NFL", "Game Total"): 0.01, ("NFL", "Team Total"): 0.01,
                    # Dec 19 follow-up: team totals in NBA (148 lines: books 0.2504, app 0.2532,
                    # held 0.2507) and NHL (90 lines: books 0.2347, app 0.2361, held 0.2344).
                    ("NBA", "Team Total"): 0.01, ("NHL", "Team Total"): 0.01}


# First-half, first-quarter and first-period lines too ("1H Spread", "1Q Total", "1P Total"):
# on the graded boards the books beat the app on every NFL period line priced so far
# (1Q total 0.2244 vs 0.2505, 1H total 0.2493 vs 0.2639) and on the NHL first-period
# total (0.2334 vs 0.2350, 60 lines).
# NBA halves and quarters too (326 graded lines): 1H total books 0.2509 / app 0.2606 / held
# 0.2511, 1H spread 0.2518 / 0.2546 / 0.2526, 1Q total 0.2504 / 0.2525 / 0.2506, 1Q spread
# 0.2499 / 0.2519 / 0.2509.
GUARD_TIGHT_PERIODS = {"NFL": ("1H", "1Q"), "NHL": ("1P",), "NBA": ("1H", "1Q")}
_PERIOD_BASE = {"Moneyline": "Moneyline", "Spread": "Spread", "Total": "Game Total",
                "Team Total": "Team Total"}


def default_cap(sport, market=None):
    """The guard's default distance for this market: GUARD_CAP_MARKET (and the
    GUARD_TIGHT_PERIODS lines), else GUARD_CAP."""
    if market is None:
        return GUARD_CAP
    sk, mk = _key(sport), _key(market)
    for (sp, m), cap in GUARD_CAP_MARKET.items():
        if _key(sp) == sk and _key(m) == mk:
            return cap
    head, _, rest = mk.partition(" ")
    for sp, heads in GUARD_TIGHT_PERIODS.items():
        if _key(sp) == sk and head in heads and rest in _PERIOD_BASE:
            return 0.01
    return GUARD_CAP


GUARD_CAPS = (0.01, 0.02, 0.03, 0.04, 0.05, 0.07, 0.10, 0.15)
GUARD_TEMPERS = (0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
MIN_GUARD_N = 60        # effective (game, player, stat) groups in the training slice
STATE.setdefault("guard", {})
STATE.setdefault("sim_lean", {})
LAST_GUARD = {}
LAST_SIM_LEAN = {}


def _guard_raw(p, m, cap, k):
    """Pull the app's number toward the books by the temper k (1.0 = no
    pull), then keep it within cap of them. The result is never further from
    the books than the app's own number and never on the other side of them.
    With no market there is nothing to pull toward, so it is left alone."""
    if m is not None:
        p = m + k * (p - m)
        p = min(m + cap, max(m - cap, p))
    return min(0.99, max(0.01, p))


def guard_spec(sport, market=None):
    """(cap, temper, source) in use: the market's own learned guard when it
    has one (sport|market), else the sport's, else the pooled fit, else the
    default (5 points; 1 point for the markets in GUARD_CAP_MARKET). A market
    whose own rows kept the default stays on it, and a market with a tighter
    default never borrows a wider sport or pooled cap."""
    g = STATE.get("guard") if isinstance(STATE.get("guard"), dict) else {}
    dcap = default_cap(sport, market)
    keys = ([f"{_key(sport)}|{_key(market)}"] if market is not None else []) + [_key(sport), "*"]
    if dcap != GUARD_CAP:
        keys = keys[:1]
    for key in keys:
        spec = g.get(key)
        if not isinstance(spec, dict):
            continue
        if spec.get("kept"):
            return dcap, 1.0, "default"
        cap, k = _finite(spec.get("cap")), _finite(spec.get("k"))
        if cap is not None and k is not None and 0 <= cap <= 0.25 and 0 <= k <= 1:
            return cap, k, "learned"
    return dcap, 1.0, "default"


def guard(p, market_p, sport, market=None):
    """The shipped chance after the market guard: kept within the learned (or
    5-point default) distance of the no-vig market after a learned pull toward
    it (1.0 = no pull). None in, None out."""
    p, m = _prob(p), _prob(market_p)
    if p is None:
        return None
    cap, k, _src = guard_spec(sport, market)
    return round(_guard_raw(p, m, cap, k), 4)


def _pre_guard(r):
    """The number before the guard: saved since the guard shipped, else the
    saved prob (older rows had no guard)."""
    bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
    p = _prob(bp.get("_meta_p_pre_guard"))
    return p if p is not None else _prob(r.get("prob_db", r.get("prob")))


def _guard_grid_best(sample, ws):
    """The (cap, temper) with the lowest weighted Brier on sample, scored for
    the whole grid at once with numpy. Same filtering and the same first-best
    tie-break as min() over _wbrier in the plain loop. None when any row
    isn't a plain (p, m, hit) with p, m in [0, 1], a weight > 0 and a 0/1
    hit, so the caller falls back to the plain loop."""
    try:
        import numpy as np
    except Exception:
        return None
    rows = []
    for x, w in zip(sample, ws):
        if not (isinstance(x, (tuple, list)) and len(x) >= 3):
            return None
        p, m, y, w = _prob(x[0]), x[1], _outcome(x[-1]), _weight(w)
        if w is None or y is None:
            continue                # _wbrier skips these rows too
        if p is None or m is None or _prob(m) is None or float(p) != float(x[0]) or _prob(m) != m:
            return None
        rows.append((p, m, y, w))
    if not rows:
        return None
    P, M, Y, W = (np.array(c, dtype=float) for c in zip(*rows))
    tot = W.sum()
    best = None
    for c in GUARD_CAPS:
        for k in GUARD_TEMPERS:
            q = np.clip(np.minimum(M + c, np.maximum(M - c, M + k * (P - M))), 0.01, 0.99)
            b = float((W * (q - Y) ** 2).sum() / tot)
            if best is None or b < best[0]:
                best = (b, (c, k))
    return best[1]


def _pick_guard(xs, ws, groups, min_n, dcap=None):
    dcap = GUARD_CAP if dcap is None else dcap
    tr, ho = blocked_split(groups)
    n_tr, n_ho = n_eff([ws[i] for i in tr]), n_eff([ws[i] for i in ho])
    info = {"n": round(n_eff(ws)), "n_train": round(n_tr), "n_holdout": round(n_ho)}
    if n_tr < min_n or n_ho < 20:
        return None, {**info, "adopted": False, "reason": f"need {min_n} in the training slice"}

    def score(cap, k, idx, fn=_wbrier):
        return fn([xs[i] for i in idx], lambda x: _guard_raw(x[0], x[1], cap, k), [ws[i] for i in idx])

    best = _guard_grid_best([xs[i] for i in tr], [ws[i] for i in tr])
    if best is None:   # numpy unavailable or unusual rows: the plain loop, same answer
        best = min(((c, k) for c in GUARD_CAPS for k in GUARD_TEMPERS), key=lambda ck: score(*ck, tr))
    # Judge the candidate where it bites: the held-out rows on which it and
    # the default give different numbers. Rows inside both caps add nothing
    # but zeros to the comparison, and on a market where the number only
    # strays far from the books now and then (the sim's big rebound calls)
    # those zeros buried a real gain: on 190 rebound rows 8+ points from the
    # books the 5-point cap scored 0.2397 and a 15-point cap 0.2303, while
    # the all-rows mean moved by less than the margin.
    bind = [i for i in ho if abs(_guard_raw(xs[i][0], xs[i][1], *best)
                                 - _guard_raw(xs[i][0], xs[i][1], dcap, 1.0)) > 1e-9]
    n_bind = n_eff([ws[i] for i in bind])
    base, new = score(dcap, 1.0, bind), score(*best, bind)
    base_ll, new_ll = score(dcap, 1.0, bind, _wlogloss), score(*best, bind, _wlogloss)
    info.update(cap=best[0], k=best[1], n_binding=round(n_bind),
                holdout=round(new, 5) if new is not None else None,
                default=round(base, 5) if base is not None else None)
    if best != (dcap, 1.0) and n_bind >= 20 and new is not None and base is not None \
            and new < base - ADOPT_MARGIN_BRIER and new_ll <= base_ll + LOGLOSS_GUARD:
        # A tighter guard only pulls the chance back toward the books, so it needs the games
        # but not the proof; a looser one lets the chance stray further and has to clear the
        # game-level bar like everything else that moves away from the books.
        tighter = best[0] <= dcap and best[1] <= 1.0
        ok, ginfo = game_gate([(_guard_raw(xs[i][0], xs[i][1], dcap, 1.0) - xs[i][2]) ** 2
                               - (_guard_raw(xs[i][0], xs[i][1], *best) - xs[i][2]) ** 2 for i in bind],
                              [ws[i] for i in bind], [groups[i] for i in bind], [groups[i] for i in tr],
                              need_gain=not tighter,
                              moves=[_guard_raw(xs[i][0], xs[i][1], *best) - _guard_raw(xs[i][0], xs[i][1], dcap, 1.0)
                                     for i in bind])
        info.update({k: v for k, v in ginfo.items() if k != "reason"})
        if not ok:
            return None, {**info, "adopted": False, "reason": ginfo["reason"]}
        return {"cap": best[0], "k": best[1]}, {**info, "adopted": True}
    return None, {**info, "adopted": False, "reason": "the default guard did as well on the newest games"}


def fit_guard(rows, min_n=MIN_GUARD_N):
    """Learn the market guard per sport (and pooled as "*") from graded rows,
    oldest first. Needs the number before the guard, the market and the result."""
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_GUARD_N
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")
            and _pre_guard(r) is not None and _prob(r.get("market_prob")) is not None]
    by = defaultdict(list)
    dcaps = {}
    for r, gw in zip(rows, group_weights(rows)):
        x = (_pre_guard(r), _prob(r.get("market_prob")), 1.0 if r["result"] in ("win", "hit") else 0.0)
        g = r.get("event_id") or None
        sk = _key(r.get("sport"))
        by[sk].append((x, gw, g))
        by["*"].append((x, gw, g))
        dcaps.setdefault(sk, GUARD_CAP); dcaps.setdefault("*", GUARD_CAP)
        # Per market too: the full-roster sim's disagreements with the books
        # are real on rebounds and combos (Over hit 41% where the books said
        # 59% and the sim 45%) and only half right on points, so the cap
        # that pays differs by market.
        if r.get("market"):
            mk = f"{sk}|{_key(r.get('market'))}"
            by[mk].append((x, gw, g))
            dcaps[mk] = default_cap(r.get("sport"), r.get("market"))
    out, report = {}, {}
    for sport, items in by.items():
        spec, info = _pick_guard([i[0] for i in items], [i[1] for i in items],
                                 [i[2] for i in items], min_n, dcaps.get(sport, GUARD_CAP))
        report[sport] = info
        if spec:
            out[sport] = spec
        elif sport != "*" and "need" not in (info.get("reason") or ""):
            # Enough games and the default held up: keep the default here
            # rather than borrowing the pooled (or, for a market, the sport's) fit.
            out[sport] = {"cap": dcaps.get(sport, GUARD_CAP), "k": 1.0, "kept": True}
    STATE["guard"] = out
    LAST_GUARD.clear()
    LAST_GUARD.update(report)
    return out, report


# ---------- fade big disagreements with the books ----------
# Graded boards Dec 12-16 2026 (7,170 bets with both numbers): when the stats
# model sat 10+ points from the no-vig market, the model's side won LESS often
# than the market said (player props 44-47% against a 46-47% market, team
# props 31% against 50%). Those rows were most of the PLAY picks, which went
# 18 for 53 while rating about 55%. A big gap usually means the model is
# missing news (injury, role, lineup), so past a learned gap the shipped number
# is pulled back toward the books. Learned per prop kind (and per sport where
# there is enough), adopted only when the newest games agree; off otherwise.
FADE_GAPS = (0.08, 0.10, 0.12, 0.15, 0.20)
FADE_KEEPS = (0.0, 0.25, 0.5)
MIN_FADE_N = 60          # effective (game, player, stat) groups in the training slice
STATE.setdefault("fade", {})
LAST_FADE = {}
_TEAM_WORDS = ("moneyline", "spread", "total", "puck line", "run line")


def prop_kind(market):
    """'team' for game/team markets, 'player' for player props."""
    m = str(market or "").lower()
    return "team" if any(w in m for w in _TEAM_WORDS) else "player"


def _fade_raw(p, m, raw, gap, keep):
    """When the stats model (raw) is gap or more from the books (m), keep only
    `keep` of the shipped number's distance from the books. Never moves a
    number away from the books or across them."""
    if p is None:
        return None
    if m is not None and raw is not None and gap is not None and abs(raw - m) >= gap - 1e-9:
        p = m + keep * (p - m)
    return min(0.99, max(0.01, p))


def fade_spec(sport, market):
    """(gap, keep, source) in use for this sport and market; gap None = off."""
    f = STATE.get("fade") if isinstance(STATE.get("fade"), dict) else {}
    kind = prop_kind(market)
    for key in (f"{_key(sport)}|{kind}", kind):
        spec = f.get(key)
        if isinstance(spec, dict) and spec.get("off"):
            return None, 1.0, key
        if isinstance(spec, dict):
            gap, keep = _finite(spec.get("gap")), _finite(spec.get("keep"))
            if gap is not None and keep is not None and 0 < gap <= 0.5 and 0 <= keep <= 1:
                return gap, keep, key
    return None, 1.0, "off"


def fade(p, market_p, raw_p, sport, market):
    """The shipped chance after the big-gap fade. None in, None out."""
    p = _prob(p)
    if p is None:
        return None
    gap, keep, _src = fade_spec(sport, market)
    return round(_fade_raw(p, _prob(market_p), _prob(raw_p), gap, keep), 4)


def _pre_fade(r):
    """The number before the fade: saved since the fade shipped, else the
    saved prob (older rows had no fade)."""
    bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
    p = _prob(bp.get("_meta_p_pre_fade"))
    return p if p is not None else _prob(r.get("prob_db", r.get("prob")))


def _pick_fade(xs, ws, groups, min_n):
    tr, ho = blocked_split(groups)
    n_tr, n_ho = n_eff([ws[i] for i in tr]), n_eff([ws[i] for i in ho])
    n_big = sum(1 for x in xs if abs(x[2] - x[1]) >= min(FADE_GAPS))
    info = {"n": round(n_eff(ws)), "n_train": round(n_tr), "n_holdout": round(n_ho), "n_big_gap": n_big}
    if n_tr < min_n or n_ho < 20:
        return None, {**info, "adopted": False, "reason": f"need {min_n} in the training slice"}

    _sub = {}

    def score(gap, keep, idx, fn=_wbrier):
        got = _sub.get(id(idx))
        if got is None or got[0] is not idx:
            got = (idx, [xs[i] for i in idx], [ws[i] for i in idx])
            _sub[id(idx)] = got
        return fn(got[1], lambda x: _fade_raw(x[0], x[1], x[2], gap, keep), got[2])

    best = min(((g, k) for g in FADE_GAPS for k in FADE_KEEPS), key=lambda gk: score(*gk, tr))
    off, new = score(None, 1.0, ho), score(*best, ho)
    off_ll, new_ll = score(None, 1.0, ho, _wlogloss), score(*best, ho, _wlogloss)
    info.update(gap=best[0], keep=best[1], holdout=round(new, 5), off=round(off, 5))
    if new < off - ADOPT_MARGIN_BRIER and new_ll <= off_ll + LOGLOSS_GUARD:
        # A fade only pulls a far-off chance back toward the books: it needs the games, not the proof.
        ok, ginfo = game_gate([0.0 for _ in ho], [ws[i] for i in ho], [groups[i] for i in ho],
                              [groups[i] for i in tr], need_gain=False)
        info.update(games_train=ginfo.get("games_train"), games_holdout=ginfo.get("games_holdout"))
        if not ok:
            return None, {**info, "adopted": False, "reason": ginfo["reason"]}
        return {"gap": best[0], "keep": best[1]}, {**info, "adopted": True}
    return None, {**info, "adopted": False, "reason": "no fade did better on the newest games"}


def fit_fade(rows, min_n=MIN_FADE_N):
    """Learn the big-gap fade per prop kind, and per sport and kind where there
    are enough games, from graded rows oldest first. Needs the shipped number
    before the fade, the books' number, the stats model's number and the result."""
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_FADE_N
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")
            and _pre_fade(r) is not None and _prob(r.get("market_prob")) is not None
            and _prob(r.get("model_prob")) is not None]
    by = defaultdict(list)
    for r, gw in zip(rows, group_weights(rows)):
        x = (_pre_fade(r), _prob(r.get("market_prob")), _prob(r.get("model_prob")),
             1.0 if r["result"] in ("win", "hit") else 0.0)
        g = r.get("event_id") or None
        kind = prop_kind(r.get("market"))
        by[kind].append((x, gw, g))
        by[f"{_key(r.get('sport'))}|{kind}"].append((x, gw, g))
    out, report = {}, {}
    for key, items in by.items():
        spec, info = _pick_fade([i[0] for i in items], [i[1] for i in items],
                                [i[2] for i in items], min_n)
        report[key] = info
        if spec:
            out[key] = spec
        elif "|" in key and "need" not in (info.get("reason") or ""):
            # Enough games here and no fade helped: stay off rather than
            # borrow the pooled fade.
            out[key] = {"off": True}
    STATE["fade"] = out
    LAST_FADE.clear()
    LAST_FADE.update(report)
    return out, report


# ---------- PLAY results check ----------
PLAY_CHECK_DAYS = 14     # only PLAYs from games in this window count, so a raised bar wears off
PLAY_CHECK_MIN = 15      # graded PLAYs a sport needs before its bar can move
PLAY_CHECK_Z = (-2.0, -3.0)      # how far short of the books, in standard errors...
PLAY_CHECK_BUMPS = (2.0, 4.0)    # ...raises the EV bar by this many points
STATE.setdefault("play_check", {})


def fit_play_check(rows, now=None, days=PLAY_CHECK_DAYS, min_n=PLAY_CHECK_MIN):
    """Per sport: did graded PLAY picks from the last `days` win about as
    often as the books said they would? When they fell clearly short
    (z <= -2), the sport's EV bar goes up 2 points; z <= -3, 4 points. It is
    recomputed on every learn, so the bar drops back as those PLAYs age out
    of the window or newer ones win. {sport: bump} and a report."""
    from datetime import datetime, timedelta, timezone
    now = now or datetime.now(timezone.utc)
    cut = now - timedelta(days=days)
    by = defaultdict(lambda: [0, 0.0, 0.0, 0, set()])
    for r in rows or []:
        if not isinstance(r, dict) or r.get("verdict") != "PLAY" \
                or r.get("result") not in ("win", "loss", "hit"):
            continue
        m = _prob(r.get("market_prob"))
        if m is None:
            continue
        try:
            ct = datetime.fromisoformat(str(r.get("commence_time")).replace("Z", "+00:00"))
            if ct.tzinfo is None:
                ct = ct.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if ct < cut or ct > now:
            continue
        a = by[str(r.get("sport") or "")]
        a[0] += 1
        a[1] += m
        a[2] += m * (1 - m)
        a[3] += 1 if r["result"] in ("win", "hit") else 0
        if r.get("event_id"):
            a[4].add(r["event_id"])
    out, report = {}, {}
    for sport, (n, e, v, w, games) in by.items():
        z = (w - e) / math.sqrt(v) if v > 0 else 0.0
        info = {"n": n, "wins": w, "expected": round(e, 1), "z": round(z, 2), "games": len(games)}
        bump = 0.0
        if n >= min_n and len(games) >= 5:
            for zc, b in zip(PLAY_CHECK_Z, PLAY_CHECK_BUMPS):
                if z <= zc:
                    bump = b
        else:
            info["reason"] = f"need {min_n} graded PLAYs in {days} days"
        info["bump"] = bump
        report[sport] = info
        if bump:
            out[sport] = bump
    STATE["play_check"] = report
    return out, report


# ---------- edge ceiling: when a big gap from the books is a warning ----------
# Graded boards Nov 27 - Dec 17 2026: NBA rows the app shipped 5+ points above
# the no-vig market won 43% of the time (441 game groups on Overs, 287 on
# Unders) while the books said 47-48% and the app said 55-56%. Rows 2.5 to 5
# points above the market won about what the app said. So past a learned edge
# a sport's bets stop being PLAYs. This only changes the verdict: the saved
# chances, and everything learned from them, stay exactly as they are.
EDGE_CEIL_DAYS = 30            # only games from this window count, so a ceiling wears off
EDGE_CEILS = (0.05, 0.08, 0.10)  # candidate ceilings, smallest first
EDGE_MID_LO = 0.025            # the band just under a ceiling has to hold up
MIN_EDGE_CEIL_N = 100          # effective (game, player, stat) groups above the ceiling
EDGE_CEIL_Z = -2.0             # how far short of the books, in standard errors
STATE.setdefault("edge_ceiling", {})
LAST_EDGE_CEIL = {}


def _edge_z(items):
    """(n_eff, won, books' expectation, z) for weighted (p, m, y, w) items.
    z compares wins with what the books expected, scaled by the effective
    number of independent bets so twenty alt lines of one game count once."""
    ws = [w for _p, _m, _y, w in items]
    tot = sum(ws)
    if not tot:
        return 0.0, 0.0, 0.0, 0.0
    ne = n_eff(ws)
    won = sum(w * y for _p, _m, y, w in items) / tot
    exp_ = sum(w * m for _p, m, _y, w in items) / tot
    var = sum(w * m * (1 - m) for _p, m, _y, w in items) / tot
    z = (won - exp_) * math.sqrt(ne / var) if var > 0 and ne > 0 else 0.0
    return ne, won, exp_, z


def fit_edge_ceiling(rows, now=None, days=EDGE_CEIL_DAYS, min_n=MIN_EDGE_CEIL_N):
    """Per sport: the smallest edge (shipped chance minus the no-vig market)
    past which recent graded bets clearly won less often than the books said,
    while bets in the band just under it held up. Checked on the whole window
    and again on its newest games (event-blocked), so one bad night can't set
    it. Recomputed on every learn. {sport: ceiling} and a report."""
    from datetime import datetime, timedelta, timezone
    min_n = _finite(min_n)
    min_n = max(1.0, min_n) if min_n is not None else MIN_EDGE_CEIL_N
    now = now or datetime.now(timezone.utc)
    cut = now - timedelta(days=days)
    keep = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss", "hit"):
            continue
        p, m = _prob(r.get("prob_db", r.get("prob"))), _prob(r.get("market_prob"))
        if p is None or m is None or not 0.02 <= m <= 0.98:
            continue
        try:
            ct = datetime.fromisoformat(str(r.get("commence_time")).replace("Z", "+00:00"))
            if ct.tzinfo is None:
                ct = ct.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if ct < cut or ct > now:
            continue
        keep.append((r, p, m))
    by = defaultdict(list)
    for (r, p, m), gw in zip(keep, group_weights([k[0] for k in keep])):
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        item = ((p, m, y, gw), r.get("event_id") or None)
        by[_key(r.get("sport"))].append(item)
        by["*"].append(item)
    out, report = {}, {}
    for sport, items in sorted(by.items()):
        xs = [i[0] for i in items]
        _tr, ho = blocked_split([i[1] for i in items])
        ho = set(ho)
        info = {"adopted": False, "ceiling": None, "checked": []}
        for c in EDGE_CEILS:
            above = [x for x in xs if x[0] - x[1] >= c - 1e-9]
            # The comparison band is the 2.5 points just under this edge, so a
            # good 3-point band can't vouch for 6- to 8-point bets.
            mid = [x for x in xs if c - EDGE_MID_LO - 1e-9 <= x[0] - x[1] < c - 1e-9]
            above_new = [x for i, x in enumerate(xs) if i in ho and x[0] - x[1] >= c - 1e-9]
            n_a, won_a, exp_a, z_a = _edge_z(above)
            n_m, _won_m, _exp_m, z_m = _edge_z(mid)
            _n_h, won_h, exp_h, _z_h = _edge_z(above_new)
            row = {"edge": c, "n": round(n_a), "won": round(won_a, 3), "books": round(exp_a, 3),
                   "said": round(sum(x[3] * x[0] for x in above) / (sum(x[3] for x in above) or 1), 3),
                   "z": round(z_a, 2), "mid_n": round(n_m), "mid_z": round(z_m, 2),
                   "newest_won": round(won_h, 3), "newest_books": round(exp_h, 3)}
            info["checked"].append(row)
            if n_a < min_n:
                row["reason"] = f"need {int(min_n)} game groups past this edge"
                continue
            if n_m < min_n / 2:
                # Without enough bets just under the edge there is nothing to
                # show the loss is about edge size, so no ceiling here.
                row["mid_short"] = True
                continue
            if z_a <= EDGE_CEIL_Z and z_m > EDGE_CEIL_Z and above_new and won_h < exp_h:
                info.update(adopted=True, ceiling=c)
                out[sport] = c
                break
        if not info["adopted"]:
            # A sport answers for itself only with bets on both sides of an
            # edge; otherwise it falls back to the pooled ceiling.
            enough = any(not row.get("reason") and not row.get("mid_short")
                         for row in info["checked"])
            info["reason"] = ("big edges did about as well as the books said" if enough
                              else f"need {int(min_n)} game groups past {EDGE_CEILS[0] * 100:g} pts")
            if sport != "*" and enough:
                # Enough games here and big edges held up: no ceiling for this
                # sport, rather than borrowing the pooled one.
                out[sport] = 0.0
        report[sport] = info
    STATE["edge_ceiling"] = out
    LAST_EDGE_CEIL.clear()
    LAST_EDGE_CEIL.update(report)
    return out, report


def edge_ceiling(sport):
    """The learned edge ceiling for a sport (0-1), or None when it is off."""
    e = STATE.get("edge_ceiling") if isinstance(STATE.get("edge_ceiling"), dict) else {}
    c = e.get(_key(sport))
    c = _finite(e.get("*") if c is None else c)
    return c if c is not None and 0 < c <= 0.5 else None


def kind_scores_by_day(rows, days=7, tz_hours=-5):
    """Player and team props, app vs books, per game day (Eastern by
    default), newest `days` days. {kind: [(YYYY-MM-DD, n, final, market)]}
    oldest day first."""
    from datetime import datetime, timedelta, timezone
    acc = defaultdict(lambda: [0, 0.0, 0.0])
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss", "hit"):
            continue
        p = _prob(r.get("prob_db", r.get("prob")))
        m = _prob(r.get("market_prob"))
        if p is None or m is None:
            continue
        try:
            ct = datetime.fromisoformat(str(r.get("commence_time")).replace("Z", "+00:00"))
            if ct.tzinfo is None:
                ct = ct.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        day = (ct + timedelta(hours=tz_hours)).date().isoformat()
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        a = acc[(prop_kind(r.get("market")), day)]
        a[0] += 1
        a[1] += (p - y) ** 2
        a[2] += (m - y) ** 2
    out = defaultdict(list)
    for (kind, day), a in sorted(acc.items(), key=lambda kv: kv[0][1]):
        out[kind].append((day, a[0], round(a[1] / a[0], 4), round(a[2] / a[0], 4)))
    return {k: v[-days:] for k, v in out.items()}


def change_effects(rows, changes, before_days=7, now=None):
    """For each training change (iso time, label): app vs books on graded
    bets priced before it (the `before_days` before) and after it. A bet's
    time is its board_pulled_at, else its commence_time. Gap = app Brier
    minus books Brier, so negative means the app was closer.
    [{"at", "label", "before": (n, gap), "after": (n, gap)}]"""
    from datetime import datetime, timedelta, timezone

    def _ts(v):
        try:
            t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        except Exception:
            return None
    graded = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss", "hit"):
            continue
        p = _prob(r.get("prob_db", r.get("prob")))
        m = _prob(r.get("market_prob"))
        t = _ts(r.get("board_pulled_at")) or _ts(r.get("commence_time"))
        if p is None or m is None or t is None:
            continue
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        graded.append((t, (p - y) ** 2 - (m - y) ** 2))
    out = []
    for at, label in changes or []:
        t0 = _ts(at)
        if t0 is None:
            continue
        b = [g for t, g in graded if t0 - timedelta(days=before_days) <= t < t0]
        a = [g for t, g in graded if t >= t0]
        out.append({"at": at, "label": label,
                    "before": (len(b), round(sum(b) / len(b), 4) if b else None),
                    "after": (len(a), round(sum(a) / len(a), 4) if a else None)})
    return out


def kind_scores(rows):
    """Brier score of the shipped number, the books and the stats model, for
    player props and team props, on graded rows that carry all three. Lower
    is better. {kind: {"n", "final", "market", "model"}}"""
    acc = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("result") not in ("win", "loss", "hit"):
            continue
        p = _prob(r.get("prob_db", r.get("prob")))
        m, raw = _prob(r.get("market_prob")), _prob(r.get("model_prob"))
        if p is None or m is None or raw is None:
            continue
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        a = acc.setdefault(prop_kind(r.get("market")), [0, 0.0, 0.0, 0.0])
        a[0] += 1
        a[1] += (p - y) ** 2
        a[2] += (m - y) ** 2
        a[3] += (raw - y) ** 2
    return {k: {"n": a[0], "final": round(a[1] / a[0], 4), "market": round(a[2] / a[0], 4),
                "model": round(a[3] / a[0], 4)} for k, a in acc.items() if a[0]}


# ---------- the sim's Over/Under lean ----------
SIM_LEAN_K = 60          # shrink: a lean measured on n groups keeps n/(n+K) of itself
SIM_LEAN_MAX = 0.08      # never move the sim more than 8 points
MIN_SIM_LEAN_N = 40


def _sim_src(r):
    bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
    return "full" if _prob(bp.get("_meta_raw_sim_prob")) is not None else "light"


def _fit_lean(xs, ws, groups, min_n):
    tr, ho = blocked_split(groups)
    n_tr, n_ho = n_eff([ws[i] for i in tr]), n_eff([ws[i] for i in ho])
    info = {"n": round(n_eff(ws)), "n_train": round(n_tr), "n_holdout": round(n_ho)}
    if n_tr < min_n or n_ho < 15:
        return None, {**info, "adopted": False, "reason": f"need {min_n} in the training slice"}
    tw = sum(ws[i] for i in tr)
    raw = sum(ws[i] * (xs[i][1] - xs[i][0]) for i in tr) / tw if tw else 0.0
    d = max(-SIM_LEAN_MAX, min(SIM_LEAN_MAX, raw * n_tr / (n_tr + SIM_LEAN_K)))
    hold = [xs[i] for i in ho]
    hw = [ws[i] for i in ho]
    base = _wbrier(hold, lambda x: x[0], hw)
    new = _wbrier(hold, lambda x: min(0.98, max(0.02, x[0] + d)), hw)
    info.update(shift=round(d, 4), holdout=round(new, 5), before=round(base, 5))
    ok, ginfo = lean_gate(([xs[i][1] - xs[i][0] for i in tr], [ws[i] for i in tr], [groups[i] for i in tr]),
                          ([x[1] - x[0] for x in hold], hw, [groups[i] for i in ho]))
    info.update({k: v for k, v in ginfo.items() if k != "reason"})
    if abs(d) >= 0.005 and new < base - ADOPT_MARGIN_BRIER:
        if ok:
            return round(d, 4), {**info, "adopted": True}
        return None, {**info, "adopted": False, "reason": ginfo["reason"]}
    return None, {**info, "adopted": False, "reason": "no steady lean on the newest games"}


def fit_sim_lean(rows, min_n=MIN_SIM_LEAN_N):
    """How far the sim's Over chance runs off what Overs actually did, per
    (sport, market, sim kind), with a (sport, "*", kind) fallback. Learned in
    Over space (an Under is its Over turned around), shrunk toward no shift and
    kept only when the newest games agree. Rows oldest first; sim_prob is the
    sim's own number before this correction."""
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_SIM_LEAN_N
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")
            and _prob(r.get("sim_prob")) is not None and r.get("side") in OU_SIDES]
    by = defaultdict(list)
    for r, gw in zip(rows, group_weights(rows)):
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        s, y, _m = over_space(_prob(r["sim_prob"]), y, None, r.get("side"))
        src, sport = _sim_src(r), _key(r.get("sport"))
        item = ((s, y), gw, r.get("event_id") or None)
        by[(sport, _key(r.get("market")), src)].append(item)
        by[(sport, "*", src)].append(item)
    out, report = {}, {}
    for key, items in by.items():
        d, info = _fit_lean([i[0] for i in items], [i[1] for i in items], [i[2] for i in items], min_n)
        report["|".join(key)] = info
        if d is not None:
            out[key] = d
        elif key[1] != "*" and "need" not in (info.get("reason") or ""):
            # Enough bets and no steady lean: this market keeps the sim as is
            # rather than borrowing the sport-wide shift.
            out[key] = 0.0
    STATE["sim_lean"] = out
    LAST_SIM_LEAN.clear()
    LAST_SIM_LEAN.update(report)
    return out, report


def sim_lean(sport, market, full):
    """Over-space shift learned for this sim, or 0.0."""
    lean = STATE.get("sim_lean") if isinstance(STATE.get("sim_lean"), dict) else {}
    src = "full" if full else "light"
    d = lean.get((_key(sport), _key(market), src))
    if d is None:
        d = lean.get((_key(sport), "*", src))
    d = _finite(d)
    return max(-SIM_LEAN_MAX, min(SIM_LEAN_MAX, d)) if d is not None else 0.0


def correct_sim(p_side, side, sport, market, full):
    """The sim's chance for this side after its learned lean. p_side and the
    result are 0-1."""
    p = _prob(p_side)
    if p is None:
        return None
    d = sim_lean(sport, market, full)
    if not d:
        return p
    over = side not in UNDER_SIDES
    po = p if over else 1 - p
    po = min(0.98, max(0.02, po + d))
    return po if over else 1 - po


# ---------- calibration nudge on the shipped number ----------
# Graded picks Nov 27 - Dec 17 2026: NBA HIGH picks said about 70% and won
# about 65%; NBA Points Overs and NFL receiving-yards Overs ran a few points
# hot too. The guard and fade work on the distance from the books; this is the
# last small step, in Over space (an Under is its Over turned around), learned
# per (sport, market) with a sport-wide fallback, shrunk hard toward no change,
# never more than 3 points, and kept only when the newest games agree. It is
# learned on the number before the nudge, saved with every bet, never on its
# own output.
NUDGE_K = 200            # a lean measured on n groups keeps n/(n+K) of itself
NUDGE_MAX = 0.03         # never move the shipped number more than 3 points
MIN_NUDGE_N = 200        # effective (game, player, stat) groups in the training slice
NUDGE_Z = 2.0            # how clear the training slice's lean must be, in standard errors
STATE.setdefault("nudge", {})
LAST_NUDGE = {}


def _pre_nudge(r):
    """The number before the nudge: saved since the nudge shipped, else the
    saved prob (older rows had no nudge, so the two were the same)."""
    bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
    p = _prob(bp.get("_meta_p_pre_nudge"))
    return p if p is not None else _prob(r.get("prob_db", r.get("prob")))


def _shipped(x, d, cap):
    """What core ships for an Over-space (p, market, hit) bet with shift d:
    the nudge, then kept inside the guard's distance from the books (a number
    already outside may only come back toward them), as core does."""
    p, m = x[0], x[1]
    q = min(0.99, max(0.01, p + d))
    if m is not None and cap is not None:
        q = min(max(q, min(m - cap, p)), max(m + cap, p))
    return q


def _fit_nudge(xs, ws, groups, min_n, cap=None):
    tr, ho = blocked_split(groups)
    n_tr, n_ho = n_eff([ws[i] for i in tr]), n_eff([ws[i] for i in ho])
    info = {"n": round(n_eff(ws)), "n_train": round(n_tr), "n_holdout": round(n_ho)}
    if n_tr < min_n or n_ho < 30:
        return None, {**info, "adopted": False, "reason": f"need {int(min_n)} in the training slice"}
    tw = sum(ws[i] for i in tr)
    raw = sum(ws[i] * (xs[i][2] - xs[i][0]) for i in tr) / tw if tw else 0.0
    d = max(-NUDGE_MAX, min(NUDGE_MAX, raw * n_tr / (n_tr + NUDGE_K)))
    hold, hw = [xs[i] for i in ho], [ws[i] for i in ho]

    def before(x):
        return x[0]

    def after(x):
        # Scored on what would ship, guard cap included, not the raw shift.
        return _shipped(x, d, cap)

    base, new = _wbrier(hold, before, hw), _wbrier(hold, after, hw)
    base_ll, new_ll = _wlogloss(hold, before, hw), _wlogloss(hold, after, hw)
    # The newest games have to lean the same way on their own.
    hwt = sum(hw)
    lean_ho = sum(w * (x[2] - x[0]) for x, w in zip(hold, hw)) / hwt if hwt else 0.0
    info.update(shift=round(d, 4), newest_lean=round(lean_ho, 4),
                holdout=round(new, 5), before=round(base, 5))
    # A pure lean gains little Brier even when it is real, so the bar is a
    # clear lean on the training slice (2+ standard errors) that the newest
    # games share and score better with, not the usual Brier margin.
    # The lean is tested across games, on both slices: one game's props lean together, so
    # the ladder count overstates how much evidence a lean rests on (see lean_gate).
    ok, ginfo = lean_gate(([xs[i][2] - xs[i][0] for i in tr], [ws[i] for i in tr], [groups[i] for i in tr]),
                          ([x[2] - x[0] for x in hold], hw, [groups[i] for i in ho]), z=NUDGE_Z)
    info.update({k: v for k, v in ginfo.items() if k != "reason"})
    if abs(d) >= 0.005 and lean_ho * d > 0 and new < base and new_ll <= base_ll + LOGLOSS_GUARD:
        if ok:
            return round(d, 4), {**info, "adopted": True}
        return None, {**info, "adopted": False, "reason": ginfo["reason"]}
    return None, {**info, "adopted": False, "reason": "no steady lean on the newest games"}


def fit_nudge(rows, min_n=MIN_NUDGE_N):
    """Learn the Over-space nudge per (sport, market) and per sport ("*"),
    from graded rows oldest first. Needs the number before the nudge and the
    result; Over/Under (and Yes/No) bets only."""
    min_n = _finite(min_n)
    min_n = max(0.0, min_n) if min_n is not None else MIN_NUDGE_N
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("result") in ("win", "loss", "hit")
            and r.get("side") in OU_SIDES and _pre_nudge(r) is not None]
    by = defaultdict(list)
    for r, gw in zip(rows, group_weights(rows)):
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        mk = r.get("prob_market")
        mk = _prob(mk if mk is not None else r.get("market_prob"))
        p, y, m = over_space(_pre_nudge(r), y, mk, r.get("side"))
        sport = _key(r.get("sport"))
        item = ((p, m, y), gw, r.get("event_id") or None)
        by[(sport, _key(r.get("market")))].append(item)
        by[(sport, "*")].append(item)
    out, report = {}, {}
    for key, items in by.items():
        d, info = _fit_nudge([i[0] for i in items], [i[1] for i in items],
                             [i[2] for i in items], min_n,
                             # score with the cap the live nudge is clipped by (core uses
                             # guard_spec(sport, market)); the sport cap is 5x wider on
                             # totals/period lines and overstated the held-out gain
                             guard_spec(key[0], key[1] if key[1] != "*" else None)[0])
        report["|".join(key)] = info
        if d is not None:
            out[key] = d
        elif key[1] != "*" and "need" not in (info.get("reason") or ""):
            # Enough bets here and no steady lean: no nudge for this market,
            # rather than borrowing the sport-wide one.
            out[key] = 0.0
    STATE["nudge"] = out
    LAST_NUDGE.clear()
    LAST_NUDGE.update(report)
    return out, report


def nudge_shift(sport, market):
    """Over-space shift learned for this sport and market, or 0.0."""
    n = STATE.get("nudge") if isinstance(STATE.get("nudge"), dict) else {}
    d = n.get((_key(sport), _key(market)))
    if d is None:
        d = n.get((_key(sport), "*"))
    d = _finite(d)
    return max(-NUDGE_MAX, min(NUDGE_MAX, d)) if d is not None else 0.0


def nudge(p, side, sport, market):
    """The shipped chance after the nudge. Only Over/Under and Yes/No bets
    move; None in, None out."""
    p = _prob(p)
    if p is None:
        return None
    d = nudge_shift(sport, market)
    if not d or side not in OU_SIDES:
        return round(p, 4)
    over = side not in UNDER_SIDES
    po = p if over else 1 - p
    po = min(0.99, max(0.01, po + d))
    return round(po if over else 1 - po, 4)


# ---------- players and teammates out (fit_player_bias) ----------
# Every graded board row has the player, his market, the side, the chance
# the app shipped and the result. Two adaptive corrections come out of that,
# both in over space (an Under row is its Over mirrored) and both held out:
#
# OUT_BIAS: when teammates are out the stats model adds a fixed +2% per
#   teammate to his projection (model.py) and leans on games they missed.
#   Whether that over- or under-shoots is learned per sport and per count
#   out (1, 2, 3+), from rows stamped _meta_mates_out (saved since this was
#   added; older rows carry no count and are left out, never read as zero).
# PLAYER_BIAS: some players' props run hotter or colder than their numbers
#   for a stretch (a role change, a minutes cap, books shading a star). Each
#   (sport, player, market) gets a logit offset = one Newton step of a
#   logistic intercept from 0 with a Gaussian prior of strength PLAYER_K,
#   so a player with a few games barely moves and only a long, consistent
#   streak earns a real offset (capped). His alt lines in one game count as
#   one game. Fitted on top of OUT_BIAS so the two never count one effect twice.
#
# Gate (per sport, each correction on its own): fit on the oldest 70% of
# games (event-blocked), adopt only if the newest 30% beats the uncorrected
# chance on Brier by 2 paired SEs and a floor, without losing log-loss.
# Adopted offsets are then refit on all rows. The fit reads the chance from
# before this step (_meta_p_pre_player), so it never learns from itself.
PLAYER_BIAS = {}      # "sport|player|market" -> over-space logit offset
OUT_BIAS = {}         # "sport|1" / "sport|2" / "sport|3" -> over-space logit offset
ABSENT_BIAS = {}      # "sport|absent player|market" -> offset for HIS TEAMMATES' props when he's out
OPP_ABSENT_BIAS = {}  # "sport|absent opponent|market" -> offset for props AGAINST his team when he's out
ABSENT_K = 30.0
ABSENT_MIN_GAMES = 4  # games he missed (with teammates' props graded) before he can carry one
PLAYER_K = 40.0       # prior strength (effective games) toward no offset
PLAYER_MIN_GAMES = 8  # games before a player can carry an offset at all
PLAYER_CAP = 0.35     # largest offset, logit (about 8.5 points at 50%)
OUT_K = 60.0
OUT_MIN_ROWS = 150.0  # effective rows per sport in the training slice
LAST_PLAYER = {}
PLAYER_HALF_LIFE_D = 60.0  # older graded games count less (roles, rotations and shading change)
# The same four layers learned on the full-roster sim's own chance (its saved
# post-CAL number, before any of this), applied to the sim before it is blended
# in: the sim moves minutes when someone sits but not usage, and this is where
# graded results teach it which absences it under- or over-prices.
SIM_OUT_BIAS, SIM_ABSENT_BIAS, SIM_OPP_ABSENT_BIAS, SIM_PLAYER_BIAS = {}, {}, {}, {}
LAST_SIM_PLAYER = {}
STORES = {
    "shipped": {"out": OUT_BIAS, "absent": ABSENT_BIAS, "opp": OPP_ABSENT_BIAS, "player": PLAYER_BIAS,
                "report": LAST_PLAYER},
    "sim": {"out": SIM_OUT_BIAS, "absent": SIM_ABSENT_BIAS, "opp": SIM_OPP_ABSENT_BIAS,
            "player": SIM_PLAYER_BIAS, "report": LAST_SIM_PLAYER},
}


def _norm_name(s):
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum())


def _out_bucket(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    return None if n < 0 else (0 if n == 0 else min(n, 3))


def _base_market(mk):
    # "1st Quarter Points" style period markets keep their own key.
    return _key(mk)


def player_key(sport, player, market):
    return f"{_key(sport)}|{_norm_name(player)}|{_base_market(market)}"


def absent_key(sport, absent, market):
    return f"{_key(sport)}|{_norm_name(absent)}|{_base_market(market)}"


def player_offset(sport, player, market, n_out=None, out_keys=None, opp_keys=None, source="shipped"):
    """Total over-space logit offset for this player/market tonight: his own,
    the count of teammates out, each specific teammate out, and each
    specific opponent out (a missing stopper or rim protector).
    source "sim": the offsets learned on the full-roster sim's own chance."""
    st_ = STORES.get(source) or STORES["shipped"]
    d = st_["player"].get(player_key(sport, player, market), 0.0)
    b = _out_bucket(n_out)
    if b:
        d += st_["out"].get(f"{_key(sport)}|{b}", 0.0)
    for k in out_keys or ():
        d += st_["absent"].get(absent_key(sport, k, market), 0.0)
    for k in opp_keys or ():
        d += st_["opp"].get(absent_key(sport, k, market), 0.0)
    return max(-2 * PLAYER_CAP, min(2 * PLAYER_CAP, d))


def player_adjust(p, sport, player, market, side, n_out=None, out_keys=None, opp_keys=None,
                  source="shipped"):
    """The chance after the learned player / who's-out offsets (0-1)."""
    p = _finite(p)
    if p is None or not (0 < p < 1) or side not in OU_SIDES:
        return p
    d = player_offset(sport, player, market, n_out, out_keys, opp_keys, source)
    if not d:
        return p
    over = side in ("Over", "Yes")
    po = p if over else 1 - p
    po = _sigmoid(_logit(min(0.99, max(0.01, po))) + d)
    return round(min(0.99, max(0.01, po if over else 1 - po)), 4)


def _age_days(r, newest):
    try:
        t = datetime.fromisoformat(str(r.get("commence_time")).replace("Z", "+00:00"))
        return max(0.0, (newest - t).total_seconds() / 86400)
    except (TypeError, ValueError):
        return 0.0


def _player_items(rows, source="shipped"):
    """[(over p, over y, row, n_out bucket, teammate keys, opponent keys, recency weight)]
    oldest first. source "sim": the full-roster sim's saved chance (rows without one skip)."""
    out = []
    for r in rows or []:
        res, side = r.get("result"), r.get("side")
        if res not in ("win", "loss", "hit") or side not in OU_SIDES or not r.get("selection"):
            continue
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        if source == "sim":
            p = _prob(bp.get("_meta_raw_sim_prob"))
        else:
            p = _prob(bp.get("_meta_p_pre_player"))
            if p is None:
                p = _prob(r.get("prob"))
        if p is None:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        over = side in ("Over", "Yes")
        ks = bp.get("_meta_mates_out_keys")
        ks = tuple(_norm_name(k) for k in ks if k) if isinstance(ks, (list, tuple)) else None
        oks = bp.get("_meta_opp_out_keys")
        oks = tuple(_norm_name(k) for k in oks if k) if isinstance(oks, (list, tuple)) else None
        out.append((p if over else 1 - p, y if over else 1 - y, r, _out_bucket(bp.get("_meta_mates_out")),
                    ks, oks))
    times = []
    for it in out:
        try:
            times.append(datetime.fromisoformat(str(it[2].get("commence_time")).replace("Z", "+00:00")))
        except (TypeError, ValueError):
            pass
    newest = max(times) if times else None
    return [it + ((0.5 ** (_age_days(it[2], newest) / PLAYER_HALF_LIFE_D)) if newest else 1.0,)
            for it in out]


def _intercepts(items, key_fn, k, min_groups, cap, base_fn=None):
    """{key: offset}: one Newton step per key of a logistic intercept from 0,
    shrunk by a Gaussian prior. Rows of one game for a key share weight 1.

    The prior strength is empirical Bayes: tau^2 (how much true offsets vary
    between keys) is estimated from the spread of the raw offsets minus their
    sampling noise, and K = 1/tau^2, never below k. When the raw offsets are
    no wider than noise, tau^2 is 0 and nothing gets an offset.

    The noise is measured from how a key's own games differ from each other.
    Assuming 1/den instead (one plain bet per game) was right for a player's
    own offset but several times too big for an absent player: his game's value
    is an average over all his teammates' props, split between everyone who
    was out. tau^2 then came out at 0 every time and no absence could ever be
    learned (Dec 25 2026)."""
    acc = {}
    for i, it in enumerate(items):
        keys = key_fn(it)
        if not keys:
            continue
        keys = [keys] if isinstance(keys, str) else list(keys)
        ev = it[2].get("event_id") or ("row", i)
        for key in keys:
            # A row with two absences splits its weight between them.
            rw = it[6] if len(it) > 6 else 1.0
            acc.setdefault(key, {}).setdefault(ev, []).append((it, rw / len(keys)))
    stats = {}
    for key, evs in acc.items():
        if len(evs) < min_groups:
            continue
        num = den = 0.0
        games = []   # each game's (sum of misses, information)
        for rows_ in evs.values():
            w = 1.0 / len(rows_)
            gn = gd = 0.0
            for it, wk in rows_:
                p = base_fn(it) if base_fn else it[0]
                gn += w * wk * (it[1] - p)
                gd += w * wk * p * (1 - p)
            num, den = num + gn, den + gd
            games.append((gn, gd))
        if den > 0:
            raw, g = num / den, len(games)
            # Noise in this key's sum, from its games' own scatter around its offset.
            var = sum((gn - raw * gd) ** 2 for gn, gd in games) * g / (g - 1.0) if g > 1 else den
            stats[key] = (num, den, var)
    if not stats:
        return {}
    # Pooled over keys: one key's handful of games says little about its own noise.
    # c = noise as a share of den, what one plain bet per game would give (c = 1).
    c = sum(v for _n, _d, v in stats.values()) / sum(d for _n, d, _v in stats.values())
    c = max(c, 0.02)
    # Method of moments: E[raw^2] = tau^2 + c/den.
    excess = [(n / d) ** 2 - c / d for n, d, _v in stats.values()]
    tau2 = sum(excess) / len(excess)
    if tau2 <= 0:
        return {}
    kk = max(k, 1.0 / tau2)
    out = {}
    for key, (num, den, _v) in stats.items():
        # num / den shrunk by its real information, den / c.
        d = num / den * (den / c) / (den / c + kk)
        if abs(d) >= 0.005:
            out[key] = max(-cap, min(cap, d))
    return out


def _gate(items, tr_i, ho_i, fit_fn, apply_fn, base_fn=None):
    """Fit on train indices, judge on holdout against base_fn (default: the
    chance as shipped). Returns (adopted, info)."""
    tr = [items[i] for i in tr_i]
    ho = [items[i] for i in ho_i]
    offs = fit_fn(tr)
    hw = group_weights([it[2] for it in ho])
    pairs = [(((base_fn(it) if base_fn else it[0]), apply_fn(it, offs)), it[1]) for it in ho]
    base = _wbrier([(a, y) for (a, _), y in pairs], lambda x: x[0], hw)
    new = _wbrier([(b, y) for (_, b), y in pairs], lambda x: x[0], hw)
    base_ll = _wlogloss([(a, y) for (a, _), y in pairs], lambda x: x[0], hw)
    new_ll = _wlogloss([(b, y) for (_, b), y in pairs], lambda x: x[0], hw)
    ev = lambda it: (it[2].get("event_id") or None) if isinstance(it[2], dict) else None
    gok, ginfo = game_gate([(a - y) ** 2 - (b - y) ** 2 for (a, b), y in pairs], hw, [ev(it) for it in ho],
                           [ev(it) for it in tr], moves=[b - a for (a, b), _y in pairs])
    margin = max(ADOPT_MARGIN_BRIER, GAME_Z * (ginfo.get("gain_se") or 0.0))
    touched = sum(1 for (a, b), _ in pairs if abs(a - b) > 1e-9)
    info = {"keys": len(offs), "holdout": base if base is None else round(new, 5),
            "prior": base if base is None else round(base, 5), "margin": round(margin, 5),
            "holdout_rows_moved": touched, **{k: v for k, v in ginfo.items() if k != "reason"}}
    ok = base is not None and new < base - margin and new_ll <= base_ll + LOGLOSS_GUARD and gok
    if not gok and base is not None and new < base:
        info["reason"] = ginfo["reason"]
    return ok, info


def fit_player_bias(rows, source="shipped"):
    """Learn the who's-out layers then PLAYER_BIAS per sport (see the block
    comment), on the shipped chance or (source "sim") the sim's own chance.
    Rows oldest first. Returns {sport: {layer: adopted}}."""
    items = _player_items(rows, source)
    by = {}
    for it in items:
        by.setdefault(_key(it[2].get("sport")), []).append(it)
    out_all, ab_all, op_all, pl_all, report = {}, {}, {}, {}, {}
    for sport, its in by.items():
        groups = [it[2].get("event_id") or None for it in its]
        tr_i, ho_i = blocked_split(groups)
        # Built once: inside the counts below, a set per row made this fit
        # four times slower each time the graded history doubled.
        tr_set, ho_set = set(tr_i), set(ho_i)
        gw = group_weights([it[2] for it in its])
        n_tr = n_eff([gw[i] for i in tr_i])
        n_ho = n_eff([gw[i] for i in ho_i])
        rep = {"n": len(its), "n_train": round(n_tr), "n_holdout": round(n_ho)}

        def out_key(it):
            return f"{sport}|{it[3]}" if it[3] else None

        def fit_out(sub):
            return _intercepts(sub, out_key, OUT_K, 30, PLAYER_CAP)

        def apply_out(it, offs):
            d = offs.get(out_key(it), 0.0) if out_key(it) else 0.0
            return _sigmoid(_logit(min(0.99, max(0.01, it[0]))) + d) if d else it[0]

        stamped = [i for i in range(len(its)) if its[i][3] is not None]
        out_offs = {}
        if n_eff([gw[i] for i in stamped if i in tr_set]) >= OUT_MIN_ROWS and \
                n_eff([gw[i] for i in ho_i if its[i][3] is not None]) >= 50:
            ok, info = _gate(its, tr_i, ho_i, fit_out, apply_out)
            rep["out"] = {**info, "adopted": ok}
            if ok:
                out_offs = fit_out(its)
        else:
            rep["out"] = {"adopted": False, "reason": "need more graded rows with teammates-out stamped"}

        def ab_keys(it):
            mk = _base_market(it[2].get("market"))
            return [f"{sport}|{k}|{mk}" for k in (it[4] or ())] or None

        def fit_ab(sub):
            return _intercepts(sub, ab_keys, ABSENT_K, ABSENT_MIN_GAMES, PLAYER_CAP,
                               base_fn=lambda it: apply_out(it, out_offs))

        def apply_ab(it, offs):
            p = apply_out(it, out_offs)
            d = sum(offs.get(k, 0.0) for k in (ab_keys(it) or ()))
            d = max(-2 * PLAYER_CAP, min(2 * PLAYER_CAP, d))
            return _sigmoid(_logit(min(0.99, max(0.01, p))) + d) if d else p

        ab_offs = {}
        with_keys = [i for i in range(len(its)) if its[i][4]]
        # Effective (game-weighted) counts, not raw rows: alt lines of
        # one player's prop are one bet's worth of evidence, not twenty.
        if n_eff([gw[i] for i in with_keys if i in tr_set]) >= 200 and \
                n_eff([gw[i] for i in with_keys if i in ho_set]) >= 60:
            ok, info = _gate(its, tr_i, ho_i, fit_ab, apply_ab, base_fn=lambda it: apply_out(it, out_offs))
            rep["absent"] = {**info, "adopted": ok}
            if ok:
                ab_offs = fit_ab(its)
        else:
            rep["absent"] = {"adopted": False, "reason": "need more graded rows with who-was-out stamped"}

        def op_keys(it):
            mk = _base_market(it[2].get("market"))
            return [f"{sport}|{k}|{mk}" for k in (it[5] or ())] or None

        def fit_op(sub):
            return _intercepts(sub, op_keys, ABSENT_K, ABSENT_MIN_GAMES, PLAYER_CAP,
                               base_fn=lambda it: apply_ab(it, ab_offs))

        def apply_op(it, offs):
            p = apply_ab(it, ab_offs)
            d = sum(offs.get(k, 0.0) for k in (op_keys(it) or ()))
            d = max(-2 * PLAYER_CAP, min(2 * PLAYER_CAP, d))
            return _sigmoid(_logit(min(0.99, max(0.01, p))) + d) if d else p

        op_offs = {}
        with_opp = [i for i in range(len(its)) if its[i][5]]
        # Effective (game-weighted) counts, not raw rows: alt lines of
        # one player's prop are one bet's worth of evidence, not twenty.
        if n_eff([gw[i] for i in with_opp if i in tr_set]) >= 200 and \
                n_eff([gw[i] for i in with_opp if i in ho_set]) >= 60:
            ok, info = _gate(its, tr_i, ho_i, fit_op, apply_op, base_fn=lambda it: apply_ab(it, ab_offs))
            rep["opp"] = {**info, "adopted": ok}
            if ok:
                op_offs = fit_op(its)
        else:
            rep["opp"] = {"adopted": False, "reason": "need more graded rows with opponents-out stamped"}

        def pl_key(it):
            return f"{sport}|{_norm_name(it[2].get('selection'))}|{_base_market(it[2].get('market'))}"

        def fit_pl(sub):
            return _intercepts(sub, pl_key, PLAYER_K, PLAYER_MIN_GAMES, PLAYER_CAP,
                               base_fn=lambda it: apply_op(it, op_offs))

        def apply_pl(it, offs):
            p = apply_op(it, op_offs)
            d = offs.get(pl_key(it), 0.0)
            return _sigmoid(_logit(min(0.99, max(0.01, p))) + d) if d else p

        if n_tr >= MIN_TRAIN * 3 and n_ho >= MIN_TRAIN:
            # Judged against the out-adjusted chance: the player offset has
            # to earn its own keep on top of the teammates-out correction.
            ok, info = _gate(its, tr_i, ho_i, fit_pl, apply_pl, base_fn=lambda it: apply_op(it, op_offs))
            rep["player"] = {**info, "adopted": ok}
            if ok:
                pl_all.update(fit_pl(its))
        else:
            rep["player"] = {"adopted": False, "reason": "need more graded rows"}
        out_all.update(out_offs)
        ab_all.update(ab_offs)
        op_all.update(op_offs)
        report[sport] = rep
    st_ = STORES[source]
    for name, vals in (("out", out_all), ("absent", ab_all), ("opp", op_all), ("player", pl_all),
                       ("report", report)):
        st_[name].clear()
        st_[name].update(vals)
    return {s: {"out": bool(r.get("out", {}).get("adopted")),
                "absent": bool(r.get("absent", {}).get("adopted")),
                "opp": bool(r.get("opp", {}).get("adopted")),
                "player": bool(r.get("player", {}).get("adopted"))} for s, r in report.items()}


def absent_bias_top(sport=None, n=10, opp=False):
    """The absences that move teammates (or, opp=True, opponents) most, for the Settings report."""
    src = OPP_ABSENT_BIAS if opp else ABSENT_BIAS
    items = [(k, v) for k, v in src.items() if not sport or k.startswith(f"{_key(sport)}|")]
    items.sort(key=lambda kv: -abs(kv[1]))
    return items[:n]


def player_bias_top(sport=None, n=10):
    """The biggest adopted player offsets, for the Settings report."""
    items = [(k, v) for k, v in PLAYER_BIAS.items() if not sport or k.startswith(f"{_key(sport)}|")]
    items.sort(key=lambda kv: -abs(kv[1]))
    return items[:n]
