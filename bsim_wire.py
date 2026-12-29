"""Additive UI wiring for full-roster ladders, SGP, what-if, and live re-sim.

Calls the existing bsim APIs. Does not change simulator models, coefficients,
probability formulas, or calibration. Missing, demo, or offline data returns a
labeled empty result instead of raising. Full-roster trial arrays are cached
per (sport, game_id, lineup_signature) with a hard LRU cap of 2 games.
"""
from __future__ import annotations

import copy
import hashlib
import math
from collections import OrderedDict

TRIAL_CAP = 2
UI_RUNS = 4000
DEMO_RUNS = 1200
DEFAULT_BLEND = 0.80      # what-if slider's start; None asks the engine for its learned weight

_TRIALS = OrderedDict()
_TEST_CONTEXT = {}

MARKET_STAT = {
    "NBA": {
        "Points": "pts", "Rebounds": "reb", "Assists": "ast", "3PM": "fg3m",
        "Pts+Reb+Ast": "pts+reb+ast", "Pts+Reb": "pts+reb", "Pts+Ast": "pts+ast",
        "Reb+Ast": "reb+ast", "Steals": "stl", "Blocks": "blk", "Turnovers": "tov",
    },
    "NHL": {
        "Shots on Goal": "hsog", "Points": "hpts", "Goals": "hg", "Assists": "ha",
        "Saves": "hsv", "Blocked Shots": "hblk",
    },
    "NFL": {
        "Pass Yds": "pyds", "Pass TDs": "ptd", "Rush Yds": "ryds", "Receptions": "rec",
        "Rec Yds": "recyds", "Anytime TD": "td", "Rush+Rec Yds": "ryds+recyds",
        "Completions": "cmp",
    },
    "MLB": {
        "Hits": "H", "Total Bases": "TB", "Home Runs": "HR", "RBIs": "RBI",
        "Strikeouts": "K",
    },
}

_NBA_RATE = {"pts": 0.45, "reb": 0.18, "ast": 0.12, "fg3m": 0.04, "stl": 0.03, "blk": 0.02, "tov": 0.06}
_NHL_RATE = {"sog": 0.10, "g": 0.012, "a": 0.018, "blk": 0.04, "hit": 0.06}


def clear_trial_cache():
    _TRIALS.clear()


def trial_cache_keys():
    return list(_TRIALS.keys())


def trial_cache_size():
    return len(_TRIALS)


def set_test_context(sport, game_id, D, g, L=None):
    """Tests inject a synthetic game so pricing never needs the network."""
    _TEST_CONTEXT[(str(sport).upper(), str(game_id))] = (D, g, L or {})


def clear_test_context():
    _TEST_CONTEXT.clear()


def _num(value, default=None):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    if n != n or abs(n) == float("inf"):
        return default
    return n


def _text(value, n=80):
    s = "" if value is None else str(value).strip()
    return s[:n]


def sport_of(row):
    return _text((row or {}).get("sport"), 8).upper()


def player_of(row):
    row = row if isinstance(row, dict) else {}
    return _text(row.get("selection") or row.get("player/team") or row.get("player") or row.get("name"), 80)


def game_id_of(row):
    row = row if isinstance(row, dict) else {}
    return _text(row.get("event_id") or row.get("game_id") or row.get("game") or "game", 80)


def home_away(row):
    row = row if isinstance(row, dict) else {}
    home = _text(row.get("home_team") or row.get("home"), 80)
    away = _text(row.get("away_team") or row.get("away"), 80)
    game = _text(row.get("game"), 120)
    if (not home or not away) and " @ " in game:
        left, right = [p.strip() for p in game.split(" @ ", 1)]
        away = away or left
        home = home or right
    return home, away


def stat_of(row):
    sport = sport_of(row)
    market = _text((row or {}).get("market") or (row or {}).get("stat"), 40)
    return (MARKET_STAT.get(sport) or {}).get(market) or _text((row or {}).get("stat"), 24) or None


def lineup_signature(out=None, starters=None, benched=None, extra=None):
    """Stable short hash of who is in / out. Cached board dicts are not mutated."""
    bits = []
    if isinstance(out, dict):
        bits.append("out:" + ",".join(sorted(f"{k}={int(bool(v))}" for k, v in out.items())))
    elif out:
        bits.append("out:" + ",".join(sorted(str(x) for x in out)))
    if starters:
        bits.append("st:" + ",".join(sorted(str(x) for x in starters)))
    if benched:
        bits.append("bn:" + ",".join(sorted(str(x) for x in benched)))
    if extra:
        bits.append(str(extra))
    raw = "|".join(bits) or "base"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def cache_key(sport, game_id, lineup_sig):
    return (str(sport or "").upper(), str(game_id or ""), str(lineup_sig or "base"))


def _lru_get(key):
    hit = _TRIALS.get(key)
    if hit is None:
        return None
    _TRIALS.move_to_end(key)
    return hit


def _lru_put(key, value):
    _TRIALS[key] = value
    _TRIALS.move_to_end(key)
    while len(_TRIALS) > TRIAL_CAP:
        _TRIALS.popitem(last=False)
    return value


def max_buy_cents(fair_p, rate=0.07):
    """Highest whole-cent price whose ask+fee still sits at or under fair."""
    fair_p = _num(fair_p)
    if fair_p is None or not 0 < fair_p < 1:
        return None
    try:
        import pricing
        fee_fn = pricing.kalshi_fee
        cost_fn = pricing.cost_per_contract
    except Exception:
        fee_fn = None
        cost_fn = None
    best = None
    for cents in range(1, 100):
        price = cents / 100.0
        if cost_fn is not None:
            cost = cost_fn(price, 1.0, rate)
        elif fee_fn is not None:
            fee = fee_fn(price, 1.0, rate)
            cost = price + (fee if fee == fee else 1)
        else:
            raw = rate * price * (1.0 - price)
            fee = math.ceil(raw * 100 - 1e-9) / 100.0
            cost = price + fee
        if cost == cost and cost <= fair_p + 1e-12:
            best = cents
        elif best is not None:
            break
    return best


