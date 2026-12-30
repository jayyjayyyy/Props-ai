"""Price-first test: a paper-only record of picks chosen on price alone.

No projection, sim or check is used. A line qualifies when the price at one of
the regular US books beats the no-vig chance from the OTHER books by a set
margin. Nothing here changes a verdict, a stake or a chance.

The rule was fixed on Dec 24 2026. core.grade_boards stamps a qualifying line
with RULE as it grades the game, from the last board saved before the start, so
the record only holds games graded after the rule was written down. If the rule
changes, change RULE too: results under different rules must not be pooled.
"""
import math

import pricing

RULE = "v1"
STAMP = "_meta_price_first"          # book_probs key holding the rule version
STAMP_EV = "_meta_price_first_ev"    # the edge, in percent
START = "2026-12-24T00:00:00Z"       # the rule did not exist before this
MIN_EV, MAX_EV = 2.5, 10.0           # percent; bigger gaps are usually an old price
MIN_OTHERS = 4                       # other books needed to judge a price
MAX_PRICE = 250                      # skip long shots and heavy favourites
MIN_BETS, MIN_GAMES = 300, 100       # below this the page says "too early"

# Odds feed title -> key. The key is needed to leave the book's own price out
# of the chance it is judged against; a title not listed here never qualifies.
BOOKS = {"DraftKings": "draftkings", "FanDuel": "fanduel", "BetMGM": "betmgm",
         "Caesars": "williamhill_us", "BetRivers": "betrivers", "Fanatics": "fanatics",
         "ESPN BET": "espnbet", "theScore Bet": "espnbet", "Bally Bet": "ballybet",
         "Hard Rock Bet": "hardrockbet"}
# Kalshi is left out, as in the engine's own anchor. Underdog is a line source,
# so it counts toward the chance but not toward MIN_OTHERS.
SKIP = {"kalshi"}
NOT_A_BOOK = {"underdog"}


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def edge(row, weight):
    """Percent edge of a board row under the rule, or None when it doesn't qualify.
    weight: book key -> its weight in the consensus (core.BOOK_WEIGHT)."""
    if not isinstance(row, dict) or row.get("book_bettable") is False or row.get("one_sided"):
        return None
    own = BOOKS.get(row.get("book"))
    price = _num(row.get("price"))
    probs = row.get("book_probs")
    if own is None or price is None or not 100 <= abs(price) <= MAX_PRICE or not isinstance(probs, dict):
        return None
    num = den = 0.0
    n = 0
    for book, p in probs.items():
        if not isinstance(book, str) or book == own or book in SKIP \
                or book.startswith(("_meta", "kalshi_")):
            continue
        p = _num(p)
        if p is None or not 0 < p < 1:
            continue
        w = weight.get(book, 1.0)
        num, den = num + p * w, den + w
        n += book not in NOT_A_BOOK
    if n < MIN_OTHERS or den <= 0:
        return None
    ev = (num / den * pricing.decimal(price) - 1) * 100
    return round(ev, 2) if MIN_EV <= ev < MAX_EV else None


def stamp(row, weight, stale=False, before_start=True):
    """book_probs keys to save on a graded row: the rule version and edge, or {}."""
    if stale or not before_start:
        return {}
    ev = edge(row, weight)
    return {} if ev is None else {STAMP: RULE, STAMP_EV: ev}


def _bet_key(r):
    """One bet per player and market in a game; both teams share one side bet."""
    market = str(r.get("market") or "")
    team_side = "Spread" in market or "Moneyline" in market
    return r.get("event_id"), market, None if team_side else r.get("selection")


def one_per_bet(rows):
    """Keep the biggest edge per bet, so a ladder of lines counts once. The
    result is never looked at; ties go to the lower pick_key."""
    best = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ev = _num(r.get("ev_price"))
        if ev is None:
            continue
        rank = (-ev, str(r.get("pick_key") or ""))
        k = _bet_key(r)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r)
    return [r for _, r in best.values()]


def fair(price, ev):
    """The other books' chance for a qualifying line, read back from its price and edge
    (edge = chance x decimal price - 1), so graded rows need nothing new saved."""
    price, ev = _num(price), _num(ev)
    if price is None or ev is None or abs(price) < 100:
        return None
    p = (1 + ev / 100) / pricing.decimal(price)
    return p if 0 < p < 1 else None


