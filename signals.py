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
    """Minutes the best book's quote lags the freshest quote, or None."""
    best = _when(row.get("best_quote_at"))
    fresh = _when(row.get("_quote_at") or row.get("quote_at"))
    if best is None or fresh is None:
        return None
    try:
        return max(0.0, (fresh - best).total_seconds() / 60.0)
    except TypeError:
        return None


def steam_flag(row):
    move = _num(row.get("move_pp")) or 0
    if move < 3 or row.get("agreement") not in ("High", "Medium"):
        return False
    vel = _num(row.get("move_velocity_pp_hr"))
    recent = _num(row.get("recent_move_pp"))
    if vel is not None and recent is not None and vel <= -2 and recent < 0:
        return False  # reversing: the early move is giving back
    return True


def stale_flag(row):
    ev = _num(row.get("ev")) or 0
    if ev < 8:
        return False
    if row.get("agreement") == "Low" or (_num(row.get("spread_pp")) or 0) >= 8:
        return True
    lag = quote_lag_min(row)
    if lag is not None and lag >= 30:
        return True
    gap = _num(row.get("second_gap_pp"))
    return gap is not None and gap >= 4


def flag_label(row):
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
    v = r.get("verdict") or "NO"
    if v == "OUT":
        return "OUT"
    checks = r.get("profile_checks") or []
    if checks:
        if any(c.get("status") == "fail" and c.get("blocks", True) for c in checks):
            return "NO"
        if any(c.get("status") == "pending" and c.get("blocks", True) for c in checks):
            return "PENDING"
        return v
    for pair in (r.get("gates") or {}).values():
        status = pair[0] if isinstance(pair, (list, tuple)) and pair else None
        if status == "fail" and v == "PLAY":
            return "NO"
        if status == "pending" and v == "PLAY":
            return "PENDING"
    return v


def digest_counts(rows):
    """Tonight digest numbers from board rows (pure, testable)."""
    rows = list(rows or [])
    return {
        "priced": len(rows),
        "play": sum(effective_verdict(r) == "PLAY" for r in rows),
        "high": sum(effective_verdict(r) == "HIGH" for r in rows),
        "pending": sum(effective_verdict(r) == "PENDING" for r in rows),
        "steam": sum(steam_flag(r) for r in rows),
        "stale": sum(stale_flag(r) for r in rows),
    }
