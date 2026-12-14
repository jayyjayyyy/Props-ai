"""NHL: data prep from NHL box scores (sportsdataverse / fastRhockey) + Monte Carlo game and player simulation.
Port of Betting Sim's nhl.js. Stat keys are prefixed with "h" (hsog, hpts...) like the original."""
import re
from datetime import date

import numpy as np

from .common import num, z, r2, parse_csv, days_between, jsum

KEYS = ["hsog", "hpts", "hg", "ha", "hblk", "hhit", "hsv"]
LABEL = {"hsog": "Shots on goal", "hpts": "Points", "hg": "Goals", "ha": "Assists", "hblk": "Blocked shots",
         "hhit": "Hits", "hsv": "Saves"}
TEAMS = {"Anaheim Ducks": "ANA", "Boston Bruins": "BOS", "Buffalo Sabres": "BUF", "Carolina Hurricanes": "CAR",
         "Columbus Blue Jackets": "CBJ", "Calgary Flames": "CGY", "Chicago Blackhawks": "CHI", "Colorado Avalanche": "COL",
         "Dallas Stars": "DAL", "Detroit Red Wings": "DET", "Edmonton Oilers": "EDM", "Florida Panthers": "FLA",
         "Los Angeles Kings": "LAK", "Minnesota Wild": "MIN", "Montreal Canadiens": "MTL", "Montréal Canadiens": "MTL",
         "New Jersey Devils": "NJD", "Nashville Predators": "NSH", "New York Islanders": "NYI", "New York Rangers": "NYR",
         "Ottawa Senators": "OTT", "Philadelphia Flyers": "PHI", "Pittsburgh Penguins": "PIT", "Seattle Kraken": "SEA",
         "San Jose Sharks": "SJS", "St Louis Blues": "STL", "St. Louis Blues": "STL", "Tampa Bay Lightning": "TBL",
         "Toronto Maple Leafs": "TOR", "Utah Mammoth": "UTA", "Utah Hockey Club": "UTA", "Vancouver Canucks": "VAN",
         "Vegas Golden Knights": "VGK", "Winnipeg Jets": "WPG", "Washington Capitals": "WSH"}
_SK = ["sog", "g", "a", "blk", "hit"]
_COL = {"sog": "shots_on_goal", "g": "goals", "a": "assists", "blk": "blocked_shots", "hit": "hits"}


def toi_min(s):
    m = re.match(r"^(\d+):(\d+)$", str(s or ""))
    return int(m.group(1)) + int(m.group(2)) / 60 if m else 0


def _reg(r):
    return str(r.get("game_id", ""))[4:6] == "02"


