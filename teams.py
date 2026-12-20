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
from bsim import periods
from core import ESPN, cache, get


def get_obj(url, **params):
    """This module's get() for ESPN feeds that answer with a JSON object; any other reply is
    raised so the caller's except path handles it (see core.get_obj). Uses this module's get,
    so a test that replaces it still applies."""
    data, remaining = get(url, **params)
    if not isinstance(data, dict):
        raise ValueError(f"unexpected reply ({type(data).__name__})")
    return data, remaining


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
# History-fitted hca / sd / tsd / half-life / total level per league (game_cal.py):
# the shipped three-season walk-forward fit at import, refreshed weekly from
# the warehouse by core.learn via game_cal.maybe_refit. See SIM_REVIEW.md.
try:
    import game_cal as _game_cal
    for _lg, _spec in _game_cal.fit_defaults().items():
        if _lg in SPORT:
            SPORT[_lg].update({k: _spec[k] for k in ("hca", "sd", "tsd", "half", "total_bias")
                               if _spec.get(k) is not None})
        if isinstance(_spec.get("team_priors"), dict):
            _game_cal.TEAM_PRIORS[_lg] = dict(_spec["team_priors"])
except Exception:
    pass


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


@cache(10800, max_entries=64, max_bytes=4*1024*1024)
def season(espn_path, team_id):
    """Every finished game this season, newest first: home?, points for / against, opponent id."""
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/teams/{team_id}/schedule")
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


@cache(43200, max_entries=256, max_bytes=2*1024*1024)
def game_poss(espn_path, event_id):
    """Possessions in one finished game (average of both teams) from the ESPN box score:
    FGA - offensive rebounds + turnovers + 0.44 x FTA."""
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/summary", event=event_id)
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


@cache(10800, max_entries=64, max_bytes=2*1024*1024)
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


