"""Point-in-time backtest harness over graded boards.

Replays graded rows using ONLY what was saved before tip: checks, probs,
lines, prices, verdicts, and verifiable board/event timestamps. Rows pulled
at or after commence are excluded (leakage); rows with missing or malformed
pull/start timestamps are counted as unverifiable and excluded. Candidates are scored walk-forward by date: parameters for a
fold are fitted on earlier folds only, then scored on the fold.

Candidates:
- baseline: shipped canonical prob (p_canonical/p_cal/prob as saved)
- market: market_prob
- model: model_prob
- sim: saved sim prob
- weights: learn.reconstruct_prob with candidate check multipliers,
  fitted per fold via learn.walk_forward on the training slice
- sim_cal: residual CAL correction fitted per fold (sim_cal._gate on
  training samples, applied to the fold's sim probs)
- gate:<ev_min>: baseline restricted to rows whose saved EV/verdict
  clears a threshold (selection scoring, n reported)

Metrics per candidate per fold + pooled: n, log-loss, Brier, ECE, and
CLV (close_prob - implied(price)) where a qualifying close was saved.
Pure functions; jobs/backtest.py is the CLI, Record shows the summary.
"""
import math
from collections import defaultdict

import learn as learn_mod
import signals as signals_mod
import sim_cal
from pricing import canonical_prob, instant, time_key

FOLDS = 4


def _prob(v):
    return sim_cal._prob(v)


def _y(row):
    if row.get("result") in ("win", "hit"):
        return 1.0
    if row.get("result") == "loss":
        return 0.0
    return None


def _canonical(row):
    return canonical_prob(row)


def _sim_p(row):
    bp = row.get("book_probs") if isinstance(row.get("book_probs"), dict) else {}
    for v in (bp.get("_meta_raw_sim_prob"), row.get("raw_sim_prob"), row.get("sim_prob")):
        p = _prob(v)
        if p is not None:
            return p
    return None


def point_in_time(rows):
    """(verifiable pregame rows oldest-first, stats).

    A row is usable only when both the board-pull and event-start timestamps
    parse and the pull is strictly before tip. Missing or malformed timestamps
    cannot prove that features were available pregame, so they are excluded.
    """
    usable, leaked, unverifiable = [], 0, 0
    for r in rows or []:
        if not isinstance(r, dict) or _y(r) is None:
            continue
        pulled_at = instant(r.get("board_pulled_at"))
        commence_at = instant(r.get("commence_time"))
        if pulled_at is None or commence_at is None:
            unverifiable += 1
            continue
        if pulled_at >= commence_at:
            leaked += 1
            continue
        usable.append(r)
    usable.sort(key=lambda r: (time_key(r.get("commence_time")),
                               str(r.get("pick_key") or "")))
    return usable, {"rows": len(usable), "leaked_excluded": leaked,
                    "unstamped": unverifiable,
                    "unverifiable_excluded": unverifiable}


def metrics(pairs):
    """pairs: [(p, y, w, clv_or_None)] -> log-loss/Brier/ECE/CLV."""
    clean = []
    for pair in pairs or []:
        if not isinstance(pair, (tuple, list)) or len(pair) < 4:
            continue
        p, y, w, c = _prob(pair[0]), pair[1], learn_mod._weight(pair[2]), pair[3]
        if p is None or y not in (0.0, 1.0, 0, 1) or isinstance(y, bool) or w is None:
            continue
        c = learn_mod._finite(c)
        c = max(-1.0, min(1.0, c)) if c is not None else None
        clean.append((min(0.999, max(0.001, p)), float(y), w, c))
    pairs = clean
    if not pairs:
        return {"n": 0}
    den = sum(w for _p, _y, w, _c in pairs)
    ll = sum(w * (-(y * math.log(p) + (1 - y) * math.log(1 - p)))
             for p, y, w, _c in pairs) / den
    br = sum(w * (p - y) ** 2 for p, y, w, _c in pairs) / den
    bins = defaultdict(lambda: [0.0, 0.0, 0.0])
    for p, y, w, _c in pairs:
        b = bins[min(9, int(p * 10))]
        b[0] += w * p
        b[1] += w * y
        b[2] += w
    ece = sum(abs(v[0] - v[1]) for v in bins.values()) / den
    clvs = [(c, w) for _p, _y, w, c in pairs if c is not None]
    out = {"n": len(pairs), "n_eff": round(learn_mod.n_eff([w for _p, _y, w, _c in pairs]), 1),
           "log_loss": round(ll, 5), "brier": round(br, 5), "ece": round(ece, 4)}
    if clvs:
        out["clv_pp"] = round(100 * sum(c * w for c, w in clvs) / sum(w for _c, w in clvs), 2)
        out["clv_n"] = len(clvs)
    return out