def all_in_cents(ask_cents, rate=0.07):
    ask = _num(ask_cents)
    if ask is None:
        return None, None
    if ask > 1:
        price = ask / 100.0
        cents = ask
    else:
        price = ask
        cents = ask * 100.0
    if not 0 < price < 1:
        return None, None
    try:
        import pricing
        fee = pricing.kalshi_fee(price, 1.0, rate)
    except Exception:
        raw = rate * price * (1.0 - price)
        fee = math.ceil(raw * 100 - 1e-9) / 100.0
    if fee != fee:
        return cents, None
    return cents, cents + fee * 100.0


def _fair_cents(prob):
    p = _num(prob)
    if p is None:
        return None
    p = min(0.99, max(0.01, p))
    return int(round(p * 100))


def _row_ask_cents(row):
    quote = (row or {}).get("kalshi") if isinstance(row, dict) else None
    if not isinstance(quote, dict):
        return None
    cents = _num(quote.get("ask_cents"))
    if cents is None:
        ask = _num(quote.get("ask"))
        if ask is not None and 0 < ask < 1:
            cents = ask * 100.0
        elif ask is not None and 1 < ask < 100:
            cents = ask
    if cents is None or not 0 < cents < 100:
        return None
    return cents


def _row_bid_cents(row):
    quote = (row or {}).get("kalshi") if isinstance(row, dict) else None
    if not isinstance(quote, dict):
        return None
    bid = _num(quote.get("bid_cents"))
    if bid is None:
        raw = quote.get("yes_bid")
        if raw is None:
            raw = quote.get("bid")
        n = _num(raw)
        if n is not None and 0 < n < 1:
            bid = n * 100.0
        elif n is not None and 1 < n < 100:
            bid = n
    if bid is None or not 0 < bid < 100:
        return None
    return bid


def _abbr(name):
    words = [w for w in _text(name, 80).replace(".", "").split() if w]
    if not words:
        return "TM"
    if len(words) == 1:
        return words[0][:3].upper()
    return "".join(w[0] for w in words[-2:]).upper()[:3]


def _nba_player(pid, name, minutes, star=False):
    rate = dict(_NBA_RATE)
    if star:
        rate = {"pts": 0.72, "reb": 0.24, "ast": 0.16, "fg3m": 0.07, "stl": 0.03, "blk": 0.02, "tov": 0.07}
    mins = float(minutes or (34 if star else 22))
    return {
        "id": str(pid), "n": name, "pos": "GFC"[hash(name) % 3], "min": mins, "mins": 900.0,
        "missed": 0, "out": False, "st": 1 if mins >= 28 else 0, "rate": dict(rate),
        "rrate": dict(rate), "pr": 1.0, "q": False,
    }


def _nhl_player(pid, name, toi, star=False):
    rate = dict(_NHL_RATE)
    if star:
        rate = {"sog": 0.16, "g": 0.025, "a": 0.035, "blk": 0.03, "hit": 0.04}
    return {
        "id": str(pid), "n": name, "pos": "F" if hash(name) % 3 else "D",
        "toi": float(toi or (20 if star else 14)), "mins": 900.0, "missed": 0, "out": False,
        "shp": 0.10, "raw_g": 10, "raw_sog": 100, "pr": 1.0,
        "rate": dict(rate),
    }


def _fill_nba_roster(named, team_key):
    roster = []
    seen = set()
    for i, item in enumerate(named):
        name = item["name"]
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        roster.append(_nba_player(f"{team_key}{i}", name, item.get("min"), star=item.get("star")))
    i = len(roster)
    while len(roster) < 10:
        roster.append(_nba_player(f"{team_key}x{i}", f"{team_key} Bench {i}", 18 if i < 8 else 10))
        i += 1
    return roster


def _fill_nhl_roster(named, team_key):
    roster = []
    seen = set()
    for i, item in enumerate(named):
        name = item["name"]
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        roster.append(_nhl_player(f"{team_key}{i}", name, item.get("min"), star=item.get("star")))
    i = len(roster)
    while len(roster) < 18:
        pos_toi = 18 if i < 12 else 16
        roster.append(_nhl_player(f"{team_key}x{i}", f"{team_key} Skater {i}", pos_toi))
        i += 1
    return roster


