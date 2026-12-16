"""NBA: data prep from ESPN box scores (sportsdataverse) + Monte Carlo game and player simulation.
Port of Betting Sim's nba.js. The simulation is vectorised over runs with numpy."""
from datetime import date

import numpy as np

from .common import num, z, r2, parse_csv, days_between, jsum, today_et

STATS = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov"]
TEAMS = {"Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN", "Charlotte Hornets": "CHA",
         "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE", "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN",
         "Detroit Pistons": "DET", "Golden State Warriors": "GS", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
         "Los Angeles Clippers": "LAC", "LA Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM",
         "Miami Heat": "MIA", "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NO",
         "New York Knicks": "NY", "Oklahoma City Thunder": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI",
         "Phoenix Suns": "PHX", "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SA",
         "Toronto Raptors": "TOR", "Utah Jazz": "UTAH", "Washington Wizards": "WSH"}
_STAT_COL = {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "three_point_field_goals_made",
             "stl": "steals", "blk": "blocks", "tov": "turnovers"}


def build(csv, today=None, decay=0.97, prior=None):
    pb = [r for r in parse_csv(csv["player"]) if r.get("season_type") == "2"]
    tb = [r for r in parse_csv(csv["team"]) if r.get("season_type") == "2"]
    sc = parse_csv(csv["sched"], lambda c, k: c[k["season_type"]] == "2")
    today = today or today_et().isoformat()
    before = lambda r: r["game_date"] < today
    tg = []
    for r in tb:
        if not before(r):
            continue
        fga, orb = num(r["field_goals_attempted"]), num(r["offensive_rebounds"])
        tov = num(r.get("total_turnovers")) or num(r.get("turnovers"))
        if tov != tov:
            tov = num(r.get("turnovers"))
        fta = num(r["free_throws_attempted"])
        x = {"id": r["game_id"], "d": r["game_date"], "t": r["team_abbreviation"], "o": r["opponent_team_abbreviation"],
             "pf": num(r["team_score"]), "pa": num(r["opponent_team_score"]), "home": r["team_home_away"] == "home",
             "poss": fga - orb + tov + 0.44 * fta}
        if x["pf"] == x["pf"] and x["poss"] == x["poss"]:
            tg.append(x)
    by_id = {}
    for r in tg:
        by_id.setdefault(r["id"], []).append(r)
    games = []
    for a in by_id.values():
        if len(a) == 2:
            poss = (a[0]["poss"] + a[1]["poss"]) / 2
            for r in a:
                games.append({**r, "poss": poss})
    dates = sorted({r["d"] for r in games})
    last_d = dates[-1] if dates else today
    w = lambda r: decay ** (round(days_between(r["d"], last_d)) / 2)
    lp = lpp = lw = 0.0
    for r in games:
        lp += r["poss"]; lpp += r["pf"] / r["poss"]; lw += 1
    lg = {"poss": lp / lw if lw else 99, "ppp": lpp / lw if lw else 1.14}
    off, dfn, pace, gp = {}, {}, {}, {}
    for r in games:
        off[r["t"]] = 0.0; dfn[r["t"]] = 0.0; gp[r["t"]] = gp.get(r["t"], 0) + 1
    wts = [w(r) for r in games]
    for _ in range(25):
        so, sd, ws = {}, {}, {}
        for r, wt in zip(games, wts):
            t = r["t"]
            so[t] = so.get(t, 0) + wt * (r["pf"] / r["poss"] - lg["ppp"] - dfn.get(r["o"], 0))
            sd[t] = sd.get(t, 0) + wt * (r["pa"] / r["poss"] - lg["ppp"] - off.get(r["o"], 0))
            ws[t] = ws.get(t, 0) + wt
        for t in ws:
            off[t] = so[t] / ws[t]; dfn[t] = sd[t] / ws[t]
    sp, ws = {}, {}
    for r, wt in zip(games, wts):
        sp[r["t"]] = sp.get(r["t"], 0) + wt * r["poss"]; ws[r["t"]] = ws.get(r["t"], 0) + wt
    for t in ws:
        pace[t] = sp[t] / ws[t]
    K, teams, prior = 10, {}, prior or {}
    for t in gp:
        k = gp[t] / (gp[t] + K)
        pr = prior.get(t) or {"off": 0, "def": 0, "pace": lg["poss"]}
        teams[t] = {"gp": gp[t], "off": r2(k * off[t] + (1 - k) * 0.5 * pr["off"], 4),
                    "def": r2(k * dfn[t] + (1 - k) * 0.5 * pr["def"], 4),
                    "pace": r2(k * pace[t] + (1 - k) * (0.5 * pr["pace"] + 0.5 * lg["poss"]), 2)}
    # what each defense allows (rebounds, assists, threes) relative to league
    opp_a = {}
    for r in pb:
        if not before(r) or r.get("did_not_play") == "true":
            continue
        if not num(r["minutes"]) > 0:
            continue
        x = opp_a.setdefault(r["opponent_team_abbreviation"], {"reb": 0, "ast": 0, "fg3m": 0})
        x["reb"] += z(num(r["rebounds"])); x["ast"] += z(num(r["assists"]))
        x["fg3m"] += z(num(r["three_point_field_goals_made"]))
    opp_games = {}
    for r in games:
        opp_games[r["o"]] = opp_games.get(r["o"], 0) + 1
    lr = la = l3 = ln = 0.0
    for t, x in opp_a.items():
        lr += x["reb"]; la += x["ast"]; l3 += x["fg3m"]; ln += opp_games.get(t, 0)
    for t in teams:
        x, n = opp_a.get(t), opp_games.get(t, 0)
        if not x or not n:
            continue
        k = n / (n + 15)
        teams[t]["oreb"] = r2(1 + k * ((x["reb"] / n) / (lr / ln) - 1), 3)
        teams[t]["oast"] = r2(1 + k * ((x["ast"] / n) / (la / ln) - 1), 3)
        teams[t]["o3"] = r2(1 + k * ((x["fg3m"] / n) / (l3 / ln) - 1), 3)
    by_p = {}
    for r in pb:
        if before(r):
            by_p.setdefault(r["athlete_id"], []).append(r)
    team_dates = {}
    for g in games:
        team_dates.setdefault(g["t"], []).append(g["d"])
    for t in team_dates:
        team_dates[t].sort()
    players, pos_avg = {}, {}
    for pid, rows in by_p.items():
        rows.sort(key=lambda r: r["game_date"])
        last = rows[-1]
        team = last["team_abbreviation"]
        pl = [r for r in rows if r.get("did_not_play") != "true" and num(r["minutes"]) > 0]
        td = team_dates.get(team, [])
        last_played = pl[-1]["game_date"] if pl else None
        missed = len([d for d in td if d > last_played]) if last_played else len(td)
        if not pl:
            continue
        wm = ws_ = 0.0
        tot = {s: 0.0 for s in STATS}
        mins = 0.0
        starts = 0
        recent = pl[-10:]
        for i, r in enumerate(recent):
            wt = 0.85 ** (len(recent) - 1 - i)
            wm += wt * num(r["minutes"]); ws_ += wt
        for r in pl:
            mins += num(r["minutes"])
            if r.get("starter") == "true":
                starts += 1
            for s in STATS:
                tot[s] += z(num(r[_STAT_COL[s]]))
        pos = (last.get("athlete_position_abbreviation") or "F")[0]
        p = {"id": pid, "n": last["athlete_display_name"], "pos": pos if pos in ("G", "C") else "F", "team": team,
             "gp": len(pl), "min": r2(wm / ws_, 1), "smin": r2(mins / len(pl), 1), "mins": r2(mins, 0),
             "st": 1 if starts / len(pl) >= 0.5 else 0, "missed": missed, "out": False, "last": last_played, "rate": {}}
        for s in STATS:
            p["rate"][s] = tot[s] / mins if mins > 0 else 0
        rm = 0.0
        rt = {s: 0.0 for s in STATS}
        for r in recent:
            rm += num(r["minutes"])
            for s in STATS:
                rt[s] += z(num(r[_STAT_COL[s]]))
        p["rrate"] = {s: (rt[s] / rm if rm > 0 else p["rate"][s]) for s in STATS}
        p["avg"] = {s: r2(tot[s] / len(pl), 2) for s in STATS}
        players.setdefault(team, []).append(p)
        pa = pos_avg.setdefault(p["pos"], {"m": 0.0})
        pa["m"] += mins
        for s in STATS:
            pa[s] = pa.get(s, 0) + tot[s]
    for pa in pos_avg.values():
        for s in STATS:
            pa[s] = pa[s] / pa["m"] if pa["m"] else 0
    for t in players:
        players[t].sort(key=lambda p: -p["min"])
    # Only games already played before `today` are finished. A full-season file still
    # replays cleanly when today is set in the past.
    done = {r["game_id"] for r in tb if r.get("game_date", "") < today}
    last_play = {}
    for r in games:
        if r["t"] not in last_play or r["d"] > last_play[r["t"]]:
            last_play[r["t"]] = r["d"]
    up = [r for r in sc if r["game_date"] >= today and r["game_id"] not in done
          and str(r.get("status_type_completed", "")).lower() != "true"]
    ds = sorted({r["game_date"] for r in up})[:2]
    up = [r for r in up if r["game_date"] in ds]
    up.sort(key=lambda r: str(r.get("start_date") or r.get("date") or ""))
    out = []
    for r in up:
        h, a = r["home_abbreviation"], r["away_abbreviation"]
        rest = lambda t: round(days_between(last_play[t], r["game_date"])) if t in last_play else 3
        g = {"id": r["game_id"], "day": r["game_date"], "at": r.get("start_date") or r.get("date"), "home": h, "away": a,
             "hrest": rest(h), "arest": rest(a), "neutral": r.get("neutral_site") == "true"}
        if g["home"] in teams and g["away"] in teams:
            out.append(g)
    log = sorted((r["d"], r["t"], r["o"], r["pf"], r["pa"]) for r in games if r["home"])
    return {"sport": "nba", "asOf": today, "through": last_d, "lg": lg, "teams": teams, "players": players,
            "posAvg": pos_avg, "games": out, "log": log, "built": date.today().isoformat()}


