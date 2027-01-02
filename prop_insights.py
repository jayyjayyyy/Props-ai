"""Compact, evidence-first insight blocks for player prop cards.

Pure presentation helpers: they never alter projections, probabilities, gates,
or rankings. All splits are computed from saved game logs at the active line.
"""
import html


def _esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def _summary(values, line, side):
    if not values or line is None:
        return None
    hits = pushes = graded = 0
    for value in values:
        if value == line:
            pushes += 1
            continue
        graded += 1
        over = str(side or "Over").lower() not in ("under", "no", "lower")
        hits += int(value > line if over else value < line)
    return {
        "hits": hits,
        "n": graded,
        "pushes": pushes,
        "rate": hits / graded if graded else None,
        "avg": sum(values) / len(values),
        "games": len(values),
    }


def _recent_values(row):
    series = row.get("recent_games")
    if not isinstance(series, list):
        return []
    for item in series:
        if not isinstance(item, (list, tuple)) or len(item) < 2 or not isinstance(item[1], list):
            continue
        values = []
        # The board stores newest-first; cards read oldest -> newest.
        for game in reversed(item[1]):
            if isinstance(game, (list, tuple)) and len(game) >= 2:
                value = _num(game[1])
                if value is not None:
                    values.append(value)
        return values
    return []


def _rate_tuple(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) < 3:
        return None
    rate, hits, n = _num(raw[0]), _num(raw[1]), _num(raw[2])
    if rate is None or n is None or n <= 0:
        return None
    return {"rate": max(0.0, min(1.0, rate)), "hits": int(hits or 0), "n": int(n)}


def _split_pairs(form):
    with_rows = form.get("with", [])
    without_rows = form.get("without", [])
    if not isinstance(with_rows, (list, tuple)):
        with_rows = []
    if not isinstance(without_rows, (list, tuple)):
        without_rows = []
    by_name = {}
    for item in with_rows:
        if isinstance(item, dict) and item.get("name"):
            by_name.setdefault(str(item["name"]).casefold(), {})["with"] = item
    for item in without_rows:
        if isinstance(item, dict) and item.get("name"):
            by_name.setdefault(str(item["name"]).casefold(), {})["without"] = item
    return [(name, pair) for name, pair in by_name.items()
            if isinstance(pair.get("with"), dict) and isinstance(pair.get("without"), dict)]


def _split_card(name, pair):
    bits = []
    for mode in ("with", "without"):
        item = pair[mode]
        n = int(_num(item.get("n")) or 0)
        hits = int(_num(item.get("hits")) or 0)
        avg = _num(item.get("avg"))
        rate = _num(item.get("rate"))
        if n <= 0 or avg is None:
            continue
        pct = max(0.0, min(100.0, (rate or 0.0) * 100.0))
        bits.append(
            f'<div class="bb-split-row"><span class="bb-split-label">{mode.upper()}</span>'
            f'<span class="bb-split-meter"><i style="width:{pct:.1f}%"></i></span>'
            f'<b>{hits}/{n}</b><small>avg {avg:.1f}</small></div>'
        )
    if len(bits) != 2:
        return ""
    return (f'<div class="bb-mate-split"><div class="bb-mate-title">👥 With vs without '
            f'{_esc(name)} <span>same prop line</span></div>{"".join(bits)}</div>')


def card_html(row):
    """Visible L5/L10 hit bubbles plus teammate on/off splits when both exist."""
    if not isinstance(row, dict) or row.get("market") in (
        "Moneyline", "Spread", "Game Total", "Team Total"
    ):
        return ""
    line = _num(row.get("point"))
    if line is None:
        return ""
    side = row.get("side") or "Over"
    values = _recent_values(row)
    if not values:
        return ""
    form = row.get("form") if isinstance(row.get("form"), dict) else {}
    chunks = []
    for label, count in (("LAST 5", 5), ("LAST 10", 10)):
        sample = values[-count:]
        if not sample:
            continue
        summary = _summary(sample, line, side)
        if not summary:
            continue
        dots = []
        for idx, value in enumerate(sample):
            mark = "push" if value == line else (
                "hit" if (value > line if str(side).lower() not in ("under", "no", "lower") else value < line)
                else "miss"
            )
            dots.append(f'<i class="bb-dot {mark}" title="Game {idx + 1}: {_esc(value):s}"></i>')
        chunks.append(
            f'<div class="bb-form-window"><div class="bb-form-head"><b>{label}</b>'
            f'<strong>{summary["hits"]}/{summary["n"]}</strong>'
            f'<span>{summary["rate"] * 100:.0f}% hit</span></div>'
            f'<div class="bb-dots">{"".join(dots)}</div></div>'
        )
    splits = []
    for name, pair in _split_pairs(form)[:2]:
        item = _split_card(pair["with"].get("name") or pair["without"].get("name") or name, pair)
        if item:
            splits.append(item)
    if not chunks and not splits:
        return ""
    return (f'<section class="bb-prop-insights"><div class="bb-insights-heading">'
            f'<span>PLAYER FORM</span><small>Results vs {_esc(line)} { _esc(side).lower() }</small></div>'
            f'<div class="bb-form-grid">{"".join(chunks)}</div>{"".join(splits)}</section>')