def demo_context(sport, rows=None, focus=None):
    """Synthetic full-roster context built from board rows. Used when live files are offline."""
    sport = str(sport or "").upper()
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    focus = focus if isinstance(focus, dict) else (rows[0] if rows else {})
    home, away = home_away(focus)
    home = home or "Home"
    away = away or "Away"
    home_ab, away_ab = _abbr(home), _abbr(away)
    if home_ab == away_ab:
        away_ab = away_ab + "A"
    gid = game_id_of(focus) or "demo"
    named = {home_ab: [], away_ab: []}
    for row in rows or [focus]:
        if sport_of(row) and sport_of(row) != sport:
            continue
        rh, ra = home_away(row)
        if rh and home and rh != home and ra != away:
            continue
        who = player_of(row)
        if not who:
            continue
        team = _text(row.get("team"), 80)
        bucket = home_ab if (team and team == home) or row.get("home") else away_ab
        if team and team == away:
            bucket = away_ab
        named[bucket].append({
            "name": who,
            "min": _num(row.get("exp_min")),
            "star": True,
        })
        mate = _text(row.get("teammate"), 80)
        if mate:
            named[bucket].append({"name": mate, "min": None, "star": True})
    if sport == "NBA":
        D = {
            "lg": {"poss": 99.0, "ppp": 1.14},
            "teams": {home_ab: {"off": 0.0, "def": 0.0, "pace": 99.0},
                      away_ab: {"off": 0.0, "def": 0.0, "pace": 99.0}},
            "players": {home_ab: _fill_nba_roster(named[home_ab], home_ab),
                        away_ab: _fill_nba_roster(named[away_ab], away_ab)},
            "posAvg": {p: dict(_NBA_RATE) for p in "GFC"},
        }
        g = {"id": gid, "home": home_ab, "away": away_ab, "day": "2026-12-29", "hrest": 2, "arest": 2}
        return D, g, {}
    if sport == "NHL":
        pa = {k: 0.1 for k in ("sog", "g", "a", "blk", "hit")}
        D = {
            "lg": {"sog": 30, "sh": 0.10, "eng": 0.4, "so": 0.09},
            "teams": {t: {"sf": 1.0, "sa": 1.0, "sh": 0.10} for t in (home_ab, away_ab)},
            "goalies": {t: [{"id": f"g{t}", "n": f"{t} Goalie", "recent": 8, "svp": 0.91}]
                        for t in (home_ab, away_ab)},
            "players": {home_ab: _fill_nhl_roster(named[home_ab], home_ab),
                        away_ab: _fill_nhl_roster(named[away_ab], away_ab)},
            "posAvg": {"F": dict(pa), "D": dict(pa)},
        }
        g = {"id": gid, "home": home_ab, "away": away_ab, "day": "2026-12-29"}
        return D, g, {}
    if sport == "NFL":
        try:
            import json
            import os
            path = os.path.join(os.path.dirname(__file__), "tests", "fixtures_nfl_game.json")
            with open(path, encoding="utf-8") as fh:
                packed = json.load(fh)
            D = copy.deepcopy(packed["D"])
            g = copy.deepcopy(packed["g"])
            g["id"] = gid
            # Keep the fixture math; stamp board names onto skill players when present.
            names = [player_of(r) for r in rows if player_of(r)]
            skill = []
            for team, roster in (D.get("players") or {}).items():
                for p in roster or []:
                    if str(p.get("pos") or "") in ("QB", "RB", "WR", "TE"):
                        skill.append(p)
            for p, name in zip(skill, names):
                p["n"] = name
            return D, g, {}
        except Exception:
            return None, None, {}
    return None, None, {}


def _load_real(sport):
    try:
        from bsim import data
        D = data.load(sport)
    except Exception:
        return None
    if not isinstance(D, dict) or not D.get("players") or not D.get("games"):
        return None
    return D


def resolve_context(row, rows=None, demo=False, D=None, g=None, L=None):
    """Return (D, g, L, source). Never mutates the board row."""
    row = row if isinstance(row, dict) else {}
    sport = sport_of(row)
    gid = game_id_of(row)
    injected = _TEST_CONTEXT.get((sport, gid))
    if injected:
        return injected[0], injected[1], injected[2], "test"
    if isinstance(D, dict) and isinstance(g, dict):
        return D, g, L or {}, "given"
    home, away = home_away(row)
    if sport in ("NBA", "NHL", "NFL") and not demo:
        real = _load_real(sport)
        if real is not None and home and away:
            try:
                from bsim import engine
                found = engine.game_for(real, sport, home, away)
            except Exception:
                found = None
            if isinstance(found, dict):
                lines = {}
                try:
                    from bsim import engine
                    made = engine.lines_from_rows(rows or [row], home)
                    if isinstance(made, dict):
                        lines = made
                except Exception:
                    lines = {}
                return real, found, lines, "live"
    if demo and sport in ("NBA", "NHL", "NFL"):
        Dd, gg, LL = demo_context(sport, rows or [row], focus=row)
        if Dd is not None and gg is not None:
            return Dd, gg, LL, "demo"
    return None, None, {}, "missing"


def _player_in_context(D, name):
    if not isinstance(D, dict) or not name:
        return False
    want = name.strip().lower()
    for roster in (D.get("players") or {}).values():
        for p in roster or []:
            if str(p.get("n") or "").strip().lower() == want:
                return True
            if str(p.get("id") or "") == name:
                return True
    return False


def ensure_trials(row, rows=None, demo=False, n=None, seed=7, out=None,
                  starters=None, benched=None, D=None, g=None, L=None,
                  blend=None):
    """Load or simulate aligned full-roster trials. LRU-capped at 2 games."""
    row = row if isinstance(row, dict) else {}
    sport = sport_of(row)
    if sport not in ("NBA", "NHL", "NFL", "MLB"):
        return {"ok": False, "reason": "Full-roster trials cover NBA, NHL, NFL, and MLB.", "R": None}
    D, g, L, source = resolve_context(row, rows=rows, demo=demo, D=D, g=g, L=L)
    if D is None or g is None:
        return {"ok": False, "reason": "Full-roster trials aren't available for this game.", "R": None,
                "source": source}
    who = player_of(row)
    if who and not _player_in_context(D, who) and source != "demo":
        # Live files loaded but this player isn't on the roster: try demo only in demo mode.
        if demo:
            D, g, L, source = resolve_context(row, rows=rows, demo=True)
        else:
            return {"ok": False, "reason": "This player isn't on the sim roster yet.", "R": None,
                    "source": source, "D": D, "g": g}
    runs = int(n if n is not None else (DEMO_RUNS if source == "demo" or demo else UI_RUNS))
    # The lines and run count are part of the game that was played: without them a moved total, or
    # a first call that had no total, kept handing back the old trials.
    lines = ",".join(f"{k}={v}" for k, v in sorted((L or {}).items()))
    sig = lineup_signature(out=out, starters=starters, benched=benched,
                           extra=f"{source}:{blend}:{runs}:{seed}:{lines}")
    key = cache_key(sport, g.get("id") or game_id_of(row), sig)
    cached = _lru_get(key)
    if isinstance(cached, dict) and cached.get("R") is not None:
        return dict(cached, hit=True)
    mkt = None if blend is None else float(blend)
    try:
        from bsim.sgp import run_trials
        R = run_trials(sport, D, g, L=L, n=runs, seed=seed, mkt=mkt, out=out,
                       starters=starters, benched=benched, keep_full=True)
    except Exception as exc:
        return {"ok": False, "reason": "The full-roster sim didn't finish for this game.",
                "R": None, "source": source, "error": str(exc)[:160]}
    packed = {"ok": True, "R": R, "D": D, "g": g, "L": L, "source": source,
              "key": key, "n": runs, "hit": False, "sport": sport}
    _lru_put(key, packed)
    return packed


