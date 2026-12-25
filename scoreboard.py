"""Plain reads of the app's graded record and of the bets you placed.

Every threshold here was checked on graded games on Dec 25 2026:
* A result is only called winning or losing when it is over 2.6 error margins
  from zero across 30+ games. The margin is per game, since lines from one game
  win and lose together.
* Closing line: lines taken 2h+ before the start that beat the close by 2%+
  returned +8.7% (866 lines, 112 games, margin 3.9); lines 5%+ behind it
  returned -8.9% (3,149 lines, 123 games, margin 1.9).
* Parlays: 36,000 tickets of 2 to 4 legs from different graded games. The
  all-hit chance was right (24.6% said, 25.2% hit for two legs). Tickets priced
  15%+ against the bettor lost 12% to 29% in all six groups. Tickets priced in
  the bettor's favor were NOT reliably profitable, so nothing here praises one.
"""
import math

MIN_GAMES = 30
Z = 2.6
BAD_PARLAY_EV = -0.15
MIN_CLV_BETS = 30
VALUE_LABELS = {"1": "Good value, 4%+", "2": "Good value, 2-4%", "3": "Slight value, 0-2%", "4": "Bad value"}
SAID_LABELS = {"50": "50-55%", "55": "55-60%", "60": "60-65%", "65": "65-70%", "70": "70%+"}


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def verdict(row, good="Winning", bad="Losing"):
    v, se, games = _num(row.get("value")), _num(row.get("se")), _num(row.get("games")) or 0
    if v is None or not se or games < MIN_GAMES:
        return "Too early"
    if abs(v) < Z * se:
        return "Can't tell yet"
    return good if v > 0 else bad


def said_read(row):
    """Said vs hit: within 3 points of what the app said is what it should do."""
    got = verdict(row, "Hits more", "Hits less")
    return "On target" if got == "Can't tell yet" and abs(_num(row.get("value"))) <= 0.03 else got


def table(rows, section, league="All"):
    """Display rows for one section, in a fixed order (never sorted by profit:
    that floats lucky small samples to the top)."""
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or r.get("section") != section or _num(r.get("value")) is None:
            continue
        if league not in (None, "All") and r.get("sport") != league:
            continue
        base = {"League": r.get("sport"), "Games": int(_num(r.get("games")) or 0)}
        lab = str(r.get("label"))
        if section == "said":
            out.append({**base, "App said": SAID_LABELS.get(lab, lab), "Average": _num(r.get("said")) * 100,
                        "Hit": _num(r.get("hit")) * 100, "Read": said_read(r)})
        else:
            out.append({**base, ("Value" if section == "value" else "Bet type"):
                        VALUE_LABELS.get(lab, lab) if section == "value" else lab,
                        "Per $1": _num(r["value"]) * 100, "Read": verdict(r)})
    return out


def leg_bets(tickets):
    """Legs of saved tickets as single rows, for the closing-line check. Only
    legs with a real price: an assumed -110 would make up a result."""
    out = []
    for t in tickets or []:
        if not isinstance(t, dict):
            continue
        for leg in t.get("legs") if isinstance(t.get("legs"), list) else []:
            if isinstance(leg, dict) and leg.get("pick_key") and leg.get("got") is not None:
                out.append({**{k: leg.get(k) for k in ("event_id", "market", "selection", "side", "point", "sport")},
                            "price": leg["got"], "commence_time": leg.get("commence")})
    return out


def clv_read(clv):
    n = int((clv or {}).get("n") or 0)
    if not n:
        return "No closing prices for your bets yet. They're saved in the last 90 minutes before a game."
    if n < MIN_CLV_BETS:
        return f"Only {n} so far. Wait for {MIN_CLV_BETS} or more before reading anything into it."
    return ("You're getting better prices than the final line, the best early sign of an edge."
            if clv["avg"] > 0 else "You're getting worse prices than the final line. Bet earlier or compare books.")


def parlay_check(legs, detail, dec):
    """Plain facts about a ticket before it's saved, or why there aren't any.

    legs: the legs with their chance (0-1, None when unknown) and label.
    detail: core.parlay_detail for them. dec: the ticket's own decimal odds."""
    legs = [l for l in legs or [] if isinstance(l, dict)]
    if len(legs) < 2 or not dec or dec <= 1:
        return None
    known = [l for l in legs if _num(l.get("p")) is not None]
    if len(known) < len(legs):
        return {"known": False, "missing": len(legs) - len(known)}
    p, ev = _num((detail or {}).get("prob")), _num((detail or {}).get("ev"))
    if p is None:
        return {"known": False, "missing": 0}
    ev = p * dec - 1 if ev is None else ev
    weak = min(known, key=lambda l: l["p"])
    games = [l.get("event_id") for l in legs]
    return {"known": True, "prob": p, "ev": ev, "bad": ev <= BAD_PARLAY_EV, "need": 1 / dec,
            "weakest": weak.get("label") or "", "weakest_p": weak["p"], "same_game": len(set(games)) < len(games)}
