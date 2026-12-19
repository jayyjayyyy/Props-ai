"""Close shots: bets that didn't pass every check but came nearest.

Ranked by what it would take to turn each one into a PLAY:
  1. fewest checks in the way that won't clear by waiting (a fresh pull, the lineup and the
     3-hour window clear on their own as tip-off nears),
  2. what kind of miss it is: only waiting (lineup news, closer to tip) first, then misses a
     better price would fix (price, stake, break-even form, Kalshi ask, books clearing the
     price), then the rest,
  3. how far the price is from the one it needs,
  4. the app's chance.
Closeness is relative to tonight's board: the nearest bets show, however many checks they miss.
Pure functions over board rows, so the ranking is tested without the app.
"""
import math
from datetime import datetime, timezone

import pricing

# Checks that clear on their own when the line moves our way: the price and stake checks,
# and Matchup, whose bar is the price's break-even.
PRICE_FIXED = {"price", "risk", "matchup", "kalshi ask", "books clear the price",
               "edge over the market"}
# Checks that clear on their own as tip-off nears: a fresh pull, the lineup, the 3-hour window.
WAIT_FIXED = {"lineup", "close to tip", "data freshness", "starting goalies"}
KIND_ORDER = {"wait": 0, "price": 1, "other": 2}
KIND_LABEL = {"wait": "⏳ Waiting on news or tip-off",
              "price": "💲 A better price would clear it",
              "other": "🔧 Needs more than a price move"}
MIN_PROB = 50.0         # a bet the app thinks loses isn't one


def _f(v):
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def misses(r):
    """[(label, status, detail)] for every gate and blocking check that failed or is pending,
    one per label (a gate and a profile check with the same name count once)."""
    out, seen = [], set()
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    for g, v in gates.items():
        st = v[0] if isinstance(v, (list, tuple)) and v else v
        if st in ("fail", "pending"):
            key = str(g).lower()
            if key not in seen:
                seen.add(key)
                det = v[1] if isinstance(v, (list, tuple)) and len(v) > 1 else ""
                out.append((str(g), st, str(det or "")))
    for c in r.get("profile_checks") or []:
        if not isinstance(c, dict) or c.get("status") not in ("fail", "pending") \
                or not c.get("blocks", True):
            continue
        label = str(c.get("label") or c.get("key") or "")
        key = label.lower()
        if key and key not in seen:
            seen.add(key)
            out.append((label, c["status"], str(c.get("detail") or "")))
    return out


def _soft(m):
    lab, st, _ = m
    return st == "pending" or lab.lower() in WAIT_FIXED


def hard(ms):
    """Misses that won't clear by just waiting for tip-off."""
    return [m for m in ms if not _soft(m)]


def kind(ms):
    h = hard(ms)
    if ms and not h:
        return "wait"
    if h and all(lab.lower() in PRICE_FIXED for lab, _, _ in h):
        return "price"
    return "other"


def price_gap(r):
    """How far the price is from the one it needs, in chance points (0 = there already).
    None when the row doesn't say what price it needs."""
    need = _f(str(r.get("price_needed") or "").replace("+", ""))
    now = _f(r.get("price"))
    if need is None or now is None or need == 0 or now == 0:
        return None
    try:
        gap = (pricing.implied(now) - pricing.implied(need)) * 100
    except Exception:
        return None
    return max(0.0, round(gap, 1)) if math.isfinite(gap) else None


def _started(r, now):
    t = pricing.instant(r.get("commence_time"))
    return t is not None and t <= now


def rank(rows, now=None, limit=None):
    """Close shots from board rows, nearest first. Each returned row carries `_close`:
    {"misses", "kind", "gap"}."""
    now = now or datetime.now(timezone.utc)
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("verdict") not in ("NO", "PENDING"):
            continue
        p = _f(r.get("prob"))
        if p is None or p < MIN_PROB or _started(r, now):
            continue
        gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
        lineup = gates.get("Lineup")
        if isinstance(lineup, (list, tuple)) and lineup and lineup[0] == "fail":
            continue
        ms = misses(r)
        if not ms:
            continue
        k = kind(ms)
        out.append({**r, "_close": {"misses": ms, "kind": k, "gap": price_gap(r)}})
    out.sort(key=lambda r: (len(hard(r["_close"]["misses"])), KIND_ORDER[r["_close"]["kind"]],
                            r["_close"]["gap"] if r["_close"]["gap"] is not None else 99.0,
                            -(_f(r.get("prob")) or 0)))
    return out[:limit] if limit else out


def short_detail(detail, n=90):
    """The first clause of a check's reason: the part that says what it needs."""
    d = str(detail or "").split(" · ")[0].strip()
    return d if len(d) <= n else d[: n - 1].rstrip() + "…"