def _asks_from_rows(rows, player, sport):
    """{stat: {line: YES ask}}. An Under's quote buys NO, so it isn't a price for the rung."""
    asks = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if player_of(row).lower() != str(player or "").lower():
            continue
        cents = _row_ask_cents(row)
        if cents is None or not _is_over(row):
            continue
        stat = stat_of(row)
        line = _num(row.get("point"))
        if stat and line is not None:
            asks.setdefault(stat, {})[line] = cents / 100.0
    return asks


def _is_over(row):
    return _text((row or {}).get("side") or "Over", 8).lower() in ("over", "yes")


def _shipped_prob(row):
    """The chance on this bet's card (0-1), or None."""
    try:
        import pricing
        p = pricing.canonical_prob(row)
    except Exception:
        return None
    return p if p is not None and 0 < p < 1 else None


def _anchored(p, sim_at_line, shipped_over):
    """A rung's chance moved by however far the card's chance sits from the sim's at the posted
    line, in log-odds. On 16,061 graded alt lines this beat the sim alone (SIM_REVIEW.md)."""
    lo = lambda x: math.log(min(0.995, max(0.005, x)) / (1 - min(0.995, max(0.005, x))))
    return 1 / (1 + math.exp(-(lo(p) + lo(shipped_over) - lo(sim_at_line))))


def ladder_table(row, rows=None, demo=False, packed=None):
    """Milestones + alt ladder priced off one game's trials. Highlights one best rung."""
    row = row if isinstance(row, dict) else {}
    packed = packed or ensure_trials(row, rows=rows, demo=demo)
    if not packed.get("ok"):
        return {"ok": False, "reason": packed.get("reason") or "Ladder unavailable.", "rows": [],
                "best": None, "source": packed.get("source")}
    R = packed["R"]
    sport = packed.get("sport") or sport_of(row)
    who = player_of(row)
    asks = _asks_from_rows(rows or [row], who, sport)
    try:
        from bsim import ladders
        board = ladders.player_board(R, who, sport=sport, kalshi_asks=asks)
    except Exception as exc:
        return {"ok": False, "reason": "Alt ladder couldn't be priced from these trials.",
                "rows": [], "best": None, "error": str(exc)[:160], "source": packed.get("source")}
    out_rows = []
    posted_line = _num(row.get("point"))
    posted_stat = stat_of(row)
    posted_ask = _row_ask_cents(row)

    def add_rung(label, kind, fair_p, ask_cents, line=None, stat=None, side=None):
        fair = _fair_cents(fair_p)
        yes_p = _num(fair_p) or 0.0
        # A quote is a price for one side only: judge that side, not whichever is likelier.
        side = side or ("YES" if yes_p >= 0.5 else "NO")
        side_p = yes_p if side == "YES" else 1.0 - yes_p
        side_fair = _fair_cents(side_p)
        ask, all_in = all_in_cents(ask_cents) if ask_cents is not None else (None, None)
        buy_p = side_p
        max_buy = max_buy_cents(buy_p)
        edge = None
        if all_in is not None and side_fair is not None:
            edge = side_fair - all_in
        out_rows.append({
            "label": label, "kind": kind, "line": line, "stat": stat,
            "side": side, "fair_p": yes_p, "fair_cents": fair,
            "side_fair_cents": side_fair, "ask_cents": ask, "all_in_cents": all_in,
            "max_buy_cents": max_buy, "edge": edge,
        })

    markets = (board.get("markets") or {}) if isinstance(board, dict) else {}
    for mid, item in markets.items():
        if not isinstance(item, dict):
            continue
        add_rung(item.get("label") or mid, "milestone", item.get("prob_cal", item.get("prob")),
                 None)
    ladders_map = (board.get("ladders") or {}) if isinstance(board, dict) else {}
    focus_stat = posted_stat if posted_stat in ladders_map else next(iter(ladders_map), None)
    lad = ladders_map.get(focus_stat) if focus_stat else None
    if isinstance(lad, dict):
        rungs = [dict(r) for r in lad.get("rungs") or []]
        shipped = _shipped_prob(row) if focus_stat == posted_stat and posted_line is not None else None
        if shipped is not None:
            try:
                at = ladders.alt_ladder(R, who, focus_stat, lines=[posted_line], sport=sport)["rungs"][0]
                over = shipped if _is_over(row) else 1 - shipped
                if not any(abs(float(r["line"]) - posted_line) < 1e-9 for r in rungs):
                    rungs = sorted(rungs + [dict(at)], key=lambda r: r["line"])
                for r in rungs:
                    r["prob_cal"] = _anchored(r["prob_cal"], at["prob_cal"], over)
            except Exception:
                pass
        for rung in rungs:
            line = rung.get("line")
            ask = None
            if posted_line is not None and line is not None and abs(float(line) - posted_line) < 1e-9:
                ask = posted_ask
            elif posted_ask is not None and line is not None and posted_line is not None:
                # Nearby posted quote is only attached to the matching strike.
                ask = None
            label = f"{focus_stat} {line:g}+" if line is not None else str(focus_stat)
            add_rung(label, "alt", rung.get("prob_cal", rung.get("prob")), ask, line=line, stat=focus_stat,
                     side=None if ask is None else "YES" if _is_over(row) else "NO")
    best = None
    alts = [r for r in out_rows if r.get("kind") == "alt"]
    with_ask = [r for r in alts if r.get("ask_cents") is not None and r.get("edge") is not None]
    if with_ask:
        best = max(with_ask, key=lambda r: (r["edge"], r.get("side_fair_cents") or 0))
    elif posted_line is not None:
        match = [r for r in alts if r.get("line") is not None
                 and abs(float(r["line"]) - float(posted_line)) < 1e-9]
        best = match[0] if match else None
    if best is None and alts:
        # Closest-to-even alt is the informative strike; longshot milestone NOs are not a bet slip.
        best = min(alts, key=lambda r: abs((r.get("fair_p") or 0.5) - 0.5))
    if best is None and out_rows:
        priced = [r for r in out_rows if r.get("ask_cents") is not None]
        best = max(priced, key=lambda r: r.get("edge") or -999) if priced else out_rows[0]
    for r in out_rows:
        r["best"] = best is not None and r is best
    return {
        "ok": True, "rows": out_rows, "best": best, "player": who, "sport": sport,
        "stat": focus_stat, "source": packed.get("source"), "n": packed.get("n"),
        "board": board,
    }