def _clv(row):
    close = _prob(row.get("close_prob"))
    price = row.get("price")
    if close is None or price is None:
        return None
    from pricing import implied as _implied, valid_american
    if not valid_american(price):
        return None
    implied = _implied(price)
    if implied is None:
        return None
    return close - implied



def _fold_bounds(rows, folds):
    """Expanding folds blocked by event: an event never splits train/test.
    Test slices partition the scored tail exactly once -- a huge event
    snapping one fold forward must not make the next fold re-score rows,
    and rows without an event id are their own group, not one giant game."""
    rows = list(rows or [])
    n = len(rows)
    folds = int(folds) if isinstance(folds, (int, float)) and not isinstance(folds, bool) \
        and math.isfinite(folds) else FOLDS
    folds = max(1, min(20, folds))
    if n < 2:
        return []
    def key(i):
        r = rows[i] if isinstance(rows[i], dict) else {}
        g = r.get("event_id") or r.get("commence_time") or r.get("pick_key")
        return str(g) if g not in (None, "") else ("__row__", i)
    def snap(i):
        while 0 < i < n and key(i) == key(i - 1):
            i += 1
        return i
    edges = []
    for i in range(folds + 1):
        e = n if i == folds else snap(int(n * (i + 1) / (folds + 1)))
        if e and (not edges or e > edges[-1]):
            edges.append(e)
    if not edges or edges[-1] < n:
        edges.append(n)
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)
            if edges[i + 1] > edges[i]]


