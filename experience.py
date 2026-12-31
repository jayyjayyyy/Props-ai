import re
"""Experience helpers: tonight snapshot, plain-English why, copy-slip,
line shopping, parlay correlation summary, loss autopsy, tendencies.

Pure functions over the row/bet dicts the app already builds -- no
Streamlit, no Supabase, no new data. Every number shown comes from fields
already computed by core/model/signals; nothing here changes a verdict,
probability, or price.
"""
import math
from collections import defaultdict
from datetime import datetime, timezone

from signals import effective_verdict


def _num(x):
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _prob_pct(r):
    """The one shipped hit chance in percent (pricing.canonical_prob)."""
    from pricing import canonical_prob
    p = canonical_prob(r or {})
    return None if p is None else p * 100


def _edge(r):
    e = _num((r or {}).get("edge_pp"))
    if e is None:
        e = _num((r or {}).get("ev"))
    return e


def evidence_snapshot(r):
    """Summarize evidence actually present on a pick without inventing a confidence score.

    Counts and ranges are descriptive only: book count is not independence,
    recent results are not a forecast, and gate coverage is not a probability.
    """
    r = r if isinstance(r, dict) else {}
    items, limits = [], []

    books = _num(r.get("books"))
    spread = _num(r.get("spread_pp"))
    if books is not None and books > 0:
        count = max(0, int(round(books)))
        detail = f"{count} sportsbook price{'s' if count != 1 else ''} included"
        if spread is not None and spread >= 0:
            detail += f" · {spread:.1f}-point range"
        items.append({"label": "Market coverage", "detail": detail})
        if count < 3:
            limits.append("Limited book coverage; the market comparison may be noisy.")

    n = _num(r.get("recent_n"))
    rate = _num(r.get("recent_rate"))
    if n is not None and n > 0 and rate is not None and 0 <= rate <= 1:
        n = int(n)
        hits = max(0, min(n, int(round(rate * n))))
        items.append({"label": "Recent results", "detail": f"{hits} of {n} games hit this line"})
        if n < 5:
            limits.append("Small recent sample; this describes past results, not a forecast.")

    sim_share = _num(r.get("sim_share_w"))
    sim = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    sim_prob = _num(sim.get("prob"))
    if sim_share is not None and sim_share > 0 and sim_prob is not None:
        items.append({"label": "Full-roster simulation",
                      "detail": f"{sim_prob:.0f}% estimate · {sim_share:.0%} weight in the blended number"})

    gates = r.get("gates") if isinstance(r.get("gates"), dict) else None
    statuses = []
    if gates:
        for value in gates.values():
            status = value[0] if isinstance(value, (list, tuple)) and value else value
            status = str(status or "").lower()
            if status in ("pass", "fail", "pending", "caution"):
                statuses.append(status)
    else:
        checks = r.get("profile_checks") if isinstance(r.get("profile_checks"), (list, tuple)) else []
        statuses = [str(c.get("status") or "").lower() for c in checks
                    if isinstance(c, dict) and not c.get("demoted")
                    and str(c.get("status") or "").lower() in ("pass", "fail", "pending", "caution")]
    if statuses:
        passed = sum(status == "pass" for status in statuses)
        items.append({"label": "Checks", "detail": f"{passed} of {len(statuses)} available checks passing"})
        if any(status == "pending" for status in statuses):
            limits.append("At least one check is still pending.")

    return {"items": items, "limitations": limits}


def pick_label(r):
    r = r or {}
    who = r.get("player/team") or r.get("selection") or ""
    pick = r.get("pick") or ""
    if who and pick.startswith(who):
        pick = pick[len(who):].strip()
    market = r.get("market") or ""
    bits = [who, market, pick]
    return " ".join(b for b in bits if b).strip() or "Pick"