def _team_side(leg):
    """(side, line) for a moneyline or spread in the sim's terms, or None when the leg's team
    isn't one of the two. The sim's margin is home minus away, so home -3.5 is margin over 3.5
    and away +3.5 is margin under 3.5."""
    home, away = home_away(leg)
    who = _text(leg.get("side"), 80).lower()
    names = {"home": True, "away": False}
    if home:
        names[home.lower()] = True
    if away:
        names[away.lower()] = False
    if who not in names:
        who = _text(leg.get("selection"), 80).lower()
    if who not in names:
        return None
    is_home = names[who]
    if _text(leg.get("market"), 40) == "Moneyline":
        return ("home" if is_home else "away"), None
    pt = _num(leg.get("point") if leg.get("point") is not None else leg.get("line"))
    if pt is None:
        return None
    return ("Over", -pt) if is_home else ("Under", pt)


def _leg_for_sgp(leg):
    leg = leg if isinstance(leg, dict) else {}
    sport = sport_of(leg)
    market = _text(leg.get("market"), 40)
    teamish = market in ("Game Total", "Spread", "Moneyline", "Team Total")
    return {
        "player": None if teamish else player_of(leg),
        "market": market,
        "stat": None if teamish else stat_of(leg),
        "line": _num(leg.get("point") if leg.get("point") is not None else leg.get("line")),
        "side": _text(leg.get("side") or "Over", 16) or "Over",
        "selection": player_of(leg),
        "point": leg.get("point"),
        "sport": sport,
        "event_id": game_id_of(leg),
        "home_team": home_away(leg)[0],
        "away_team": home_away(leg)[1],
        "game": leg.get("game"),
        "team": leg.get("team"),
    }


def price_same_game(legs, rows=None, demo=False, n=None, packed=None):
    """Price one same-game group with bsim.sgp. None when trials aren't available."""
    legs = [lg for lg in (legs or []) if isinstance(lg, dict)]
    if len(legs) < 2:
        return None
    host = next((lg for lg in legs if _text(lg.get("market"), 40) not in
                 ("Game Total", "Spread", "Moneyline", "Team Total")), None)
    if host is None:
        return None     # team lines only: sim.joint prices those
    packed = packed or ensure_trials(host, rows=rows or legs, demo=demo, n=n)
    if not packed.get("ok"):
        return None
    parsed = [_leg_for_sgp(lg) for lg in legs]
    for lg, out in zip(legs, parsed):
        if out["market"] in ("Moneyline", "Spread"):
            got = _team_side(lg)
            if got is None:
                return None
            out["side"], out["line"] = got
            out["point"] = got[1]
    try:
        from bsim.sgp import price_sgp
        priced = price_sgp(packed["R"], parsed, sport=packed.get("sport") or sport_of(host),
                           leg_probs=[_shipped_prob(lg) for lg in legs])
    except Exception:
        return None
    if not isinstance(priced, dict) or priced.get("joint_prob") is None:
        return None
    joint = float(priced["joint_prob"])
    indep = float(priced.get("independent_prob") or 0.0)
    fair = _fair_cents(joint)
    return {
        "ok": True,
        "joint_prob": joint,
        "independent_prob": indep,
        "corr_multiplier": priced.get("corr_multiplier"),
        "fair_kalshi_cents": priced.get("fair_kalshi_cents") or fair,
        "max_buy_cents": max_buy_cents(joint),
        "n_trials": priced.get("n_trials"),
        "source": "full-roster trials",
        "method": "bsim",
        "legs": parsed,
    }


def looks_demo_legs(legs):
    for leg in legs or []:
        if str((leg or {}).get("event_id") or "").startswith("pm-"):
            return True
    return False


