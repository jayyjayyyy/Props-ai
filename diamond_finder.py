"""Conservative longshot-value discovery built on the shipped board probability.

Diamond Finder does not invent a second probability. It uses the same calibrated,
canonical probability that the board ships, compares it with the listed American
price, and only surfaces candidates when the price math clears explicit floors.
A candidate is not a recommendation or a guarantee; stale quotes remain labeled.
"""
import math
import re

from pricing import canonical_prob, decimal, implied, valid_american, fmt_odds, instant


DEFAULTS = {
    "min_odds": 100,
    "max_odds": 3000,
    "min_edge_pp": 2.0,
    "min_ev_pct": 3.0,
    "min_prob": 0.08,
    "max_prob": 0.50,
}


def _finite(value):
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def price_quality(row):
    """Explain market/quote reliability without hiding a positive-EV candidate.

    These are verification flags, not extra probability inputs or hard gates.
    A stale or fragmented price can still be a real opportunity, but the user
    should verify the exact book and price before treating the displayed EV
    as executable.
    """
    if not isinstance(row, dict):
        return {"warnings": [], "quality": "Unknown", "quote_lag_min": None}
    warnings = []
    best = instant(row.get("best_quote_at"))
    fresh = instant(row.get("_quote_at") if row.get("_quote_at") is not None
                    else row.get("quote_at"))
    lag = (max(0.0, (fresh - best).total_seconds() / 60.0)
           if best is not None and fresh is not None else None)
    if lag is not None and lag >= 30:
        warnings.append(f"Best quote is {lag:.0f} minutes behind the freshest quote")
    agreement = str(row.get("agreement") or "").strip().lower()
    if agreement == "low":
        warnings.append("Books show low agreement")
    try:
        spread = float(row.get("spread_pp"))
    except (TypeError, ValueError):
        spread = None
    if spread is not None and math.isfinite(spread) and spread >= 8:
        warnings.append(f"Wide book spread ({spread:.1f}pp)")
    try:
        gap = float(row.get("second_gap_pp"))
    except (TypeError, ValueError):
        gap = None
    if gap is not None and math.isfinite(gap) and gap >= 4:
        warnings.append(f"Best price is an outlier ({gap:.1f}pp from the next book)")
    if warnings:
        quality = "Verify price"
    elif agreement in ("high", "medium") and spread is not None and spread < 4:
        quality = "Consistent market"
    else:
        quality = "Limited market confirmation"
    return {"warnings": warnings, "quality": quality,
            "quote_lag_min": None if lag is None else round(lag, 1)}


def candidate(row, *, min_odds=100, max_odds=3000,
              min_edge_pp=2.0, min_ev_pct=3.0,
              min_prob=0.08, max_prob=0.50):
    """Return an auditable candidate record, or None when evidence is insufficient.

    Edge is measured against the listed price's raw implied probability, not a
    claimed no-vig market probability. This is intentionally conservative and
    is labeled that way in the UI.
    """
    if not isinstance(row, dict):
        return None
    odds = _finite(row.get("price"))
    if odds is None or not valid_american(odds):
        return None
    odds = int(round(odds))
    if odds < min_odds or odds > max_odds:
        return None
    prob = canonical_prob(row)
    if prob is None or not min_prob <= prob <= max_prob:
        return None
    implied_prob = implied(odds)
    dec = decimal(odds)
    if not (math.isfinite(implied_prob) and math.isfinite(dec) and dec > 1):
        return None
    edge_pp = (prob - implied_prob) * 100.0
    ev_pct = (prob * dec - 1.0) * 100.0
    if edge_pp < min_edge_pp or ev_pct < min_ev_pct:
        return None

    quality = price_quality(row)
    model = row.get("model") if isinstance(row.get("model"), dict) else {}
    checks = [
        check for check in (model.get("checks") or [])
        if isinstance(check, dict)
        and not check.get("trial")
        and not str(check.get("label") or check.get("name") or "")
                .strip().casefold().endswith("trial")
        and canonical_prob({"model_prob": check.get("prob")}) is not None
    ]
    market = str(row.get("market") or "Prop")
    return {
        "row": row,
        "probability": prob,
        "listed_implied": implied_prob,
        "edge_pp": edge_pp,
        "ev_pct": ev_pct,
        "odds": odds,
        "odds_label": fmt_odds(odds),
        "market": market,
        "evidence_checks": len(checks),
        "price_quality": quality["quality"],
        "price_warnings": quality["warnings"],
        "quote_lag_min": quality["quote_lag_min"],
        "tier": "Higher modeled edge" if edge_pp >= 4.0 and ev_pct >= 6.0
                else "Research candidate",
        "reason": (f"Model estimate is {edge_pp:.1f} percentage points above "
                   f"the listed price's {implied_prob:.1%} break-even rate; "
                   f"estimated return is {ev_pct:+.1f}% per unit staked."),
    }


