"""Justin's hard checks, one pass/fail (or pending) line per pick.

The standard profile still uses the five gates in core.py. Justin's profile
adds these and a pick is a PLAY only when every blocking check passes. The
same calibrated probability feeds the price check and the stake.
"""
from datetime import datetime, timezone

from pricing import (beats_ask, canonical_prob, contracts_for_stake,
                     cost_per_contract, ev_pct, implied)




def _age_min(value, now=None):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 60.0)


SPLIT_PP = 2.0  # both reads must sit at least this far from the market, on opposite sides


def _pct(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return v * 100 if v <= 1 else v


def model_sim_split(r):
    """A plain line when the stats model (before the sim is mixed in) and the
    sim point opposite ways from the books by SPLIT_PP or more each, else None.
    On graded boards, the app's number lost most when one of the two strayed
    far from the market while the other did not, so a split read is no PLAY."""
    m = r.get("model") or {}
    sm = r.get("sim") or {}
    mkt = _pct(r.get("prob_market", r.get("market_prob")))
    pre = _pct(m.get("prob_pre_sim"))
    sim = _pct(sm.get("prob_adj", sm.get("prob")))
    if mkt is None or pre is None or sim is None:
        return None
    a, b = pre - mkt, sim - mkt
    if a * b < 0 and min(abs(a), abs(b)) >= SPLIT_PP:
        return (f"Stats model {pre:.0f}% and sim {sim:.0f}% point opposite ways "
                f"from the books' {mkt:.0f}%")
    return None


def _add(out, key, label, status, detail, blocks=True):
    out.append({"key": key, "label": label, "status": status, "detail": detail, "blocks": blocks})


def _rate_check(out, key, label, triple, floor, breakeven, min_n, blocks=True):
    """Hit rate versus the live price. `triple` is (rate, hits, n) or None."""
    need = max(floor, breakeven) if breakeven is not None else floor
    if not triple or not triple[2]:
        _add(out, key, label, "fail", "No games to check against the live line", blocks)
        return
    rate, hits, n = triple
    if n < min_n:
        _add(out, key, label, "fail", f"{hits}/{n} vs the live line — need {min_n} games", blocks)
        return
    ok = rate + 1e-9 >= need
    _add(out, key, label, "pass" if ok else "fail",
         f"{hits}/{n} ({rate:.0%}) vs the live line, needs {need:.0%}", blocks)


def evaluate(r, profile):
    """Fill r['profile_checks']. Does not change the verdict; the caller does that for Justin."""
    p = profile or {}
    justin = p.get("id") == "justin"
    checks = []
    sport = r.get("sport") or ""
    market = r.get("market") or ""
    side = r.get("side") or ""
    point = r.get("point")
    team = market in ("Moneyline", "Spread", "Game Total", "Team Total") or market[:2] in ("1H", "1Q", "1P")
    # A period prefix still counts as a team market for the player-only rules.
    head = market.split(" ", 1)[0] if market else ""
    if head in ("1H", "1Q", "1P"):
        team = True
    over = side in ("Over", "Yes")
    model_p = canonical_prob(r)
    kq = r.get("kalshi") or None
    book_be = None
    if r.get("price") is not None:
        try:
            book_be = implied(r["price"])
        except (TypeError, ValueError):
            book_be = None
    breakeven = (kq or {}).get("implied") if kq else book_be

    # --- rules that remove a market entirely ---
    if p.get("no_nba_threes") and sport == "NBA" and market == "3PM":
        _add(checks, "no_threes", "No made threes", "fail", "NBA made-threes are off in this profile")
    if p.get("no_baby_lines") and not team and point is not None and abs(float(point) - float(p.get("baby_line", 0.5))) < 0.011:
        _add(checks, "baby", "No 0.5 lines", "fail", f"{point:g} is a 0.5 line")
    if not p.get("nhl_player_props", True) and sport == "NHL" and not team:
        _add(checks, "nhl_props", "NHL player props", "fail", "NHL player props are off (historically a losing category)")

    # --- price: model must clear the Kalshi ask after fees ---
    if kq and kq.get("ask") is not None:
        if model_p is None:
            _add(checks, "kalshi", "Kalshi ask", "fail",
                 f"Kalshi buy {kq['action']} at {kq['ask_cents']}¢ — no model probability")
        else:
            stake = float(p.get("unit_dollars") or 10.0) * float(p.get("max_units") or 2.0)
            contracts = contracts_for_stake(stake, kq["ask"])
            margin = float(p.get("ev_margin") or 0.0) if justin else 0.0
            cost = cost_per_contract(kq["ask"], contracts)
            ev = ev_pct(model_p, kq["ask"], contracts=contracts)
            ok = beats_ask(model_p, kq["ask"], contracts=contracts, margin=margin)
            thin = " · thin book" if kq.get("thin") else ""
            depth = ("contracts available unknown" if kq.get("depth") is None
                     else f"{int(kq['depth']):,} contracts available")
            margin_bit = f" · needs +{margin:.0%} margin" if margin else ""
            _add(checks, "kalshi", "Kalshi ask", "pass" if ok else "fail",
                 f"Buy {kq['action']} at {kq['ask_cents']}¢ per contract · {depth}{thin} · "
                 f"costs {cost:.0%} after fees at stake · model {model_p:.0%}{margin_bit}"
                 + (f" · {ev:+.1f}% EV" if ev is not None else ""))
    elif justin:
        _add(checks, "kalshi", "Kalshi ask", "fail", "No Kalshi ask at this line")
    else:
        _add(checks, "kalshi", "Kalshi ask", "na", "No Kalshi quote (standard profile uses the books)", blocks=False)

    # Absolute staleness: a board/ask/injury report can be uniformly old even
    # when every quote is fresh relative to the others.
    if justin:
        ages = []
        stale_bits = []
        for label, value, cap_key in (
                ("Kalshi ask", (kq or {}).get("fetched_at") or r.get("_kalshi_fetched_at"), "max_ask_age_min"),
                ("board", r.get("_board_pulled_at") or r.get("board_pulled_at"), "max_board_age_min"),
                ("odds quote", r.get("_quote_at") or r.get("quote_at"), "max_quote_age_min"),
                ("injury report", r.get("_injury_at") or r.get("injury_at"), "max_injury_age_min")):
            cap = p.get(cap_key)
            age = _age_min(value)
            if cap is None:
                continue
            if age is None:
                # Only the ask is knowable on every Justin row; missing board
                # stamps on legacy saved rows are labelled, not silently fresh.
                if label == "Kalshi ask" and kq:
                    stale_bits.append(f"{label} age unknown")
                continue
            ages.append(age)
            if age > float(cap):
                stale_bits.append(f"{label} {age:.0f}m old (cap {float(cap):.0f}m)")
        if stale_bits:
            _add(checks, "staleness", "Data freshness", "fail", "; ".join(stale_bits))
        elif ages:
            _add(checks, "staleness", "Data freshness", "pass", f"Oldest checked input {max(ages):.0f}m old")
        else:
            _add(checks, "staleness", "Data freshness", "na", "No timestamps on this saved row", blocks=False)

    # 70% is a player-prop floor. Team sides, totals, and moneylines are not held to it.
    if not team:
        floor = float(p.get("player_min_prob") or 0)
        if floor > 0:
            if model_p is None:
                _add(checks, "floor", "Model floor", "fail", f"No model probability (needs {floor:.0%})")
            else:
                ok = model_p + 1e-9 >= floor
                _add(checks, "floor", "Model floor", "pass" if ok else "fail",
                     f"Calibrated model {model_p:.0%} vs {floor:.0%} floor")
    else:
        _add(checks, "floor", "Model floor", "na", "70% floor is for player props", blocks=False)

    # --- hit rates versus the live line ---
    # Team markets only have a recent window. A missing window is shown and does not block;
    # a player prop with no log does block, because there is nothing to be confident about.
    for key, label, triple, floor, min_n in (
            ("l5", "Last 5", r.get("_l5"), float(p.get("l5_min") or 0), int(p.get("l5_min_n") or 4)),
            ("l10", "Last 10", r.get("_l10"), float(p.get("l10_min") or 0), int(p.get("l10_min_n") or 8)),
            ("season", "Season", r.get("_season"), float(p.get("season_min") or 0), int(p.get("season_min_n") or 10))):
        if team and not triple:
            _add(checks, key, label, "na", "No team log for this window", blocks=False)
        else:
            _rate_check(checks, key, label, triple, floor, breakeven, min_n,
                        blocks=justin or bool(floor))

    h2h = r.get("_h2h")
    h_min = float(p.get("h2h_min") if p.get("h2h_min") is not None else 0.55)
    h_n = int(p.get("h2h_min_n") or 2)
    if team and not h2h:
        _add(checks, "h2h", "Head to head", "na", "No head-to-head log", blocks=False)
    elif not h2h or h2h[2] < h_n:
        n = 0 if not h2h else h2h[2]
        _add(checks, "h2h", "Head to head", "na",
             f"{n} game{'s' if n != 1 else ''} vs this opponent — need {h_n} (bar is {h_min:.0%})",
             blocks=False)
    else:
        ok = h2h[0] + 1e-9 >= h_min
        _add(checks, "h2h", "Head to head", "pass" if ok else "fail",
             f"{h2h[1]}/{h2h[2]} ({h2h[0]:.0%}) vs this opponent, needs {h_min:.0%}")

    # Opponent defense, symmetrically: Overs die against stingy defenses and
    # Unders/No die against leaky ones. Rank is judged by percentile when the
    # denominator is known, so 10th of 12 is not treated like 10th of 30.
    rank = r.get("_def_rank")
    rank_of = r.get("_def_rank_of")
    if team:
        _add(checks, "defense", "Opponent defense", "na", "Not a player prop", blocks=False)
    elif rank is None:
        _add(checks, "defense", "Opponent defense", "na", "No defensive rank yet", blocks=False)
    else:
        fail_n = int(p.get("def_rank_fail") or 10)
        denom = int(rank_of) if rank_of else 30
        pct = float(rank) / max(denom, 1)  # 0 = stingiest, 1 = leakiest
        tough = pct <= fail_n / 30.0
        leaky = pct >= 1.0 - fail_n / 30.0
        where = f"{rank} of {denom}" if rank_of else str(rank)
        if over and tough:
            _add(checks, "defense", "Opponent defense", "fail",
                 f"Opponent ranks {where} at defending this stat (stingiest third fails an over)")
        elif not over and leaky:
            _add(checks, "defense", "Opponent defense", "fail",
                 f"Opponent ranks {where} at defending this stat (leakiest third fails an under/no)")
        else:
            _add(checks, "defense", "Opponent defense", "pass",
                 f"Opponent ranks {where} defending this stat")

    # Just back from an injury, and teammates who are out.
    if r.get("_just_back"):
        _add(checks, "return", "Back from injury", "fail", r.get("_jb_detail") or "Just back from a long absence")
    elif not team:
        _add(checks, "return", "Back from injury", "pass", "Not just back from a 3+ game absence")
    else:
        _add(checks, "return", "Back from injury", "na", "Team market", blocks=False)

    mates = r.get("_mates") or []
    stars = [m for m in mates if m.get("star")]
    bad = [m for m in mates if m.get("rate") is not None and breakeven is not None and m["rate"] < breakeven]
    if not team and stars and any(m.get("rate") is None for m in stars):
        names = ", ".join(m["name"] for m in stars if m.get("rate") is None)
        _add(checks, "mates", "Teammates out", "fail", f"Star teammate out with no split: {names}")
    elif not team and bad:
        m = bad[0]
        _add(checks, "mates", "Teammates out", "fail",
             f"Without {m['name']}: {m.get('hits', '?')}/{m.get('n', '?')} ({m['rate']:.0%}), under the live line")
    elif not team and mates:
        _add(checks, "mates", "Teammates out", "pass",
             "Teammates out, and the without-them split still clears the live line")
    elif not team:
        _add(checks, "mates", "Teammates out", "pass", "No teammates out")
    else:
        _add(checks, "mates", "Teammates out", "na", "Team market", blocks=False)

    if sport == "NHL" and market == "Moneyline" and p.get("nhl_ml_goalies", True):
        if r.get("_goalies") is True:
            _add(checks, "goalies", "Starting goalies", "pass", "Both starting goalies are confirmed")
        else:
            _add(checks, "goalies", "Starting goalies", "pending", "NHL moneyline needs both starting goalies confirmed")
    else:
        _add(checks, "goalies", "Starting goalies", "na", "Not an NHL moneyline", blocks=False)

    split = model_sim_split(r)
    if split:
        _add(checks, "agree", "Model and sim agree", "fail", split)
    elif (r.get("model") or {}).get("prob_pre_sim") is not None:
        _add(checks, "agree", "Model and sim agree", "pass", "The stats model and the sim lean the same way")
    else:
        _add(checks, "agree", "Model and sim agree", "na", "No sim on this bet", blocks=False)

    r["profile_checks"] = checks
    return checks


def justin_verdict(r):
    """PLAY only when every blocking check passes. Pending goalies stay pending. Out stays out."""
    gates = r.get("gates") or {}
    lineup = (gates.get("Lineup") or ("na",))[0]
    checks = r.get("profile_checks") or []
    if lineup == "fail":
        r["verdict"] = "OUT"
        return
    if lineup == "pending" or any(c["status"] == "pending" and c["blocks"] for c in checks):
        r["verdict"] = "PENDING"
        return
    if any(c["status"] == "fail" and c["blocks"] for c in checks):
        r["verdict"] = "NO"
        return
    r["verdict"] = "PLAY"


def slip_flags(legs):
    """Same player, same game, and NHL team totals inside a combo. Shown on the slip."""
    flags = []
    by_player, by_game = {}, {}
    for leg in legs:
        if leg.get("market") not in ("Moneyline", "Spread", "Game Total", "Team Total"):
            key = (leg.get("event_id"), (leg.get("selection") or "").lower())
            by_player.setdefault(key, []).append(leg)
        by_game.setdefault(leg.get("event_id"), []).append(leg)
    for xs in by_player.values():
        if len(xs) > 1:
            flags.append({"kind": "same_player",
                          "detail": f"{xs[0].get('selection')} is on {len(xs)} legs"})
    for xs in by_game.values():
        if len(xs) > 1:
            flags.append({"kind": "same_game",
                          "detail": f"{xs[0].get('game') or 'This game'} has {len(xs)} legs — they move together"})
    if not _combo_ok(legs):
        flags.append({"kind": "nhl_team_total",
                      "detail": "Kalshi combos don't include NHL team totals. Bet that leg by itself."})
    return flags


def _combo_ok(legs):
    from kalshi_client import combo_allows
    return combo_allows(legs)


def blocks_fail(checks):
    return [c for c in checks or [] if c.get("blocks") and c.get("status") == "fail"]