# gk shapes are gamma-Poisson (negative binomial) dispersion, fit on 2025-26 player-games
# before 2026-02-21 and checked on the rest of the season. Points k≈5.3 once the shared
# team night (teamK) is included: 1/6.1 + 1/40 ≈ 1/5.3. Threes were too fat at k=4
# (high lines hit less often than that curve); 7.1 matches the holdout. b2b is points
# the tired team scores below its rested games (−0.88 in the fit window, −0.67 after).
# blow 0.60 lines up with starters losing about 4 minutes when the final margin is 15+.
# injM 0.5: with the real list of who sat, cutting the short team's scoring (injF) made totals
# 4-5 points too low in 2024-25 and 2025-26, while moving the same edge into the margin
# alone cut margin error (12.66 -> 12.10 and 9.80 -> 9.73 points) and left totals alone.
DEFAULTS = {"hfa": 2.4, "b2b": 0.75, "mw": 0, "injF": 0, "injM": 0.5, "kShrink": 40, "recW": 0.35, "minSd": 0.13, "exitP": 0.02,
            "blow": 0.60, "benchBlow": 0.15,
            "gk": {"pts": 6.1, "reb": 11.5, "ast": 11.6, "fg3m": 8.6, "stl": 4.3, "blk": 4.8, "tov": 7.8},
            "teamK": 40,
            "ppSd": 0.065, "possSd": 3.5, "oppW": 1, "freshN": 1}


