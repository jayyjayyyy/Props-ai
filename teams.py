"""Team rating model — the stats model's opinion on spreads, moneylines and game totals.

Like vantic.live's "rating model with rest and lineup adjustments":
1. Rating: each team's scoring margin this season, recent games counted more, adjusted for home
   court and for how good the opponents were (average rating of the teams it played).
2. Projected margin = rating difference + home court + rest (back-to-backs) + key players out
   who have been playing (a player out all season is already in the team's results).
3. Projected total from each side's recent points for / against.
4. Chance of covering / winning / going over from a normal curve around the projection, with the
   usual spread of results for that sport.

Returns the same shape as model.evaluate() so the gates, cards and the Vantic read can use it.
"""
import math
from concurrent.futures import ThreadPoolExecutor

import core
from core import ESPN, cache, get

# per sport: home edge (pts), margin SD, total SD, recency half-life (games), back-to-back cost
SPORT = {
    "NBA":   {"hca": 2.3, "sd": 12.5, "tsd": 19.0, "half": 20, "b2b": 1.5},
    "NCAAB": {"hca": 3.0, "sd": 11.0, "tsd": 17.0, "half": 15, "b2b": 1.0},
    "NFL":   {"hca": 1.5, "sd": 13.5, "tsd": 13.5, "half": 6,  "b2b": 0.0},
    "NCAAF": {"hca": 2.5, "sd": 16.0, "tsd": 16.0, "half": 5,  "b2b": 0.0},
    "NHL":   {"hca": 0.2, "sd": 2.4,  "tsd": 2.3,  "half": 25, "b2b": 0.25},
    "MLB":   {"hca": 0.15, "sd": 4.2, "tsd": 4.4,  "half": 20, "b2b": 0.0},
}
MIN_GAMES = 5


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


@cache(10800)
def season(espn_path, team_id):
    """Every finished game this season, newest first: home?, points for / against, opponent id."""
    try:
        data, _ = get(f"{ESPN}/{espn_path}/teams/{team_id}/schedule")
    except Exception:
        return []
    out = []
    for e in data.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        if not comp.get("status", {}).get("type", {}).get("completed"):
            continue
        cs = comp.get("competitors", [])
        me = next((c for c in cs if str(c.get("team", {}).get("id")) == str(team_id)), None)
        opp = next((c for c in cs if c is not me), None)
        if not me or not opp:
            continue
        sc = lambda c: float((c.get("score") or {}).get("value", 0) if isinstance(c.get("score"), dict)
                             else c.get("score") or 0)
        out.append({"id": e.get("id"), "date": e.get("date", ""), "home": me.get("homeAway") == "home",
                    "neutral": bool(comp.get("neutralSite")), "opp_id": str(opp.get("team", {}).get("id", "")),
                    "for": sc(me), "against": sc(opp)})
    out.sort(key=lambda g: g["date"], reverse=True)
    return out


def weights(n, half):
    return [0.5 ** (i / half) for i in range(n)]


def raw(games, cfg):
    """Recency-weighted margin with home court taken out, plus points for / against."""
    if not games:
        return None
    w = weights(len(games), cfg["half"])
    hca = lambda g: 0 if g["neutral"] else (cfg["hca"] if g["home"] else -cfg["hca"])
    sw = sum(w)
    return {"margin": sum(wi * (g["for"] - g["against"] - hca(g)) for wi, g in zip(w, games)) / sw,
            "pf": sum(wi * g["for"] for wi, g in zip(w, games)) / sw,
            "pa": sum(wi * g["against"] for wi, g in zip(w, games)) / sw, "n": len(games)}


@cache(10800)
def rating(sport, team_id):
    """Margin adjusted for schedule strength: own margin + average raw margin of opponents."""
    cfg, espn = SPORT[sport], core.SPORTS[sport][1]
    games = season(espn, team_id)
    me = raw(games, cfg)
    if not me or me["n"] < MIN_GAMES:
        return None
    opps = list(dict.fromkeys(g["opp_id"] for g in games if g["opp_id"]))
    with ThreadPoolExecutor(8) as ex:
        opp_raw = dict(zip(opps, ex.map(lambda o: raw(season(espn, o), cfg), opps)))
    w = weights(len(games), cfg["half"])
    sos_vals = [(wi, opp_raw[g["opp_id"]]["margin"]) for wi, g in zip(w, games) if opp_raw.get(g["opp_id"])]
    sos = sum(a * b for a, b in sos_vals) / sum(a for a, _ in sos_vals) if sos_vals else 0.0
    # Regress to average: a few games are noisy. Effective games from the recency weights.
    n_eff = sum(w) ** 2 / sum(x * x for x in w)
    k = cfg.get("regress", 8)
    shrink = n_eff / (n_eff + k)
    return {**me, "sos": sos, "rating": (me["margin"] + sos) * shrink, "shrink": shrink,
            "last": games[0]["date"] if games else ""}