def build(csv, today=None, decay=0.97):
    sk = [r for r in parse_csv(csv["skater"]) if _reg(r)]
    gl = [r for r in parse_csv(csv["goalie"]) if _reg(r)]
    tb = [r for r in parse_csv(csv["team"]) if _reg(r)]
    sc = [r for r in parse_csv(csv["sched"]) if r.get("game_type") == "R"]
    names = {r["player_id"]: r["full_name"] for r in parse_csv(csv.get("roster") or "") if r.get("full_name")}
    today = today or date.today().isoformat()
    before = lambda r: r["game_date"] < today
    tg, by_g = [], {}
    for r in tb:
        if before(r):
            by_g.setdefault(r["game_id"], []).append(r)
    for gid, a in by_g.items():
        if len(a) == 2:
            for x, y in ((a[0], a[1]), (a[1], a[0])):
                tg.append({"id": gid, "d": x["game_date"], "t": x["team_abbrev"], "o": y["team_abbrev"],
                           "gf": num(x["goals"]), "ga": num(y["goals"]), "sf": num(x["shots_on_goal"]),
                           "sa": num(y["shots_on_goal"]), "home": x["home_away"] == "home"})
    dates = sorted({r["d"] for r in tg})
    last_d = dates[-1] if dates else today
    w = lambda r: decay ** (round(days_between(r["d"], last_d)) / 2)
    lg_s = lg_g = n = 0.0
    for r in tg:
        lg_s += r["sf"]; lg_g += r["gf"]; n += 1
    lg = {"sog": lg_s / n if n else 28, "gpg": lg_g / n if n else 3.05}
    lg["sh"] = lg["gpg"] / lg["sog"]
    so, sd, gp = {}, {}, {}
    for r in tg:
        so[r["t"]] = 1.0; sd[r["t"]] = 1.0; gp[r["t"]] = gp.get(r["t"], 0) + 1
    wts = [w(r) for r in tg]
    for _ in range(20):
        a_, b_, ws = {}, {}, {}
        for r, wt in zip(tg, wts):
            t = r["t"]
            a_[t] = a_.get(t, 0) + wt * r["sf"] / (lg["sog"] * (sd.get(r["o"]) or 1))
            b_[t] = b_.get(t, 0) + wt * r["sa"] / (lg["sog"] * (so.get(r["o"]) or 1))
            ws[t] = ws.get(t, 0) + wt
        for t in ws:
            so[t] = a_[t] / ws[t]; sd[t] = b_[t] / ws[t]
    fin = {}
    for r in tg:
        f = fin.setdefault(r["t"], [0.0, 0.0]); f[0] += r["gf"]; f[1] += r["sf"]
    teams = {}
    for t in gp:
        k = gp[t] / (gp[t] + 8)
        f = fin.get(t)
        sh = (f[0] + 400 * lg["sh"]) / (f[1] + 400) if f and f[1] else lg["sh"]
        teams[t] = {"gp": gp[t], "sf": r2(1 + k * (so[t] - 1), 3), "sa": r2(1 + k * (sd[t] - 1), 3), "sh": r2(sh, 4)}
    pos_g, pos_s = {"F": 0.0, "D": 0.0}, {"F": 0.0, "D": 0.0}
    for r in sk:
        if not before(r):
            continue
        pos = "D" if r.get("position") == "D" else "F"
        pos_g[pos] += z(num(r.get("goals")))
        pos_s[pos] += z(num(r.get("shots_on_goal")))
    pos_sh = {pos: (pos_g[pos] / pos_s[pos] if pos_s[pos] > 200 else 0.095) for pos in ("F", "D")}
    gls = {}
    for r in gl:
        if not before(r):
            continue
        x = gls.setdefault(r["player_id"], {"id": r["player_id"], "n": names.get(r["player_id"]) or r["player_name"],
                                            "team": r["team_abbrev"], "sa": 0.0, "sv": 0.0, "gp": 0, "starts": [], "last": ""})
        x["team"] = r["team_abbrev"]
        sa, sv = num(r["shots_against"]), num(r["saves"])
        if sa > 0:
            x["sa"] += sa; x["sv"] += sv; x["gp"] += 1
        if r.get("starter") == "true":
            x["starts"].append(r["game_date"])
        if r["game_date"] > x["last"]:
            x["last"] = r["game_date"]
    lg_sv = 1 - lg["sh"]
    goalies = {}
    for x in gls.values():
        x["svp"] = r2((x["sv"] + 900 * lg_sv) / (x["sa"] + 900), 4)
        x["svAvg"] = r2(x["sv"] / x["gp"], 1) if x["gp"] else 0
        goalies.setdefault(x["team"], []).append(x)
    for t, lst in goalies.items():
        tgd = sorted(r["d"] for r in tg if r["t"] == t)[-10:]
        for x in lst:
            x["recent"] = len([d for d in x["starts"] if d in tgd])
        lst.sort(key=lambda x: (-x["recent"], -len(x["starts"])))
    by_p = {}
    for r in sk:
        if before(r):
            by_p.setdefault(r["player_id"], []).append(r)
    team_dates = {}
    for r in tg:
        team_dates.setdefault(r["t"], []).append(r["d"])
    players = {}
    pos_avg = {"F": {"sog": 0, "g": 0, "a": 0, "blk": 0, "hit": 0, "toi": 0},
               "D": {"sog": 0, "g": 0, "a": 0, "blk": 0, "hit": 0, "toi": 0}}
    for pid, rows in by_p.items():
        rows.sort(key=lambda r: r["game_date"])
        last = rows[-1]
        team, pos = last["team_abbrev"], "D" if last.get("position") == "D" else "F"
        missed = len([d for d in team_dates.get(team, []) if d > last["game_date"]])
        t = {"sog": 0.0, "g": 0.0, "a": 0.0, "blk": 0.0, "hit": 0.0, "toi": 0.0}
        wt = wtoi = 0.0
        rec = rows[-10:]
        for i, r in enumerate(rec):
            x = 0.85 ** (len(rec) - 1 - i)
            wtoi += x * toi_min(r["toi"]); wt += x
        for r in rows:
            for k in _SK:
                t[k] += z(num(r[_COL[k]]))
            t["toi"] += toi_min(r["toi"])
        if t["toi"] < 1:
            continue
        p = {"id": pid, "n": names.get(pid) or last["player_name"], "pos": pos, "team": team, "gp": len(rows),
             "toi": r2(wtoi / wt, 1), "stoi": r2(t["toi"] / len(rows), 1), "mins": r2(t["toi"], 0), "missed": missed,
             "out": False, "rate": {}, "avg": {}}
        for k in _SK:
            p["rate"][k] = t[k] / t["toi"]
            p["avg"][k] = r2(t[k] / len(rows), 2)
        p["avg"]["pts"] = r2((t["g"] + t["a"]) / len(rows), 2)
        l5 = rows[-5:]
        p["l5"] = {"sog": jsum(z(num(r["shots_on_goal"])) for r in l5) / len(l5),
                   "pts": jsum(z(num(r.get("points"))) for r in l5) / len(l5),
                   "toi": jsum(toi_min(r["toi"]) for r in l5) / len(l5)}
        p["raw_g"], p["raw_sog"] = t["g"], t["sog"]
        p["shp"] = shrunk_sh(t["g"], t["sog"], 0.095)
        players.setdefault(team, []).append(p)
        pa = pos_avg[pos]
        for k in _SK:
            pa[k] += t[k]
        pa["toi"] += t["toi"]
    for pa in pos_avg.values():
        for s in _SK:
            pa[s] = pa[s] / pa["toi"] if pa["toi"] else 0
    for t in players:
        players[t].sort(key=lambda p: -p["toi"])
    done = {r["game_id"] for r in tb if str(r.get("game_date", "")) < today}
    last_play = {}
    for r in tg:
        if r["t"] not in last_play or r["d"] > last_play[r["t"]]:
            last_play[r["t"]] = r["d"]
    up = [r for r in sc if r["game_date"] >= today and r["game_id"] not in done
          and r.get("game_state") not in ("OFF", "FINAL")]
    ds = sorted({r["game_date"] for r in up})[:2]
    up = [r for r in up if r["game_date"] in ds]
    up.sort(key=lambda r: str(r.get("game_time") or ""))
    games = []
    for r in up:
        h, a = r["home_team_abbr"], r["away_team_abbr"]
        rest = lambda t: round(days_between(last_play[t], r["game_date"])) if t in last_play else 3
        g = {"id": r["game_id"], "day": r["game_date"], "at": r.get("game_time"), "home": h, "away": a,
             "hrest": rest(h), "arest": rest(a)}
        if h in teams and a in teams:
            games.append(g)
    log = sorted((r["d"], r["t"], r["o"], r["gf"], r["ga"]) for r in tg if r["home"])
    return {"sport": "nhl", "asOf": today, "through": last_d, "lg": lg, "teams": teams, "players": players,
            "goalies": goalies, "log": log, "posAvg": pos_avg, "games": games, "posSh": pos_sh,
            "built": date.today().isoformat()}


