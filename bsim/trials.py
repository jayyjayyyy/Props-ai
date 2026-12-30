"""Aligned full-roster trial arrays for SGP, ladders, and what-if re-sims.

The sport simulators normally drop the nights a part-time player sat, so a
prop is priced on the games he played. Same-game joints need every player
on the same run index, so callers pass keep_full=True (see engine.run) and
this module reads those length-N arrays. Cached game contexts are never
mutated: clone_D copies player dicts before any override.
"""
import copy

import numpy as np

from .common import norm, over_prob, game_seed

SPORTS = ("NBA", "NHL", "NFL", "MLB")

# Board / book names -> sim stat keys.
STAT_ALIASES = {
    "NBA": {
        "pts": "pts", "points": "pts", "reb": "reb", "rebounds": "reb",
        "ast": "ast", "assists": "ast", "fg3m": "fg3m", "3pm": "fg3m",
        "threes": "fg3m", "stl": "stl", "steals": "stl", "blk": "blk",
        "blocks": "blk", "tov": "tov", "turnovers": "tov",
        "pra": "pts+reb+ast", "pts+reb+ast": "pts+reb+ast",
        "pts+reb": "pts+reb", "pts+ast": "pts+ast", "reb+ast": "reb+ast",
        "min": "min", "minutes": "min",
    },
    "NHL": {
        "hsog": "hsog", "sog": "hsog", "shots": "hsog", "shots on goal": "hsog",
        "hpts": "hpts", "points": "hpts", "hg": "hg", "goals": "hg",
        "ha": "ha", "assists": "ha", "hblk": "hblk", "blocks": "hblk",
        "hhit": "hhit", "hits": "hhit", "toi": "toi", "hsv": "hsv", "saves": "hsv",
    },
    "NFL": {
        "pyds": "pyds", "pass yds": "pyds", "pass yards": "pyds",
        "ptd": "ptd", "pass tds": "ptd", "ryds": "ryds", "rush yds": "ryds",
        "rush yards": "ryds", "rec": "rec", "receptions": "rec",
        "recyds": "recyds", "rec yds": "recyds", "receiving yards": "recyds",
        "td": "td", "anytime td": "td", "car": "car", "cmp": "cmp",
        "ryds+recyds": "ryds+recyds",
    },
    "MLB": {
        "h": "H", "hits": "H", "tb": "TB", "total bases": "TB",
        "hr": "HR", "home runs": "HR", "r": "R", "runs": "R",
        "rbi": "RBI", "bb": "BB", "k": "K", "strikeouts": "K",
        "hrr": "HRR", "pa": "PA",
    },
}

TEAM_LEGS = {
    "game total": "total", "total": "total", "over/under": "total",
    "spread": "margin", "margin": "margin",
    "moneyline": "ml", "ml": "ml",
}


def clone_D(D):
    """Copy a loaded sim context so overrides cannot leak into the cache."""
    if D is None:
        return None
    out = dict(D)
    players = D.get("players")
    if isinstance(players, dict):
        out["players"] = {t: [dict(p) for p in (roster or [])] for t, roster in players.items()}
    for key in ("teams", "goalies", "bat", "pit", "pen"):
        src = D.get(key)
        if isinstance(src, dict):
            copied = {}
            for k, v in src.items():
                if isinstance(v, dict):
                    copied[k] = dict(v)
                elif isinstance(v, list):
                    copied[k] = [dict(x) if isinstance(x, dict) else x for x in v]
                else:
                    copied[k] = v
            out[key] = copied
    if isinstance(D.get("lg"), dict):
        out["lg"] = dict(D["lg"])
    return out


def clone_game(g):
    if not g:
        return {}
    g2 = dict(g)
    if isinstance(g.get("lineups"), dict):
        g2["lineups"] = {t: list(ids) for t, ids in g["lineups"].items()}
    if isinstance(g.get("sp"), dict):
        g2["sp"] = dict(g["sp"])
    if isinstance(g.get("goalie_ids"), dict):
        g2["goalie_ids"] = dict(g["goalie_ids"])
    return g2