def likeliest_per_bet(rows):
    """Keep the line the other books call most likely per bet, among lines that already
    qualify on price. Same bets as one_per_bet, a different rung of the ladder: the edge
    floor is unchanged, so this trades size of edge for chance of winning and nothing
    else. The result is never looked at; ties go to the bigger edge, then the lower pick_key."""
    best = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ev = _num(r.get("ev_price"))
        p = fair(r.get("price"), ev)
        if p is None:
            continue
        rank = (-round(p, 6), -ev, str(r.get("pick_key") or ""))
        k = _bet_key(r)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r)
    return [r for _, r in best.values()]


def upcoming(boards, weight, stale_flag, pick=None):
    """Lines that qualify on saved boards for games still to start, best edge first
    (pick=likeliest_per_bet: the likeliest qualifying line per bet, likeliest first)."""
    out = []
    for eid, gv in (boards or {}).items():
        game = gv.get("game") if isinstance(gv, dict) and isinstance(gv.get("game"), dict) else {}
        for r in (gv.get("rows") if isinstance(gv, dict) else None) or []:
            ev = None if not isinstance(r, dict) or stale_flag(r) else edge(r, weight)
            if ev is not None:
                out.append({"event_id": eid, "commence_time": game.get("commence_time"),
                            "game": f"{game.get('away_team') or ''} @ {game.get('home_team') or ''}",
                            "market": r.get("market"), "selection": r.get("selection"),
                            "side": r.get("side"), "point": r.get("point"), "price": r.get("price"),
                            "book": r.get("book"), "ev_price": ev, "row": r,
                            "fair": fair(r.get("price"), ev),
                            "pick_key": f"{eid}|{r.get('market')}|{r.get('selection')}|{r.get('side')}|{r.get('point')}"})
    if pick is likeliest_per_bet:
        return sorted(pick(out), key=lambda x: (-(x["fair"] or 0), -x["ev_price"], x["pick_key"]))
    return sorted(one_per_bet(out), key=lambda x: (-x["ev_price"], x["pick_key"]))


# What this rule did on the boards graded Dec 13-24 2026, last saved price, one bet
# per player and market. The rule was written by someone who could see most of those
# games, so this is a hint and not proof; report() on games since START is the test.
# Nearby settings (1-5% floor, 6-20% cap, 3-8 other books) ran +4.5% to +11.5%, and it
# stayed ahead with any one day left out. Gaps over 10% went 2-7: old or wrong prices.
LOOKBACK = {"n": 304, "games": 121, "hit": 0.586, "breakeven": 0.539,
            "roi": 0.089, "low": -0.012, "high": 0.190}
# Those are lines that still qualified on the last board. Bet the moment a line first
# qualified and it is a different story (saved price snapshots, checked Dec 25 2026):
# the 370 graded ones lost 2.9% a bet, 305 of them were gone by the last board and those
# lost 6.6%, and every line either way together made +1.0% [-6.5%, +8.8%] over 609 bets.
# The other books' number usually moved to meet the odd price, not the reverse. So a
# line on an early board is only something to look at again nearer the start.
ALL_SHOWN = {"n": 609, "roi": 0.010, "low": -0.065, "high": 0.088}
GONE_BY_LAST = 0.82
# Pushes wait for the last pull: the graded record is prices saved about 10-20 minutes before the
# start, and lines bet when they first showed up lost money (above).
# "Most likely" order (likeliest_per_bet), written Dec 30 2026 after he asked for the
# highest chance of hitting without giving up price. It is an order, not a new rule:
# every line still clears MIN_EV. On the 120 graded picks at his books (Dec 25-29, 59
# games) no bet had two qualifying rungs, so both orders hold the same picks and share
# one record. By the other books' chance: top third said 61.5%, hit 65.0% (40 picks,
# +9.5% a bet, range -16% to +35%); bottom third said 50.5%, hit 42.5%. Too few to prove.
ALERT_MIN = 45                       # minutes
WINDOW_H = 3.0                       # hours; the same window a PLAY is judged in


def worst_price(price, ev):
    """The lowest American price that still clears MIN_EV, given today's price and edge."""
    dec = (1 + MIN_EV / 100) / ((1 + ev / 100) / pricing.decimal(price))
    return math.ceil((dec - 1) * 100) if dec >= 2 else -math.floor(100 / (dec - 1))


