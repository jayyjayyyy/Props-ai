"""Bankroll & exposure layer: pure logic, no Streamlit/Supabase imports.

Settings live in the existing props_settings table (key "bankroll", JSON
value) via core.setting()/core.save_setting() — no new table needed.

Exposure model: a ticket's stake is counted ONCE in the total. For the
by-game / by-player / by-market breakdowns the stake is split equally
across the distinct games / selections / markets in that ticket, so the
breakdowns always sum back to the total at risk instead of double-counting
parlay legs.
"""
import json
import math
from collections import defaultdict
from datetime import datetime, timezone

DEFAULTS = {
    "bankroll": 1000.0,       # dollars the sizing math is based on
    "unit_dollars": 10.0,     # 1u in dollars (matches profiles.py default)
    "max_bet_pct": 5.0,       # cap: % of bankroll on one bet/ticket
    "max_day_pct": 15.0,      # cap: % of bankroll open at once
    "max_game_pct": 10.0,     # warning threshold: % of bankroll on one game
    "max_player_pct": 10.0,   # warning threshold: % of bankroll on one player
}
SETTING_KEY = "bankroll"


def parse_config(raw):
    """Settings JSON string / dict / None -> validated config dict."""
    cfg = dict(DEFAULTS)
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    if isinstance(data, dict):
        for k in DEFAULTS:
            try:
                v = float(data[k])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(v) and v > 0:
                # A corrupted 500% cap silently disabled every cap.
                cfg[k] = min(v, 100.0) if k.endswith("_pct") else v
    return cfg


def config_errors(cfg):
    """Plain-English problems with bankroll settings, [] when saveable.
    Zero/NaN bankroll or unit must never silently save as a default."""
    errs = []
    labels = {"bankroll": "Bankroll", "unit_dollars": "Unit $ (1u)",
              "max_bet_pct": "Max bet %", "max_day_pct": "Max open/day %",
              "max_game_pct": "Warn-over %", "max_player_pct": "Warn-over %"}
    for k, lab in labels.items():
        try:
            v = float((cfg or {}).get(k))
        except (TypeError, ValueError):
            v = float("nan")
        if not math.isfinite(v) or v <= 0:
            errs.append(f"{lab} must be more than 0.")
        elif k.endswith("_pct") and v > 100:
            errs.append(f"{lab} can't be over 100%.")
    return errs


def is_saved_config(raw):
    """True when a bankroll setting was actually saved (vs built-in defaults)."""
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            return False
    return isinstance(data, dict) and not config_errors(
        {**DEFAULTS, **{k: data[k] for k in DEFAULTS if k in data}})


def config_json(cfg):
    return json.dumps({k: float(cfg[k]) for k in DEFAULTS})


def _money(x):
    return round(float(x) + 1e-9, 2)


def stake_for_units(units, cfg, open_exposure=0.0):
    """Kelly units -> dollars, clipped by the per-bet and per-day caps.

    Returns (dollars, capped_by) where capped_by is None, "bet" or "day".
    """
    try:
        units = float(units or 0)
    except (TypeError, ValueError):
        units = 0.0
    if not math.isfinite(units) or units <= 0:
        return 0.0, None
    cfg = parse_config(cfg)
    dollars = units * cfg["unit_dollars"]
    capped = None
    bet_cap = cfg["bankroll"] * cfg["max_bet_pct"] / 100.0
    if dollars > bet_cap:
        dollars, capped = bet_cap, "bet"
    try:
        open_f = float(open_exposure or 0)
    except (TypeError, ValueError):
        open_f = 0.0
    if not math.isfinite(open_f) or open_f < 0:
        # NaN exposure made day_left NaN and every comparison False,
        # so the day cap never bit.
        open_f = 0.0
    day_left = cfg["bankroll"] * cfg["max_day_pct"] / 100.0 - open_f
    if dollars > day_left:
        dollars, capped = max(0.0, day_left), "day"
    return _money(dollars), capped