def run(rows, base_weights=None, folds=FOLDS, gate_ev=None):
    """Walk-forward backtest. base_weights: model.BASE_W for the weights
    candidate (skipped when None). gate_ev: EV threshold for gate candidate."""
    gate_ev = learn_mod._finite(gate_ev) if gate_ev is not None else None
    base_weights = base_weights if isinstance(base_weights, dict) else None
    usable, stats = point_in_time(rows)
    gw = learn_mod.group_weights(usable)
    report = {"point_in_time": stats, "folds": [], "pooled": {},
              # Steam/stale vs results/CLV (display only, never a gate).
              "signals": signals_mod.signal_slices(usable)}
    if len(usable) < 40:
        report["reason"] = f"{len(usable)} usable graded rows; need 40+ to backtest"
        return report
    pooled = defaultdict(list); paired = defaultdict(list)
    for lo, hi in _fold_bounds(usable, folds):
        train, test = usable[:lo], usable[lo:hi]
        test_gw = gw[lo:hi]
        cands = {}

        def add(name, fn):
            cands[name] = [(fn(r), _y(r), w, _clv(r))
                           for r, w in zip(test, test_gw)]

        add("baseline", _canonical)
        add("market", lambda r: _prob(r.get("market_prob")))
        add("model", lambda r: _prob(r.get("model_prob")))
        add("sim", _sim_p)
        if base_weights:
            weights, _rep = learn_mod.walk_forward(train, base_weights)
            mult = weights or {}
            add("weights" if weights else "weights_base", lambda r, m=mult: learn_mod.reconstruct_prob(
                r.get("model_checks") or {}, base_weights, multipliers=m))
        # Sim CAL candidate: residual fit on training samples only.
        # sim_cal.samples rows are 7-tuples (event_id last, for its own
        # event-blocked gate); this candidate only needs (p, y, weight).
        train_xs = [(p, y, w) for _b, _s, p, y, _t, w, _eid in sim_cal.samples(train)]
        alpha, beta, _info = sim_cal._gate(train_xs) if train_xs else (None, None, {})
        if alpha is not None:
            # The residual is fitted on the Over's chance (sim_cal.samples),
            # so an Under is corrected as its Over and turned back.
            def resid_p(r, a=alpha, b=beta):
                p = _sim_p(r)
                if p is None:
                    return None
                under = r.get("side") in learn_mod.UNDER_SIDES
                q = sim_cal._sigmoid(a + b * sim_cal._logit(1.0 - p if under else p))
                return 1.0 - q if under else q
            add("sim_cal", resid_p)
        # Direct over-space CAL candidate: per-bucket fit on training raw
        # rows only, applied to test rows carrying a raw_over. Buckets
        # without enough training raw rows simply don't score.
        raw_train = {}
        for b, _s, raw, y, _t, w, _e in sim_cal.over_samples(train):
            if sim_cal.DIRECT_TAIL <= raw <= 1.0 - sim_cal.DIRECT_TAIL:
                raw_train.setdefault(b, []).append((raw, y, w))
        direct_cal = {}
        for b, xs in raw_train.items():
            if b in sim_cal.DEFAULT_CAL and \
                    learn_mod.n_eff([x[2] for x in xs]) >= 100:
                direct_cal[b] = sim_cal.fit_direct(xs, sim_cal.DEFAULT_CAL[b])
        if direct_cal:
            def direct_p(r, cal_by_bucket=direct_cal):
                bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
                b = bp.get("_meta_cal_bucket")
                raw_over = _prob(bp.get("_meta_sim_raw_over"))
                if b not in cal_by_bucket or raw_over is None:
                    return None
                p_over = sim_cal._sigmoid(
                    sim_cal._cal_z(cal_by_bucket[b], sim_cal._logit(raw_over)))
                return p_over if r.get("side") in ("Over", "Yes") else 1.0 - p_over
            add("sim_cal_direct", direct_p)
        if gate_ev is not None:
            def gated(r):
                ev = r.get("ev")
                try:
                    return _canonical(r) if ev is not None and float(ev) >= gate_ev else None
                except (TypeError, ValueError):
                    return None
            add(f"gate_ev>={gate_ev:g}", gated)
        fold = {"train": lo, "test": hi - lo,
                "from": str(test[0].get("commence_time") or "")[:10],
                "to": str(test[-1].get("commence_time") or "")[:10],
                "candidates": {}}
        for name, pairs in cands.items():
            m = metrics(pairs)
            if m.get("n"):
                fold["candidates"][name] = m
                pooled[name].extend(pairs)
                # Paired common support vs baseline on identical rows.
                paired[name].extend([(p,y,w,c) for (p,y,w,c),(bp,by,bw,bc)
                    in zip(pairs,cands["baseline"]) if p is not None and bp is not None])
                paired[name+"_base"].extend([(bp,by,bw,bc) for (p,y,w,c),(bp,by,bw,bc)
                    in zip(pairs,cands["baseline"]) if p is not None and bp is not None])
        report["folds"].append(fold)
    report["pooled"] = {name: metrics(pairs) for name, pairs in pooled.items()
                        if metrics(pairs).get("n")}
    for name, m in report["pooled"].items():
        pm, bm = metrics(paired.get(name,[])), metrics(paired.get(name+"_base",[]))
        if pm.get("log_loss") is not None and bm.get("log_loss") is not None:
            m["vs_baseline_ll"] = round(pm["log_loss"] - bm["log_loss"], 5)
            m["paired_n"] = pm["n"]
    return report


def report_lines(report):
    if not report:
        return ["Backtest: not run yet."]
    pit = report.get("point_in_time") or {}
    lines = [f"Point-in-time backtest: {pit.get('rows', 0)} graded rows "
             f"({pit.get('leaked_excluded', 0)} post-tip excluded, "
             f"{pit.get('unstamped', 0)} unverifiable pregame timestamps)."]
    if report.get("reason"):
        lines.append(report["reason"])
        return lines
    for name, m in sorted((report.get("pooled") or {}).items(),
                          key=lambda kv: kv[1].get("log_loss", 9)):
        clv = f", CLV {m['clv_pp']:+.2f}pp (n={m['clv_n']})" if m.get("clv_n") else ""
        vs = (f", {m['vs_baseline_ll']:+.5f} vs baseline"
              if m.get("vs_baseline_ll") not in (None, 0) else "")
        lines.append(f"  {name}: n={m['n']} log-loss {m['log_loss']:.5f} "
                     f"Brier {m['brier']:.5f} ECE {m['ece']:.4f}{vs}{clv}")
    lines.extend(signals_mod.signal_report_lines(report.get("signals") or {}))
    return lines