def shrunk_sh(goals, shots, prior, pseudo=60.0):
    """Shooting rate pulled toward `prior` by `pseudo` shots. Forwards and defensemen do not share a prior."""
    return (float(goals) + float(prior) * pseudo) / (float(shots) + pseudo)


def starter_mixture(lst, confirmed_id=None, rest=None):
    """(goalie, weight) pairs. One pair when the starter is named or has taken most of the recent starts.

    Two goalies split the weight when neither has 75% of the recent starts. A confirmed
    id (the user, or a announced starter) is a single weight. The betting gate still
    waits until both NHL starters are confirmed; this only stops the sim from pretending
    a guess is certain.
    """
    if not lst:
        return []
    if confirmed_id:
        g = next((x for x in lst if x["id"] == confirmed_id), lst[0])
        return [(g, 1.0)]
    ordered = list(lst)
    if rest == 1 and len(ordered) > 1 and ordered[1].get("recent", 0) >= 2:
        ordered = [ordered[1], ordered[0]]
    a = ordered[0]
    if len(ordered) == 1:
        return [(a, 1.0)]
    b = ordered[1]
    ra, rb = float(a.get("recent") or 0), float(b.get("recent") or 0)
    if ra + rb < 2 or ra / (ra + rb) >= 0.75:
        return [(a, 1.0)]
    wa, wb = ra + 0.5, rb + 0.5
    z = wa + wb
    return [(a, wa / z), (b, wb / z)]


def starter(D, t, g, goalie=None):
    """The most likely goalie: a named starter, else the mixture's top weight."""
    lst = D["goalies"].get(t) or []
    rest = g.get("hrest") if t == g.get("home") else g.get("arest")
    mix = starter_mixture(lst, (goalie or {}).get(t), rest)
    return mix[0][0] if mix else None


