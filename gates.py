"""Justin's hard checks, one pass/fail (or pending) line per pick.

The standard profile still uses the five gates in core.py. Justin's profile
adds these and a pick is a PLAY only when every blocking check passes. The
same calibrated probability feeds the price check and the stake.
"""
import math
from datetime import datetime, timedelta, timezone

from pricing import (beats_ask, canonical_prob, contracts_for_stake,
                     cost_per_contract, ev_pct, implied, instant)


def _f(v):
    """Finite float or None. Booleans are not numbers here."""
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _prob(v):
    v = _f(v)
    return v if v is not None and 0 < v < 1 else None


def _threshold(v, default):
    """A profile threshold in [0, 1], else None (corrupted profile).

    A NaN floor used to compare False everywhere and silently drop the
    check, so a corrupted profile could PLAY a 51% player prop. Callers
    fail the check closed when this returns None."""
    if v is None:
        return default
    v = _f(v)
    return v if v is not None and 0 <= v <= 1 else None




def _age_min(value, now=None):
    """Age in minutes, or None when unknown/unreadable.

    A bare number is already an age in minutes and must be finite and
    non-negative (NaN/negative used to read as fresh). A timestamp far
    in the future is a broken clock/feed, not a fresh quote: small
    clock skew is clamped to 0, anything beyond 5 minutes is unknown."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        v = _f(value)
        return v if v is not None and v >= 0 else None
    dt = instant(value)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    if dt > now + timedelta(minutes=5):
        return None
    return max(0.0, (now - dt).total_seconds() / 60.0)


SPLIT_PP = 2.0  # both reads must sit at least this far from the market, on opposite sides


def _pct(v):
    v = _f(v)
    if v is None or v < 0 or v > 100:
        return None
    return v  # percent fields (prob_market, model/sim prob): never rescale by size


def model_sim_split(r):
    """A plain line when the stats model (before the sim is mixed in) and the
    sim point opposite ways from the books by SPLIT_PP or more each, else None.
    On graded boards, the app's number lost most when one of the two strayed
    far from the market while the other did not, so a split read is no PLAY."""
    if not isinstance(r, dict):
        return None
    m = r.get("model") if isinstance(r.get("model"), dict) else {}
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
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


def _clean_triple(triple):
    """(rate, hits, n) with sane values, or None. A corrupt triple (string
    rate, hits > n, rate outside 0-1) is no evidence, never a crash and
    never a pass."""
    if not isinstance(triple, (list, tuple)) or len(triple) < 3:
        return None
    rate, hits, n = _f(triple[0]), _f(triple[1]), _f(triple[2])
    if rate is None or hits is None or n is None:
        return None
    if not 0 <= rate <= 1 or n <= 0 or hits < 0 or hits > n:
        return None
    return rate, int(hits), int(n)


def _rate_check(out, key, label, triple, floor, breakeven, min_n, blocks=True):
    """Hit rate versus the live price. `triple` is (rate, hits, n) or None."""
    if floor is None:
        _add(out, key, label, "fail", "Profile threshold is unreadable", blocks)
        return
    need = max(floor, breakeven) if breakeven is not None else floor
    triple = _clean_triple(triple)
    if not triple:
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
    if not isinstance(r, dict):
        r = {}
    p = profile if isinstance(profile, dict) else {}
    justin = p.get("id") == "justin"
    checks = []
    sport = r.get("sport") if isinstance(r.get("sport"), str) else ""
    market = r.get("market") if isinstance(r.get("market"), str) else ""
    side = r.get("side") if isinstance(r.get("side"), str) else ""
    point = _f(r.get("point"))
    team = market in ("Moneyline", "Spread", "Game Total", "Team Total") or market[:2] in ("1H", "1Q", "1P")
    # A period prefix still counts as a team market for the player-only rules.
    head = market.split(" ", 1)[0] if market else ""
    if head in ("1H", "1Q", "1P"):
        team = True
    over = side.strip().lower() in ("over", "yes")
    model_p = canonical_prob(r)
    kq = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else None
    book_be = _prob(implied(r["price"])) if r.get("price") is not None else None
    # A corrupted Kalshi implied (NaN, or 55 meaning percent) must not set
    # the hit-rate bar; fall back to the book break-even.
    breakeven = _prob((kq or {}).get("implied")) if kq else None
    if breakeven is None:
        breakeven = book_be

    # --- rules that remove a market entirely ---
    if p.get("no_nba_threes") and sport == "NBA" and market == "3PM":
        _add(checks, "no_threes", "No made threes", "fail", "NBA made-threes are off in this profile")
    baby = _f(p.get("baby_line", 0.5))
    if p.get("no_baby_lines") and not team and point is not None and baby is not None \
            and abs(point - baby) < 0.011:
        _add(checks, "baby", "No 0.5 lines", "fail", f"{point:g} is a 0.5 line")
    if not p.get("nhl_player_props", True) and sport == "NHL" and not team:
        _add(checks, "nhl_props", "NHL player props", "fail", "NHL player props are off (historically a losing category)")

    # --- price: model must clear the Kalshi ask after fees ---
    ask = _prob((kq or {}).get("ask")) if kq else None
    if kq and kq.get("ask") is not None and ask is None:
        _add(checks, "kalshi", "Kalshi ask", "fail", "Kalshi ask is unreadable")
    elif kq and ask is not None:
        cents = _f(kq.get("ask_cents"))
        cents = int(round(cents)) if cents is not None and 1 <= cents <= 99 \
            else int(round(ask * 100))
        action = kq.get("action") if kq.get("action") in ("YES", "NO") else "YES"
        if kq.get("stale"):
            _add(checks, "kalshi", "Kalshi ask", "fail",
                 f"Kalshi buy {action} at {cents}¢ — stale quote, not a fresh PLAY price")
        elif model_p is None:
            _add(checks, "kalshi", "Kalshi ask", "fail",
                 f"Kalshi buy {action} at {cents}¢ — no model probability")
        else:
            unit, max_units = _f(p.get("unit_dollars")), _f(p.get("max_units"))
            stake = (unit if unit and unit > 0 else 10.0) * \
                (max_units if max_units and max_units > 0 else 2.0)
            contracts = contracts_for_stake(stake, ask)
            margin = _threshold(p.get("ev_margin"), 0.0) if justin else 0.0
            cost = cost_per_contract(ask, contracts)
            ev = ev_pct(model_p, ask, contracts=contracts)
            # A corrupted margin fails closed instead of dropping to zero.
            ok = margin is not None and beats_ask(
                model_p, ask, contracts=contracts, margin=margin)
            thin = " · thin book" if kq.get("thin") else ""
            depth_n = _f(kq.get("depth"))
            depth = ("contracts available unknown" if depth_n is None or depth_n < 0
                     else f"{int(depth_n):,} contracts available")
            margin_bit = f" · needs +{margin:.0%} margin" if margin else ""
            cost_bit = f"{cost:.0%}" if _f(cost) is not None else "an unreadable cost"
            _add(checks, "kalshi", "Kalshi ask", "pass" if ok else "fail",
                 f"Buy {action} at {cents}¢ per contract · {depth}{thin} · "
                 f"costs {cost_bit} after fees at stake · model {model_p:.0%}{margin_bit}"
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
                ("Kalshi ask", (kq or {}).get("fetched_at")
                 if (kq or {}).get("fetched_at") is not None
                 else r.get("_kalshi_fetched_at"), "max_ask_age_min"),
                ("board", r.get("_board_pulled_at")
                 if r.get("_board_pulled_at") is not None
                 else r.get("board_pulled_at"), "max_board_age_min"),
                ("odds quote", r.get("_quote_at")
                 if r.get("_quote_at") is not None else r.get("quote_at"),
                 "max_quote_age_min"),
                ("injury report", r.get("_injury_at")
                 if r.get("_injury_at") is not None else r.get("injury_at"),
                 "max_injury_age_min")):
            cap = p.get(cap_key)
            if cap is None:
                continue
            cap = _f(cap)
            if cap is None or cap < 0:
                # A NaN cap compared False against every age and passed
                # a 99999-minute-old board as fresh.
                stale_bits.append(f"{label} freshness cap is unreadable")
                continue
            age = _age_min(value)
            if age is None:
                # Missing stamps on legacy saved rows are labelled, not
                # silently fresh; a present-but-unreadable stamp (NaN,
                # negative, far-future) fails for every input.
                if value is not None or (label == "Kalshi ask" and kq):
                    stale_bits.append(f"{label} age unknown")
                continue
            ages.append(age)
            if age > cap:
                stale_bits.append(f"{label} {age:.0f}m old (cap {cap:.0f}m)")
        if stale_bits:
            _add(checks, "staleness", "Data freshness", "fail", "; ".join(stale_bits))
        elif ages:
            _add(checks, "staleness", "Data freshness", "pass", f"Oldest checked input {max(ages):.0f}m old")
        else:
            _add(checks, "staleness", "Data freshness", "na", "No timestamps on this saved row", blocks=False)

    # Early board: wait for a pull inside the play window (core.early_board_note).
    try:
        import core as _core
        _early = _core.early_board_note(r, p.get("play_window_hours"))
        _h = _core.hours_to_tip(r)
    except Exception:
        _early, _h = "", None
    if _early:
        _add(checks, "timing", "Close to tip", "pending", _early)
    elif _h is not None:
        _add(checks, "timing", "Close to tip", "pass", f"Board pulled {_h:.1f}h before tip")
    else:
        _add(checks, "timing", "Close to tip", "na", "No pull or tip time on this row", blocks=False)

    # Books must clear the price: the no-vig market chance (sharp-tilted,
    # Justin: without Kalshi) at or above what the price needs. See
    # core.books_clear_price for the graded record behind it.
    if p.get("books_clear_price", True):
        try:
            import core as _core
            bc = _core.books_clear_price(r)
        except Exception:
            bc = None
        if bc is None:
            _add(checks, "books", "Books clear the price", "na", "No market chance or price to compare", blocks=False)
        else:
            _add(checks, "books", "Books clear the price", "pass" if bc[0] else "fail", bc[1])
    else:
        _add(checks, "books", "Books clear the price", "na", "Off in this profile", blocks=False)

    # Edge over the market: the shipped chance must beat the no-vig market
    # anchor by min_lean_pp. On 60 days of graded boards, bets whose EV
    # came from the price alone (lean under 2.5 points) hit 47% for -10%
    # ROI across 349 rows; 2.5-6 points of lean hit 60% for +21% (99 rows).
    # A soft book's number is not an edge; the model disagreeing with the
    # market is.
    _min_lean = _f(p.get("min_lean_pp"))
    if _min_lean is None:
        _min_lean = 2.5
    # Board rows carry the market chance as a PERCENT (0.7 means 0.7%, a
    # +9900 longshot): always divide, never guess by magnitude.
    _mkt = _f(r.get("prob_market") if r.get("prob_market") is not None else r.get("market_prob"))
    _mkt = _prob(_mkt / 100.0) if _mkt is not None else None
    if _min_lean <= 0:
        _add(checks, "lean", "Edge over the market", "na", "Off in this profile", blocks=False)
    elif model_p is None or _mkt is None:
        _add(checks, "lean", "Edge over the market", "na", "No market chance to compare", blocks=False)
    else:
        _lean = (model_p - _mkt) * 100
        if _lean >= _min_lean:
            _add(checks, "lean", "Edge over the market", "pass",
                 f"Model {model_p:.0%} vs market {_mkt:.0%} ({_lean:+.1f} pts)")
        else:
            _add(checks, "lean", "Edge over the market", "fail",
                 f"Only {_lean:+.1f} pts over the market (needs +{_min_lean:g}) — "
                 "the value here is the price, not the read")

    # 70% is a player-prop floor. Team sides, totals, and moneylines are not held to it.
    if not team:
        floor = _threshold(p.get("player_min_prob"), 0.0)
        if floor is None:
            _add(checks, "floor", "Model floor", "fail",
                 "Profile model floor is unreadable")
        elif floor > 0:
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
    def _min_n(v, default):
        v = _f(v)
        return int(v) if v is not None and v >= 1 else default

    for key, label, triple, floor, min_n in (
            ("l5", "Last 5", r.get("_l5"), _threshold(p.get("l5_min"), 0.0),
             _min_n(p.get("l5_min_n"), 4)),
            ("l10", "Last 10", r.get("_l10"), _threshold(p.get("l10_min"), 0.0),
             _min_n(p.get("l10_min_n"), 8)),
            ("season", "Season", r.get("_season"),
             _threshold(p.get("season_min"), 0.0),
             _min_n(p.get("season_min_n"), 10))):
        if team and not triple:
            _add(checks, key, label, "na", "No team log for this window", blocks=False)
        else:
            _rate_check(checks, key, label, triple, floor, breakeven, min_n,
                        blocks=justin or floor is None or bool(floor))

    h2h = _clean_triple(r.get("_h2h"))
    h_min = _threshold(p.get("h2h_min"), 0.55)
    h_n = _min_n(p.get("h2h_min_n"), 2)
    if team and not h2h:
        _add(checks, "h2h", "Head to head", "na", "No head-to-head log", blocks=False)
    elif h_min is None:
        _add(checks, "h2h", "Head to head", "fail",
             "Profile head-to-head bar is unreadable")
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
    rank, rank_of = _f(r.get("_def_rank")), _f(r.get("_def_rank_of"))
    if team:
        _add(checks, "defense", "Opponent defense", "na", "Not a player prop", blocks=False)
    elif rank is None:
        _add(checks, "defense", "Opponent defense", "na", "No defensive rank yet", blocks=False)
    else:
        fail_n = _f(p.get("def_rank_fail"))
        fail_n = fail_n if fail_n is not None and 0 < fail_n <= 30 else 10
        denom = int(rank_of) if rank_of is not None and rank_of >= 1 else 30
        if rank < 1 or rank > denom:
            # NaN/negative/out-of-range rank used to fall through both
            # thirds and pass the defense check.
            _add(checks, "defense", "Opponent defense", "na",
                 "Defensive rank is unreadable", blocks=False)
        else:
            pct = rank / denom  # 0 = stingiest, 1 = leakiest
            # Epsilon: 20/30 is 0.666...6 while 1-10/30 is 0.666...7,
            # so the leakiest-third boundary missed by one float ulp.
            tough = pct <= fail_n / 30.0 + 1e-9
            leaky = pct >= 1.0 - fail_n / 30.0 - 1e-9
            where = f"{rank:g} of {denom}" if rank_of is not None else f"{rank:g}"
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

    mates = [m for m in (r.get("_mates") or []) if isinstance(m, dict)] \
        if isinstance(r.get("_mates"), (list, tuple)) else []
    def _mate_rate(m):
        v = _f(m.get("rate"))
        return v if v is not None and 0 <= v <= 1 else None
    stars = [m for m in mates if m.get("star")]
    bad = [m for m in mates if _mate_rate(m) is not None
           and breakeven is not None and _mate_rate(m) < breakeven]
    if not team and stars and any(_mate_rate(m) is None for m in stars):
        # A NaN split rate is no split: it used to compare False against
        # the break-even and pass as if the split cleared the line.
        names = ", ".join(str(m.get("name") or "a star teammate")
                          for m in stars if _mate_rate(m) is None)
        _add(checks, "mates", "Teammates out", "fail", f"Star teammate out with no split: {names}")
    elif not team and bad:
        m = bad[0]
        _add(checks, "mates", "Teammates out", "fail",
             f"Without {m.get('name') or 'him'}: {m.get('hits', '?')}/{m.get('n', '?')} "
             f"({_mate_rate(m):.0%}), under the live line")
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

    # Edge ceiling (core._past_edge_ceiling, learned in learn.fit_edge_ceiling):
    # lately, bets this far over the books lost to them. Off until learned.
    note = r.get("edge_ceiling_note")
    if isinstance(note, str) and note:
        _add(checks, "edge_ceiling", "Edge not too big", "fail", note)

    split = model_sim_split(r)
    if split:
        _add(checks, "agree", "Model and sim agree", "fail", split)
    elif isinstance(r.get("model"), dict) \
            and r["model"].get("prob_pre_sim") is not None:
        _add(checks, "agree", "Model and sim agree", "pass", "The stats model and the sim lean the same way")
    else:
        _add(checks, "agree", "Model and sim agree", "na", "No sim on this bet", blocks=False)

    # Checks graded bets say add nothing (learn.fit_check_value): passing
    # them did no better against the books than failing them, across
    # several nights held out. Still shown, never blocking.
    demoted = _demoted_checks(r.get("sport"))
    if demoted:
        for c in checks:
            if c.get("key") in demoted and c.get("blocks"):
                c["blocks"] = False
                c["demoted"] = True
                c["detail"] = (c.get("detail") or "") + \
                    " · shown only: on your graded bets, passing this did no better than failing it"
    r["profile_checks"] = checks
    return checks


def _demoted_checks(sport):
    """Check keys learn.fit_check_value demoted for this sport (or pooled)."""
    try:
        import learn
        return learn.demoted_checks(sport)
    except Exception:
        return set()


def justin_verdict(r):
    """PLAY only when every blocking check passes. Pending goalies stay
    pending. Out stays out. A blocking fail outranks pending (matching
    signals.effective_verdict): a pick that already failed a check is NO,
    not "wait for news" that cannot revive it. No checks at all is NO,
    never a default PLAY."""
    if not isinstance(r, dict):
        return
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    lineup_pair = gates.get("Lineup")
    lineup = lineup_pair[0] if isinstance(lineup_pair, (list, tuple)) \
        and lineup_pair else "na"
    checks = [c for c in (r.get("profile_checks") or [])
              if isinstance(c, dict)] \
        if isinstance(r.get("profile_checks"), (list, tuple)) else []
    blocking = [c for c in checks if c.get("blocks")]
    if lineup == "fail":
        r["verdict"] = "OUT"
    elif any(c.get("status") == "fail" for c in blocking):
        r["verdict"] = "NO"
    elif lineup == "pending" or any(c.get("status") == "pending"
                                    for c in blocking):
        r["verdict"] = "PENDING"
    elif blocking and all(c.get("status") == "pass" for c in blocking):
        r["verdict"] = "PLAY"
    else:
        r["verdict"] = "NO"


def slip_flags(legs):
    """Same player, same game, and NHL team totals inside a combo. Shown on the slip."""
    flags = []
    by_player, by_game = {}, {}
    legs = [leg for leg in (legs or []) if isinstance(leg, dict)]
    for leg in legs:
        if leg.get("market") not in ("Moneyline", "Spread", "Game Total", "Team Total"):
            sel = leg.get("selection")
            key = (leg.get("event_id"),
                   sel.lower() if isinstance(sel, str) else "")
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


