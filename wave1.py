"""Wave 1 helpers: promo math, saved-snapshot line movement, graded-bet diagnostics.

Every number comes from a posted price, a saved snapshot, or a graded bet.
Missing inputs stay missing. Public ticket-percentage splits are never invented.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

ODDS_BANDS = (
    ("≤ -200", lambda p: p <= -200),
    ("-199 to -110", lambda p: -199 <= p <= -110),
    ("-109 to +110", lambda p: -109 <= p <= 110),
    ("+111 to +200", lambda p: 111 <= p <= 200),
    ("+201 or longer", lambda p: p >= 201),
)
TIME_BANDS = (
    ("Under 30 min", lambda m: m < 30),
    ("30–90 min", lambda m: 30 <= m < 90),
    ("90 min–6 h", lambda m: 90 <= m < 360),
    ("6 h or more", lambda m: m >= 360),
)
STAKE_BANDS = (
    ("Under $10", lambda s: s < 10),
    ("$10–$24.99", lambda s: 10 <= s < 25),
    ("$25–$49.99", lambda s: 25 <= s < 50),
    ("$50 or more", lambda s: s >= 50),
)
STEAM_PP = 3.0
STEAM_LINE = 0.5


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n != n or abs(n) == float("inf"):
        return None
    return n


def _american(value):
    n = _num(value)
    if n is None or abs(n) < 100:
        return None
    return n


def implied_prob(price):
    p = _american(price)
    if p is None:
        return None
    if p < 0:
        return -p / (-p + 100.0)
    return 100.0 / (p + 100.0)


def decimal_odds(price):
    p = _american(price)
    if p is None:
        return None
    if p < 0:
        return 1.0 + 100.0 / -p
    return 1.0 + p / 100.0


def american_from_decimal(dec):
    d = _num(dec)
    if d is None or d <= 1:
        return None
    if d >= 2:
        return int(round((d - 1.0) * 100.0))
    return int(round(-100.0 / (d - 1.0)))


def american_from_prob(prob):
    p = _num(prob)
    if p is None or not 0 < p < 1:
        return None
    if p >= 0.5:
        return int(round(-100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def fmt_odds(price):
    p = _american(price)
    if p is None:
        return ""
    n = int(round(p))
    return f"+{n}" if n > 0 else str(n)


def no_vig_fair(price_a, price_b):
    """Two-way no-vig fair probabilities and American odds.

    Uses the same power de-vig as the rest of the app when pricing is
    importable; otherwise proportional normalization. A missing side
    returns None rather than treating the remaining price as 100%.
    """
    a, b = _american(price_a), _american(price_b)
    if a is None or b is None:
        return None
    try:
        import pricing
        fair = pricing.devig((a, b))
        pa, pb = _num(fair[0]), _num(fair[1])
        if pa is None or pb is None or pa <= 0 or pb <= 0:
            raise ValueError("devig")
    except Exception:
        ia, ib = implied_prob(a), implied_prob(b)
        if ia is None or ib is None or ia + ib <= 0:
            return None
        pa, pb = ia / (ia + ib), ib / (ia + ib)
    return {
        "prob_a": pa,
        "prob_b": pb,
        "odds_a": american_from_prob(pa),
        "odds_b": american_from_prob(pb),
        "hold": (implied_prob(a) or 0) + (implied_prob(b) or 0) - 1.0,
    }


def bonus_hedge_stake(bonus_amount, bonus_odds, hedge_odds):
    """Cash hedge that equalizes a free/bonus bet (stake not returned)."""
    bonus = _num(bonus_amount)
    db, dh = decimal_odds(bonus_odds), decimal_odds(hedge_odds)
    if bonus is None or bonus <= 0 or db is None or dh is None or dh <= 1:
        return None
    return bonus * (db - 1.0) / dh


def bonus_conversion(bonus_amount, bonus_odds, hedge_odds):
    """Locked cash from converting a bonus bet, plus conversion percent.

    Bonus wins: bonus * (decimal-1) - hedge_stake (stake is not returned).
    Hedge wins: hedge_stake * (hedge_decimal-1). The hedge is sized so those
    two outcomes match.
    """
    bonus = _num(bonus_amount)
    hedge = bonus_hedge_stake(bonus_amount, bonus_odds, hedge_odds)
    dh = decimal_odds(hedge_odds)
    db = decimal_odds(bonus_odds)
    if bonus is None or hedge is None or dh is None or db is None:
        return None
    locked = hedge * (dh - 1.0)
    bonus_win = bonus * (db - 1.0) - hedge
    return {
        "bonus_amount": bonus,
        "bonus_odds": int(round(_american(bonus_odds))),
        "hedge_odds": int(round(_american(hedge_odds))),
        "hedge_stake": hedge,
        "locked_profit": locked,
        "bonus_win_profit": bonus_win,
        "hedge_win_profit": locked,
        "conversion_pct": (locked / bonus) * 100.0,
        "equalized": abs(bonus_win - locked) < 1e-6,
    }


def optimal_hedge_pairing(bonus_amount, bonus_odds, hedge_quotes):
    """Pick the hedge quote with the highest conversion. Quotes need price."""
    best = None
    ranked = []
    for quote in hedge_quotes or []:
        if isinstance(quote, dict):
            price = quote.get("price", quote.get("odds"))
            book = quote.get("book") or quote.get("name") or ""
        else:
            price, book = quote, ""
        row = bonus_conversion(bonus_amount, bonus_odds, price)
        if not row:
            continue
        row = {**row, "book": str(book)}
        ranked.append(row)
        if best is None or row["conversion_pct"] > best["conversion_pct"]:
            best = row
    ranked.sort(key=lambda r: r["conversion_pct"], reverse=True)
    return {"best": best, "ranked": ranked}


def boosted_decimal(price, boost_pct):
    """Sportsbook profit boost: extra percent on the profit, not the stake."""
    d = decimal_odds(price)
    boost = _num(boost_pct)
    if d is None or boost is None:
        return None
    return 1.0 + (d - 1.0) * (1.0 + boost / 100.0)


def kelly_fraction(fair_prob, price, fraction=1.0):
    """Full or fractional Kelly. Negative edges return 0, never a fade."""
    p = _num(fair_prob)
    d = decimal_odds(price) if _american(price) is not None else _num(price)
    frac = _num(fraction)
    if p is None or d is None or frac is None or d <= 1 or not 0 < p < 1:
        return None
    b = d - 1.0
    edge = b * p - (1.0 - p)
    if edge <= 0:
        return 0.0
    return max(0.0, (edge / b) * frac)


def profit_boost_ev(fair_prob, base_odds, boost_pct, bankroll=None, kelly_mult=0.25):
    """True EV of a profit-boosted price vs a fair chance, plus Kelly stake."""
    p = _num(fair_prob)
    if p is not None and p > 1:
        p = p / 100.0
    boosted = boosted_decimal(base_odds, boost_pct)
    base_d = decimal_odds(base_odds)
    if p is None or boosted is None or base_d is None or not 0 < p < 1:
        return None
    ev = p * boosted - 1.0
    base_ev = p * base_d - 1.0
    boosted_am = american_from_decimal(boosted)
    kelly = kelly_fraction(p, boosted_am, fraction=kelly_mult if kelly_mult else 1.0)
    bank = _num(bankroll)
    stake = None if bank is None or kelly is None else bank * kelly
    return {
        "fair_prob": p,
        "base_odds": int(round(_american(base_odds))),
        "boost_pct": _num(boost_pct),
        "boosted_decimal": boosted,
        "boosted_odds": boosted_am,
        "ev": ev,
        "ev_pct": ev * 100.0,
        "base_ev_pct": base_ev * 100.0,
        "kelly_fraction": kelly,
        "kelly_stake": stake,
        "plus_ev": ev > 0,
    }


def _when(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _snap_key(row):
    row = row if isinstance(row, dict) else {}
    return (
        str(row.get("event_id") or ""),
        str(row.get("market") or ""),
        str(row.get("selection") or ""),
        str(row.get("side") or ""),
    )


def _point_of(row):
    return _num((row or {}).get("point"))


def steam_on_series(points):
    """Mark steam from saved fair-prob or line moves. No ticket % is used."""
    marks = []
    prev = None
    open_fair = None
    for pt in points or []:
        fair = _num(pt.get("fair_prob"))
        line = _num(pt.get("point"))
        if open_fair is None and fair is not None:
            open_fair = fair
        steam = False
        reason = ""
        if prev is not None:
            prev_fair = _num(prev.get("fair_prob"))
            prev_line = _num(prev.get("point"))
            if fair is not None and prev_fair is not None:
                delta_pp = (fair - prev_fair) * (100.0 if max(abs(fair), abs(prev_fair)) <= 1.5 else 1.0)
                if abs(delta_pp) >= STEAM_PP:
                    steam = True
                    reason = f"fair chance moved {delta_pp:+.1f} pp"
            if line is not None and prev_line is not None and abs(line - prev_line) >= STEAM_LINE:
                steam = True
                reason = (reason + " · " if reason else "") + f"line {prev_line:g} → {line:g}"
        if steam:
            marks.append({
                "taken_at": pt.get("taken_at"),
                "reason": reason,
                "point": line,
                "fair_prob": fair,
                "best_price": pt.get("best_price"),
            })
        prev = pt
    open_to_now = None
    if points:
        first, last = points[0], points[-1]
        f0, f1 = _num(first.get("fair_prob")), _num(last.get("fair_prob"))
        if f0 is not None and f1 is not None:
            scale = 100.0 if max(abs(f0), abs(f1)) <= 1.5 else 1.0
            open_to_now = (f1 - f0) * scale
    return {"marks": marks, "open_to_now_pp": open_to_now, "steam": bool(marks)}


def build_line_movement(snapshots, event_id=None, market=None, selection=None, side=None):
    """Opening-to-current series from saved props_snapshots rows.

    Groups by event/market/selection/side. A series with fewer than one
    real snapshot is omitted. Ticket or handle percentages are not added.
    """
    groups = {}
    for row in snapshots or []:
        if not isinstance(row, dict):
            continue
        if event_id and str(row.get("event_id") or "") != str(event_id):
            continue
        if market and str(row.get("market") or "") != str(market):
            continue
        if selection and str(row.get("selection") or "") != str(selection):
            continue
        if side and str(row.get("side") or "") != str(side):
            continue
        taken = row.get("taken_at")
        if not taken:
            continue
        key = _snap_key(row)
        groups.setdefault(key, []).append(row)
    series = []
    for key, rows in groups.items():
        rows = sorted(rows, key=lambda r: str(r.get("taken_at") or ""))
        points = []
        for row in rows:
            points.append({
                "taken_at": row.get("taken_at"),
                "point": _point_of(row),
                "best_price": _num(row.get("best_price")),
                "fair_prob": _num(row.get("fair_prob")),
                "best_book": row.get("best_book") or "",
                "n_books": row.get("n_books"),
            })
        if not points:
            continue
        steam = steam_on_series(points)
        opening, current = points[0], points[-1]
        series.append({
            "event_id": key[0],
            "market": key[1],
            "selection": key[2],
            "side": key[3],
            "sport": rows[0].get("sport") or "",
            "n": len(points),
            "opening": opening,
            "current": current,
            "points": points,
            "steam_marks": steam["marks"],
            "steam": steam["steam"],
            "open_to_now_pp": steam["open_to_now_pp"],
            "line_move": (
                None if opening.get("point") is None or current.get("point") is None
                else current["point"] - opening["point"]
            ),
            "note": "Built only from saved board snapshots. Public ticket percentages are not stored, so they are not shown.",
        })
    series.sort(key=lambda s: (s["event_id"], s["selection"], s["market"], s["side"]))
    return series


def _profit(bet):
    result = str((bet or {}).get("result") or "")
    stake = _num((bet or {}).get("stake")) or 0.0
    price = _american((bet or {}).get("price"))
    if result == "push" or result == "void":
        return 0.0
    if result == "loss":
        return -stake
    if result != "win" or price is None:
        return None
    if price < 0:
        return stake * (100.0 / -price)
    return stake * (price / 100.0)


def _units(bet, unit=None):
    profit = _profit(bet)
    stake = _num((bet or {}).get("stake"))
    unit_n = _num(unit)
    if profit is None:
        return None
    if unit_n and unit_n > 0:
        return profit / unit_n
    if stake and stake > 0:
        # 1 unit = this bet's own stake when no bankroll unit is stored.
        return profit / stake
    return None


def _minutes_before(bet):
    start = _when((bet or {}).get("commence_time") or (bet or {}).get("start"))
    placed = _when((bet or {}).get("executed_at") or (bet or {}).get("created_at")
                   or (bet or {}).get("placed_at"))
    if start is None or placed is None:
        return None
    return (start - placed).total_seconds() / 60.0


def _band(value, bands, missing="Unknown"):
    n = _num(value)
    if n is None:
        return missing
    for label, pred in bands:
        try:
            if pred(n):
                return label
        except Exception:
            continue
    return missing


def _empty_bucket(name):
    return {"name": name, "n": 0, "w": 0, "l": 0, "p": 0,
            "win_pct": None, "roi": None, "profit": 0.0, "units": 0.0,
            "staked": 0.0}


def _add_bet(bucket, bet, unit=None):
    result = str(bet.get("result") or "")
    if result not in ("win", "loss", "push"):
        return
    bucket["n"] += 1
    if result == "win":
        bucket["w"] += 1
    elif result == "loss":
        bucket["l"] += 1
    else:
        bucket["p"] += 1
    profit = _profit(bet)
    stake = _num(bet.get("stake")) or 0.0
    units = _units(bet, unit)
    if profit is not None:
        bucket["profit"] += profit
    if result != "push":
        bucket["staked"] += stake
    if units is not None:
        bucket["units"] += units


def _finish(bucket):
    decided = bucket["w"] + bucket["l"]
    bucket["win_pct"] = (bucket["w"] / decided) if decided else None
    bucket["roi"] = (bucket["profit"] / bucket["staked"]) if bucket["staked"] else None
    bucket["record"] = f'{bucket["w"]}-{bucket["l"]}' + (f'-{bucket["p"]}' if bucket["p"] else "")
    return bucket


def _group(bets, key_fn, unit=None):
    buckets = {}
    for bet in bets:
        name = key_fn(bet)
        bucket = buckets.setdefault(name, _empty_bucket(name))
        _add_bet(bucket, bet, unit)
    rows = [_finish(b) for b in buckets.values()]
    rows.sort(key=lambda r: (-r["n"], r["name"]))
    return rows


def performance_diagnostics(bets, unit=None):
    """Break graded bets down by sportsbook, odds band, time before start, stake.

    Open bets are ignored. Missing book/time/stake land in Unknown rather
    than being guessed.
    """
    graded = [b for b in (bets or []) if isinstance(b, dict)
              and str(b.get("result") or "") in ("win", "loss", "push")]
    overall = _empty_bucket("All")
    for bet in graded:
        _add_bet(overall, bet, unit)
    _finish(overall)
    curve = []
    running = 0.0
    chronological = sorted(
        graded,
        key=lambda b: str(b.get("graded_at") or b.get("created_at") or ""),
    )
    for bet in chronological:
        profit = _profit(bet)
        if profit is None:
            continue
        running += profit
        curve.append(running)
    return {
        "n": overall["n"],
        "overall": overall,
        "curve": curve,
        "by_book": _group(graded, lambda b: str(b.get("book") or b.get("seen_book") or "Unknown"), unit),
        "by_odds_band": _group(graded, lambda b: _band(b.get("price"), ODDS_BANDS), unit),
        "by_time_before_start": _group(
            graded, lambda b: _band(_minutes_before(b), TIME_BANDS), unit),
        "by_stake": _group(graded, lambda b: _band(b.get("stake"), STAKE_BANDS), unit),
        "by_league": _group(graded, lambda b: str(b.get("sport") or "Unknown"), unit),
    }


def diagnostics_table_rows(groups):
    """Flat rows for Streamlit/PWA tables."""
    out = []
    for row in groups or []:
        win = row.get("win_pct")
        roi = row.get("roi")
        out.append({
            "Group": row.get("name") or "",
            "W-L-P": row.get("record") or "0-0",
            "Win %": "—" if win is None else f"{win:.1%}",
            "ROI": "—" if roi is None else f"{roi:+.1%}",
            "Profit": round(row.get("profit") or 0.0, 2),
            "Units": round(row.get("units") or 0.0, 2),
            "N": row.get("n") or 0,
        })
    return out
