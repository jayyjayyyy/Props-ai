"""Display-only accuracy signals: steam and possible stale-book flags.

These do NOT change verdicts, probabilities, or gates — calibration and
check-weight learning already live in learn.py/core.py and are trained on
graded picks. These flags only surface, in the Tonight digest, rows whose
price pattern deserves a second look before betting:

  steam  the fair chance has moved >=3pp toward this side since the first
         snapshot (move_pp, from core.line_moves) and books still agree —
         sharp money moving with you.
  stale  a big edge (>=8% EV) while books disagree (Low agreement or wide
         spread) — the "best price" may be one slow book that hasn't moved
         yet; verify it actually exists before counting on it.
"""


def steam_flag(row):
    move = row.get("move_pp") or 0
    return move >= 3 and row.get("agreement") in ("High", "Medium")


def stale_flag(row):
    ev = row.get("ev") or 0
    return ev >= 8 and (row.get("agreement") == "Low"
                        or (row.get("spread_pp") or 0) >= 8)


def flag_label(row):
    if stale_flag(row):
        return "⚠️ possible stale book — verify price"
    if steam_flag(row):
        return "💨 steam moving with this side"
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