def goal_scale(expected, target):
    """Multiplier that makes shrunk player goal rates add up to the team total."""
    if expected is None or expected <= 1e-6:
        return 1.0
    return float(target) / float(expected)


def empty_net_addons(margin, rng, p_pull=0.65, p_lead=0.16, p_trail=0.06):
    """Extra goals from a late pull when the score is one goal apart.

    margin is home minus away. Returns (home_extra, away_extra), each 0 or 1.
    The leader scores on the empty net with probability p_lead; otherwise the
    trailing team scores 6-on-5 with probability p_trail. Not both.
    """
    m = np.asarray(margin, dtype=float)
    n = int(m.shape[0])
    home = np.zeros(n)
    away = np.zeros(n)
    pull = (np.abs(m) == 1) & (rng.random(n) < p_pull)
    u = rng.random(n)
    home_leads = pull & (m > 0)
    away_leads = pull & (m < 0)
    home += (home_leads & (u < p_lead)).astype(float)
    away += (home_leads & (u >= p_lead) & (u < p_lead + p_trail)).astype(float)
    away += (away_leads & (u < p_lead)).astype(float)
    home += (away_leads & (u >= p_lead) & (u < p_lead + p_trail)).astype(float)
    return home, away


DEFAULTS = {"a0": 0.05, "a1": 0.2, "hfa": 0.06, "kShrink": 150, "toiSd": 0.1, "gkShot": 15, "astPerGoal": 1.7,
            "shK": 150, "mw": 0, "oppW": 1, "b2b": 0.04,
            "eng": True, "engPull": 0.65, "engLead": 0.16, "engTrail": 0.06,
            "gkMix": True, "blowToi": 0.04}


def _cat(rng, W, mask):
    """For runs where mask is set, pick a column of W (runs x players) in proportion to its weights."""
    idx = np.flatnonzero(mask)
    Wm = W[idx]
    c = np.cumsum(Wm, axis=1)
    u = rng.random(len(idx)) * c[:, -1]
    j = (c < u[:, None]).sum(axis=1)
    return idx, np.minimum(j, W.shape[1] - 1)