def sport_of(R, sport=None):
    if sport:
        return str(sport).upper()
    if R and R.get("sport"):
        return str(R["sport"]).upper()
    sides = (R or {}).get("sides") or []
    if sides and sides[0].get("stats"):
        st = sides[0]["stats"][0]
        if "pts" in st:
            return "NBA"
        if "hsog" in st or "hpts" in st:
            return "NHL"
        if "pyds" in st or "recyds" in st:
            return "NFL"
        if "TB" in st or "H" in st:
            return "MLB"
    return None


def n_runs(R):
    if R is None:
        return 0
    if R.get("N"):
        return int(R["N"])
    tot = R.get("total")
    return int(len(tot)) if tot is not None else 0


def _act(side):
    if "act" in side:
        return side["act"]
    c = side.get("c") or {}
    return c.get("active") or []


def iter_players(R):
    """Yield (side_index, team, player_dict, stats_dict, played_mask_or_None)."""
    N = n_runs(R)
    for i, s in enumerate(R.get("sides") or []):
        act = _act(s)
        team = s.get("t") or (s.get("c") or {}).get("team")
        played = s.get("played") or [None] * len(act)
        for j, p in enumerate(act):
            st = s["stats"][j] if j < len(s.get("stats") or []) else {}
            mask = played[j] if j < len(played) else None
            yield i, team, p, st, mask
        if s.get("gStats") and s.get("goalie"):
            gmask = s.get("goalie_played")
            yield i, team, {**s["goalie"], "pos": s["goalie"].get("pos") or "G", "goalie": True}, s["gStats"], gmask
        _ = N


def find_player(R, key):
    """Match a player by id or name. Returns the iter_players tuple or None."""
    if key is None:
        return None
    want_id = str(key)
    id_hits = [row for row in iter_players(R) if str(row[2].get("id")) == want_id]
    if id_hits:
        return id_hits[0]
    want_n = norm(key)
    if not want_n:
        return None
    name_hits = [row for row in iter_players(R) if norm(row[2].get("n") or "") == want_n]
    return name_hits[0] if name_hits else None


def _combo(st, key):
    if "+" not in key:
        arr = st.get(key)
        return None if arr is None else np.asarray(arr)
    parts = [st.get(x) for x in key.split("+")]
    if any(a is None for a in parts):
        return None
    out = np.zeros(len(parts[0]), dtype=float)
    for a in parts:
        out = out + np.asarray(a, dtype=float)
    return out


def aligned_stat(R, player_key, stat, sport=None):
    """Length-N trial array for one player stat, or None if missing / unaligned."""
    sport = sport_of(R, sport)
    key = STAT_ALIASES.get(sport, {}).get(str(stat).lower(), stat)
    row = find_player(R, player_key)
    if row is None:
        return None
    arr = _combo(row[3], key)
    if arr is None:
        return None
    N = n_runs(R)
    if N and len(arr) != N:
        raise ValueError(
            "trial arrays are not aligned (a part-time player was masked). "
            "Re-run the game with keep_full=True.")
    return np.asarray(arr, dtype=float)


def played_mask(R, player_key):
    """Boolean length-N mask: True on runs the player took part in."""
    N = n_runs(R)
    row = find_player(R, player_key)
    if row is None:
        return np.ones(N, dtype=bool)
    mask = row[4]
    if mask is None:
        return np.ones(N, dtype=bool)
    m = np.asarray(mask, dtype=bool)
    if len(m) != N:
        return np.ones(N, dtype=bool)
    return m


def resolve_stat_key(sport, stat):
    if stat is None:
        return None
    s = str(stat).strip()
    aliases = STAT_ALIASES.get(str(sport).upper(), {})
    return aliases.get(s.lower(), s)