@cache(10800, max_entries=64, max_bytes=2*1024*1024)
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
    # Early in a season the rating is pulled toward last season's (carry x its
    # end rating from the warehouse, game_cal) instead of the league average.
    try:
        import game_cal
        prior = game_cal.prior_rating(sport, team_id)
    except Exception:
        prior = 0.0
    return {**me, "sos": sos, "rating": (me["margin"] + sos) * shrink + (1 - shrink) * prior,
            "shrink": shrink, "prior": prior, "league_total": league_total,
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


# Share of the missing-player cut that comes off the total (1 = all of it, the default).
OUT_TOTAL_SHARE = {"NBA": 0.0}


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


def football_cover_push(sport, m, sd, point):
    """(chance this side covers point given no push, push chance). Point 0
    is the moneyline: a tie pushes (books refund it)."""
    pmf = football_margins(sport, m, sd)
    win = sum(v for x, v in pmf.items() if x + point > 0)
    push = sum(v for x, v in pmf.items() if x + point == 0)
    return (win / (1 - push) if push < 1 else 0.5), push


def football_cover(sport, m, sd, point):
    return football_cover_push(sport, m, sd, point)[0]


# ---------- hockey and baseball: whole-number scores ----------
# Each team's score is a count. Hockey goals are close to Poisson; baseball runs swing more
# (variance mean + phi * mean^2). With these the margin SD lands on the sport's usual 2.4 / 4.2.
SCORE_PHI = {"NHL": 0.02, "MLB": 0.25}
# A tie after regulation (or nine innings) ends with one more goal or run for the winner,
# and books count it: the overtime goal, the shootout winner, the extra-inning run.
COUNT_SPORTS = set(SCORE_PHI)


def _nb_pmf(mu, phi, kmax):
    mu = max(mu, 0.05)
    if phi <= 1e-9:
        p = [math.exp(-mu)]
        for k in range(1, kmax + 1):
            p.append(p[-1] * mu / k)
    else:
        r = 1 / phi
        q = mu / (r + mu)
        p = [(1 - q) ** r]
        for k in range(1, kmax + 1):
            p.append(p[-1] * (k - 1 + r) / k * q)
    tot = sum(p)
    return [x / tot for x in p]


NHL_SHOOTOUT_SHARE = 0.39  # share of tied NHL games decided in shootout (~9% of all games / 23% tied)


def score_grid(sport, mu_home, mu_away, rating_sd=0.0, counting=False):
    """{(home, away): chance} for final scores, ties settled by one more goal / run.

    counting=True leaves the NHL shootout winner's goal out (regulation + overtime only). Every
    full-game market settles on the final score with that goal in it, so pricing uses False.
    """
    first = _grid(sport, mu_home, mu_away, rating_sd, counting=counting)
    extra = sum((h + a) * v for (h, a), v in first.items()) - (mu_home + mu_away)
    f = max(0.5, (mu_home + mu_away - extra) / (mu_home + mu_away)) if mu_home + mu_away > 0 else 1.0
    return _grid(sport, mu_home * f, mu_away * f, rating_sd, counting=counting)


def _grid(sport, mu_home, mu_away, rating_sd, counting=False):
    phi_ = SCORE_PHI[sport]
    kmax = 20 if sport == "NHL" else 30
    nodes = [(0.0, 1.0)] if rating_sd <= 1e-6 else [(-1.2247, 1 / 6), (0.0, 2 / 3), (1.2247, 1 / 6)]
    grid = {}
    for z_, w_ in nodes:
        d = z_ * rating_sd / 2
        mh, ma = max(mu_home + d, 0.1), max(mu_away - d, 0.1)
        ph, pa = _nb_pmf(mh, phi_, kmax), _nb_pmf(ma, phi_, kmax)
        share = mh / (mh + ma)
        for i, x in enumerate(ph):
            for j, y in enumerate(pa):
                v = w_ * x * y
                if v < 1e-9:
                    continue
                if i == j:
                    if sport == "NHL" and counting:
                        # OT goal counts; shootout goal does not, leaving a
                        # counting tie (spread/total can push on it).
                        ot = 1.0 - NHL_SHOOTOUT_SHARE
                        grid[(i + 1, j)] = grid.get((i + 1, j), 0) + v * share * ot
                        grid[(i, j + 1)] = grid.get((i, j + 1), 0) + v * (1 - share) * ot
                        grid[(i, j)] = grid.get((i, j), 0) + v * NHL_SHOOTOUT_SHARE
                    else:
                        grid[(i + 1, j)] = grid.get((i + 1, j), 0) + v * share
                        grid[(i, j + 1)] = grid.get((i, j + 1), 0) + v * (1 - share)
                else:
                    grid[(i, j)] = grid.get((i, j), 0) + v
    return grid


def count_chance_push(grid, market, side_is_home, side, point):
    """(chance of the bet from the score grid given no push, push chance)."""
    win = push = 0.0
    for (h, a), v in grid.items():
        mine, theirs = (h, a) if side_is_home else (a, h)
        if market == "Game Total":
            x = h + a - point
            x = x if side == "Over" else -x
        elif market == "Team Total":
            x = mine - point if side == "Over" else point - mine
        elif market == "Spread":
            x = mine - theirs + point
        else:                                   # Moneyline
            x = mine - theirs
        if x > 0:
            win += v
        elif x == 0:
            push += v
    return (win / (1 - push) if push < 1 else 0.5), push


def count_chance(grid, market, side_is_home, side, point):
    return count_chance_push(grid, market, side_is_home, side, point)[0]


# ---------- tonight's starter: goalie (NHL) or pitcher (MLB) ----------
LG_ERA = 4.2          # MLB earned runs per 9 innings, recent seasons
ERA_PRIOR_IP = 40     # innings of league average a pitcher's ERA starts from
STARTER_SHARE = 0.6   # part of a pitcher's gap to league average that his team's runs allowed don't already hold


def _innings(v):
    """ESPN writes 5.2 for 5 and 2/3 innings."""
    try:
        whole, _, part = str(v).partition(".")
        return int(whole or 0) + (int(part[:1]) / 3 if part else 0)
    except ValueError:
        return 0.0


@cache(10800, max_entries=32, max_bytes=1024*1024)
def nhl_goalie_shift(team_name, goalie_name):
    """Extra goals the team allows tonight with this goalie in net, vs its usual mix of goalies:
    (the team's season save % - his, both pulled toward league average) x shots it allows."""
    try:
        from bsim import data as bd
        from bsim.common import norm
        D = bd.load("NHL")
    except Exception:
        return None
    ab = bd.abbr("NHL", team_name)
    lst = (D.get("goalies") or {}).get(ab) or []
    me = next((x for x in lst if norm(x.get("n", "")) == norm(goalie_name)), None)
    if not me or not lst:
        return None
    lg_sv = 1 - D["lg"].get("gk", 0.104)
    sa, sv = sum(x["sa"] for x in lst), sum(x["sv"] for x in lst)
    team_svp = (sv + 900 * lg_sv) / (sa + 900)
    shots = D["lg"]["sog"] * (D["teams"].get(ab) or {}).get("sa", 1.0)
    return {"shift": round((team_svp - me["svp"]) * shots, 3), "svp": me["svp"], "team_svp": round(team_svp, 4)}


@cache(10800, max_entries=32, max_bytes=1024*1024)
def mlb_pitcher_shift(pitcher_id):
    """Extra runs the team allows tonight with this starter, vs a league-average one, over the
    innings he usually lasts. ERA pulled toward league average by ERA_PRIOR_IP innings."""
    import model
    try:
        games = model.season_log("baseball/mlb", pitcher_id)[:15]
    except Exception:
        return None
    ip = sum(_innings(g["nums"].get("inningsPitched")) for g in games)
    er = sum(g["nums"].get("earnedRuns") or 0 for g in games)
    if not games or ip < 5:
        return None
    era = 9 * (er + LG_ERA / 9 * ERA_PRIOR_IP) / (ip + ERA_PRIOR_IP)
    per = min(7.0, ip / len(games))
    return {"shift": round(STARTER_SHARE * (era - LG_ERA) / 9 * per, 3), "era": round(era, 2),
            "ip": round(per, 1)}


def starter_shift(sport, team_name, starter):
    """{shift, detail} for tonight's probable goalie / pitcher, or None."""
    if not starter or sport not in ("NHL", "MLB"):
        return None
    if sport == "NHL":
        r = nhl_goalie_shift(team_name, starter.get("name", ""))
        if r:
            r["detail"] = (f"{starter['name']} in goal (.{round(r['svp'] * 1000)} save %, team "
                           f".{round(r['team_svp'] * 1000)}) → {r['shift']:+.2f} goals allowed")
    else:
        r = mlb_pitcher_shift(starter.get("id")) if starter.get("id") else None
        if r:
            r["detail"] = (f"{starter['name']} starting ({r['era']:.2f} ERA, about {r['ip']:g} innings) "
                           f"→ {r['shift']:+.2f} runs allowed")
    return r


# ---------- weather on totals ----------
def weather_total(sport, w):
    """Total scale and detail from tonight's forecast (outdoor games only). NFL: wind, rain and cold
    cut the passing game, which moves totals; MLB: warm air carries the ball."""
    if not w or sport not in ("NFL", "NCAAF", "MLB"):
        return None
    wind, temp = w.get("wind_mph") or 0, w.get("temp_f")
    gust = w.get("gust_mph") or w.get("gust") or wind
    eff_wind = max(wind, 0.7 * gust)
    rain_pct = float(w.get("rain_pct") or 0)
    if sport in ("NFL", "NCAAF"):
        dent = (min(0.15, 0.01 * max(0, eff_wind - 10))
                + 0.05 * min(1.0, rain_pct / 100.0)
                + (0.03 * min(1.0, max(0.0, (32 - temp) / 20.0)) if temp is not None else 0))
        scale = 1 - 0.5 * dent          # passing is about half of a total; rushing gains some back
    else:
        scale = max(0.9, min(1.1, 1 + 0.0015 * ((temp if temp is not None else 70) - 70)))
    desc = f"{temp}°F, wind {wind} mph (gusts {gust}), rain {w.get('rain_pct') or 0}%"
    if abs(scale - 1) < 0.005:
        return {"scale": 1.0, "detail": f"{desc}: no real effect on scoring"}
    return {"scale": scale, "detail": f"{desc} → {(scale - 1) * 100:+.1f}% to the total"}


def project(sport, *, home_id, away_id, b2b_home=False, b2b_away=False, out_home=(), out_away=(),
            neutral=False, ga_home=None, ga_away=None, weather=None):
    """Full-game projection: home margin, total and their spreads. Used by the simulator too."""
    r = evaluate(sport, "Game Total", "Over", 0, home_id=home_id, away_id=away_id, side_is_home=True,
                 b2b_home=b2b_home, b2b_away=b2b_away, out_home=out_home, out_away=out_away, neutral=neutral,
                 ga_home=ga_home, ga_away=ga_away, weather=weather)
    return r and r.get("game")


def evaluate(sport, market, side, point, *, home_id, away_id, side_is_home=None, b2b_home=False,
             b2b_away=False, out_home=(), out_away=(), neutral=False, period=None, ga_home=None, ga_away=None,
             weather=None):
    """Chance for one team bet. market: Moneyline / Spread / Game Total / Team Total, optionally for
    a period ("1H", "1Q", "1P"). ga_home / ga_away: starter_shift() for each side's goalie or pitcher
    tonight. weather: tonight's forecast (outdoor games). Returns model-shaped dict."""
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
    # Level correction from three seasons of the warehouse (game_cal): only
    # set when every season's walk-forward totals leaned the same way.
    bias = cfg.get("total_bias") or 0.0
    if bias:
        tot += bias
        checks.append({"key": "level", "label": "Total level", "prob": None, "n": 0,
                       "detail": f"{bias:+.2f}: the model's totals have read "
                                 f"{'high' if bias < 0 else 'low'} by that much in every season on record"})
    # Tonight's goalie or pitcher vs the team's usual: what each side allows moves the margin and total.
    sh_h = (ga_home or {}).get("shift") or 0.0
    sh_a = (ga_away or {}).get("shift") or 0.0
    if sh_h or sh_a:
        margin += sh_a - sh_h
        tot += sh_h + sh_a
        word = "goalie" if sport == "NHL" else "pitcher"
        checks.append({"key": "starter", "label": f"Starting {word}s", "prob": None, "n": 0,
                       "detail": "; ".join(f"{side}: {x['detail']}" for side, x in (("Home", ga_home), ("Away", ga_away))
                                           if x and x.get("detail"))})
    # NBA: players out move the margin, not the total. The cut above took 0.5 x their value
    # off the total, but the replacements take the shots and the opponent scores more
    # easily, and recent games already hold any absence that is not new. On the graded
    # boards of Dec 13-17 2026 (31 games) the cut averaged 1.2 points, turned a model that
    # sat 0.8 over the books' line into one 0.4 under it, and raised its miss from 10.8 to
    # 11.2 a game; in the 11 games with the biggest cuts the model was 0.8 under the line
    # and the games finished 8.5 over it. The full-roster sim found the same over two
    # seasons (bsim.nba injF 0, injM 0.5: totals 4-5 points low with the cut).
    back = 0.5 * (lh + la) * (1.0 - OUT_TOTAL_SHARE.get(sport, 1.0))
    if back:
        tot += back
    wx = weather_total(sport, weather)
    if wx:
        tot *= wx["scale"]
        checks.append({"key": "weather", "label": "Weather", "prob": None, "n": 0, "detail": wx["detail"]})
    if game_poss_:
        widen = math.sqrt(game_poss_ / POSS_BASE[sport])  # more possessions = wider range of results
    else:
        # Every other sport: a low-scoring game has fewer scores to swing it, so a narrower range.
        widen = max(0.8, min(1.25, math.sqrt(tot / L))) if L and tot > 0 else 1
    tsd, msd = cfg["tsd"] * widen, cfg["sd"] * widen
    # The ratings are estimates too; their uncertainty adds to the range of margins.
    msd = math.sqrt(msd ** 2 + h.get("se", 0) ** 2 + a.get("se", 0) ** 2)
    game = {"margin": round(margin, 2), "total": round(tot, 2), "sd": round(msd, 2), "tsd": round(tsd, 2)}
    counts = sport in COUNT_SPORTS and not period
    grid = score_grid(sport, (tot + margin) / 2, (tot - margin) / 2,
                      math.sqrt(h.get("se", 0) ** 2 + a.get("se", 0) ** 2),
                      counting=False) if counts else None   # full-game markets settle on the final score
    shp = periods.shape(sport, period) if period else {"f": 1.0, "fm": 1.0, "k": 1.0, "km": 1.0}
    f, k = shp["f"], shp["k"]
    pm, pt_, psd, ptsd = margin * shp["fm"], tot * f, msd * shp["km"], tsd * k
    tag = f" ({period})" if period else ""
    if period:
        checks.append({"key": "period", "label": f"{period} share", "prob": None, "n": 0,
                       "detail": f"{f:.0%} of the full-game total ({tot:.1f}) and {shp['fm']:.0%} of the "
                                 f"margin ({margin:+.1f})"})
    def cond_over(mu, sd, line):
        """(P(over | no push), push chance) for a whole-number line; plain
        (P(over), 0) else. A push refunds, so the shipped chance
        conditions it out -- the NHL/MLB grid and football paths already
        do -- and push_prob carries the mass EV needs."""
        if line is None or not float(line).is_integer() or not sd:
            return (1 - phi((line - mu) / sd) if sd else 0.5), 0.0
        p_over = 1 - phi((line + 0.5 - mu) / sd)
        p_under = phi((line - 0.5 - mu) / sd)
        push = max(0.0, 1.0 - p_over - p_under)
        return (p_over / (p_over + p_under) if p_over + p_under > 0 else 0.5), push
    push_prob = 0.0
    if market == "Game Total":
        proj = pt_
        if periods.is_count(sport, period):
            p_over, push_prob = periods.count_over(proj, point)
        else:
            p_over, push_prob = cond_over(proj, ptsd, point)
        p = p_over if side == "Over" else 1 - p_over
        checks.append({"key": "total", "label": "Projected total" + tag, "prob": p, "n": min(h["n"], a["n"]),
                       "detail": f"{proj:.1f} vs the {point:g} line ({how}"
                                 + (f", × {f:.2f} for the {period}" if period else "") + ")"})
    elif market == "Team Total":
        m = pm if side_is_home else -pm
        proj = (pt_ + m) / 2
        sd_t = math.sqrt(ptsd ** 2 + psd ** 2) / 2
        p_over, push_prob = cond_over(proj, sd_t, point)
        p = p_over if side == "Over" else 1 - p_over
        checks.append({"key": "total", "label": "Projected team points" + tag, "prob": p,
                       "n": min(h["n"], a["n"]),
                       "detail": f"{proj:.1f} vs the {point:g} line: half of the {pt_:.1f} total "
                                 f"{'plus' if m >= 0 else 'minus'} half the {abs(m):.1f} margin"})
    else:
        m = pm if side_is_home else -pm
        football = sport in KEY_NUMBERS and not period
        if market == "Spread":
            # Cover = margin over -point; whole-number spreads push.
            if football:
                p, push_prob = football_cover_push(sport, m, psd, point)
            else:
                p_over, push_prob = cond_over(m, psd, -float(point or 0))
                p = p_over
            detail = f"Projects {'+' if m >= 0 else ''}{m:.1f} for this side vs {point:+g}"
        else:
            if football:
                p, push_prob = football_cover_push(sport, m, psd, 0.0)
            else:
                p, push_prob = phi(m / psd), 0.0
            detail = f"Projects {'+' if m >= 0 else ''}{m:.1f} for this side"
        if football and float(point or 0).is_integer() and abs(float(point or 0)) in (3, 7, 10):
            detail += f" · {abs(point):g} is a key number: games often land exactly there and push"
        proj = m
        checks.append({"key": "margin", "label": "Projected margin" + tag, "prob": p, "n": min(h["n"], a["n"]),
                       "detail": detail})
    if grid is not None and (market == "Moneyline" or point is not None):
        # Hockey and baseball scores are whole numbers: read the chance off the score grid, with
        # pushes refunded and a tie settled by one more goal / run, as books grade it.
        p, push_prob = count_chance_push(grid, market, bool(side_is_home), side,
                                         float(point or 0))
        checks[-1]["prob"] = p
        if float(point or 0).is_integer() and market != "Moneyline":
            checks[-1]["detail"] += " · a whole-number line can push, so this is the chance given no push"
    p = min(max(p, 0.02), 0.98)
    n = min(h["n"], a["n"])
    conf = "High" if n >= 25 else "Medium" if n >= 10 else "Low"
    if n < 10:
        notes.append(f"Only {n} games this season — ratings are rough")
    return {"prob": round(p * 100, 1), "proj": round(proj, 1), "checks": checks, "notes": notes,
            "confidence": conf, "n": n, "line": point, "side": side, "kind": "team", "game": game,
            "push_prob": round(min(max(push_prob, 0.0), 0.999), 4)}