def simulate(D, g, n=10000, seed=7, out=None, goalie=None, **kw):
    o = {**DEFAULTS, **kw}
    rng = np.random.default_rng(seed)
    L, out = D["lg"], out or {}
    is_out = lambda p: out[p["id"]] if p["id"] in out else p.get("out")
    sides = [{"t": g["home"], "o": g["away"]}, {"t": g["away"], "o": g["home"]}]
    for s in sides:
        T, O = D["teams"][s["t"]], D["teams"][s["o"]]
        rest_for = lambda club: g.get("hrest") if club == g["home"] else g.get("arest")
        opp_mix = starter_mixture(D["goalies"].get(s["o"]) or [], (goalie or {}).get(s["o"]), rest_for(s["o"]))
        own_mix = starter_mixture(D["goalies"].get(s["t"]) or [], (goalie or {}).get(s["t"]), rest_for(s["t"]))
        s["goalieOpp"] = opp_mix[0][0] if opp_mix else None
        s["goalie"] = own_mix[0][0] if own_mix else None
        s["gkMix"] = opp_mix if o.get("gkMix", True) and len(opp_mix) > 1 else None
        home = s["t"] == g["home"]
        rest = rest_for(s["t"])
        s["shots"] = (L["sog"] * T["sf"] * O["sa"] ** o["oppW"] * (1 + o["hfa"] / 2 if home else 1 - o["hfa"] / 2)
                      * (1 - o["b2b"] if rest == 1 else 1)
                      * (g.get("adj") or {}).get("h" if home else "a", 1))     # home/away splits, head to head
        if opp_mix:
            svp = sum(w * x["svp"] for x, w in opp_mix)
        else:
            svp = 1 - L["sh"]
        s["pGoal"] = min(0.2, T["sh"] * (1 - svp) / L["sh"])
        s["pGoalParts"] = [(min(0.2, T["sh"] * (1 - x["svp"]) / L["sh"]), w) for x, w in opp_mix] if s["gkMix"] else None
        s["eGoals"] = s["shots"] * s["pGoal"]
        roster = [p for p in D["players"].get(s["t"], []) if p["missed"] <= 5]
        s["act"] = [p for p in roster if not is_out(p)][:18]
    if o["mw"] > 0 and g.get("total") is not None:
        Tt = sides[0]["eGoals"] + sides[1]["eGoals"]
        f = ((1 - o["mw"]) * Tt + o["mw"] * g["total"]) / Tt
        for s in sides:
            s["shots"] *= f ** 0.5; s["pGoal"] *= f ** 0.5; s["eGoals"] = s["shots"] * s["pGoal"]
    PA = D["posAvg"]
    for s in sides:
        act = s["act"]
        m = [p["toi"] for p in act]
        for pos in ("F", "D"):
            idx = [i for i, p in enumerate(act) if p["pos"] == pos]
            want = 12 * 15.2 if pos == "F" else 6 * 20.3
            have = jsum(m[i] for i in idx) or 1
            for i in idx:
                m[i] *= want / have
        s["mExp"] = np.array(m, dtype=float)
        s["rate"] = []
        for p in act:
            k = p["mins"] / (p["mins"] + o["kShrink"])
            pa = PA[p["pos"]]
            s["rate"].append({st: k * p["rate"][st] + (1 - k) * pa[st] for st in _SK})
        e_s = jsum(s["rate"][i]["sog"] * m[i] for i in range(len(act))) or 1
        s["sScale"] = s["shots"] / e_s
        s["shp"] = np.array([p["shp"] for p in act], dtype=float)
        # Defensemen shoot about 6% and forwards about 12%. A shared 9.5% prior
        # pulled defensemen up and forwards down. The rates are the shots and goals
        # already in this build, which stops at `today`.
        if o.get("posSh", True) and D.get("posSh"):
            s["shp"] = np.array([
                shrunk_sh(p.get("raw_g") or 0, p.get("raw_sog") or 0, D["posSh"].get(p["pos"], 0.095))
                for p in act], dtype=float)
        # Player shooting rates are shrunk toward a prior, so their goals add up short of
        # the team total. The team total (shots × team shooting, goalie-adjusted) matches
        # the league. Scale the player rates up to that total, leaving the empty-net mean
        # out so the late pull does not get counted twice.
        sog_exp = s["mExp"] * np.array([r["sog"] for r in s["rate"]], dtype=float) * s["sScale"]
        pg_bar = np.minimum(0.35, s["shp"] * s["pGoal"] / (L["sh"] or 1))
        exp_g = float(np.sum(sog_exp * pg_bar))
        eng = float(o.get("engMean", 0.02)) if o.get("eng", True) else 0.0
        s["goalScale"] = goal_scale(exp_g, max(0.05, s["eGoals"] - eng)) if o.get("matchTeam", True) else 1.0

    N = n
    pace = rng.gamma(30, 1 / 30, N)
    for s in sides:
        P = len(s["act"])
        tf = rng.gamma(o["gkShot"], 1 / o["gkShot"], N)
        mexp = s["mExp"][:, None]
        mj = mexp * np.exp(o["toiSd"] * rng.standard_normal((P, N)) - o["toiSd"] ** 2 / 2)
        R = s["rate"]
        rs = lambda k: np.array([r[k] for r in R], dtype=float)[:, None]
        sog = rng.poisson(np.maximum(0, rs("sog") * mj * s["sScale"] * pace * tf * rng.gamma(6, 1 / 6, (P, N))))
        sog = np.minimum(255, sog)
        if s.get("pGoalParts"):
            u = rng.random(N)
            p_run = np.full(N, s["pGoalParts"][-1][0])
            cdf, assigned = 0.0, np.zeros(N, dtype=bool)
            for p_i, w_i in s["pGoalParts"]:
                cdf += w_i
                take = (~assigned) & (u < cdf)
                p_run = np.where(take, p_i, p_run)
                assigned |= take
            pg = np.minimum(0.35, s["shp"][:, None] * p_run / D["lg"]["sh"] * s.get("goalScale", 1.0))
        else:
            pg = np.minimum(0.35, s["shp"] * s["pGoal"] / D["lg"]["sh"] * s.get("goalScale", 1.0))[:, None]
        goals = rng.binomial(sog, np.broadcast_to(pg, sog.shape))
        blk = np.minimum(255, rng.poisson(np.maximum(0, rs("blk") * mj * pace * rng.gamma(4, 1 / 4, (P, N)))))
        hit = np.minimum(255, rng.poisson(np.maximum(0, rs("hit") * mj * rng.gamma(3, 1 / 3, (P, N)))))
        s["sw"] = (rs("a") * mj).T                               # N x P assist weights (rate x ice time this game)
        s["hsog"], s["hg"], s["hblk"], s["hhit"], s["toi"] = sog, goals, blk, hit, mj
        s["shotsI"] = sog.sum(axis=0)
        s["score"] = goals.sum(axis=0)
    # Leading stars lose ice in a blowout. Goals stay: deleting them pulled the total
    # further below the 2025-26 games. Ice time is what actually shrinks.
    if o.get("blowToi"):
        for i, s in enumerate(sides):
            lead = s["score"] - sides[1 - i]["score"]
            cut = np.clip(o["blowToi"] * np.maximum(0, lead - 2), 0, 0.18)
            for j in range(len(s["act"])):
                if s["mExp"][j] < 17 or not np.any(cut):
                    continue
                s["toi"][j] = s["toi"][j] * (1 - cut)
    # Empty-net goals count for the total, the team total, and the puck line. They are
    # real goals, so one skater on that side is credited. Shootouts are still separate.
    if o.get("eng", True):
        home_x, away_x = empty_net_addons(sides[0]["score"] - sides[1]["score"], rng,
                                          o.get("engPull", 0.65), o.get("engLead", 0.16), o.get("engTrail", 0.06))
        for extra, s in ((home_x, sides[0]), (away_x, sides[1])):
            mask = extra > 0
            if mask.any() and len(s["act"]):
                wts = np.array([s["rate"][j]["sog"] * float(s["mExp"][j]) for j in range(len(s["act"]))])
                W = np.broadcast_to(np.maximum(wts, 1e-6), (N, len(wts)))
                idx, j = _cat(rng, W, mask)
                np.add.at(s["hg"], (j, idx), 1)
            s["score"] = s["hg"].sum(axis=0) if len(s["act"]) else s["score"] + extra
    # Shootouts pick a winner for the moneyline only. Sportsbook totals, team totals,
    # and player goals do not include that goal (ESPN's displayed score does).
    for s in sides:
        s["score_reg"] = s["score"].copy()
    tie = sides[0]["score_reg"] == sides[1]["score_reg"]
    pH = sides[0]["eGoals"] / (sides[0]["eGoals"] + sides[1]["eGoals"])
    hw = rng.random(N) < pH
    for k, s in enumerate(sides):
        won = tie & (hw if k == 0 else ~hw)
        s["score"] = s["score_reg"] + won.astype(s["score_reg"].dtype)
    # assists on each goal (by assist rate x ice time, never the scorer)
    for s in sides:
        P = len(s["act"])
        ha = np.zeros((P, N), dtype=np.int64)
        W = s["sw"]
        for j in range(P):
            gj = s["hg"][j]
            for q in range(int(gj.max()) if P else 0):
                has = gj > q
                u1, u2 = rng.random(N), rng.random(N)
                na = np.where(u1 < o["a0"], 0, np.where(u2 < o["a1"], 1, 2))
                used = np.full(N, -1)
                for a in range(2):
                    want = has & (na > a)
                    if not want.any():
                        continue
                    idx, x = _cat(rng, W, want)
                    bad = (x == j) | (x == used[idx])
                    if bad.any():
                        idx2, x2 = _cat(rng, W, np.isin(np.arange(N), idx[bad]))
                        x = x.copy()
                        x[bad] = x2
                    ok = (x != j) & (x != used[idx])
                    np.add.at(ha, (x[ok], idx[ok]), 1)
                    used[idx[ok]] = x[ok]
        s["ha"] = ha
        s["hpts"] = s["hg"] + ha
    for k, s in enumerate(sides):
        opp = sides[1 - k]
        og = opp["hg"].sum(axis=0) if len(opp["act"]) else 0
        s["hsv"] = np.clip(opp["shotsI"] - og, 0, 255)
    for s in sides:
        s["stats"] = [{"hsog": s["hsog"][j], "hg": s["hg"][j], "ha": s["ha"][j], "hpts": s["hpts"][j],
                       "hblk": s["hblk"][j], "hhit": s["hhit"][j], "toi": s["toi"][j]} for j in range(len(s["act"]))]
        s["gStats"] = {"hsv": s["hsv"]}
    # Moneyline margin includes the shootout winner. The total does not.
    margin = (sides[0]["score"] - sides[1]["score"]).astype(np.int16)
    total = (sides[0]["score_reg"] + sides[1]["score_reg"]).astype(np.int16)
    return {"N": N, "sides": sides, "margin": margin, "total": total, "eh": sides[0]["eGoals"], "ea": sides[1]["eGoals"]}