def price_parlay_groups(groups, rows=None, demo=False):
    """Price every same-game group. Returns None if any group lacks trials."""
    groups = groups or {}
    joints = {}
    details = []
    flat = []
    for legs in groups.values():
        flat.extend(legs or [])
    demo = bool(demo or looks_demo_legs(flat) or looks_demo_legs(rows))
    for event, legs in groups.items():
        if len(legs) < 2:
            continue
        priced = price_same_game(legs, rows=rows, demo=demo)
        if not priced:
            return None
        joints[event] = priced["joint_prob"]
        details.append(priced)
    if not joints:
        return None
    joint = 1.0
    indep = 1.0
    for item in details:
        joint *= item["joint_prob"]
        indep *= item["independent_prob"] if item["independent_prob"] else 1.0
    # Single-leg groups stay on the caller's independent product.
    return {
        "ok": True,
        "joints": joints,
        "joint_prob": joint,
        "independent_prob": indep,
        "corr_multiplier": (joint / indep) if indep > 1e-15 else None,
        "details": details,
        "max_buy_cents": max_buy_cents(joint),
        "fair_kalshi_cents": _fair_cents(joint),
        "method": "bsim",
        "source": "full-roster trials",
    }


def rfq_max_price(fair_p, rfq_cents=None):
    """Pay-at-most cents next to an optional Kalshi RFQ combo quote."""
    cap = max_buy_cents(fair_p)
    rfq = _num(rfq_cents)
    out = {"max_buy_cents": cap, "rfq_cents": rfq, "pay_at_most": cap, "rfq_ok": None}
    if rfq is None:
        return out
    ask, all_in = all_in_cents(rfq)
    out["rfq_all_in"] = all_in
    if cap is None or all_in is None:
        out["rfq_ok"] = False
        return out
    out["rfq_ok"] = all_in <= cap + 1e-9
    return out


def _ids_for_overrides(D, mapping):
    """Resolve names to player ids before what-if. Fixture names like P1
    must not be passed through as names: bsim.common.norm strips digits."""
    mapping = mapping or {}
    if not mapping or not isinstance(D, dict):
        return dict(mapping)
    by_id, by_name = {}, {}
    for roster in (D.get("players") or {}).values():
        for p in roster or []:
            if p.get("id") is not None:
                by_id[str(p["id"])] = p["id"]
            if p.get("n"):
                by_name[str(p["n"]).strip().lower()] = p.get("id")
    out = {}
    for key, val in mapping.items():
        if str(key) in by_id:
            out[by_id[str(key)]] = val
        elif str(key).strip().lower() in by_name:
            out[by_name[str(key).strip().lower()]] = val
        else:
            out[key] = val
    return out


def _teammates(D, g, player):
    names = []
    if not isinstance(D, dict) or not isinstance(g, dict):
        return names
    home, away = g.get("home"), g.get("away")
    team = None
    for t in (home, away):
        for p in (D.get("players") or {}).get(t) or []:
            if str(p.get("n") or "") == player or str(p.get("id") or "") == str(player):
                team = t
                break
        if team:
            break
    roster = (D.get("players") or {}).get(team) or []
    scored = []
    for p in roster:
        name = p.get("n")
        if not name or name == player:
            continue
        minutes = _num(p.get("min") if p.get("min") is not None else p.get("toi"), 0) or 0
        scored.append((minutes, name, bool(p.get("q") or p.get("out")), p.get("id")))
    scored.sort(reverse=True)
    for minutes, name, flagged, pid in scored[:6]:
        names.append({"name": name, "id": pid, "minutes": minutes, "flagged": flagged})
    return names


def _prop_fair(R, player, stat, line, side="Over"):
    try:
        from bsim.trials import aligned_stat, played_mask
        from bsim.common import over_prob
        arr = aligned_stat(R, player, stat, R.get("sport"))
        if arr is None:
            return None
        mask = played_mask(R, player)
        vals = arr[mask] if mask is not None else arr
        if line is None:
            p_over = float((vals >= 1).mean()) if len(vals) else None
        else:
            p_over = over_prob(vals, float(line))
        if p_over is None:
            return None
        side_l = str(side or "Over").lower()
        p = p_over if side_l in ("over", "yes") else 1.0 - p_over
        return {"prob": p, "fair_cents": _fair_cents(p), "max_buy_cents": max_buy_cents(p)}
    except Exception:
        return None


def whatif_compare(row, rows=None, demo=False, availability=None, minutes=None,
                   blend=None, slip_legs=None, n=None):
    """Before → after fair cents. Does not mutate D, g, or cached board dicts."""
    row = copy.deepcopy(row) if isinstance(row, dict) else {}
    packed = ensure_trials(row, rows=rows, demo=demo, n=n, blend=DEFAULT_BLEND)
    if not packed.get("ok"):
        return {"ok": False, "reason": packed.get("reason") or "What-if unavailable.",
                "source": packed.get("source")}
    D, g = packed["D"], packed["g"]
    sport = packed.get("sport") or sport_of(row)
    who = player_of(row)
    stat = stat_of(row)
    line = _num(row.get("point"))
    side = row.get("side") or "Over"
    blend = DEFAULT_BLEND if blend is None else min(1.0, max(0.0, float(blend)))
    before_fp = None
    try:
        from bsim.trials import fingerprint
        before_fp = fingerprint(D, g)
    except Exception:
        before_fp = None
    avail = _ids_for_overrides(D, availability)
    mins = {}
    if minutes is not None and who:
        mins = _ids_for_overrides(D, {who: minutes})
    try:
        from bsim.whatif import resim
        after_R = resim(sport, D, g, L=packed.get("L"), n_trials=n or packed.get("n") or UI_RUNS,
                        seed=7, minutes_overrides=mins or None,
                        availability_overrides=avail or None,
                        market_blend_weight=blend, keep_full=True)
    except Exception as exc:
        return {"ok": False, "reason": "What-if re-sim didn't finish.", "error": str(exc)[:160],
                "source": packed.get("source")}
    mutated = False
    try:
        from bsim.trials import fingerprint
        mutated = before_fp is not None and fingerprint(D, g) != before_fp
    except Exception:
        mutated = bool((after_R.get("whatif") or {}).get("mutated_input"))
    before = _prop_fair(packed["R"], who, stat, line, side)
    after = _prop_fair(after_R, who, stat, line, side)
    mates = []
    for mate in _teammates(D, g, who)[:4]:
        b = _prop_fair(packed["R"], mate["name"], stat, line, "Over")
        a = _prop_fair(after_R, mate["name"], stat, line, "Over")
        mates.append({"name": mate["name"], "before": b, "after": a, "flagged": mate.get("flagged")})
    slip = []
    for leg in slip_legs or []:
        if not isinstance(leg, dict):
            continue
        if game_id_of(leg) != game_id_of(row) and _text(leg.get("game")) != _text(row.get("game")):
            continue
        b = _prop_fair(packed["R"], player_of(leg), stat_of(leg), _num(leg.get("point")),
                       leg.get("side") or "Over")
        a = _prop_fair(after_R, player_of(leg), stat_of(leg), _num(leg.get("point")),
                       leg.get("side") or "Over")
        slip.append({"name": player_of(leg), "market": leg.get("market"), "before": b, "after": a})
    ask = _row_ask_cents(row)
    def edge_of(item):
        if not item or ask is None:
            return None
        _, all_in = all_in_cents(ask)
        if all_in is None or item.get("fair_cents") is None:
            return None
        return item["fair_cents"] - all_in
    return {
        "ok": True,
        "player": who,
        "stat": stat,
        "line": line,
        "blend": blend,
        "before": before,
        "after": after,
        "before_edge": edge_of(before),
        "after_edge": edge_of(after),
        "teammates": mates,
        "slip": slip,
        "roster": _teammates(D, g, who),
        "mutated_input": mutated,
        "source": packed.get("source"),
        "minutes": minutes,
        "availability": avail,
    }