def team_array(R, market):
    name = str(market or "").strip().lower()
    kind = TEAM_LEGS.get(name)
    if kind == "total":
        return np.asarray(R["total"], dtype=float), "total"
    if kind == "margin":
        return np.asarray(R["margin"], dtype=float), "margin"
    if kind == "ml":
        # Home win = 1. Legs should use side Home/Away rather than a numeric line.
        return np.asarray(R["margin"], dtype=float), "ml"
    return None, None


def parse_leg(leg, sport):
    """Normalise a leg dict.

    Player leg: {player|player_id|name, stat|market, line|point, side}
    Team leg:   {market: Game Total|Spread|Moneyline, line, side}
    Milestone:  {player, stat, at_least: 10}  -> Over 9.5
    """
    if not isinstance(leg, dict):
        raise ValueError("each SGP leg must be a dict")
    market = leg.get("market") or leg.get("stat") or ""
    side = str(leg.get("side") or "Over")
    line = leg.get("line", leg.get("point"))
    if leg.get("at_least") is not None:
        line = float(leg["at_least"]) - 0.5
        side = "Over"
    player = leg.get("player", leg.get("player_id", leg.get("name", leg.get("selection"))))
    teamish = str(market).strip().lower() in TEAM_LEGS or leg.get("team_leg")
    return {
        "player": None if teamish else player,
        "market": market,
        "stat": None if teamish else resolve_stat_key(sport, leg.get("stat") or market),
        "line": None if line is None else float(line),
        "side": side,
        "team_leg": bool(teamish),
        "label": leg.get("label") or _leg_label(player, market, line, side),
    }


def _leg_label(player, market, line, side):
    bits = [str(x) for x in (player, market, side, line) if x is not None and x != ""]
    return " ".join(bits)


def leg_values(R, leg, sport=None):
    """(values, eligible_mask) for one parsed leg."""
    sport = sport_of(R, sport)
    N = n_runs(R)
    if leg.get("team_leg"):
        arr, kind = team_array(R, leg["market"])
        if arr is None:
            raise ValueError(f"unknown team market {leg['market']!r}")
        return arr, np.ones(N, dtype=bool), kind
    arr = aligned_stat(R, leg["player"], leg["stat"], sport)
    if arr is None:
        raise ValueError(f"no trial array for {leg['player']!r} {leg['stat']!r}")
    return arr, played_mask(R, leg["player"]), "player"


def hit_mask(values, eligible, line, side, kind="player"):
    """Boolean hits. Whole-number pushes are misses for a joint (books void the ticket
    only when a single is pushed; an SGP with a push is typically a loss of that leg).
    Eligible False (DNP) is not a hit."""
    side_l = str(side or "Over").strip().lower()
    v = np.asarray(values, dtype=float)
    ok = np.asarray(eligible, dtype=bool)
    if kind == "ml":
        if side_l in ("home", "h", "1"):
            hit = v > 0
        else:
            hit = v < 0
        return ok & hit
    if line is None:
        # Anytime / Yes: at least 1 of the counting stat (TD, goal, ...)
        hit = v >= 1 if side_l in ("over", "yes", "y") else v < 1
        return ok & hit
    if side_l in ("under", "u", "no", "n"):
        hit = v < float(line)
    else:
        hit = v > float(line)
    return ok & hit


def hit_mask_at(values, eligible, line, side, kind, p, key=""):
    """Hits for a leg held to chance `p` (0-1) among eligible trials.

    The best-scoring share p of runs hit, so the leg keeps its shipped chance and only how it
    moves with the other legs comes from the sim. Ties are broken by a draw fixed by `key`, so the
    order legs are listed in can't change the price."""
    v = np.asarray(values, dtype=float)
    ok = np.asarray(eligible, dtype=bool)
    s = str(side or "Over").strip().lower()
    down = s not in ("home", "h", "1") if kind == "ml" else s in ("under", "u", "no", "n")
    score = np.where(np.isfinite(v), -v if down else v, -np.inf)[ok]
    rng = np.random.default_rng(game_seed("leg", key))
    order = np.lexsort((rng.random(len(score)), score))
    top = order[len(score) - int(round(float(p) * len(score))):]
    hit = np.zeros(len(v), dtype=bool)
    hit[np.flatnonzero(ok)[top]] = True
    return hit