def _gamma(rng, k, n):
    """Gamma draws with shape k and mean 1."""
    return rng.gamma(k, 1.0 / k, n)


def minutes_cap(ot):
    """Most minutes one player can play: 48 regulation + 5 per overtime.
    (The old flat 53 cap let ~1% of star runs exceed 48 in regulation.)"""
    return 48.0 + 5.0 * np.asarray(ot, dtype=float)


def simulate(D, g, n=10000, seed=None, out=None, **kw):
    """One game played n times. g may carry total/spread (home favored by) for the market blend (mw)."""
    o = {**DEFAULTS, **kw}
    if seed is None:
        from .common import game_seed
        seed = game_seed("NBA", g.get("id"), g.get("home"), g.get("away"), g.get("day"))
    rng = np.random.default_rng(seed)
    L, out = D["lg"], out or {}
    is_out = lambda p: out[p["id"]] if p["id"] in out else p.get("out")
    sides = [{"t": g["home"], "o": g["away"], "home": 1}, {"t": g["away"], "o": g["home"], "home": 0}]
    for s in sides:
        T, O = D["teams"][s["t"]], D["teams"][s["o"]]
        roster = [p for p in D["players"].get(s["t"], []) if p["missed"] <= 6]
        s["act"] = [p for p in roster if not is_out(p)]
        prod = lambda p: p["min"] * (p["rate"]["pts"] + 0.5 * p["rate"]["reb"] + 0.7 * p["rate"]["ast"])
        fresh = [p for p in roster if p["missed"] <= o["freshN"]]
        tot_prod = jsum(prod(p) for p in fresh) or 1
        lost = jsum(prod(p) for p in fresh if is_out(p)) / tot_prod
        s["ppp"] = L["ppp"] + T["off"] + o["oppW"] * O["def"] - o["injF"] * lost * L["ppp"] * 0.25
        s["pace"] = T["pace"]; s["lost"] = lost
    # A missing star moves the margin, not the total: replacements soak up most of the
    # shots, so the team's own scoring barely drops while the opponent's edge grows.
    # injM moves that much of the lost production from one side's rate to the other's.
    if o["injM"]:
        d0, d1 = (o["injM"] * s_["lost"] * L["ppp"] * 0.25 for s_ in sides)
        sides[0]["ppp"] += d1 - d0
        sides[1]["ppp"] += d0 - d1
    poss = sides[0]["pace"] * sides[1]["pace"] / L["poss"]
    hf = 0 if g.get("neutral") else o["hfa"] / 2
    eh, ea = poss * sides[0]["ppp"] + hf, poss * sides[1]["ppp"] - hf
    if g.get("hrest") == 1:
        eh -= o["b2b"]
    if g.get("arest") == 1:
        ea -= o["b2b"]
    adj = g.get("adj") or {}
    eh, ea = eh * adj.get("h", 1), ea * adj.get("a", 1)     # home/away splits and head to head
    model_total, model_margin = eh + ea, eh - ea
    if o["mw"] > 0 and g.get("total") is not None and g.get("spread") is not None:
        Tm = (1 - o["mw"]) * model_total + o["mw"] * g["total"]
        Mm = (1 - o["mw"]) * model_margin + o["mw"] * g["spread"]
        eh, ea = (Tm + Mm) / 2, (Tm - Mm) / 2
    sides[0]["e"], sides[1]["e"] = eh, ea
    sides[0]["pp"], sides[1]["pp"] = eh / poss, ea / poss
    PA = D["posAvg"]
    for s in sides:
        act, T = s["act"], D["teams"].get(s["o"]) or {}
        m = [p["min"] for p in act]
        out_p = [p for p in D["players"].get(s["t"], []) if p["missed"] <= 6 and is_out(p)]
        for q in out_p:
            same = [i for i, p in enumerate(act) if p["pos"] == q["pos"]]
            tot = jsum(m[i] for i in same)
            if tot > 0:
                add = [0.6 * q["min"] * m[i] / tot for i in same]
                for i, a in zip(same, add):
                    m[i] += a
        sm = jsum(m) or 1
        m = [x * 240 / sm for x in m]
        m = [min(42, x) for x in m]
        s["mExp"] = np.array(m, dtype=float)
        rate = []
        for p in act:
            ms = p["mins"]
            k = ms / (ms + o["kShrink"])
            pa = PA.get(p["pos"]) or PA["F"]
            rate.append({st: k * ((1 - o["recW"]) * p["rate"][st] + o["recW"] * p["rrate"][st]) + (1 - k) * pa[st]
                         for st in STATS})
        s["rate"] = rate
        s["env"] = {"reb": (T.get("oreb") or 1) ** 0.7, "ast": (T.get("oast") or 1) ** 0.7,
                    "fg3m": (T.get("o3") or 1) ** 0.7}
        e_pts = jsum(rate[i]["pts"] * m[i] for i in range(len(act))) or 1
        s["ptsScale"] = s["e"] / e_pts

    N = n
    pz = rng.standard_normal(N)
    poss_i = poss + o["possSd"] * pz
    sh = rng.standard_normal(N)
    sc = [poss_i * s["pp"] * (1 + o["ppSd"] * (0.35 * sh + 0.94 * rng.standard_normal(N))) for s in sides]
    ot = np.zeros(N)
    for _ in range(4):
        tie = np.floor(sc[0] + 0.5) == np.floor(sc[1] + 0.5)
        if not tie.any():
            break
        ot += tie
        sc[0] = sc[0] + tie * (10.5 + 3 * rng.standard_normal(N))
        sc[1] = sc[1] + tie * (10.5 + 3 * rng.standard_normal(N))
    s0, s1 = np.floor(sc[0] + 0.5), np.floor(sc[1] + 0.5)
    sides[0]["score"], sides[1]["score"] = s0.astype(np.int16), s1.astype(np.int16)
    margin, total = (s0 - s1).astype(np.int16), (s0 + s1).astype(np.int16)
    pace_f = poss_i / L["poss"]
    blow = np.maximum(0, np.abs(s0 - s1) - 14)
    # One shooting night per team, shared by every teammate, so points move together
    # and with the total. Mean 1, so a single player's rate is unchanged.
    for s in sides:
        s["teamHot"] = _gamma(rng, o["teamK"], N)
    for s in sides:
        act, P = s["act"], len(s["act"])
        tm = 240 + 25 * ot
        mexp = s["mExp"][:, None]                                    # P x 1
        x = mexp * np.exp(o["minSd"] * rng.standard_normal((P, N)) - o["minSd"] ** 2 / 2)
        played = [None] * P
        if o.get("qMix", True):
            for j, p_ in enumerate(act):
                pp = float(p_.get("pp") or 1.0) if p_.get("q") else 1.0
                if pp < 1.0:
                    on = rng.random(N) < pp
                    played[j] = on
                    # If he plays, minutes are usually reduced.
                    x[j] = np.where(on, x[j] * 0.85, 0.0)
        s["played"] = played
        x = x - (blow > 0) * (mexp > 26) * (o["blow"] * blow * (mexp - 20) / 15)
        # Rotation players do not gain minutes in blowouts; only a thin garbage-time bump.
        x = x + (blow > 0) * (mexp < 16) * (o["benchBlow"] * blow * 0.5)
        ex = rng.random((P, N)) < o["exitP"]
        x = np.where(ex, x * rng.random((P, N)), x)
        mm = np.maximum(0, x)
        ms = mm.sum(axis=0)
        f = np.where(ms > 0, tm / np.where(ms > 0, ms, 1), 0)
        sF = s["score"] / np.maximum(60, s["e"] * tm / 240)
        stats = []
        for j in range(P):
            mj = np.minimum(minutes_cap(ot), mm[j] * f)
            R, on = s["rate"][j], mj > 0
            hot = _gamma(rng, o["gk"]["pts"], N)
            night = s["teamHot"]
            g_ = lambda k: _gamma(rng, o["gk"][k], N)
            lam = lambda v: np.where(on, np.maximum(v, 0), 0)
            st = {"min": mj.astype(np.float32)}
            st["pts"] = np.minimum(255, rng.poisson(lam(R["pts"] * mj * s["ptsScale"] * sF * night * hot)))
            st["fg3m"] = np.minimum(255, rng.poisson(lam(R["fg3m"] * mj * s["env"]["fg3m"] * pace_f * night * hot ** 0.8 * g_("fg3m"))))
            st["reb"] = np.minimum(255, rng.poisson(lam(R["reb"] * mj * s["env"]["reb"] * pace_f * g_("reb"))))
            st["ast"] = np.minimum(255, rng.poisson(lam(R["ast"] * mj * s["env"]["ast"] * pace_f * night * g_("ast"))))
            st["stl"] = rng.poisson(lam(R["stl"] * mj * pace_f * g_("stl")))
            st["blk"] = rng.poisson(lam(R["blk"] * mj * pace_f * g_("blk")))
            st["tov"] = rng.poisson(lam(R["tov"] * mj * pace_f * g_("tov")))
            for k in STATS:
                st[k] = st[k].astype(np.int16)
            if s.get("played") and s["played"][j] is not None and s["played"][j].any():
                mask = s["played"][j]
                st = {k: v[mask] for k, v in st.items()}
            stats.append(st)
        s["stats"] = stats
    return {"N": N, "sides": sides, "margin": margin, "total": total, "eh": eh, "ea": ea,
            "modelTotal": model_total, "modelMargin": model_margin, "poss": poss}