def tonight(boards, weight, stale_flag, now, pick=None):
    """Qualifying lines you could still bet: the game hasn't started and he isn't ruled out.
    "early" marks a price saved more than WINDOW_H before the start (or at an unknown time)."""
    live, early = {}, set()
    for eid, gv in (boards or {}).items():
        if not isinstance(gv, dict):
            continue
        game = gv.get("game") if isinstance(gv.get("game"), dict) else {}
        start = pricing.instant(game.get("commence_time"))
        if start is None or start <= now:
            continue
        pulled = pricing.instant(gv.get("pulled"))
        if pulled is None or (start - pulled).total_seconds() > WINDOW_H * 3600:
            early.add(eid)
        live[eid] = {**gv, "rows": [r for r in gv.get("rows") or []
                                    if isinstance(r, dict) and r.get("verdict") != "OUT"]}
    out = upcoming(live, weight, stale_flag, pick)
    for r in out:
        r["down_to"] = worst_price(r["price"], r["ev_price"])
        r["early"] = r["event_id"] in early
    return out


def bet_id(r):
    """One id per bet whatever its line, so a moved line doesn't push twice."""
    return "|".join(str(x or "") for x in _bet_key(r))


def alert_push(found, sent, now, cap=5):
    """(title, body, sent) for new lines near the start, or (None, None, sent) when there are none.

    found: tonight()'s lines. sent: {bet_id: ISO time} already pushed; ids over two days old are
    dropped from the copy returned. Early lines never push: most are gone by the start."""
    keep = {}
    for k, at in (sent if isinstance(sent, dict) else {}).items():
        t = pricing.instant(at)
        if t is not None and (now - t).total_seconds() < 2 * 86400:
            keep[k] = at
    new = [r for r in found or [] if not r.get("early") and bet_id(r) not in keep]
    if not new:
        return None, None, keep
    lines = []
    for r in new[:cap]:
        side = "" if r["side"] in (None, r["selection"]) else str(r["side"])
        pt = "" if r["point"] is None else f'{r["point"]:g}'
        pick = " ".join(x for x in (str(r["selection"] or ""), side, pt, str(r["market"] or "")) if x)
        lines.append(f'{pick}: {pricing.fmt_odds(r["price"])} at {r["book"]}, {r["ev_price"]:.1f}% better '
                     f'than the other books. Skip below {pricing.fmt_odds(r["down_to"])}.')
    if len(new) > cap:
        lines.append(f"+{len(new) - cap} more under Best prices")
    lines.append("Still a test, not PLAYs.")
    title = f'💲 {len(new)} good price{"s" if len(new) != 1 else ""} near the start'
    return title, "\n".join(lines), {**keep, **{bet_id(r): now.isoformat() for r in new}}


def report(rows, pick=None):
    """Flat one-unit results. The range is a 95% interval that treats each game
    as one observation, because bets in a game tend to win or lose together.
    pick chooses the one line per bet (default: the biggest edge)."""
    bets, games = [], {}
    for r in (pick or one_per_bet)(rows):
        price, result = _num(r.get("price")), r.get("result")
        if price is None or abs(price) < 100 or result not in ("win", "loss", "push"):
            continue
        profit = {"win": pricing.decimal(price) - 1, "loss": -1.0, "push": 0.0}[result]
        bets.append((result, pricing.implied(price), profit))
        g = games.setdefault(r.get("event_id"), [0, 0.0])
        g[0] += 1
        g[1] += profit
    n = len(bets)
    settled = [b for b in bets if b[0] != "push"]
    out = {"n": n, "games": len(games), "wins": sum(b[0] == "win" for b in bets),
           "losses": sum(b[0] == "loss" for b in bets), "pushes": n - len(settled),
           "units": sum(b[2] for b in bets), "hit": None, "breakeven": None,
           "roi": None, "low": None, "high": None}
    if settled:
        out["hit"] = out["wins"] / len(settled)
        out["breakeven"] = sum(b[1] for b in settled) / len(settled)
    if n:
        out["roi"] = roi = out["units"] / n
        k = len(games)
        if k >= 2:
            se = math.sqrt(k / (k - 1) * sum((p - roi * c) ** 2 for c, p in games.values())) / n
            out["low"], out["high"] = roi - 1.96 * se, roi + 1.96 * se
    out["status"] = status(out)
    return out


def status(rep):
    if rep["n"] < MIN_BETS or rep["games"] < MIN_GAMES:
        return "early"
    if rep["low"] is not None and rep["low"] > 0:
        return "ahead"
    if rep["high"] is not None and rep["high"] < 0:
        return "behind"
    return "unclear"


STATUS_TEXT = {
    "early": f"Too early to judge. Wait for at least {MIN_BETS} picks across {MIN_GAMES} games.",
    "ahead": "Ahead by more than luck usually explains. That is still no promise about future games.",
    "behind": "Behind by more than luck usually explains. Picking on price alone is not working.",
    "unclear": "Enough picks, but the result could still be luck either way.",
}