def single_prob(values, eligible, line, side, kind="player"):
    """Push-aware single-leg probability on eligible trials (matches over_prob)."""
    v = np.asarray(values, dtype=float)[np.asarray(eligible, dtype=bool)]
    if not len(v):
        return 0.5
    side_l = str(side or "Over").strip().lower()
    if kind == "ml":
        if side_l in ("home", "h", "1"):
            return float(np.mean(v > 0))
        return float(np.mean(v < 0))
    if line is None:
        p = float(np.mean(v >= 1))
        return p if side_l in ("over", "yes", "y") else 1.0 - p
    p_over = over_prob(v, float(line))
    return p_over if side_l in ("over", "yes", "y") else 1.0 - p_over


def fair_odds(p):
    """Fair American, decimal, and Kalshi implied cents for a probability."""
    from .common import prob_to_am
    if p is None or not np.isfinite(p) or p <= 0 or p >= 1:
        return {"american": None, "decimal": None, "kalshi_cents": None, "prob": p}
    return {
        "american": prob_to_am(float(p)),
        "decimal": round(1.0 / float(p), 4),
        "kalshi_cents": int(round(float(p) * 100)),
        "prob": float(p),
    }


def kalshi_taker_fee(price, contracts=1.0, rate=0.07):
    """Kalshi taker fee in dollars. Matches pricing.kalshi_fee (ceil to the next cent)."""
    import math
    try:
        price = float(price)
        contracts = float(contracts)
        rate = float(rate)
    except (TypeError, ValueError):
        return float("nan")
    if not (0 < price < 1) or contracts <= 0:
        return 0.0
    if rate < 0 or rate > 1 or rate != rate:
        return float("nan")
    raw = rate * contracts * price * (1.0 - price)
    return math.ceil(raw * 100 - 1e-9) / 100.0


def kalshi_edge(fair_p, ask, contracts=1.0):
    """Edge of a fair probability vs a Kalshi yes ask after the taker fee."""
    try:
        ask = float(ask)
        fair_p = float(fair_p)
    except (TypeError, ValueError):
        return None
    fee = kalshi_taker_fee(ask, contracts)
    if fee != fee or not (0 < ask < 1):
        return None
    cost = ask + fee / max(contracts, 1.0)
    return {
        "ask": ask,
        "fee": fee,
        "cost": cost,
        "fair": fair_p,
        "edge": fair_p - cost,
        "beats_ask": fair_p > cost,
    }


def book_edge(fair_p, american):
    from .common import am_to_prob
    imp = am_to_prob(american)
    if imp is None or fair_p is None:
        return None
    return {"american": american, "implied": imp, "fair": float(fair_p), "edge": float(fair_p) - imp}


def blend_prob(model_p, market_p, weight=0.80):
    """Model-vs-market blend. weight is the market share (validated prior 0.80)."""
    w = 0.80 if weight is None else float(weight)
    w = min(1.0, max(0.0, w))
    if market_p is None:
        return float(model_p)
    if model_p is None:
        return float(market_p)
    return (1.0 - w) * float(model_p) + w * float(market_p)


def fingerprint(D, g=None):
    """Cheap identity of a context, used to assert what-if did not mutate it."""
    players = []
    for t, roster in sorted((D.get("players") or {}).items()):
        for p in roster:
            players.append((t, p.get("id"), p.get("n"), p.get("min"), p.get("toi"),
                            p.get("out"), p.get("q"), p.get("pp")))
    bats = None
    if g and isinstance(g.get("lineups"), dict):
        bats = {t: list(ids) for t, ids in g["lineups"].items()}
    return (tuple(players), bats, copy.copy(g.get("home") if g else None))
