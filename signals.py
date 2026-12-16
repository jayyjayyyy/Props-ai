"""Display-only accuracy signals: steam and possible stale-book flags.

These do NOT change verdicts, probabilities, or gates — calibration and
check-weight learning already live in learn.py/core.py and are trained on
graded picks. These flags only surface, in the Tonight digest, rows whose
price pattern deserves a second look before betting:

  steam  the fair chance has moved >=3pp toward this side since the first
         snapshot (move_pp, from core.line_moves) and books still agree —
         sharp money moving with you. V2: not steam if the most recent
         snapshot interval is reversing hard (recent_move_pp < 0 with
         velocity <= -2pp/hr) — that move is already giving back.
  stale  a big edge (>=8% EV) while books disagree (Low agreement or wide
         spread) — the "best price" may be one slow book that hasn't moved
         yet; verify it actually exists before counting on it. V2 also
         flags it when the best book's quote lags the freshest quote by
         >=30m, or the best price beats the second book by >=4pp implied
         (one outlier book), even if the consensus looks calm.
"""
from datetime import datetime

from pricing import canonical_prob, instant, post_tip, time_key, valid_american


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _when(x):
    try:
        return datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def quote_lag_min(row):
    """Minutes the best book's quote lags the freshest quote, or None.
    Naive stamps read as UTC (pricing.instant), so a naive/aware pair
    still measures a lag instead of silently reporting none."""
    if not isinstance(row, dict):
        return None
    best = instant(row.get("best_quote_at"))
    fresh = instant(row.get("_quote_at")
                    if row.get("_quote_at") is not None
                    else row.get("quote_at"))
    if best is None or fresh is None:
        return None
    return max(0.0, (fresh - best).total_seconds() / 60.0)


def _agreement(row):
    v = row.get("agreement") if isinstance(row, dict) else None
    return v.strip().title() if isinstance(v, str) else ""


def steam_flag(row):
    if not isinstance(row, dict):
        return False
    move = _num(row.get("move_pp")) or 0
    if move < 3 or _agreement(row) not in ("High", "Medium"):
        return False
    vel = _num(row.get("move_velocity_pp_hr"))
    recent = _num(row.get("recent_move_pp"))
    if vel is not None and recent is not None and vel <= -2 and recent < 0:
        return False  # reversing: the early move is giving back
    return True


def stale_flag(row):
    if not isinstance(row, dict):
        return False
    ev = _num(row.get("ev")) or 0
    if ev < 8:
        return False
    if _agreement(row) == "Low" or (_num(row.get("spread_pp")) or 0) >= 8:
        return True
    lag = quote_lag_min(row)
    if lag is not None and lag >= 30:
        return True
    gap = _num(row.get("second_gap_pp"))
    return gap is not None and gap >= 4


def flag_label(row):
    if not isinstance(row, dict):
        return ""
    if stale_flag(row):
        lag = quote_lag_min(row)
        extra = f" (best quote {lag:.0f}m behind)" if lag is not None and lag >= 30 else ""
        return f"⚠️ possible stale book — verify price{extra}"
    if steam_flag(row):
        vel = _num(row.get("move_velocity_pp_hr"))
        extra = f" ({vel:+.1f}pp/hr lately)" if vel is not None and abs(vel) >= 0.5 else ""
        return f"💨 steam moving with this side{extra}"
    return ""


def effective_verdict(r):
    """A failed/pending blocking check overrides a PLAY stamp. Leaf-module
    home so digest, rank_best, auto_parlay and cards all agree."""
    if not isinstance(r, dict):
        return "NO"
    v = r.get("verdict")
    v = v.strip().upper() if isinstance(v, str) and v.strip() else "NO"
    if v == "OUT":
        return "OUT"
    checks = [c for c in (r.get("profile_checks") or [])
              if isinstance(c, dict)] \
        if isinstance(r.get("profile_checks"), (list, tuple)) else []
    if checks:
        if any(c.get("status") == "fail" and c.get("blocks", True) for c in checks):
            return "NO"
        if any(c.get("status") == "pending" and c.get("blocks", True) for c in checks):
            return "PENDING"
        return v
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    for pair in gates.values():
        status = pair[0] if isinstance(pair, (list, tuple)) and pair else None
        if status == "fail" and v == "PLAY":
            return "NO"
        if status == "pending" and v == "PLAY":
            return "PENDING"
    return v


