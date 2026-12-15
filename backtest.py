"""Point-in-time backtest harness over graded boards.

Replays graded rows using ONLY what was saved before tip: checks, probs,
lines, prices, verdicts, board_pulled_at. Rows pulled at/after commence
are excluded (leakage), rows without a pull timestamp are counted and
flagged. Candidates are scored walk-forward by date: parameters for a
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
    bp = row.get("book_probs") if isinstance(row.get("book_probs"), dict) else {}
    for k in ("p_cal", "p_canonical", "prob_canonical", "true_prob", "prob"):
        for src in (row, bp):
            v = _prob(src.get(k) if k in src else src.get("_meta_" + k))
            if v is not None:
                return v
    return None


def _sim_p(row):
    bp = row.get("book_probs") if isinstance(row.get("book_probs"), dict) else {}
    for v in (bp.get("_meta_raw_sim_prob"), row.get("raw_sim_prob"), row.get("sim_prob")):
        p = _prob(v)
        if p is not None:
            return p
    return None


def point_in_time(rows):
    """(usable oldest-first, stats). Excludes post-tip pulls."""
    usable, leaked, unstamped = [], 0, 0
    for r in rows or []:
        if _y(r) is None:
            continue
        pulled, start = r.get("board_pulled_at"), r.get("commence_time")
        if pulled and start and str(pulled) >= str(start):
            leaked += 1
            continue
        if not pulled:
            unstamped += 1
        usable.append(r)
    usable.sort(key=lambda r: (str(r.get("commence_time") or ""),
                               str(r.get("pick_key") or "")))
    return usable, {"rows": len(usable), "leaked_excluded": leaked,
                    "unstamped": unstamped}


def metrics(pairs):
    """pairs: [(p, y, w, clv_or_None)] -> log-loss/Brier/ECE/CLV."""
    pairs = [(min(0.999, max(0.001, p)), y, w, c) for p, y, w, c in pairs
             if p is not None and y is not None]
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
    try:
        price = float(price)
    except (TypeError, ValueError):
        return None
    implied = (-price / (-price + 100)) if price < 0 else (100 / (price + 100))
    return close - implied


def _event_key(r):
    return str(r.get("event_id") or r.get("commence_time") or r.get("pick_key") or "")

def _fold_bounds(rows, folds):
    """Expanding folds blocked by event: an event never splits train/test."""
    n=len(rows); bounds=[]
    for i in range(folds):
        lo=int(n*(i+1)/(folds+1)); hi=int(n*(i+2)/(folds+1)) if i<folds-1 else n
        while 0<lo<n and _event_key(rows[lo])==_event_key(rows[lo-1]): lo+=1
        while 0<hi<n and _event_key(rows[hi])==_event_key(rows[hi-1]): hi+=1
        if hi>lo and (not bounds or lo>bounds[-1][0]): bounds.append((lo,hi))
    return bounds


def run(rows, base_weights=None, folds=FOLDS, gate_ev=None):
    """Walk-forward backtest. base_weights: model.BASE_W for the weights
    candidate (skipped when None). gate_ev: EV threshold for gate candidate."""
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
            add("sim_cal", lambda r, a=alpha, b=beta: (
                sim_cal._sigmoid(a + b * sim_cal._logit(_sim_p(r)))
                if _sim_p(r) is not None else None))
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
             f"{pit.get('unstamped', 0)} without pull timestamp)."]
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
