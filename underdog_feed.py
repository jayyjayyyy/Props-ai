"""Underdog's pick'em lines as one more opinion in the market consensus.

Underdog hangs a line per player and stat and pays a fixed table, so each line
is the number the house thinks is the middle (a shaded Higher/Lower payout
says which side it leans). Fed into `core.analyze` as a synthetic bookmaker
called "underdog" with both sides priced from the payout multipliers
(1x / 1x = a coin flip at that line), it moves the market projection and the
no-vig consensus the way any other book does, at a low weight
(core.BOOK_WEIGHT), and the learned book weights grade it against the
other books once 150 shared bets are in. It is a line source only: it is
never the "best price", never counts toward the three real books a market
needs, and nothing here places or prices a pick'em entry.

Off with the environment variable UD_LINES=0.
"""
import math
import os
import time
from datetime import datetime, timezone

_MEMO = {}
TTL = 600
BOOK_KEY = "underdog"
TITLE = "Underdog"


def enabled(env=None):
    env = os.environ if env is None else env
    return str(env.get("UD_LINES", "1")).strip().lower() not in ("0", "false", "off", "no")


def implied_over(hi, lo):
    """Underdog's chance of Higher from its payout multipliers (1/1 = 0.5)."""
    try:
        h = float(hi) if hi is not None else 1.0
        l = float(lo) if lo is not None else 1.0
    except (TypeError, ValueError):
        return 0.5
    if not (math.isfinite(h) and math.isfinite(l)) or h <= 0 or l <= 0:
        return 0.5
    return min(0.9, max(0.1, l / (h + l)))


def american(p):
    p = min(0.95, max(0.05, float(p)))
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def pull(sport, puller=None, now=None):
    """{norm(name)|stat key: record} for this sport, cached TTL seconds. Never raises."""
    now = time.time() if now is None else now
    hit = _MEMO.get(sport)
    if hit and now - hit[0] < TTL:
        return hit[1]
    try:
        if puller is None:
            from bsim.flex import pull_underdog as puller
        got = puller(sport) or {}
        by = got.get("byKey") if isinstance(got, dict) else {}
        by = by if isinstance(by, dict) else {}
    except Exception:
        by = {}
    _MEMO[sport] = (now, by)
    return by


def _market_key_for(sport):
    """stat key (bsim) -> Odds API market key."""
    try:
        from bsim.dfs import MARKET_KEY
        import core
    except Exception:
        return {}
    name_to_odds = {v: k for k, v in core.MARKET_NAMES.items()}
    out = {}
    for name, k in (MARKET_KEY.get(sport) or {}).items():
        if name in name_to_odds:
            out[k] = name_to_odds[name]
    return out


def bookmaker(ev, sport, lines=None, now=None):
    """A synthetic Odds API bookmaker for this event from Underdog's lines, or None.
    Only players the event's real books already list are included, so a line
    from another game can never land on this board."""
    if not isinstance(ev, dict):
        return None
    try:
        from bsim.common import norm
    except Exception:
        return None
    lines = pull(sport) if lines is None else lines
    if not lines:
        return None
    keys = _market_key_for(sport)
    if not keys:
        return None
    names = {}
    for bk in ev.get("bookmakers") or []:
        if not isinstance(bk, dict) or bk.get("key") == BOOK_KEY:
            continue
        for m in bk.get("markets") or []:
            for o in (m.get("outcomes") or []) if isinstance(m, dict) else []:
                d = (o or {}).get("description")
                if d:
                    names.setdefault(norm(d), d)
    if not names:
        return None
    stamp = (now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
    markets = {}
    for key, rec in lines.items():
        if not isinstance(rec, dict):
            continue
        nm, _, k = str(key).partition("|")
        mk = keys.get(k)
        desc = names.get(nm)
        if not mk or not desc:
            continue
        try:
            line = float(rec.get("line"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(line):
            continue
        p = implied_over(rec.get("hi"), rec.get("lo"))
        outs = markets.setdefault(mk, [])
        outs.append({"name": "Over", "description": desc, "point": line, "price": american(p)})
        outs.append({"name": "Under", "description": desc, "point": line, "price": american(1 - p)})
    if not markets:
        return None
    return {"key": BOOK_KEY, "title": TITLE, "last_update": stamp,
            "markets": [{"key": mk, "last_update": stamp, "outcomes": outs} for mk, outs in markets.items()]}


def inject(ev, sport, lines=None):
    """The event with Underdog's lines added as a bookmaker (a copy; never raises)."""
    try:
        if not enabled() or not isinstance(ev, dict):
            return ev
        bk = bookmaker(ev, sport, lines)
        if not bk:
            return ev
        books = [b for b in (ev.get("bookmakers") or []) if not (isinstance(b, dict) and b.get("key") == BOOK_KEY)]
        return {**ev, "bookmakers": books + [bk]}
    except Exception:
        return ev
