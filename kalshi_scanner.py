"""Kalshi-only ladder mispricing and stale-quote scanner.

Uses quotes already downloaded for the slate. No extra API calls.
Flags inverted ladders, locked YES/NO pairs, and outlier or stale quotes.
"""
from pricing import kalshi_fee, series_fee_rates


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def _series_key(q):
    return (
        str(q.get("sport") or ""),
        str(q.get("event_ticker") or q.get("event_date") or ""),
        str(q.get("kind") or ""),
        str(q.get("market") or ""),
        str(q.get("player") or ""),
        str(q.get("team") or ""),
    )


def _taker_rate(q):
    taker, _, _ = series_fee_rates(q.get("fee_type"), q.get("fee_multiplier"))
    return taker


def _ask_cost(price, q):
    price = _num(price)
    if price is None or not 0 < price < 1:
        return None
    return price + kalshi_fee(price, 1.0, _taker_rate(q))


def scan_quotes(quotes, stale_gap_s=900, outlier_cents=12):
    """Flag inverted ladders, locked pairs, and outlier/stale quotes.

    Returns a list of dicts: {kind, tickers, detail, edge}.
    """
    quotes = [q for q in quotes or [] if isinstance(q, dict) and q.get("line") is not None]
    groups = {}
    for q in quotes:
        groups.setdefault(_series_key(q), []).append(q)
    flags = []
    for key, rows in groups.items():
        rows = sorted(rows, key=lambda r: float(r["line"]))
        flags.extend(_inverted(rows))
        flags.extend(_locked(rows))
        flags.extend(_outliers(rows, outlier_cents))
    flags.extend(_stale(quotes, stale_gap_s))
    return flags


def _inverted(rows):
    """A harder YES strike priced richer than an easier YES strike."""
    flags = []
    kind = (rows[0].get("kind") if rows else "") or ""
    # For overs / player props, a higher line is harder for YES.
    harder_is_higher = kind in ("player", "total", "team", "")
    ordered = rows if harder_is_higher else list(reversed(rows))
    for i, easy in enumerate(ordered):
        ye = _num(easy.get("yes_ask"))
        if ye is None:
            continue
        for hard in ordered[i + 1:]:
            yh = _num(hard.get("yes_ask"))
            if yh is None:
                continue
            if yh > ye + 0.005:
                flags.append({
                    "kind": "inverted",
                    "tickers": [easy.get("ticker"), hard.get("ticker")],
                    "detail": (f"Harder YES {hard.get('line')} at {yh * 100:.0f}¢ is richer than "
                               f"easier YES {easy.get('line')} at {ye * 100:.0f}¢"),
                    "edge": round((yh - ye) * 100, 1),
                    "player": easy.get("player") or easy.get("team") or "",
                    "market": easy.get("market") or "",
                })
                break
    return flags


def _locked(rows):
    """Easier YES + harder NO costing under $1 after both taker fees."""
    flags = []
    kind = (rows[0].get("kind") if rows else "") or ""
    harder_is_higher = kind in ("player", "total", "team", "")
    ordered = rows if harder_is_higher else list(reversed(rows))
    for i, easy in enumerate(ordered):
        yes_cost = _ask_cost(easy.get("yes_ask"), easy)
        if yes_cost is None:
            continue
        for hard in ordered[i + 1:]:
            no_cost = _ask_cost(hard.get("no_ask"), hard)
            if no_cost is None:
                continue
            total = yes_cost + no_cost
            if total < 0.995:
                flags.append({
                    "kind": "locked",
                    "tickers": [easy.get("ticker"), hard.get("ticker")],
                    "detail": (f"Easier YES {easy.get('line')} + harder NO {hard.get('line')} "
                               f"cost {total * 100:.1f}¢ after fees"),
                    "edge": round((1.0 - total) * 100, 1),
                    "player": easy.get("player") or easy.get("team") or "",
                    "market": easy.get("market") or "",
                })
    return flags


def _outliers(rows, outlier_cents):
    flags = []
    asks = [_num(r.get("yes_ask")) for r in rows]
    known = [a for a in asks if a is not None]
    if len(known) < 3:
        return flags
    known_sorted = sorted(known)
    mid = known_sorted[len(known_sorted) // 2]
    for r, ask in zip(rows, asks):
        if ask is None:
            continue
        gap = abs(ask - mid) * 100
        if gap >= outlier_cents and (ask > 0.92 or ask < 0.08 or gap >= outlier_cents + 6):
            flags.append({
                "kind": "outlier",
                "tickers": [r.get("ticker")],
                "detail": (f"{r.get('player') or r.get('team') or r.get('market')} "
                           f"{r.get('line')} YES {ask * 100:.0f}¢ is {gap:.0f}¢ from the ladder median"),
                "edge": round(gap, 1),
                "player": r.get("player") or r.get("team") or "",
                "market": r.get("market") or "",
            })
    return flags


def _stale(quotes, stale_gap_s):
    flags = []
    stamps = []
    for q in quotes:
        if q.get("stale"):
            flags.append({
                "kind": "stale",
                "tickers": [q.get("ticker")],
                "detail": f"{q.get('ticker')} is a retained stale quote, not a fresh PLAY price",
                "edge": None,
                "player": q.get("player") or q.get("team") or "",
                "market": q.get("market") or "",
            })
            continue
        stamps.append(q)
    # Quotes whose fetched_at lags the newest quote in the same scan.
    times = []
    for q in stamps:
        raw = str(q.get("fetched_at") or "")
        times.append(raw)
    newest = max(times) if times else ""
    if not newest:
        return flags
    for q in stamps:
        raw = str(q.get("fetched_at") or "")
        if raw and raw < newest:
            # ISO timestamps compare lexicographically when both are UTC Z/+00.
            flags.append({
                "kind": "stale",
                "tickers": [q.get("ticker")],
                "detail": f"{q.get('ticker')} quote is older than the rest of this Kalshi pull",
                "edge": None,
                "player": q.get("player") or q.get("team") or "",
                "market": q.get("market") or "",
            })
    return flags


def flags_html(flags, limit=8):
    """Compact HTML panel. Empty string when nothing is flagged."""
    flags = [f for f in flags or [] if isinstance(f, dict)]
    if not flags:
        return ""
    items = []
    for f in flags[:limit]:
        kind = str(f.get("kind") or "flag")
        items.append(
            f'<li><b>{kind}</b> · {f.get("detail") or ""}</li>'
        )
    extra = "" if len(flags) <= limit else f"<small>+{len(flags) - limit} more</small>"
    return (
        '<section class="pm-block pm-kx-scan"><h3>Kalshi ladder scan</h3>'
        f'<ul>{"".join(items)}</ul>{extra}'
        '<p>These flags reuse the quotes already on the slate. They are not PLAY signals.</p>'
        '</section>'
    )