def stake_for_kelly(pct, cfg, open_exposure=0.0):
    """A quarter-Kelly size (a PERCENT of bankroll, what core stores in r["units"])
    -> (dollars, capped_by). The card and the save form both use this, so they
    can't show two different stakes for one bet."""
    cfg = parse_config(cfg)
    try:
        pct = float(pct or 0)
    except (TypeError, ValueError):
        pct = 0.0
    return stake_for_units(pct * cfg["bankroll"] / 100.0 / cfg["unit_dollars"], cfg, open_exposure)


def american_odds(dec):
    """Decimal odds -> whole American odds (int)."""
    return int(round((dec - 1) * 100)) if dec >= 2 else int(round(-100 / (dec - 1)))


def settle_ticket(t):
    """A won parlay with a pushed or voided leg pays the odds without that leg.

    The ticket keeps the full price it was bet at, so profit, ROI and the
    bankroll curve paid it as if every leg had won. Returns the ticket with
    price (and seen_price) divided by the refunded legs' odds; the originals
    stay in paid_price / paid_seen_price. Every other ticket comes back as is.
    A leg saved without odds counts as -110, as save_ticket prices it. Books
    can round differently, so this is a close estimate of the real payout."""
    if not isinstance(t, dict) or t.get("result") != "win" or "paid_price" in t:
        return t
    lr = t.get("leg_results")
    legs = t.get("legs")
    if not isinstance(lr, dict) or not isinstance(legs, list):
        return t
    ratio = 1.0
    for leg in legs:
        if isinstance(leg, dict) and lr.get(leg.get("pick_key")) in ("push", "void"):
            ratio *= decimal_odds(leg.get("price")) or decimal_odds(-110)
    if ratio <= 1.0:
        return t
    out = {**t, "paid_price": t.get("price"), "paid_seen_price": t.get("seen_price")}
    for k in ("price", "seen_price"):
        dec = decimal_odds(t.get(k))
        if dec is not None:
            out[k] = american_odds(max(1.01, dec / ratio))
    return out


def decimal_odds(price):
    if isinstance(price, bool):
        return None
    try:
        p = float(price)
    except (TypeError, ValueError):
        return None
    # Real American prices only: -50/+50 glitches priced as 3.0/1.5.
    if not math.isfinite(p) or abs(p) < 100 or abs(p - round(p)) > 1e-9:
        return None
    return 1 + (p / 100.0 if p > 0 else 100.0 / -p)


def profit_for(result, stake, price):
    """Graded profit in dollars. Push/void/open -> 0."""
    try:
        stake = float(stake or 0) if not isinstance(stake, bool) else 0.0
    except (TypeError, ValueError):
        stake = 0.0
    if not math.isfinite(stake) or stake < 0:
        stake = 0.0
    if result == "loss":
        return -stake
    if result == "win":
        dec = decimal_odds(price)
        return stake * (dec - 1) if dec else 0.0
    return 0.0


def _legs_of(item):
    if not isinstance(item, dict):
        return []
    legs = item.get("legs")
    if isinstance(legs, list) and legs:
        return [l for l in legs if isinstance(l, dict)]
    # single bet (props_bets row) or a board row
    return [{"game": item.get("game"), "selection": item.get("selection")
             or item.get("player/team"), "market": item.get("market"),
             "event_id": item.get("event_id"), "sport": item.get("sport")}]


def normalize(items, kind="ticket"):
    """Tickets/bets -> exposure items. Only open (ungraded) with a stake count."""
    out = []
    for it in items or []:
        if not isinstance(it, dict) or it.get("result") in ("win", "loss", "push", "void"):
            continue
        try:
            stake = float(it.get("stake") or 0)
        except (TypeError, ValueError):
            stake = 0.0
        if not math.isfinite(stake) or stake <= 0:
            continue
        legs = _legs_of(it)
        out.append({"kind": kind, "stake": stake, "legs": legs,
                    "created_at": it.get("created_at"),
                    "first_start": it.get("first_start") or it.get("commence_time")})
    return out


def _split(stake, keys):
    keys = [str(k) for k in dict.fromkeys(str(k) for k in keys if k not in (None, ""))]
    if not keys:
        return {}
    share = stake / len(keys)
    return {k: share for k in keys}


