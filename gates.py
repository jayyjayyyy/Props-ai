"""Justin's hard checks, one pass/fail (or pending) line per pick.

The standard profile still uses the five gates in core.py. Justin's profile
adds these and a pick is a PLAY only when every blocking check passes. The
same calibrated probability feeds the price check and the stake.
"""
from pricing import beats_ask, implied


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
    model_p = r.get("p_cal")
    if model_p is None and (r.get("model") or {}).get("prob") is not None:
        model_p = r["model"]["prob"] / 100.0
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
                 f"{kq['ticker']} buy {kq['action']} at {kq['ask_cents']}¢ — no model probability")
        else:
            ok = beats_ask(model_p, kq["ask"])
            thin = " · thin book" if kq.get("thin") else ""
            depth = "depth unknown" if kq.get("depth") is None else f"depth {kq['depth']}"
            _add(checks, "kalshi", "Kalshi ask", "pass" if ok else "fail",
                 f"{kq['ticker']} · buy {kq['action']} · {kq['ask_cents']}¢ ask · {depth}{thin} · "
                 f"costs {kq['implied']:.0%} after fees · model {model_p:.0%}"
                 + (f" · {kq['ev']:+.1f}% EV" if kq.get("ev") is not None else ""))
    elif justin:
        _add(checks, "kalshi", "Kalshi ask", "fail", "No Kalshi ask at this line")
    else:
        _add(checks, "kalshi", "Kalshi ask", "na", "No Kalshi quote (standard profile uses the books)", blocks=False)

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

    # Opponent defense: an over dies against a top-10 defense for that stat.
    rank = r.get("_def_rank")
    if team or not over:
        _add(checks, "defense", "Opponent defense", "na",
             "Checked on overs" if not over else "Not a player over", blocks=False)
    elif rank is None:
        _add(checks, "defense", "Opponent defense", "na", "No defensive rank yet", blocks=False)
    elif rank <= int(p.get("def_rank_fail") or 10):
        _add(checks, "defense", "Opponent defense", "fail",
             f"Opponent ranks {rank} at defending this stat (top {p.get('def_rank_fail') or 10} fails an over)")
    else:
        _add(checks, "defense", "Opponent defense", "pass", f"Opponent ranks {rank} defending this stat")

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