def _identity_text(value):
    """Normalize harmless case/whitespace differences in prop identity."""
    return " ".join(str(value or "").casefold().split())


def _event_identity(row, index):
    """Return a sport-scoped event key without merging unrelated slate games."""
    sport = str(row.get("sport") or row.get("league") or "?").strip().casefold()
    event_id = row.get("event_id")
    normalized_event_id = str(event_id).strip().casefold() if event_id is not None else ""
    if normalized_event_id:
        return sport, "id", normalized_event_id
    matchup = row.get("game") or row.get("matchup") or row.get("event_name")
    if not matchup:
        away = row.get("away_team") or row.get("away")
        home = row.get("home_team") or row.get("home")
        if away and home:
            matchup = f"{away} @ {home}"
    start = row.get("commence_time") or row.get("game_date") or row.get("date")
    if start and matchup:
        parsed = instant(start)
        when = parsed.isoformat() if parsed is not None else str(start).strip()
        normalized = " ".join(str(matchup).casefold().split())
        # Archives can reverse home/away order for the same fixture.
        teams = re.split(r"\s+(?:@|vs?\.?)\s+", normalized)
        if len(teams) == 2 and all(teams):
            normalized = " vs ".join(sorted(
                " ".join(team.split()) for team in teams))
        return sport, "time_matchup", when, normalized
    # Insufficient identity: retain both candidates rather than silently
    # deduplicating different games into one longshot.
    return sport, "row", index


def rank_candidates(rows, sort_by="value", **thresholds):
    """Keep the best available price for each exact prop and rank candidates."""
    best = {}
    for row_index, row in enumerate(rows or []):
        item = candidate(row, **thresholds)
        if item is None:
            continue
        r = item["row"]
        # Feed casing/whitespace differences should not create duplicate
        # cards for the same exact selection. Keep the displayed source row.
        selection = r.get("selection") or r.get("player")
        market = r.get("market")
        side = r.get("side")
        # Do not collapse incomplete records: without all three identity
        # fields, two rows may be different props that happen to share blanks.
        prop_identity = (
            (_identity_text(selection), _identity_text(market),
             _identity_text(side), _finite(r.get("point")))
            if selection and market and side
            else ("incomplete", row_index)
        )
        key = (_event_identity(r, row_index), prop_identity)
        prior = best.get(key)
        if prior is None or (item["ev_pct"], item["edge_pp"]) > (
                prior["ev_pct"], prior["edge_pp"]):
            best[key] = item
    found = list(best.values())
    if sort_by == "probability":
        return sorted(found, key=lambda x: (x["probability"], x["ev_pct"]), reverse=True)
    return sorted(found, key=lambda x: (x["ev_pct"], x["edge_pp"]), reverse=True)


def explain(candidate_row):
    """Short, factual explanation for a surfaced candidate."""
    if not isinstance(candidate_row, dict):
        return ""
    lines = [str(candidate_row.get("reason") or "")]
    quality = str(candidate_row.get("price_quality") or "")
    if quality:
        lines.append(f"Price quality: {quality.lower()}.")
    warnings = candidate_row.get("price_warnings")
    if isinstance(warnings, list):
        lines.extend(str(w) for w in warnings if w)
    return " ".join(line for line in lines if line)