def exposure(items):
    """Total at risk + by-game/by-player/by-market (equal-split allocation)."""
    by_game, by_player, by_market = defaultdict(float), defaultdict(float), defaultdict(float)
    total = 0.0
    items = [it for it in items or [] if isinstance(it, dict)
             and isinstance(it.get("stake"), (int, float))
             and not isinstance(it.get("stake"), bool)
             and math.isfinite(it["stake"]) and it["stake"] > 0]
    for it in items:
        it = {**it, "legs": [l for l in it.get("legs") or []
                             if isinstance(l, dict)]}
        total += it["stake"]
        for k, v in _split(it["stake"], [l.get("game") for l in it["legs"]]).items():
            by_game[k] += v
        for k, v in _split(it["stake"], [l.get("selection") for l in it["legs"]]).items():
            by_player[k] += v
        for k, v in _split(it["stake"], [l.get("market") for l in it["legs"]]).items():
            by_market[k] += v
    rank = lambda d: sorted(({"name": k, "dollars": _money(v)} for k, v in d.items()),
                            key=lambda x: -x["dollars"])
    return {"total": _money(total), "count": len(items),
            "by_game": rank(by_game), "by_player": rank(by_player),
            "by_market": rank(by_market)}


def _pct(dollars, cfg):
    return 100.0 * dollars / cfg["bankroll"] if cfg["bankroll"] else 0.0


def overlap_warnings(items, cfg):
    """Concentration warnings for the current open book. Strings, worst first."""
    cfg = parse_config(cfg)
    items = [dict(it) for it in items or [] if isinstance(it, dict)]
    for it in items:
        it.setdefault("legs", [])
        it["legs"] = [l for l in it["legs"] if isinstance(l, dict)] \
            if isinstance(it["legs"], list) else []
        try:
            it["stake"] = float(it.get("stake") or 0)
        except (TypeError, ValueError):
            it["stake"] = 0.0
        if not math.isfinite(it["stake"]) or it["stake"] < 0:
            it["stake"] = 0.0
    exp = exposure(items)
    warns = []
    day_cap = cfg["bankroll"] * cfg["max_day_pct"] / 100.0
    if exp["total"] > day_cap:
        warns.append(f"⚠️ Open exposure ${exp['total']:,.0f} is over your "
                     f"{cfg['max_day_pct']:g}% day cap (${day_cap:,.0f}).")
    for row in exp["by_game"]:
        if _pct(row["dollars"], cfg) > cfg["max_game_pct"]:
            warns.append(f"⚠️ ${row['dollars']:,.0f} ({_pct(row['dollars'], cfg):.0f}% of "
                         f"bankroll) rides on one game: {row['name']}.")
    for row in exp["by_player"]:
        if _pct(row["dollars"], cfg) > cfg["max_player_pct"]:
            warns.append(f"⚠️ ${row['dollars']:,.0f} ({_pct(row['dollars'], cfg):.0f}% of "
                         f"bankroll) rides on one player: {row['name']}.")
    # same player/game appearing in several separate tickets/bets
    seen = defaultdict(int)
    for it in items:
        for name in {str(l.get("selection")) for l in it["legs"] if l.get("selection")}:
            seen[("player", name)] += 1
        for name in {str(l.get("game")) for l in it["legs"] if l.get("game")}:
            seen[("game", name)] += 1
    for (kind, name), n in sorted(seen.items(), key=lambda kv: -kv[1]):
        if n >= 3:
            warns.append(f"⚠️ {name} is in {n} open {'bets' if kind == 'player' else 'tickets/bets'} "
                         f"— one bad {kind} sinks them all.")
    # correlated legs inside a single ticket (same game, 2+ legs)
    for it in items:
        games = [str(l.get("game")) for l in it["legs"] if l.get("game")]
        dup = [g for g in set(games) if games.count(g) > 1]
        for g in dup:
            warns.append(f"⚠️ Correlated ticket: {games.count(g)} legs from {g} "
                         f"on one ${it['stake']:,.0f} ticket.")
    return warns