_BOX_STAT = {
    "NBA": {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m", "3PT": "fg3m",
            "STL": "stl", "BLK": "blk", "TO": "tov", "MIN": "min", "PF": "pf"},
    "NHL": {"S": "hsog", "SOG": "hsog", "G": "hg", "A": "ha", "P": "hpts",
            "PTS": "hpts", "HIT": "hhit", "BLK": "hblk", "TOI": "toi", "SV": "hsv"},
    "NFL": {"YDS": "pyds", "C/ATT": "cmp", "CAR": "car", "REC": "rec", "TD": "td"},
}


def live_state_from_box(sport, box, raw=None):
    """Map ESPN parse_box / summary JSON onto bsim.live.resim state."""
    sport = str(sport or "").upper()
    box = box if isinstance(box, dict) else {}
    home = box.get("home") if isinstance(box.get("home"), dict) else {}
    away = box.get("away") if isinstance(box.get("away"), dict) else {}
    state = {
        "home_score": _num(home.get("score"), 0) or 0,
        "away_score": _num(away.get("score"), 0) or 0,
        "period": box.get("period") or 1,
        "clock": box.get("clock") or "",
        "players": [],
        "fouls": {},
        "outs": [],
    }
    aliases = _BOX_STAT.get(sport) or {}
    for team in box.get("teams") or []:
        for grp in (team or {}).get("groups") or []:
            cols = [str(c).upper() for c in (grp.get("columns") or [])]
            for raw_row in grp.get("rows") or []:
                if not raw_row:
                    continue
                name = str(raw_row[0]).rsplit(" ", 1)[0] if raw_row else ""
                # Keep the full label if stripping a position token emptied it.
                label = str(raw_row[0] or "")
                who = label
                parts = label.split()
                if len(parts) >= 2 and len(parts[-1]) <= 3 and parts[-1].isalpha() and parts[-1].isupper():
                    who = " ".join(parts[:-1])
                rec = {"n": who or name, "name": who or name}
                dnp = any(str(x).upper() in ("DNP", "OUT") for x in raw_row[1:3])
                if dnp:
                    state["outs"].append(who or name)
                    rec["out"] = True
                for i, col in enumerate(cols[1:], start=1):
                    if i >= len(raw_row):
                        break
                    key = aliases.get(col)
                    val = _num(str(raw_row[i]).split("-")[0] if col == "C/ATT" else raw_row[i])
                    if key and val is not None:
                        rec[key] = val
                    if col in ("PF", "F") and val is not None:
                        rec["pf"] = val
                        state["fouls"][who or name] = val
                state["players"].append(rec)
    if raw and not state["players"]:
        try:
            import live_scores
            packed = live_scores.box_dict(raw)
            for key, stats in (packed or {}).items():
                rec = {"n": key, "name": key}
                if isinstance(stats, dict):
                    rec.update(stats)
                    if stats.get("__dnp") == "1":
                        state["outs"].append(key)
                state["players"].append(rec)
        except Exception:
            pass
    return state


def demo_live_box(sport="NBA"):
    """In-progress sample box so demo Live can render without ESPN."""
    sport = str(sport or "NBA").upper()
    if sport == "NHL":
        return {
            "state": "in", "period": 2, "clock": "8:12", "short": "2nd 8:12",
            "home": {"name": "Edmonton Oilers", "abbr": "EDM", "score": "2"},
            "away": {"name": "Calgary Flames", "abbr": "CGY", "score": "1"},
            "teams": [{
                "abbr": "EDM",
                "groups": [{
                    "title": "Skaters",
                    "columns": ["Player", "G", "A", "P", "S", "TOI"],
                    "rows": [["Connor McDavid C", "1", "1", "2", "4", "12:04"],
                             ["Leon Draisaitl C", "0", "1", "1", "3", "11:40"]],
                }],
            }, {
                "abbr": "CGY",
                "groups": [{
                    "title": "Skaters",
                    "columns": ["Player", "G", "A", "P", "S", "TOI"],
                    "rows": [["Nazem Kadri C", "1", "0", "1", "2", "10:11"]],
                }],
            }],
        }
    return {
        "state": "in", "period": 3, "clock": "6:12", "short": "Q3 6:12",
        "home": {"name": "Boston Celtics", "abbr": "BOS", "score": "78"},
        "away": {"name": "New York Knicks", "abbr": "NYK", "score": "71"},
        "teams": [{
            "abbr": "BOS",
            "groups": [{
                "title": "Players",
                "columns": ["Player", "MIN", "PTS", "REB", "AST", "PF"],
                "rows": [
                    ["Jayson Tatum F", "24", "18", "6", "3", "2"],
                    ["Jaylen Brown G", "22", "14", "4", "2", "5"],
                    ["Derrick White G", "18", "8", "2", "4", "1"],
                ],
            }],
        }, {
            "abbr": "NYK",
            "groups": [{
                "title": "Players",
                "columns": ["Player", "MIN", "PTS", "REB", "AST", "PF"],
                "rows": [["Jalen Brunson G", "23", "16", "2", "5", "3"]],
            }],
        }],
    }