def lineup_cost(sport, out_players):
    """Points a team loses for players out tonight who HAVE been playing.
    out_players: [{"name", "pos", "min", "recent_share"}], recent_share = share of the team's
    last 10 games he played (0-1). Players out all season cost nothing (already in the results)."""
    cost, notes = 0.0, []
    for p in out_players:
        share = p.get("recent_share") or 0
        if share < 0.6:
            continue
        v = 0.0
        if sport in ("NBA", "NCAAB") and p.get("min"):
            v = max(0.0, p["min"] - 12) * 0.15            # 36 mpg ≈ 3.6 pts, 20 mpg ≈ 1.2
        elif sport in ("NFL", "NCAAF") and (p.get("pos") or "").upper() == "QB":
            v = 4.0
        elif sport == "NHL" and p.get("min") and p["min"] >= 18:   # top-pair D / top-six F by ice time
            v = 0.12
        if v:
            cost += v * share
            notes.append(f"{p['name']} out (−{v * share:.1f})")
    return cost, notes


def evaluate(sport, market, side, point, *, home_id, away_id, side_is_home=None, b2b_home=False,
             b2b_away=False, out_home=(), out_away=(), neutral=False):
    """Chance for one team bet. market: Moneyline / Spread / Game Total. Returns model-shaped dict."""
    if sport not in SPORT:
        return None
    cfg = SPORT[sport]
    h, a = rating(sport, home_id), rating(sport, away_id)
    if not h or not a:
        return None
    hca = 0 if neutral else cfg["hca"]
    rest = (cfg["b2b"] if b2b_away else 0) - (cfg["b2b"] if b2b_home else 0)
    lh, nh = lineup_cost(sport, out_home)
    la, na = lineup_cost(sport, out_away)
    margin = h["rating"] - a["rating"] + hca + rest - lh + la          # home team's projected margin
    checks = [
        {"key": "rating", "label": "Team ratings", "prob": None, "n": min(h["n"], a["n"]),
         "detail": f"Home {h['rating']:+.1f} (margin {h['margin']:+.1f}, schedule {h['sos']:+.1f}) vs "
                   f"away {a['rating']:+.1f} (margin {a['margin']:+.1f}, schedule {a['sos']:+.1f})"},
        {"key": "hca", "label": "Home court", "prob": None, "n": 0,
         "detail": "Neutral site" if neutral else f"+{hca:g} for the home team"},
    ]
    notes = []
    if rest:
        checks.append({"key": "rest", "label": "Rest", "prob": None, "n": 0,
                       "detail": f"{'Away' if b2b_away else 'Home'} team on a back-to-back"
                                 + (" (both are)" if b2b_home and b2b_away else "") + f" ({rest:+.1f} home)"})
    if nh or na:
        checks.append({"key": "lineup", "label": "Players out", "prob": None, "n": 0,
                       "detail": "; ".join([f"Home: {x}" for x in nh] + [f"Away: {x}" for x in na])})
    if market == "Game Total":
        hp, ap = (h["pf"] + a["pa"]) / 2, (a["pf"] + h["pa"]) / 2
        proj = hp + ap - 0.5 * (lh + la)
        z = (proj - point) / cfg["tsd"]
        p = phi(z) if side == "Over" else 1 - phi(z)
        checks.append({"key": "total", "label": "Projected total", "prob": p, "n": min(h["n"], a["n"]),
                       "detail": f"{proj:.1f} vs the {point:g} line (home {hp:.1f}, away {ap:.1f})"})
    else:
        m = margin if side_is_home else -margin
        if market == "Spread":
            p = phi((m + point) / cfg["sd"])
            proj = m
            detail = f"Projects {'+' if m >= 0 else ''}{m:.1f} for this side vs {point:+g}"
        else:
            p = phi(m / cfg["sd"])
            proj = m
            detail = f"Projects {'+' if m >= 0 else ''}{m:.1f} for this side"
        checks.append({"key": "margin", "label": "Projected margin", "prob": p, "n": min(h["n"], a["n"]),
                       "detail": detail})
    p = min(max(p, 0.02), 0.98)
    n = min(h["n"], a["n"])
    conf = "High" if n >= 25 else "Medium" if n >= 10 else "Low"
    if n < 10:
        notes.append(f"Only {n} games this season — ratings are rough")
    return {"prob": round(p * 100, 1), "proj": round(proj, 1), "checks": checks, "notes": notes,
            "confidence": conf, "n": n, "line": point, "side": side, "kind": "team"}
