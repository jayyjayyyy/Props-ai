"""Team rating model — the stats model's opinion on spreads, moneylines and game totals.

Like vantic.live's "rating model with rest and lineup adjustments":
1. Rating: each team's scoring margin this season, recent games counted more, adjusted for home
   court and for how good the opponents were (average rating of the teams it played).
2. Projected margin = rating difference + home court + rest (back-to-backs) + key players out
   who have been playing (a player out all season is already in the team's results).
3. Pace: basketball possessions per game from box scores (pace x points per 100 possessions), and
   for every sport the scoring environment (how high-scoring each team's games run vs the league).
   Projected total blends both; faster games also widen the range of margins.
4. Chance of covering / winning / going over from a normal curve around the projection, with the
   usual spread of results for that sport.

Returns the same shape as model.evaluate() so the gates, cards and the Vantic read can use it.
"""
import math
from concurrent.futures import ThreadPoolExecutor

import core
from core import ESPN, cache, get

# per sport: home edge (pts), margin SD, total SD, recency half-life (games), back-to-back cost,
# and regress: how many games' worth of "an average team" a rating starts from. That is the
# game-to-game noise over the real spread between teams, squared (noise SD / talent SD) ** 2:
# a basketball or football margin says a lot about a team, a hockey or baseball one very little.
# rating() refines it from the league's own spread of results once enough teams have played.
SPORT = {
    "NBA":   {"hca": 2.3, "sd": 12.5, "tsd": 19.0, "half": 20, "b2b": 1.5, "regress": 5},
    "NCAAB": {"hca": 3.0, "sd": 11.0, "tsd": 17.0, "half": 15, "b2b": 1.0, "regress": 3},
    "NFL":   {"hca": 1.5, "sd": 13.5, "tsd": 13.5, "half": 6,  "b2b": 0.0, "regress": 5},
    "NCAAF": {"hca": 2.5, "sd": 16.0, "tsd": 16.0, "half": 5,  "b2b": 0.0, "regress": 2},
    "NHL":   {"hca": 0.2, "sd": 2.4,  "tsd": 2.3,  "half": 25, "b2b": 0.25, "regress": 20},
    "MLB":   {"hca": 0.15, "sd": 4.2, "tsd": 4.4,  "half": 20, "b2b": 0.0, "regress": 35},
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


# ---------- pace ----------
POSS_BASE = {"NBA": 99.0, "NCAAB": 68.0}  # typical possessions per game, for scaling the margin spread


def _num(v):
    try:
        return float(str(v).split("-")[-1]) if "-" in str(v) else float(v)
    except (TypeError, ValueError):
        return None


@cache(43200)
def game_poss(espn_path, event_id):
    """Possessions in one finished game (average of both teams) from the ESPN box score:
    FGA - offensive rebounds + turnovers + 0.44 x FTA."""
    try:
        data, _ = get(f"{ESPN}/{espn_path}/summary", event=event_id)
    except Exception:
        return None
    vals = []
    for team in data.get("boxscore", {}).get("teams", []):
        st_ = {s.get("name"): s.get("displayValue") for s in team.get("statistics", [])}
        fga = _num(st_.get("fieldGoalsMade-fieldGoalsAttempted"))
        fta = _num(st_.get("freeThrowsMade-freeThrowsAttempted"))
        orb = _num(st_.get("offensiveRebounds"))
        tov = _num(st_.get("totalTurnovers") or st_.get("turnovers"))
        if None in (fga, fta, orb, tov):
            continue
        vals.append(fga - orb + tov + 0.44 * fta)
    return sum(vals) / len(vals) if vals else None


@cache(10800)
def pace(sport, team_id, n=10):
    """Basketball: possessions per game and points per 100 possessions (for / against), last n games."""
    if sport not in POSS_BASE:
        return None
    espn = core.SPORTS[sport][1]
    games = season(espn, team_id)[:n]
    with ThreadPoolExecutor(8) as ex:
        poss = list(ex.map(lambda g: game_poss(espn, g["id"]), games))
    pairs = [(g, p) for g, p in zip(games, poss) if p and p > 30]
    if len(pairs) < 3:
        return None
    tp = sum(p for _, p in pairs)
    return {"pace": tp / len(pairs), "off": 100 * sum(g["for"] for g, _ in pairs) / tp,
            "def": 100 * sum(g["against"] for g, _ in pairs) / tp, "n": len(pairs)}


def weights(n, half):
    return [0.5 ** (i / half) for i in range(n)]


def raw(games, cfg):
    """Recency-weighted margin with home court taken out, plus points for / against."""
    if not games:
        return None
    w = weights(len(games), cfg["half"])
    hca = lambda g: 0 if g["neutral"] else (cfg["hca"] if g["home"] else -cfg["hca"])
    sw = sum(w)
    n_eff = sw * sw / sum(x * x for x in w)
    return {"n_eff": n_eff, "margin": sum(wi * (g["for"] - g["against"] - hca(g)) for wi, g in zip(w, games)) / sw,
            "pf": sum(wi * g["for"] for wi, g in zip(w, games)) / sw,
            "pa": sum(wi * g["against"] for wi, g in zip(w, games)) / sw, "n": len(games),
            "env": sum(wi * (g["for"] + g["against"]) for wi, g in zip(w, games)) / sw}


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
    k = league_regress(cfg, [o for o in opp_raw.values() if o])
    shrink = n_eff / (n_eff + k)
    envs = [o["env"] for o in opp_raw.values() if o]
    league_total = sum(envs) / len(envs) if envs else me["env"]
    # How sure the rating is: the noise of one game over (games played + the games of average
    # it started from). It widens the range of margins for teams with little to go on.
    se = cfg["sd"] / math.sqrt(n_eff + k)
    return {**me, "sos": sos, "rating": (me["margin"] + sos) * shrink, "shrink": shrink, "league_total": league_total,
            "last": games[0]["date"] if games else "", "se": se, "regress": k}


def league_regress(cfg, opps):
    """Games' worth of an average team, from the league's spread of results when 12+ opponents
    have 10+ games: noise SD squared over the real spread between teams (their margins' spread
    minus what the noise of their games alone would give). Else the sport's starting value.
    Kept between half and twice that value, so one odd season can't swing it far."""
    k0 = cfg.get("regress", 8)
    rows = [o for o in opps if o.get("n", 0) >= 10]
    if len(rows) < 12:
        return k0
    ms = [o["margin"] for o in rows]
    mean = sum(ms) / len(ms)
    var = sum((m - mean) ** 2 for m in ms) / (len(ms) - 1)
    noise = sum(cfg["sd"] ** 2 / o.get("n_eff", o["n"]) for o in rows) / len(rows)
    talent = var - noise
    if talent <= 0:
        return 2 * k0
    return max(0.5 * k0, min(2 * k0, cfg["sd"] ** 2 / talent))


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


# Share of a full game's scoring in each period, and how much the result swings relative to the
# whole game (a half is not exactly half as random: SD shrinks a bit less than the mean).
PERIOD_F = {"1H": 0.5, "1Q": 0.25, "1P": 1 / 3}
PERIOD_SD = {"1H": 0.66, "1Q": 0.45, "1P": 0.55}


# Football margins pile up on 3 and 7 (field goals and touchdowns), and on 10, 6, 4 and 14.
# Each is how much more often a game ends by exactly that many than a smooth curve says, from
# NFL results; college games bunch less, so they get those weights to the 0.6 power. Ties are rare
# (overtime), so a margin of 0 keeps a twentieth of its smooth weight.
KEY_NUMBERS = {
    "NFL": {0: 0.05, 3: 2.6, 7: 1.7, 10: 1.25, 6: 1.25, 4: 1.2, 14: 1.5, 1: 0.9, 2: 0.9},
    "NCAAF": {0: 0.05, **{k: v ** 0.6 for k, v in {3: 2.6, 7: 1.7, 10: 1.25, 6: 1.25, 4: 1.2, 14: 1.5}.items()}},
}


def football_margins(sport, m, sd):
    """Chance of each whole-number margin for this side: a bell curve around m, re-weighted on the
    key numbers, then re-centred so its average is still m."""
    keys = KEY_NUMBERS[sport]
    lo, hi = int(math.floor(m - 6 * sd)), int(math.ceil(m + 6 * sd))
    c = m
    for _ in range(3):
        pmf = {x: (phi((x + 0.5 - c) / sd) - phi((x - 0.5 - c) / sd)) * keys.get(abs(x), 1.0)
               for x in range(lo, hi + 1)}
        tot = sum(pmf.values())
        pmf = {x: v / tot for x, v in pmf.items()}
        c += m - sum(x * v for x, v in pmf.items())
    return pmf


def football_cover(sport, m, sd, point):
    """Chance this side covers point (0 for the moneyline), given the bet doesn't push."""
    pmf = football_margins(sport, m, sd)
    win = sum(v for x, v in pmf.items() if x + point > 0)
    push = sum(v for x, v in pmf.items() if x + point == 0)
    return win / (1 - push) if push < 1 else 0.5


def project(sport, *, home_id, away_id, b2b_home=False, b2b_away=False, out_home=(), out_away=(),
            neutral=False):
    """Full-game projection: home margin, total and their spreads. Used by the simulator too."""
    r = evaluate(sport, "Game Total", "Over", 0, home_id=home_id, away_id=away_id, side_is_home=True,
                 b2b_home=b2b_home, b2b_away=b2b_away, out_home=out_home, out_away=out_away, neutral=neutral)
    return r and r.get("game")


def evaluate(sport, market, side, point, *, home_id, away_id, side_is_home=None, b2b_home=False,
             b2b_away=False, out_home=(), out_away=(), neutral=False, period=None):
    """Chance for one team bet. market: Moneyline / Spread / Game Total / Team Total, optionally for
    a period ("1H", "1Q", "1P"). Returns model-shaped dict."""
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
    # Pace. Basketball: possessions from box scores. Every sport: scoring environment, i.e. how
    # high-scoring each team's games run vs the league (fast vs fast stacks, fast vs slow meets in between).
    L = (h["league_total"] + a["league_total"]) / 2
    env_total = h["env"] * a["env"] / L if L else (h["env"] + a["env"]) / 2
    ph, pa_ = pace(sport, home_id), pace(sport, away_id)
    game_poss_ = None
    if ph and pa_:
        game_poss_ = (ph["pace"] + pa_["pace"]) / 2
        checks.append({"key": "pace", "label": "Pace", "prob": None, "n": min(ph["n"], pa_["n"]),
                       "detail": f"Home {ph['pace']:.1f}, away {pa_['pace']:.1f} possessions a game → about "
                                 f"{game_poss_:.1f} tonight (typical {POSS_BASE[sport]:g})"})
    else:
        checks.append({"key": "pace", "label": "Scoring environment", "prob": None, "n": min(h["n"], a["n"]),
                       "detail": f"Home games average {h['env']:.1f}, away {a['env']:.1f}, league {L:.1f} "
                                 f"→ {env_total:.1f} for this matchup"})
    # Projected total (pace × efficiency where we have possessions, else points for/against)
    if game_poss_:
        hp = game_poss_ * (ph["off"] + pa_["def"]) / 200 + (0 if neutral else hca / 2)
        ap = game_poss_ * (pa_["off"] + ph["def"]) / 200 - (0 if neutral else hca / 2)
        tot = 0.6 * (hp + ap) + 0.4 * env_total
        how = f"pace × efficiency {hp + ap:.1f}, scoring environment {env_total:.1f}"
    else:
        hp, ap = (h["pf"] + a["pa"]) / 2, (a["pf"] + h["pa"]) / 2
        tot = 0.5 * (hp + ap) + 0.5 * env_total
        how = f"points for/against {hp + ap:.1f}, scoring environment {env_total:.1f}"
    tot -= 0.5 * (lh + la) + 0.5 * cfg["b2b"] * (b2b_home + b2b_away)   # missing players, tired legs
    if game_poss_:
        widen = math.sqrt(game_poss_ / POSS_BASE[sport])  # more possessions = wider range of results
    else:
        # Every other sport: a low-scoring game has fewer scores to swing it, so a narrower range.
        widen = max(0.8, min(1.25, math.sqrt(tot / L))) if L and tot > 0 else 1
    tsd, msd = cfg["tsd"] * widen, cfg["sd"] * widen
    # The ratings are estimates too; their uncertainty adds to the range of margins.
    msd = math.sqrt(msd ** 2 + h.get("se", 0) ** 2 + a.get("se", 0) ** 2)
    game = {"margin": round(margin, 2), "total": round(tot, 2), "sd": round(msd, 2), "tsd": round(tsd, 2)}
    f, k = PERIOD_F.get(period, 1.0), PERIOD_SD.get(period, 1.0)
    pm, pt_, psd, ptsd = margin * f, tot * f, msd * k, tsd * k
    tag = f" ({period})" if period else ""
    if period:
        checks.append({"key": "period", "label": f"{period} share", "prob": None, "n": 0,
                       "detail": f"{f:.0%} of the full-game projection ({margin:+.1f} margin, {tot:.1f} total)"})
    if market == "Game Total":
        proj = pt_
        z = (proj - point) / ptsd
        p = phi(z) if side == "Over" else 1 - phi(z)
        checks.append({"key": "total", "label": "Projected total" + tag, "prob": p, "n": min(h["n"], a["n"]),
                       "detail": f"{proj:.1f} vs the {point:g} line ({how}"
                                 + (f", × {f:.2f} for the {period}" if period else "") + ")"})
    elif market == "Team Total":
        m = pm if side_is_home else -pm
        proj = (pt_ + m) / 2
        sd_t = math.sqrt(ptsd ** 2 + psd ** 2) / 2
        z = (proj - point) / sd_t
        p = phi(z) if side == "Over" else 1 - phi(z)
        checks.append({"key": "total", "label": "Projected team points" + tag, "prob": p,
                       "n": min(h["n"], a["n"]),
                       "detail": f"{proj:.1f} vs the {point:g} line: half of the {pt_:.1f} total "
                                 f"{'plus' if m >= 0 else 'minus'} half the {abs(m):.1f} margin"})
    else:
        m = pm if side_is_home else -pm
        football = sport in KEY_NUMBERS and not period
        if market == "Spread":
            p = football_cover(sport, m, psd, point) if football else phi((m + point) / psd)
            detail = f"Projects {'+' if m >= 0 else ''}{m:.1f} for this side vs {point:+g}"
        else:
            p = football_cover(sport, m, psd, 0.0) if football else phi(m / psd)
            detail = f"Projects {'+' if m >= 0 else ''}{m:.1f} for this side"
        if football and float(point or 0).is_integer() and abs(float(point or 0)) in (3, 7, 10):
            detail += f" · {abs(point):g} is a key number: games often land exactly there and push"
        proj = m
        checks.append({"key": "margin", "label": "Projected margin" + tag, "prob": p, "n": min(h["n"], a["n"]),
                       "detail": detail})
    p = min(max(p, 0.02), 0.98)
    n = min(h["n"], a["n"])
    conf = "High" if n >= 25 else "Medium" if n >= 10 else "Low"
    if n < 10:
        notes.append(f"Only {n} games this season — ratings are rough")
    return {"prob": round(p * 100, 1), "proj": round(proj, 1), "checks": checks, "notes": notes,
            "confidence": conf, "n": n, "line": point, "side": side, "kind": "team", "game": game}