def digest_counts(rows):
    """Tonight digest numbers from board rows (pure, testable)."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    return {
        "priced": len(rows),
        "play": sum(effective_verdict(r) == "PLAY" for r in rows),
        "high": sum(effective_verdict(r) == "HIGH" for r in rows),
        "pending": sum(effective_verdict(r) == "PENDING" for r in rows),
        "steam": sum(steam_flag(r) for r in rows),
        "stale": sum(stale_flag(r) for r in rows),
    }


# ---- Signal validation (display/report only; never gates a pick) ----
# Graded rows saved since the microstructure stamp carry _meta_steam /
# _meta_stale / _meta_move_pp in book_probs. signal_slices() scores those
# flags against what actually happened -- hit rate vs predicted, flat ROI,
# and CLV where a qualifying close was attached -- overall and on a
# newest-30% event-blocked holdout, so a flag has to prove itself on rows
# nobody tuned on before anyone considers gating on it. It does not gate:
# verdicts/probabilities never read this back.

SIGNAL_MIN_EFF = 100.0    # effective rows before a slice is even readable
SIGNAL_MIN_CLV_N = 50     # closes before CLV on a slice means anything


def _meta(row):
    bp = row.get("book_probs") if isinstance(row.get("book_probs"), dict) else {}
    return bp


def _canon_p(row):
    return canonical_prob(row)


def _implied(price):
    # Only a real American price: a glitch -50 used to imply 33% and
    # book a fake +200% ROI into the steam/stale validation slices.
    if not valid_american(price):
        return None
    price = float(price)
    return (-price / (-price + 100)) if price < 0 else (100 / (price + 100))


def signal_group(row):
    """steam / stale / both / neither / unknown (no microstructure stamp)."""
    bp = _meta(row)
    stamped = any(k in bp for k in ("_meta_steam", "_meta_stale",
                                    "_meta_move_pp", "_meta_agreement"))
    if not stamped and not row.get("_meta_steam") and not row.get("_meta_stale"):
        return "unknown"
    steam = bool(bp.get("_meta_steam") or row.get("_meta_steam"))
    stale = bool(bp.get("_meta_stale") or row.get("_meta_stale"))
    if steam and stale:
        return "both"
    if steam:
        return "steam"
    if stale:
        return "stale"
    return "neither"


def _slice_metrics(items):
    """items: [(p, y, w, roi_or_None, clv_or_None)] weighted metrics."""
    if not items:
        return {"n": 0}
    den = sum(w for _p, _y, w, _r, _c in items)
    if not den:
        return {"n": 0}
    pred = sum(w * p for p, _y, w, _r, _c in items) / den
    actual = sum(w * y for _p, y, w, _r, _c in items) / den
    # Effective n (Kish) for honest CI width under group weighting.
    n_eff = den * den / sum(w * w for _p, _y, w, _r, _c in items)
    gap = actual - pred
    gap_se = (sum(w * (y - p - gap) ** 2 for p, y, w, _r, _c in items) / den
              / max(n_eff, 1.0)) ** 0.5
    out = {"n": len(items), "n_eff": round(n_eff, 1),
           "predicted": round(pred, 4), "actual": round(actual, 4),
           "gap_pp": round(100 * gap, 2),
           "gap_ci95_pp": [round(100 * (gap - 1.96 * gap_se), 2),
                           round(100 * (gap + 1.96 * gap_se), 2)]}
    rois = [(r, w) for _p, _y, w, r, _c in items if r is not None]
    if rois:
        out["roi"] = round(sum(r * w for r, w in rois) / sum(w for _r, w in rois), 4)
        out["roi_n"] = len(rois)
    clvs = [(c, w) for _p, _y, w, _r, c in items if c is not None]
    if clvs:
        cden = sum(w for _c, w in clvs)
        mean = sum(c * w for c, w in clvs) / cden
        c_eff = cden * cden / sum(w * w for _c, w in clvs)
        se = (sum(w * (c - mean) ** 2 for c, w in clvs) / cden
              / max(c_eff, 1.0)) ** 0.5
        out.update({"clv_pp": round(100 * mean, 2), "clv_n": len(clvs),
                    "clv_ci95_pp": [round(100 * (mean - 1.96 * se), 2),
                                    round(100 * (mean + 1.96 * se), 2)]})
    return out


def _signal_items(rows):
    """Usable graded rows -> [(group, move_pp, p, y, w, roi, clv, event,
    commence)] oldest first, group-weighted by event, leakage excluded."""
    usable = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        if r.get("result") not in ("win", "loss", "hit"):
            continue
        if post_tip(r.get("board_pulled_at"), r.get("commence_time")):
            continue
        p = _canon_p(r)
        if p is None:
            continue
        usable.append(r)
    usable.sort(key=lambda r: (time_key(r.get("commence_time")),
                               str(r.get("pick_key") or "")))
    counts = {}
    for r in usable:
        ev = str(r.get("event_id") or r.get("commence_time") or id(r))
        counts[ev] = counts.get(ev, 0) + 1
    items = []
    for r in usable:
        ev = str(r.get("event_id") or r.get("commence_time") or id(r))
        y = 1.0 if r["result"] in ("win", "hit") else 0.0
        imp = _implied(r.get("price"))
        roi = None
        if imp is not None and 0 < imp < 1:
            roi = (1.0 / imp - 1.0) if y else -1.0
        close = _num(r.get("close_prob"))
        if close is not None and 1 < close <= 100:
            close = close / 100.0
        elif close is not None and close > 100:
            close = None  # corrupt percent, not a closing chance
        clv = (close - imp) if (close is not None and imp is not None
                                and 0 < close < 1) else None
        items.append((signal_group(r), _num(_meta(r).get("_meta_move_pp")),
                      _canon_p(r), y, 1.0 / counts[ev], roi, clv, ev,
                      str(r.get("commence_time") or "")))
    return items


def _move_bucket(move):
    if move is None:
        return "move unknown"
    if move >= 3:
        return "move >=+3pp"
    if move >= 1:
        return "move +1..3pp"
    if move > -1:
        return "move -1..+1pp"
    return "move <=-1pp"


def signal_slices(rows):
    """Steam/stale validation report. Display only -- see module note."""
    items = _signal_items(rows)
    report = {"n": len(items), "groups": {}, "move_buckets": {},
              "holdout": {}, "verdicts": {}}
    if not items:
        report["reason"] = "no graded rows with a saved probability yet"
        return report
    # Newest-30% holdout, event-blocked.
    split = int(len(items) * 0.7)
    seen = set()
    for i, it in enumerate(items):
        if i >= split and it[7] not in seen:
            split = i
            break
        seen.add(it[7])
    else:
        split = len(items)
    hold = items[split:]
    report["holdout_n"] = len(hold)
    for name in ("steam", "stale", "both", "neither", "unknown"):
        sel = [(p, y, w, roi, clv) for g, _m, p, y, w, roi, clv, _e, _t in items
               if g == name]
        if sel:
            report["groups"][name] = _slice_metrics(sel)
        hsel = [(p, y, w, roi, clv) for g, _m, p, y, w, roi, clv, _e, _t in hold
                if g == name]
        if hsel:
            report["holdout"][name] = _slice_metrics(hsel)
    for name in ("move >=+3pp", "move +1..3pp", "move -1..+1pp",
                 "move <=-1pp", "move unknown"):
        sel = [(p, y, w, roi, clv) for _g, m, p, y, w, roi, clv, _e, _t in items
               if _move_bucket(m) == name]
        if sel:
            report["move_buckets"][name] = _slice_metrics(sel)
    for name in ("steam", "stale"):
        m = report["groups"].get(name) or {}
        h = report["holdout"].get(name) or {}
        if (m.get("n_eff") or 0) < SIGNAL_MIN_EFF:
            verdict = (f"insufficient sample (n_eff {m.get('n_eff', 0):.0f} "
                       f"< {SIGNAL_MIN_EFF:.0f}); display only, not gating")
        elif (m.get("clv_n") or 0) < SIGNAL_MIN_CLV_N:
            verdict = (f"results readable but CLV thin (n={m.get('clv_n', 0)} "
                       f"< {SIGNAL_MIN_CLV_N}); display only, not gating")
        elif (h.get("n_eff") or 0) < SIGNAL_MIN_EFF / 2:
            verdict = "holdout too thin to confirm; display only, not gating"
        else:
            verdict = ("sample + holdout readable; still display only until "
                       "a holdout-validated gating rule is built")
        report["verdicts"][name] = verdict
    return report


def signal_report_lines(report):
    if not report or not report.get("n"):
        return ["Steam/stale validation: no graded rows yet (display only)."]
    lines = [f"Steam/stale validation (display only, never gates): "
             f"{report['n']} graded rows, newest-30% holdout "
             f"n={report.get('holdout_n', 0)}."]
    for name in ("steam", "stale", "both", "neither", "unknown"):
        m = (report.get("groups") or {}).get(name)
        if not m or not m.get("n"):
            continue
        clv = (f" · CLV {m['clv_pp']:+.2f}pp (n={m['clv_n']}, 95% CI "
               f"{m['clv_ci95_pp'][0]:+.2f}..{m['clv_ci95_pp'][1]:+.2f})"
               if m.get("clv_n") else " · CLV n=0")
        roi = f" · ROI {m['roi']:+.1%}" if m.get("roi") is not None else ""
        lines.append(
            f"  {name}: n={m['n']} (eff {m['n_eff']:.0f}) · predicted "
            f"{m['predicted']:.0%} actual {m['actual']:.0%} "
            f"(gap {m['gap_pp']:+.1f}pp, 95% CI "
            f"{m['gap_ci95_pp'][0]:+.1f}..{m['gap_ci95_pp'][1]:+.1f}){roi}{clv}")
        h = (report.get("holdout") or {}).get(name)
        if h and h.get("n") and name in ("steam", "stale"):
            hclv = f" · CLV {h['clv_pp']:+.2f}pp (n={h['clv_n']})" if h.get("clv_n") else ""
            lines.append(f"    holdout: n={h['n']} (eff {h['n_eff']:.0f}) · "
                         f"gap {h['gap_pp']:+.1f}pp{hclv}")
    for name, verdict in (report.get("verdicts") or {}).items():
        lines.append(f"  {name}: {verdict}.")
    return lines