def _when(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def tonight_snapshot(rows, games=None, exposure_total=0.0, bankroll=0.0, now=None):
    """The 10-second card: best PLAY, safest, biggest edge, next game,
    open exposure. Reuses effective verdicts so it can never disagree
    with the cards below it."""
    rows = list(rows or [])
    plays = [r for r in rows if effective_verdict(r) == "PLAY"]
    strong = [r for r in rows if effective_verdict(r) in ("PLAY", "HIGH")]
    best_play = max(plays, key=lambda r: ((_edge(r) or -1e9), _prob_pct(r) or 0),
                    default=None)
    safest = max(strong, key=lambda r: (_prob_pct(r) or 0), default=None)
    biggest = max(strong, key=lambda r: ((_edge(r) or -1e9), _prob_pct(r) or 0),
                  default=None)
    now = now or datetime.now(timezone.utc)
    upcoming = []
    for g in games or []:
        t = _when(g.get("commence_time") or g.get("commence"))
        if t and t >= now:
            upcoming.append((t, g))
    next_game = min(upcoming, key=lambda x: x[0])[1] if upcoming else None
    exp = _num(exposure_total) or 0.0
    bank = _num(bankroll) or 0.0
    return {
        "best_play": best_play,
        "safest": safest,
        "biggest_edge": biggest,
        "next_game": next_game,
        "play_count": len(plays),
        "high_count": sum(effective_verdict(r) == "HIGH" for r in rows),
        "exposure": exp,
        "exposure_pct": (100 * exp / bank) if bank > 0 else None,
    }


def why_pick(r, limit=3):
    """3 plain-English reasons + 1 risk, from checks/gates/signals the
    row already carries. Never invents a reason the data doesn't show.
    limit: how many reasons to keep (the card's one-liner scans them all)."""
    r = r or {}
    reasons, risks = [], []
    p, e = _prob_pct(r), _edge(r)
    if p is not None:
        reasons.append(f"The app gives it a {p:.0f}% chance to hit.")
    if e is not None and e > 0:
        if r.get("edge_kind") == "model":
            # edge_pp on a board row is the app against the books' no-vig chance.
            reasons.append(f"{e:.1f} pts above the books' fair chance.")
        else:
            reasons.append(f"Price is {e:+.1f} pts better than fair — that's the edge.")
    for c in r.get("profile_checks") or []:
        label, detail = c.get("label") or "", (c.get("detail") or "").strip()
        text = f"{label}: {detail}" if detail else label
        if c.get("demoted"):
            continue   # learned to add nothing: shown on the checks list, not a reason or a risk
        if c.get("status") == "pass" and text:
            reasons.append(text)
        elif c.get("status") in ("fail", "pending", "caution") and text:
            risks.append(text)
    for name, pair in (r.get("gates") or {}).items():
        if not isinstance(pair, (list, tuple)) or not pair:
            continue
        status = pair[0]
        detail = str(pair[1]).strip() if len(pair) > 1 else ""
        text = f"{name}: {detail}" if detail else str(name)
        if status == "pass":
            reasons.append(text)
        elif status in ("fail", "pending", "caution"):
            risks.append(text)
    if r.get("recent_n") and r.get("recent_rate") is not None:
        n = int(r["recent_n"])
        hits = round(float(r["recent_rate"]) * n)
        if hits / max(n, 1) >= 0.6:
            reasons.append(f"Hit in {hits} of the last {n} games.")
        else:
            risks.append(f"Only hit in {hits} of the last {n} games.")
    # Where the number came from, when a learned piece moved it: the
    # full-roster sim's share, the books' correction, a line-move share.
    ws = _num(r.get("sim_share_w"))
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    sp = _num(sm.get("prob"))
    if ws and sp is not None:
        pre = _share(r.get("p_pre_sim_share"))
        now = _share(r.get("p_cal"))
        moved = f" ({pre * 100:.0f}% → {now * 100:.0f}%)" if pre is not None and now is not None \
            and abs(now - pre) >= 0.005 else ""
        reasons.append(f"Full-roster sim says {sp:.0f}% and carries {ws:.0%} of the number{moved}.")
    ac = _num(r.get("anchor_cal"))
    mk = _num(r.get("prob_market"))
    if ac is not None and mk is not None and abs(ac - mk) >= 0.5:
        reasons.append(f"Books say {mk:.0f}%, but on this stat their number has run "
                       f"{'low' if ac > mk else 'high'} this season — read as {ac:.0f}%.")
    mw = _num(r.get("move_edge_w"))
    mv = _num(r.get("move_pp")) or 0
    if mw and mv:
        reasons.append(f"Line moved {mv:+.1f} pts this way since it opened; {mw:.0%} of that is counted.")
    elif mv >= 3:
        reasons.append("Line has moved toward this side — money agrees.")
    elif mv <= -3:
        risks.append("Line has moved against this side since it opened.")
    for a in (r.get("alerts") or "").split(" · "):
        if a.strip():
            risks.append(a.strip())
    for x in r.get("risks") or []:
        if str(x).strip():
            risks.append(str(x).strip())
    # Dedupe, keep order; cap at 3 reasons + 1 risk as promised.
    seen, uniq = set(), []
    for x in reasons:
        if x.lower() not in seen:
            seen.add(x.lower())
            uniq.append(x)
    risk = next((x for x in risks if x), None)
    if risk is None:
        risk = ("No flags on this pick — the risk left is ordinary variance."
                if effective_verdict(r) in ("PLAY", "HIGH")
                else "It doesn't clear every check, so treat it as a lean, not a play.")
    # Show only reasons supported by this row. Padding to three made sparse
    # cards claim matchup/form/price support even when those inputs were absent.
    return {"reasons": uniq[:max(0, int(limit))], "risk": risk}


def _fmt_odds(price):
    p = _num(price)
    if p is None:
        return ""
    p = int(round(p))
    return f"+{p}" if p > 0 else str(p)


def slip_text(legs, dec=None, book=None, stake=None, prob=None, indep=None,
              detail=None):
    """Book-ready copy/paste slip: legs, lines, odds, stake, payout."""
    legs = list(legs or [])
    lines = [f"{len(legs)}-leg parlay" if len(legs) > 1 else "Single bet"]
    for i, l in enumerate(legs, 1):
        odds = l.get("best odds") or _fmt_odds(l.get("price"))
        where = l.get("book") or ""
        game = l.get("game") or ""
        tail = " · ".join(x for x in (odds, where, game) if x)
        lines.append(f"{i}. {pick_label(l)}" + (f" — {tail}" if tail else ""))
    if dec and _num(dec) and dec > 1:
        total = _fmt_odds((dec - 1) * 100 if dec >= 2 else -100 / (dec - 1))
        lines.append(f"Total odds: {total}" + (f" at {book}" if book else ""))
        if stake:
            lines.append(f"Stake: ${float(stake):,.2f} · pays ${float(stake) * dec:,.2f}")
    elif stake:
        lines.append(f"Stake: ${float(stake):,.2f}")
    if prob is not None:
        extra = ""
        if indep is not None and abs(prob - indep) >= 0.002:
            extra = f" ({indep:.1%} if legs were unrelated — they're linked)"
        lines.append(f"App chance all hit: {prob:.1%}{extra}")
    # Push-correct detail (core.parlay_detail): whole-line legs can push,
    # refunding that leg while the rest still pays at reduced odds, so
    # "all hit" understates the no-loss chance and prob x dec overstates EV.
    if detail and detail.get("p_no_loss") is not None and prob is not None \
            and detail["p_no_loss"] > prob + 0.0005:
        lines.append(f"No-loss chance (pushes refund that leg): "
                     f"{detail['p_no_loss']:.1%}")
    if detail and detail.get("ev") is not None:
        approx = " (approx.)" if detail.get("approximate") or \
            detail.get("push_approx") else ""
        lines.append(f"Edge: {detail['ev']:+.1%}{approx}")
    return "\n".join(lines)


def check_headline(model_prob_pct, board_row, price=None):
    """Check-a-prop headline numbers. When tonight's board has this exact
    line, the shipped canonical probability is the headline (ring, fair,
    edge, EV, conviction, share) and the stats-model number is only a
    diagnostic -- the old screen headlined the model and called the
    board's canonical number "Market says", which it is not (it already
    blends model + market + calibration). No board row: model-only, and
    labeled so. EV is push-correct via the board row's push chance."""
    from pricing import canonical_prob, decimal, implied
    mr = board_row or None
    p_can = canonical_prob(mr) if mr else None
    if p_can is not None:
        prob_pct, source = p_can * 100, "board"
    else:
        prob_pct, source = model_prob_pct, "model"
        mr = None
    be = implied(price) * 100 if price else None
    q = 0.0
    if mr is not None:
        import core as _core
        q = _core.push_prob(mr) or 0.0
    ev_units = None
    if price and prob_pct is not None:
        ev_units = round((1 - q) * (prob_pct / 100 * decimal(price) - 1), 2)
    return {"prob_pct": prob_pct, "source": source, "model_only": source == "model",
            "model_prob_pct": model_prob_pct, "board_row": mr,
            "edge_pp": round(prob_pct - be, 1) if be is not None and prob_pct is not None else None,
            "ev_units": ev_units, "push_prob": q,
            "fair_pct": prob_pct}


def _implied(price):
    p = _num(price)
    if p is None or p == 0:
        return None
    return abs(p) / (abs(p) + 100) if p < 0 else 100 / (p + 100)


def line_shop(r, your_book=None):
    """Every book's price sorted best-first, plus how much worse your
    book is than the best (implied-probability points + odds gap)."""
    lines = [b for b in (r or {}).get("book_lines") or []
             if _num(b.get("price")) is not None]
    # Exact-line prices only: a converted alt line isn't the same bet,
    # so it must never drive the "your book is worse" warning. The
    # combined card lists other lines as their own options instead.
    exact = [b for b in lines if not b.get("converted")]
    if exact:
        lines = exact
    lines.sort(key=lambda b: -float(b["price"]))
    if not lines:
        return {"rows": [], "best": None, "yours": None, "warning": ""}
    best = lines[0]
    yours = None
    if your_book:
        yours = next((b for b in lines
                      if str(b.get("book", "")).lower() == str(your_book).lower()), None)
    warning = ""
    if yours is not None and yours is not best:
        gap_pp = ((_implied(yours["price"]) or 0) - (_implied(best["price"]) or 0)) * 100
        if gap_pp >= 0.5:
            warning = (f"Your book ({yours['book']} {_fmt_odds(yours['price'])}) is "
                       f"{gap_pp:.1f} pts worse than {best['book']} "
                       f"{_fmt_odds(best['price'])} — same bet, worse price.")
        else:
            warning = f"Your book ({yours['book']}) is basically the best price here."
    elif yours is best:
        warning = f"Your book ({yours['book']}) has the best price. ✓"
    return {"rows": lines, "best": best, "yours": yours, "warning": warning}


def correlation_summary(legs, joint=None, indep=None):
    """Plain warning when legs secretly move together: joint chance vs
    naive multiplication, plus which pairs share a game/player."""
    legs = list(legs or [])
    pairs = []
    for i, a in enumerate(legs):
        for b in legs[i + 1:]:
            same_game = a.get("event_id") and a.get("event_id") == b.get("event_id")
            same_player = (a.get("selection") and b.get("selection")
                           and str(a["selection"]).lower() == str(b["selection"]).lower())
            if same_player:
                pairs.append((pick_label(a), pick_label(b), "same player"))
            elif same_game:
                pairs.append((pick_label(a), pick_label(b), "same game"))
    if indep is None and legs:
        indep = 1.0
        for l in legs:
            p = _prob_pct(l)
            indep *= (p / 100) if p is not None else 1.0
    warning = ""
    if pairs and joint is not None and indep:
        rel = joint / indep - 1
        if rel <= -0.03:
            warning = (f"⚠️ Linked legs: together they're {joint:.1%}, not the "
                       f"{indep:.1%} you'd get multiplying them as unrelated. "
                       f"Books shorten same-game payouts too — check the real price.")
        elif rel >= 0.03:
            warning = (f"🤝 Linked legs hit together more than unrelated legs would: "
                       f"{joint:.1%} vs {indep:.1%} naive. Books usually shorten "
                       f"the payout for that, so the edge may be smaller than it looks.")
        else:
            warning = (f"Legs share a game/player, but the link barely moves it: "
                       f"{joint:.1%} together vs {indep:.1%} naive.")
    elif pairs:
        warning = "⚠️ Some legs share a game/player — they don't win independently."
    return {"pairs": pairs, "joint": joint, "indep": indep, "warning": warning}


def _close_to_line(row):
    """How close the actual landed to the line, as a fraction of the line."""
    actual, point = _num(row.get("actual")), _num(row.get("point"))
    if actual is None or point is None:
        return None
    return abs(actual - point) / max(abs(point), 1.0)


def autopsy_row(row):
    """Classify one graded loss: minutes / matchup / variance / price.
    Uses only saved fields; says 'variance' only when the miss was close
    or the price was fine, never as a default excuse."""
    row = row or {}
    text = " ".join(str(row.get(k) or "") for k in
                    ("alerts", "risks", "detail", "note", "reason")).lower()
    checks = row.get("profile_checks") or []
    failed = [str(c.get("label") or c.get("key") or "").lower()
              for c in checks if c.get("status") in ("fail", "pending", "caution")]
    blob = text + " " + " ".join(failed)
    prob = _prob_pct(row)
    price_imp = _implied(row.get("price"))
    close = _close_to_line(row)
    if any(w in blob for w in ("minute", "lineup", "role", "usage", "snap",
                                "ice time", "target share", "bench", "foul")):
        cause, why = "minutes/role", "Role or minutes changed against the projection."
    elif any(w in blob for w in ("defense", "matchup", "opponent", "goalie",
                                  "weather", "rest", "travel", "blowout")):
        cause, why = "matchup", "The matchup/context check was the weak point."
    elif price_imp is not None and prob is not None and price_imp * 100 > prob + 2:
        cause, why = "price", "You paid a price that needed more than the model chance."
    elif close is not None and close <= 0.15:
        cause, why = "variance", "It landed right next to the line — ordinary variance."
    elif prob is not None and prob >= 60:
        cause, why = "variance", "A 60%+ chance still loses about 4 times in 10."
    else:
        cause, why = "variance", "No saved flag explains it; treat it as variance, not a broken check."
    return {"label": pick_label(row), "cause": cause, "why": why,
            "actual": _num(row.get("actual")), "point": _num(row.get("point"))}


def autopsy(rows, limit=12):
    losses = [r for r in rows or [] if isinstance(r, dict) and r.get("result") == "loss"]
    items = [autopsy_row(r) for r in losses[:limit]]
    counts = defaultdict(int)
    for it in items:
        counts[it["cause"]] += 1
    return {"items": items, "counts": dict(counts), "n_losses": len(losses)}


def tendencies(bets, tickets=None, min_n=3):
    """Your placed-bet tendencies by sport and market: record, ROI on
    stakes where known, and a plain read. Small samples are labeled,
    never dressed up as a leak or a strength."""
    min_n = _num(min_n)
    min_n = max(1, int(min_n)) if min_n is not None else 3
    rows = []
    for b in bets or []:
        if isinstance(b, dict) and b.get("result") in ("win", "loss"):
            rows.append(b)
    # Graded tickets count at their EXECUTION price/stake (market
    # "Parlay / ticket") so tendencies ROI is what Justin actually
    # got, not the seen leg prices.
    for t in tickets or []:
        if isinstance(t, dict) and t.get("result") in ("win", "loss"):
            rows.append({"sport": t.get("sport"), "market": "Parlay / ticket",
                         "result": t["result"], "stake": t.get("stake"),
                         "price": t.get("price")})
    # Ticket legs count by MARKET only (how did my Points legs do?). By
    # sport the ticket itself already counts once; adding its legs too made
    # one lost 3-leg parlay with 2 winning legs read "NBA 2-2, break-even".
    legs = []
    for t in tickets or []:
        if not isinstance(t, dict):
            continue
        for leg in t.get("legs") if isinstance(t.get("legs"), list) else []:
            if isinstance(leg, dict) and leg.get("result") in ("win", "loss") and leg.get("market"):
                legs.append({**leg, "stake": None, "price": leg.get("price")})
    groups = {}
    for key_fn, kind, sample in ((lambda b: str(b.get("sport") or "?"), "sport", rows),
                                 (lambda b: str(b.get("market") or "?"), "market", rows + legs)):
        agg = defaultdict(lambda: {"n": 0, "w": 0, "staked": 0.0, "profit": 0.0, "roi_n": 0})
        for b in sample:
            a = agg[key_fn(b)]
            a["n"] += 1
            a["w"] += b["result"] == "win"
            stake, dec = _num(b.get("stake")), decimal(b.get("price"))
            # Negative stakes / glitch prices once read as +200% ROI
            # "strength" on a losing record.
            if stake is not None and stake > 0 and dec is not None:
                a["roi_n"] += 1
                a["staked"] += stake
                a["profit"] += stake * (dec - 1) if b["result"] == "win" else -stake
        out = []
        for name, a in agg.items():
            roi = a["profit"] / a["staked"] if a["staked"] else None
            if a["n"] < min_n or (a["n"] < 10 and (roi is None or abs(roi) >= 0.10)):
                read = f"only {a['n']} graded — too few to judge"
            elif roi is not None and roi <= -0.15 and a["roi_n"] >= 10:
                read = "bleeding — consider cutting this"
            elif roi is not None and roi >= 0.10 and a["roi_n"] >= 10:
                read = "your strength — keep feeding it"
            elif a["w"] / a["n"] < 0.45 and a["n"] >= 10:
                read = "hit rate is dragging"
            elif roi is None and a["n"] >= 10:
                read = "hit rate only — no valid stake/price for ROI"
            else:
                read = "roughly break-even so far"
            out.append({"name": name, "n": a["n"], "roi_n": a["roi_n"], "w": a["w"],
                        "hit": a["w"] / a["n"] if a["n"] else None,
                        "roi": roi, "profit": a["profit"] if a["staked"] else None,
                        "read": read})
        groups[kind] = sorted(out, key=lambda x: -x["n"])
    return {"by_sport": groups["sport"], "by_market": groups["market"],
            "n": len(rows), "n_legs": len(legs)}


def countdown_label(mins):
    """Pure starts-in label. Negative (already started) never renders as
    'starts in -5m': it says 'started'. Far-out games get no label."""
    m = _num(mins)
    if m is None:
        return ""
    if m < 0:
        return "started"
    if m < 1:
        return "starts <1m"
    if m < 60:
        return f"starts in {int(m)}m"
    if m < 180:
        return f"starts in {int(m // 60)}h {int(m % 60)}m"
    return ""


# ---------- execution price: seen vs got ----------


def valid_price(x):
    """A real American price as an int, or None. Non-integer prices are
    rejected, not truncated: -110.9 silently becoming -110 invents
    slippage that never happened."""
    if isinstance(x, bool):
        return None
    v = _num(x)
    if v is None or abs(v) < 100 or abs(v - round(v)) > 1e-9:
        return None
    return int(round(v))


def implied(price):
    p = valid_price(price)
    if p is None:
        return None
    return abs(p) / (abs(p) + 100.0) if p < 0 else 100.0 / (p + 100.0)


def decimal(price):
    p = valid_price(price)
    if p is None:
        return None
    return 1.0 + (p / 100.0 if p > 0 else 100.0 / abs(p))


def slippage_pp(seen_price, got_price):
    """Implied-probability points gained vs the seen price.

    +2.0 = the filled price implies 2pts less chance than the app
    saw (better for Justin); -2.0 = the book moved against him.
    None when either price is missing/invalid (e.g. slip photos,
    where the app never showed a price)."""
    s, g = implied(seen_price), implied(got_price)
    if s is None or g is None:
        return None
    return (s - g) * 100.0


def profit(result, stake, price):
    """Profit at the EXECUTION price. Push/void/open -> 0/None."""
    st, dec = _num(stake), decimal(price)
    if st is None or st <= 0 or dec is None:
        return None
    if result == "win":
        return st * (dec - 1.0)
    if result == "loss":
        return -st
    if result in ("push", "void"):
        return 0.0
    return None


def _rows(bets, tickets):
    for b in bets or []:
        if isinstance(b, dict):
            yield b
    for t in tickets or []:
        if isinstance(t, dict):
            yield t


def summary(bets, tickets=None):
    """Slippage + execution ROI over saved bets and tickets.

    Only rows carrying both a seen and a filled price count toward
    slippage (pre-capture rows and slip photos are excluded, never
    assumed zero). Averages are stake-weighted where stake is known,
    plain otherwise. ``profit_delta`` is graded profit at the filled
    price minus what the seen price would have paid -- the dollars
    slippage actually cost or earned."""
    n = beat = matched = worse = 0
    wsum = wtot = plain = 0.0
    staked = graded_staked = exec_profit = profit_delta = 0.0
    graded = 0
    for r in _rows(bets, tickets):
        slip = slippage_pp(r.get("seen_price"), r.get("price"))
        stake = _num(r.get("stake")) or 0.0
        if stake < 0:
            stake = 0.0  # a corrupted negative stake is unknown, not a short
        if slip is not None:
            n += 1
            plain += slip
            if stake > 0:
                wsum += slip * stake
                wtot += stake
                staked += stake
            if slip > 0.05:
                beat += 1
            elif slip < -0.05:
                worse += 1
            else:
                matched += 1
        p = profit(r.get("result"), stake, r.get("price"))
        if p is not None:
            graded += 1
            # Push/void stakes come back: they belong in the count, not
            # in the ROI denominator, or a refunded bet dilutes ROI.
            if r.get("result") in ("win", "loss"):
                graded_staked += stake
            exec_profit += p
            seen_p = profit(r.get("result"), stake, r.get("seen_price"))
            if seen_p is not None:
                profit_delta += p - seen_p
    return {
        "n": n, "beat": beat, "matched": matched, "worse": worse,
        "avg_pp": (wsum / wtot if wtot else (plain / n if n else None)),
        "staked": staked, "graded": graded,
        "exec_profit": exec_profit,
        "exec_roi": (exec_profit / graded_staked if graded_staked else None),
        "profit_delta": profit_delta,
    }


def label(seen_price, got_price, seen_book=None, got_book=None):
    """One plain line for a card/ticket: 'app saw -110 at FanDuel ·
    you got -105 (+1.2 pts better)' -- '' when nothing to compare."""
    slip = slippage_pp(seen_price, got_price)
    if slip is None:
        return ""
    fmt = lambda p: f"{valid_price(p):+d}"
    seen = f"app saw {fmt(seen_price)}" + (f" at {seen_book}" if seen_book else "")
    got = f"you got {fmt(got_price)}" + (f" at {got_book}" if got_book and got_book != seen_book else "")
    if abs(slip) <= 0.05:
        return f"{seen} · {got} (same price)"
    word = "better" if slip > 0 else "worse"
    return f"{seen} · {got} ({slip:+.1f} pts {word})"


# ---------- how each highlight tier has done ----------


def tier_record(rows):
    """{verdict: {"w", "l", "n", "hit", "said"}} for PLAY and HIGH over
    graded picks. said = the average chance the app gave them (DB prob is a
    fraction). Pushes and voids are left out, like the record."""
    out = {}
    for v in ("PLAY", "HIGH"):
        rs = [r for r in rows or [] if isinstance(r, dict) and r.get("verdict") == v
              and r.get("result") in ("win", "loss")]
        if not rs:
            continue
        w = sum(r["result"] == "win" for r in rs)
        ps = [p for p in (_share(r.get("prob_db", r.get("prob"))) for r in rs)
              if p is not None and 0 < p < 1]
        out[v] = {"w": w, "l": len(rs) - w, "n": len(rs), "hit": w / len(rs),
                  "said": sum(ps) / len(ps) if ps else None}
    return out


def kind_record(rows, min_n=8):
    """Track record of each KIND of highlighted bet: {(sport, market, side-kind,
    verdict): {"w", "l", "n", "hit", "roi"}} over graded picks, ROI at the
    pick's own price per unit. side-kind is Over/Under for props and 'side'
    for team markets, so one team's spread picks pool with every other's.
    Only kinds with min_n decided picks; the rest are too few to say."""
    acc = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("verdict") not in ("PLAY", "HIGH") \
                or r.get("result") not in ("win", "loss"):
            continue
        side = r.get("side")
        sk = side if side in ("Over", "Under", "Yes", "No") else "side"
        key = (str(r.get("sport") or ""), str(r.get("market") or ""), sk, r["verdict"])
        price = _num(r.get("price"))
        # An unpriced pick has unknown profit: scoring it at even money
        # pulled a kind's ROI toward +-100% at whatever odds it really had.
        if price is None or not math.isfinite(price) or abs(price) < 100:
            ret = None
        elif r["result"] == "win":
            ret = price / 100.0 if price > 0 else 100.0 / -price
        else:
            ret = -1.0
        a = acc.setdefault(key, [0, 0, 0.0, 0.0, 0, 0])
        a[0] += r["result"] == "win"
        a[1] += r["result"] == "loss"
        if ret is not None:
            a[2] += ret
            a[5] += 1
        sp = _share(r.get("prob_db", r.get("prob")))
        if sp is not None and 0 < sp < 1:
            a[3] += sp
            a[4] += 1
    out = {}
    for key, (w, l, ret, psum, pn, priced) in acc.items():
        n = w + l
        if n >= max(1, int(_num(min_n) or 8)):
            out[key] = {"w": w, "l": l, "n": n, "hit": w / n,
                        "roi": ret / priced if priced else None,
                        "said": psum / pn if pn else None}
    return out


def kind_line(rec, r):
    """'📒 NBA Rebounds Unders rated HIGH: 14-9 this season (61%, +7% ROI)' for
    this card's kind, or '' when the record has too few of them."""
    if not isinstance(rec, dict) or not isinstance(r, dict):
        return ""
    v = r.get("verdict")
    if v not in ("PLAY", "HIGH"):
        return ""
    side = r.get("side")
    sk = side if side in ("Over", "Under", "Yes", "No") else "side"
    x = rec.get((str(r.get("sport") or ""), str(r.get("market") or ""), sk, v))
    if not isinstance(x, dict):
        return ""
    what = f"{r.get('sport', '')} {r.get('market', '')}".strip()
    what += {"Over": " Overs", "Under": " Unders", "Yes": " Yes", "No": " No"}.get(sk, "")
    roi = f", {x['roi']:+.0%} ROI" if x.get("roi") is not None else ""
    return (f"📒 {what} rated {v}: {x['w']}-{x['l']} this season "
            f"({x['hit']:.0%}{roi})")


def tier_line(rec, min_n=10):
    min_n = _num(min_n)
    min_n = max(1, int(min_n)) if min_n is not None else 10
    rec = rec if isinstance(rec, dict) else {}
    """One plain line for the top of Highlighted bets, or '' with too few.
    'So far: ✅ PLAY 18-35 (34%, the app said 55%) · 🔥 HIGH 128-68 (65%, said 64%)'"""
    parts = []
    for v, icon in (("PLAY", "✅"), ("HIGH", "🔥")):
        x = rec.get(v)
        if not isinstance(x, dict) or (_num(x.get("n")) or 0) < min_n:
            continue
        if _num(x.get("w")) is None or _num(x.get("l")) is None or _num(x.get("hit")) is None:
            continue
        said = f", the app said {x['said']:.0%}" if x.get("said") is not None else ""
        parts.append(f"{icon} {v} {x['w']}-{x['l']} ({x['hit']:.0%}{said})")
    return ("So far: " + " · ".join(parts)) if parts else ""


# ---------- accuracy check: the app against the books, night by night ----------
# Changes to the numbers, by the first night (Eastern date) they priced.
ACCURACY_CHANGES = (("2026-12-16", "market guard, pulled toward the books"),)


def _share(v):
    """A chance as a 0-1 share, or None. Board rows may keep percents."""
    v = _num(v)
    if v is None:
        return None
    v = v / 100 if v > 1 else v
    return v if 0 <= v <= 1 else None


def nightly_accuracy(rows, tz=None, changes=ACCURACY_CHANGES, last=10):
    """Score the app's chance and the books' no-vig chance on the same graded
    bets, one line per night (Eastern date of the game), newest first. Score
    is the Brier score: the average squared miss, lower is better.

    Returns {"nights": [...], "before": {...} | None, "after": {...} | None,
    "since": date | None}; "after" covers nights from the newest change on.
    Rows without the books' number are left out, so both sides are scored on
    exactly the same bets."""
    from zoneinfo import ZoneInfo
    tz = tz or ZoneInfo("America/New_York")
    last = _num(last)
    last = max(0, int(last)) if last is not None else 10
    changes = [c for c in (changes or []) if isinstance(c, (tuple, list)) and c]
    by = defaultdict(lambda: {"n": 0, "app": 0.0, "books": 0.0, "games": set()})
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        res = r.get("result")
        if res not in ("win", "loss", "hit"):
            continue
        # Prefer the saved DB probability, but fall through when the key
        # exists with SQL NULL/NaN. The validation report uses the same
        # alternate market fields, so the nightly comparison should too.
        p = _share(r.get("prob_db"))
        if p is None:
            p = _share(r.get("prob"))
        m = _share(r.get("market_prob"))
        if m is None:
            m = _share(r.get("prob_market"))
        if m is None and isinstance(r.get("book_probs"), dict):
            m = _share(r["book_probs"].get("_meta_consensus_prob"))
        if p is None or m is None:
            continue
        try:
            t = r["commence_time"]
            t = datetime.fromisoformat(str(t).replace("Z", "+00:00")) if not isinstance(t, datetime) else t
            night = t.astimezone(tz).date().isoformat()
        except Exception:
            continue
        y = 1.0 if res in ("win", "hit") else 0.0
        b = by[night]
        b["n"] += 1
        b["app"] += (p - y) ** 2
        b["books"] += (m - y) ** 2
        event_key = r.get("event_id") or r.get("commence_time")
        if event_key:
            b["games"].add(str(event_key))

    def line(night, b):
        app, books = b["app"] / b["n"], b["books"] / b["n"]
        d = app - books
        win = "tie" if abs(d) < 0.0005 else ("app" if d < 0 else "books")
        return {"night": night, "bets": b["n"], "games": len(b["games"]),
                "app": round(app, 4), "books": round(books, 4), "winner": win}

    nights = [line(k, by[k]) for k in sorted(by, reverse=True)]
    since = max((str(c[0]) for c in changes), default=None)

    def pool(keys):
        keys = list(keys)
        if not keys:
            return None
        tot = {"n": sum(by[k]["n"] for k in keys), "app": sum(by[k]["app"] for k in keys),
               "books": sum(by[k]["books"] for k in keys),
               "games": set().union(*(by[k]["games"] for k in keys))}
        out = line("", tot)
        out["nights"] = len(keys)
        return out

    before = pool(k for k in by if since is None or k < since)
    after = pool(k for k in by if since is not None and k >= since)
    return {"nights": nights[:last], "before": before, "after": after, "since": since}


def _breakeven_pct(price):
    """Hit rate an American price needs to break even, in percent."""
    p = _num(price)
    if p is None or p == 0 or abs(p) < 100:
        return None
    return 100.0 * -p / (-p + 100) if p < 0 else 100.0 * 100 / (p + 100)


def _needs_pct(r):
    """What the bet you'd actually place needs to hit: the Kalshi ask after
    fees when the card's buy is a Kalshi contract, else the book price."""
    k = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else None
    ask = _num(k.get("ask_cents")) if k else None
    if ask is not None and 0 < ask < 100:
        try:
            from pricing import cost_per_contract
            return cost_per_contract(ask / 100.0) * 100.0
        except Exception:
            return ask
    return _breakeven_pct(r.get("price"))


def _clip(text, n=90):
    """First clause of a gate detail, at most n characters, cut at a word."""
    t = " ".join(str(text or "").split())
    t = t.split(" · ")[0].strip(" .;")
    if len(t) > n:
        t = t[:n].rsplit(" ", 1)[0].rstrip(" ,;:(") + "…"
    return t


def _problem_text(label, detail):
    label = str(label or "").strip()
    d = _clip(detail)
    low = d.lower()
    if label.lower().startswith("kalshi"):
        if low.startswith("no kalshi"):
            return "no Kalshi price for this line"
        m = re.search(r"costs (\d+)% after fees", str(detail or ""))
        return (f"the Kalshi price is too high (costs {m.group(1)}% after fees)" if m
                else "the Kalshi price doesn't work")
    if label.lower() == "lineup" and ":" in str(detail or ""):
        status, rest = str(detail).split(":", 1)
        # "Day-To-Day: <a news blurb>" -> just the status; a list of
        # names ("Questionable: A (Spurs), B (Heat)") keeps the names.
        names = re.match(r"\s*[A-Z][\w.'-]*(?: [A-Z][\w.'-]*)* \([^)]{2,30}\)(?:,|$)", rest)
        if not names:
            return "Lineup: " + status.strip()
    if not d:
        return label
    if not label or low.startswith(label.lower()) or label.lower() in low[:len(label) + 12]:
        return d
    return f"{label}: {d}"


def _first_problem(r):
    """The one thing keeping this bet from being a play, in plain words."""
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    for g in ("Lineup",):
        v = gates.get(g)
        if isinstance(v, (list, tuple)) and v and v[0] in ("fail", "pending"):
            return _problem_text(g, v[1] if len(v) > 1 else "")
    for c in r.get("profile_checks") or []:
        if isinstance(c, dict) and c.get("blocks", True) and not c.get("demoted") \
                and c.get("status") in ("fail", "pending"):
            return _problem_text(c.get("label"), c.get("detail"))
    for g in ("Price", "Matchup", "Situation", "Risk"):
        v = gates.get(g)
        if isinstance(v, (list, tuple)) and v and v[0] in ("fail", "pending"):
            return _problem_text(g, v[1] if len(v) > 1 else "")
    return ""


def _sent(t):
    """End a reason with one period (a clipped reason already ends in …)."""
    t = str(t or "").rstrip()
    return t if t.endswith(("…", ".", "!", "?")) else t + "."


def bottom_line(r, stake_dollars=None):
    """One plain-English sentence: what to do with this bet and the one reason why.

    PLAY  -> "Model pick, not proven: 71% to hit, and this price only needs 48%. Every check passed. Suggested stake: $15 (1.5% of bankroll)."
    HIGH  -> "Likely (66%), but not at this price: it needs 68%. Worth it at -150 or better."
    NO    -> "Skip: <the first check it failed>."
    PENDING -> "Wait: <the news it's waiting on>."
    OUT   -> "Off: <why>."
    """
    r = r or {}
    from signals import effective_verdict
    v = effective_verdict(r)
    p = _prob_pct(r)
    be = _needs_pct(r)
    prob_s = f"{p:.0f}%" if p is not None else "this"
    problem = _first_problem(r)
    if v == "PLAY":
        # units is quarter-Kelly as a PERCENT of bankroll, never "1u" bets.
        # stake_dollars comes from the caller (bankroll.stake_for_kelly), the
        # same number the save form fills in.
        pct, usd = _num(r.get("units")), _num(stake_dollars)
        stake = ""
        if pct and usd:
            stake = f" Suggested stake: ${usd:,.{0 if usd >= 10 or usd == int(usd) else 2}f} ({pct:g}% of bankroll)."
        elif pct and stake_dollars is not None:
            stake = " Your open bets already fill your daily limit, so no stake is suggested."
        elif pct:
            stake = f" Suggested stake: {pct:g}% of bankroll."
        elif r.get("day_capped"):
            stake = " Stronger plays already use today's stake limit, so no stake is suggested."
        need = f", and this price only needs {be:.0f}%" if be is not None else ""
        return f"Model pick, not proven: {prob_s} to hit{need}. Every check passed.{stake}"
    if v == "HIGH":
        # Only blame the price when the price is what's short.
        if be is not None and p is not None and p < be + 0.5:
            better = f" Worth it at {r['price_needed']} or better." if r.get("price_needed") else ""
            return f"Likely ({prob_s}), but not at this price: it needs {be:.0f}%.{better}"
        why = problem or "it missed one of the play checks"
        return "Likely (" + prob_s + "), but not a play: " + _sent(why)
    if v == "PENDING":
        return "Wait: " + _sent(problem or "news that could change it") + " Check back closer to tip."
    if v == "OUT":
        return "Off: " + _sent(problem or "the player is out")
    if problem:
        return "Skip: " + _sent(problem)
    if be is not None and p is not None and p < be:
        return f"Skip: {prob_s} to hit, but this price needs {be:.0f}%."
    return "Skip: not enough edge at this price."


# ---------- over/under lean: what Over chance was given vs how often Overs hit ----------

OVER_SIDES = {"Over": True, "Yes": True, "Under": False, "No": False}


def over_lean(rows, min_props=25, top=12):
    """Per sport and market: the Over chance the sim, the app and the books gave, next to how
    often the Over actually hit. A sim that says 45% where 49% hit is leaning Under by 4 points.

    Both sides of a prop are graded and every alternate line too, so rows are put in Over space
    (an Under row's chance and result are flipped) and one player's market in one game counts
    once. Returns {"all": [...], "new": [...]}: "new" holds only rows priced by the current
    generation of a sport's simulator (stamped _meta_sim_v), so a fix shows up on its own.
    Each line: sport, market, props, went, sim, app, books (None where a number is missing)."""
    import learn
    import sim_cal
    rows = [r for r in rows or [] if isinstance(r, dict) and r.get("result") in ("win", "loss", "hit")
            and r.get("side") in OVER_SIDES]
    acc = {"all": defaultdict(lambda: defaultdict(float)), "new": defaultdict(lambda: defaultdict(float))}
    for r, w in zip(rows, learn.group_weights(rows)):
        over = OVER_SIDES[r["side"]]
        bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
        flip = lambda v: None if v is None else (v if over else 1.0 - v)
        y = 1.0 if (r["result"] in ("win", "hit")) == over else 0.0
        vals = {"sim": flip(_share(bp.get("_meta_raw_sim_prob", r.get("sim_prob")))),
                "app": flip(_share(r.get("prob_db", r.get("prob")))), "books": flip(_share(r.get("market_prob")))}
        if vals["sim"] is None and vals["app"] is None:
            continue
        key = (str(r.get("sport") or ""), str(r.get("market") or ""))
        # Rows are only stamped from the sim fix on (generation 2 up); sim_cal names the
        # generation each sport needs once that fix is merged.
        need = getattr(sim_cal, "MIN_SIM_V", {}).get(key[0], 2)
        v = _num(bp.get("_meta_sim_v"))
        for name in ("all", "new") if (v is not None and v >= need) else ("all",):
            b = acc[name][key]
            b["w"] += w
            b["y"] += w * y
            for k, x in vals.items():
                if x is not None:
                    b[k] += w * x
                    b[k + "_w"] += w
                    b[k + "_y"] += w * y
    out = {}
    for name, groups in acc.items():
        lines = []
        for (sport, market), b in groups.items():
            if b["w"] < min_props:
                continue
            line = {"sport": sport, "market": market, "props": int(round(b["w"])), "went": b["y"] / b["w"]}
            for k in ("sim", "app", "books"):
                line[k] = b[k] / b[k + "_w"] if b[k + "_w"] >= min_props else None
                # scored against the Over rate of the same rows that carry this number
                line[k + "_went"] = b[k + "_y"] / b[k + "_w"] if b[k + "_w"] >= min_props else None
            lines.append(line)
        lines.sort(key=lambda x: -x["props"])
        out[name] = lines[:top]
    return out
