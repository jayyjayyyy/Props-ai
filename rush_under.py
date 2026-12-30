"""NFL rushing yards Unders: a paper-only record at real prices.

Why: on 1,450 DraftKings rushing yards lines this season (weeks 1-16 2026) the Over won 45.4%
(+/- 2.4), but those lines were saved without prices, so nobody knows if the Under paid. Another
study of DraftKings closes found the same lean (Overs 3.3 points short of their no-vig price).

Rule, fixed on Dec 29 2026: every rushing yards Under in the graded record from START on, at the
best price among his books, on the line closest to even, one per player and game, priced -150 to
+150. Nothing here changes a pick or a stake.
"""
import price_first

START = "2026-12-30T00:00:00Z"
MAX_PRICE = 150
MIN_BETS, MIN_GAMES = 300, 60


def picks(rows):
    """price_first-style rows: the one line per player closest to an even chance."""
    out = []
    for r in rows or []:
        p, price = price_first._num(r.get("market_prob")), price_first._num(r.get("price"))
        if r.get("side") != "Under" or p is None or price is None or not 100 <= abs(price) <= MAX_PRICE:
            continue
        out.append({**r, "ev_price": -abs(p - 0.5)})      # ranks lines; the result is never looked at
    return price_first.one_per_bet(out)


def report(rows):
    rep = price_first.report(picks(rows))
    early = rep["n"] < MIN_BETS or rep["games"] < MIN_GAMES
    rep["status"] = "early" if early else "ahead" if (rep["low"] or 0) > 0 else \
        "behind" if (rep["high"] or 0) < 0 else "unclear"
    return rep