def sell_vs_hold(bid_cents, fair_p, rate=0.07):
    """Current bid minus selling fee vs live simulated fair value."""
    bid = _num(bid_cents)
    fair = _num(fair_p)
    if bid is None or fair is None:
        return None
    price = bid / 100.0 if bid > 1 else bid
    bid_c = bid if bid > 1 else bid * 100.0
    if not 0 < price < 1 or not 0 <= fair <= 1:
        return None
    try:
        import pricing
        fee = pricing.kalshi_fee(price, 1.0, rate)
    except Exception:
        raw = rate * price * (1.0 - price)
        fee = math.ceil(raw * 100 - 1e-9) / 100.0
    if fee != fee:
        return None
    sell_net = bid_c - fee * 100.0
    fair_c = fair * 100.0
    hold_edge = fair_c - sell_net
    action = "HOLD" if fair_c + 1e-9 >= sell_net else "SELL"
    return {
        "bid_cents": bid_c,
        "sell_fee_cents": fee * 100.0,
        "sell_net_cents": sell_net,
        "fair_cents": fair_c,
        "hold_edge": hold_edge,
        "action": action,
    }


def live_resim_board(sport, box, raw=None, rows=None, demo=False, n=None, D=None, g=None):
    """Live remaining-game re-sim. Uses game_for, not slate, so in-progress games resolve."""
    sport = str(sport or "").upper()
    box = box if isinstance(box, dict) else {}
    if str(box.get("state") or "") != "in":
        return {"ok": False, "reason": "Live re-sim starts once the game is in progress.",
                "experimental": True}
    home = ((box.get("home") or {}).get("name")
            or (box.get("home") or {}).get("abbr") or "")
    away = ((box.get("away") or {}).get("name")
            or (box.get("away") or {}).get("abbr") or "")
    host = {
        "sport": sport, "home_team": home, "away_team": away,
        "event_id": box.get("id") or f"live-{_abbr(away)}-{_abbr(home)}",
        "game": f"{away} @ {home}",
        "selection": player_of((rows or [{}])[0]) if rows else "",
    }
    if rows:
        host.update({k: rows[0].get(k) for k in ("selection", "player/team", "market", "point", "side")
                     if rows[0].get(k) is not None})
    D2, g2, L, source = resolve_context(host, rows=rows, demo=demo or not home, D=D, g=g)
    if D2 is None or g2 is None:
        # slate() hides started games; game_for still finds them on a loaded D.
        if D is None and sport in ("NBA", "NHL", "NFL"):
            real = _load_real(sport)
            if real is not None:
                try:
                    from bsim import engine
                    g2 = engine.game_for(real, sport, home, away)
                    D2 = real if isinstance(g2, dict) else None
                    source = "live"
                except Exception:
                    D2, g2 = None, None
        if (D2 is None or g2 is None) and demo:
            D2, g2, L = demo_context(sport, rows, focus=host)
            source = "demo"
    if D2 is None or g2 is None:
        return {"ok": False, "reason": "Couldn't match this live game to a sim roster.",
                "experimental": True, "source": source}
    state = live_state_from_box(sport, box, raw)
    try:
        from bsim.live import resim, price_prop
        R = resim(sport, D2, g2, state, n=n or (DEMO_RUNS if source == "demo" or demo else UI_RUNS),
                  seed=11)
    except Exception as exc:
        return {"ok": False, "reason": "Live re-sim didn't finish.", "error": str(exc)[:160],
                "experimental": True, "source": source}
    props = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if sport_of(row) and sport_of(row) != sport:
            continue
        who, stat, line = player_of(row), stat_of(row), _num(row.get("point"))
        if not who or not stat:
            continue
        try:
            priced = price_prop(R, who, stat, 0.5 if line is None else line, row.get("side") or "Over")
        except Exception:
            continue
        bid = _row_bid_cents(row)
        hold = sell_vs_hold(bid, priced.get("prob")) if bid is not None else None
        props.append({
            "player": who, "market": row.get("market"), "line": line,
            "side": row.get("side") or "Over",
            "prob": priced.get("prob"),
            "fair_cents": _fair_cents(priced.get("prob")),
            "mean": priced.get("mean"),
            "sell_hold": hold,
            "experimental": True,
        })
        if len(props) >= 8:
            break
    ml = None
    try:
        from bsim.live import price_moneyline
        ml = price_moneyline(R, "home")
    except Exception:
        ml = None
    return {
        "ok": True,
        "experimental": True,
        "label": "Experimental",
        "source": source,
        "state": state,
        "props": props,
        "moneyline_home": ml,
        "note": "Live re-sim is sanity-tested, not historical halftime walk-forwarded.",
        "R_live": {"remaining_frac": (R.get("live") or {}).get("remaining_frac"),
                   "n": (R.get("live") or {}).get("n")},
    }