def candidate_warnings(items, legs, stake, cfg):
    """Warnings if a candidate ticket (legs + stake) were added to the open book."""
    try:
        stake_f = float(stake or 0)
    except (TypeError, ValueError):
        stake_f = 0.0
    if not math.isfinite(stake_f) or stake_f < 0:
        stake_f = 0.0
    cand = {"kind": "candidate", "stake": stake_f,
            "legs": [{"game": l.get("game"), "selection": l.get("selection")
                      or l.get("player/team"), "market": l.get("market")}
                     for l in legs or [] if isinstance(l, dict)]}
    before = set(overlap_warnings(items, cfg))
    after = overlap_warnings(items + [cand], cfg) if cand["stake"] > 0 else \
        overlap_warnings(items + [{**cand, "stake": 0.01}], cfg)
    new = [w for w in after if w not in before]
    bet_cap = cfg["bankroll"] * cfg["max_bet_pct"] / 100.0
    if cand["stake"] > bet_cap:
        new.insert(0, f"⚠️ ${cand['stake']:,.0f} is over your {cfg['max_bet_pct']:g}% "
                      f"per-bet cap (${bet_cap:,.0f}).")
    return new


def _when(item):
    return str(item.get("graded_at") or item.get("created_at") or "") if isinstance(item, dict) else ""


def _when_key(item):
    """Sort by instant, not spelling: 15:30-05:00 is after 20:00Z."""
    s = _when(item)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (TypeError, ValueError, OverflowError):
        return float("-inf")


def bankroll_curve(graded, cfg):
    """Cumulative bankroll from graded tickets/bets (stake+price+result rows).

    Returns points [(label, bankroll)], profit, roi, max drawdown $ and %.
    Bankroll setting is the starting point; curve = start + cumulative profit.
    """
    cfg = parse_config(cfg)
    def _stake(g):
        if isinstance(g.get("stake"), bool):
            return 0.0
        try:
            v = float(g.get("stake") or 0)
        except (TypeError, ValueError):
            return 0.0
        return v if math.isfinite(v) else 0.0
    rows = []
    for g in graded or []:
        if not isinstance(g, dict) or g.get("result") not in ("win", "loss", "push", "void"):
            continue
        if _stake(g) <= 0:
            continue
        # A win with no valid price has unknown profit: counting its
        # stake at $0 profit silently drags ROI toward zero.
        if g["result"] == "win" and decimal_odds(g.get("price")) is None:
            continue
        rows.append(g)
    rows.sort(key=_when_key)
    start = cfg["bankroll"]
    bal, peak = start, start
    max_dd, dd_peak, staked, refunded, profit = 0.0, start, 0.0, 0.0, 0.0
    points = [("start", _money(start))]
    for g in rows:
        stake = _stake(g)
        p = profit_for(g["result"], stake, g.get("price"))
        profit += p
        if g["result"] in ("win", "loss"):
            staked += stake
        else:
            refunded += stake  # push/void money comes back: not ROI stake
        bal += p
        peak = max(peak, bal)
        if peak - bal > max_dd:
            max_dd, dd_peak = peak - bal, peak
        label = _when(g)[:10] or f"bet {len(points)}"
        points.append((label, _money(bal)))
    return {"points": points, "start": _money(start), "current": _money(bal),
            "profit": _money(profit), "staked": _money(staked),
            "refunded_staked": _money(refunded),
            "roi": (profit / staked if staked else None),
            "max_drawdown": _money(max_dd),
            # % of the peak the drawdown actually fell from, not a later peak.
            "max_drawdown_pct": (100.0 * max_dd / dd_peak if dd_peak > 0 else 0.0),
            "n": len(rows)}


def summary(cfg, open_items, graded):
    cfg = parse_config(cfg)
    exp = exposure(open_items)
    curve = bankroll_curve(graded, cfg)
    return {"cfg": cfg, "exposure": exp, "curve": curve,
            "open_pct": _pct(exp["total"], cfg),
            "warnings": overlap_warnings(open_items, cfg)}
