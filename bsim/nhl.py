"""NHL: data prep from NHL box scores (sportsdataverse / fastRhockey) + Monte Carlo game and player simulation.
Port of Betting Sim's nhl.js. Stat keys are prefixed with "h" (hsog, hpts...) like the original."""
import re
from datetime import date

import numpy as np

from .common import num, z, r2, parse_csv, days_between, jsum, still_questionable, today_et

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


DECAY = 0.97          # weight per two days back: recent games count more
# Shots of league-average shooting a team's shooting % starts from. Team shooting % runs hot and
# cold with luck, so it takes most of a season to mean much. Checked with tools/nhl_backtest.py on
# the 2024-25 and 2025-26 seasons: 2000 called winners better than 400, 1000 or 4000.
TEAM_SH_PRIOR = 2000


def build(csv, today=None, decay=None, sh_prior=None):
    decay = DECAY if decay is None else decay
    sh_prior = TEAM_SH_PRIOR if sh_prior is None else sh_prior
    sk = [r for r in parse_csv(csv["skater"]) if _reg(r)]
    gl = [r for r in parse_csv(csv["goalie"]) if _reg(r)]
    tb = [r for r in parse_csv(csv["team"]) if _reg(r)]
    sc = [r for r in parse_csv(csv["sched"]) if r.get("game_type") == "R"]
    names = {r["player_id"]: r["full_name"] for r in parse_csv(csv.get("roster") or "") if r.get("full_name")}
    today = today or today_et().isoformat()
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
    # Team goals count empty-net goals and the shootout winner; a goalie's save % counts neither.
    # Keep the three apart so the sim can add each back the way it happens.
    lg.update(league_extras([r for r in sk if before(r)], [r for r in gl if before(r)],
                            [r for r in tb if before(r)], len(by_g)))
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
        sh = (f[0] + sh_prior * lg["sh"]) / (f[1] + sh_prior) if f and f[1] else lg["sh"]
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
        p["pr"] = dress_rate([r["game_date"] for r in rows if r["team_abbrev"] == team], team_dates.get(team, []))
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
        p["tier"] = toi_tier(pos, p["stoi"])
        players.setdefault(team, []).append(p)
        # League averages for his position, and for his position at his ice time: a fourth-liner
        # is pulled toward fourth-liners, not toward the average forward.
        for key in (pos, p["tier"]):
            pa = pos_avg.setdefault(key, {"sog": 0, "g": 0, "a": 0, "blk": 0, "hit": 0, "toi": 0})
            for k in _SK:
                pa[k] += t[k]
            pa["toi"] += t["toi"]
    tier_sh = {}
    for key, pa in pos_avg.items():
        if len(key) > 1 and pa["sog"] >= 300:
            tier_sh[key] = r2(pa["g"] / pa["sog"], 4)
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
            "goalies": goalies, "log": log, "posAvg": pos_avg, "games": games, "posSh": pos_sh, "tierSh": tier_sh,
            "built": date.today().isoformat()}


# Share of NHL games tied after 60 minutes (about 23% in recent seasons). Each one adds exactly one
# goal to the score books grade: the overtime goal, or the shootout winner, which books count as a goal.
TIE_RATE = 0.23


# How often a skater dresses. A box score only lists the 18 who played, so a 13th
# forward or 7th defenseman who is in and out of the lineup looks like a regular in
# the games he has. The sim listed the 18 skaters with the most ice time and gave each
# a full night; about one of them did not dress (17.1 of 18 on 195 games, 2025-26 and
# 2026-27, with known injuries already taken out), and his shots, goals and assists
# came out of everyone else's: skaters who played were 4-8% low on all of them.
DRESS_GAMES = 10          # team games looked back over
DRESS_PRIOR = (0.85, 3)   # (rate, games' worth) a thin record starts from
DRESS_LIST = 20           # skaters listed; with dress rates about 18 of them play
DRESS_LISTED = 0.985      # share of a team's shots taken by listed skaters (17.7 of 18 dressed)
# Bumped when the sim's level changes enough that results graded on the old numbers
# should not train the calibration curve (sim_cal.MIN_SIM_V). 2: Dec 2026, dress rates.
# 4: Dec 19 2026, assists no longer short for a team's top scorers (aOwn).
# 5: Dec 19 2026, team shots, totals and saves no longer too spread out (gkShot, paceK).
# 6: Dec 19 2026, team goals no longer short (teamLvl) and regulars' shots 2% lower (sogLvl).
VERSION = 6


def dress_rate(played_dates, team_dates):
    """Share of his team's recent games a skater dressed for (0-1), counted over the
    DRESS_GAMES team games up to the last one he played, from when he joined the team.
    A current absence is not counted: that is the injury report's job."""
    rate, k = DRESS_PRIOR
    played = sorted(set(played_dates or []))
    if not played:
        return rate
    seen = set(played)
    window = [d for d in (team_dates or []) if played[0] <= d <= played[-1]][-DRESS_GAMES:]
    got = len([d for d in window if d in seen])
    return r2(min(1.0, (got + rate * k) / (len(window) + k)), 3)


def league_extras(sk, gl, tb, games):
    """League rates the save % and the team goal totals don't share.

    gk: goals per shot a goalie faces. eng: empty-net goals per game (skater goals minus goals
    scored on a goalie). so: shootout winner goals per game (team goals minus skater goals)."""
    team_g = sum(num(r["goals"]) for r in tb)
    skater_g = sum(z(num(r.get("goals"))) for r in sk)
    gk_sa = sum(num(r.get("shots_against")) for r in gl)
    gk_ga = sum(max(0.0, num(r.get("shots_against")) - num(r.get("saves"))) for r in gl)
    if not games or not gk_sa or not skater_g:
        return {"gk": 0.104, "eng": 0.40, "so": 0.09}
    return {"gk": gk_ga / gk_sa, "eng": max(0.0, (skater_g - gk_ga) / games),
            "so": max(0.0, (team_g - skater_g) / games)}


def empty_net_goals(margin, rng, eng_target, p_pull1=0.95, p_pull2=0.55, p_trail=0.08):
    """Sequential late empty-net model.

    State is the current margin. Each step the trailing team may pull
    (prob depends on margin), then either ties/cuts it 6-on-5 or concedes
    an empty-net goal; margin updates and pull decision is re-evaluated.
    Leader-goal probability per pull step is calibrated so total extra
    goals per game match eng_target approximately.

    Returns (home_extra, away_extra, home_empty_net, away_empty_net).
    The first pair is every extra goal (6-on-5 and empty-net) and is what
    the score uses. The second pair is only goals into an empty net.
    """
    m0 = np.asarray(margin, dtype=float).copy()
    n = int(m0.shape[0])
    home = np.zeros(n); away = np.zeros(n)
    home_eng = np.zeros(n); away_eng = np.zeros(n)
    if n == 0:
        return home, away, home_eng, away_eng
    # Calibrate per-step leader goal prob: expected pulls roughly from
    # initial margin distribution; solve by simple scaling.
    pulled0 = ((np.abs(m0) == 1) * p_pull1 + (np.abs(m0) == 2) * p_pull2)
    exp_pulls = float(pulled0.mean()) if n else 0.0
    # Each pull step: trail goal p_trail, leader goal p_lead, else clock ends.
    # Expected steps per initial pull ~1.15 due to margin-2 -> margin-1 chains.
    target_lead = max(0.0, float(eng_target) - p_trail * exp_pulls)
    p_lead = target_lead / max(exp_pulls * 1.35, 1e-6) if exp_pulls else 0.0
    p_lead = min(0.85, max(0.0, p_lead))
    m = m0.copy()
    active = np.ones(n, dtype=bool)
    for _step in range(4):
        if not active.any():
            break
        pull_p = np.where(np.abs(m) == 1, p_pull1, np.where(np.abs(m) == 2, p_pull2, 0.0))
        pulled = active & (rng.random(n) < pull_p)
        if not pulled.any():
            break
        u = rng.random(n)
        trail_goal = pulled & (u < p_trail)
        lead_goal = pulled & (u >= p_trail) & (u < p_trail + p_lead)
        # Trailing team scores 6-on-5: the goalie is still in the net, so this
        # is a shot and a goal against him. It is not an empty-net goal.
        home += np.where(trail_goal & (m < 0), 1, 0)
        away += np.where(trail_goal & (m > 0), 1, 0)
        m = m + np.where(trail_goal & (m < 0), 1, 0) - np.where(trail_goal & (m > 0), 1, 0)
        # Leader scores into the empty net: no goalie, so it is not a save or a goal against.
        home_lead = lead_goal & (m > 0)
        away_lead = lead_goal & (m < 0)
        home += np.where(home_lead, 1, 0)
        away += np.where(away_lead, 1, 0)
        home_eng += np.where(home_lead, 1, 0)
        away_eng += np.where(away_lead, 1, 0)
        m = m + np.where(home_lead, 1, 0) - np.where(away_lead, 1, 0)
        # No goal on a pull step usually means clock ran out; tied games stop.
        active = (trail_goal | lead_goal) & (m != 0) & (np.abs(m) <= 2)
    # (all extras, true empty-net goals only). 6-on-5 is all minus empty-net.
    return home.astype(float), away.astype(float), home_eng.astype(float), away_eng.astype(float)

TOI_TIERS = {"F": (11.0, 14.0, 17.0), "D": (17.0, 20.0, 23.0)}


def toi_tier(pos, toi):
    """'F0'..'F3' / 'D0'..'D3': position plus which band of ice time a skater averages."""
    cuts = TOI_TIERS["D" if pos == "D" else "F"]
    return ("D" if pos == "D" else "F") + str(sum(1 for c in cuts if float(toi or 0) >= c))


def shrunk_sh(goals, shots, prior, pseudo=60.0):
    """Shooting rate pulled toward `prior` by `pseudo` shots. Forwards and defensemen do not share a prior."""
    return (float(goals) + float(prior) * pseudo) / (float(shots) + pseudo)


def match_goalie(lst, info):
    """Sim goalie id for an ESPN probable ``{id, name}``, skipping anyone ruled out."""
    if not lst or not isinstance(info, dict):
        return None
    healthy = [x for x in lst if not x.get("out")]
    pool = healthy or list(lst)
    pid = str(info.get("id") or "")
    if pid:
        for x in pool:
            if str(x.get("id")) == pid and not x.get("out"):
                return x["id"]
    from .common import norm
    want = norm(info.get("name") or "")
    if want:
        for x in pool:
            if norm(x.get("n")) == want and not x.get("out"):
                return x["id"]
    return None


def _context_keys(name, abbr):
    """Full name, abbreviation, ``core.tkey`` nickname, and multi-word nickname.

    Both Utah names share ``UTA``, so a board keyed ``club`` still matches a
    game labeled Mammoth, and the reverse.
    """
    keys = []

    def add(key):
        key = " ".join(str(key or "").split())
        if key and key not in keys:
            keys.append(key)

    if abbr:
        add(abbr)
        add(str(abbr).lower())
    names = []
    if name:
        names.append(name)
    if abbr:
        for full, ab in TEAMS.items():
            if ab == abbr and full not in names:
                names.append(full)
    try:
        from names import team_match_keys
    except Exception:
        team_match_keys = lambda s: [str(s or "").lower()]
    try:
        from core import tkey
    except Exception:
        tkey = None
    for nm in names:
        for key in team_match_keys(nm):
            add(key)
        if tkey is not None:
            add(tkey(nm))
    return keys


def starters_from_context(D, g, ctx, home_name=None, away_name=None):
    """``{team abbr: sim goalie id}`` from ESPN ``probable_ids`` / ``probable_status``.

    Confirmed and probable starters are both named. Keys may be the full team
    name, the sim abbreviation, or the board nickname (``core.tkey``, including
    multi-word nicknames such as ``maple leafs`` and ``golden knights``). An
    out, IR or suspended goalie is left unset so ``starter_mixture`` draws the
    next healthy goalie. Returns None when the context names nobody the sim
    can use.
    """
    ctx = ctx or {}
    pids = ctx.get("probable_ids") or {}
    if not pids or not g:
        return None
    pids_l = {str(k).strip().lower(): v for k, v in pids.items()}
    status_l = {str(k).strip().lower(): str(v or "").strip().lower()
                for k, v in (ctx.get("probable_status") or {}).items()}
    sides = []
    if g.get("home"):
        sides.append((g["home"], home_name))
    if g.get("away"):
        sides.append((g["away"], away_name))
    goalie, seen = {}, set()
    for ab, name in sides:
        if not ab or ab in seen:
            continue
        keys = _context_keys(name, ab)
        info = None
        for tk in keys:
            cand = pids_l.get(str(tk).strip().lower())
            if isinstance(cand, dict):
                info = cand
                break
        if not isinstance(info, dict):
            continue
        # Any alias marked out, IR, or suspended hides a confirmed key for the same team.
        if any(status_l.get(str(tk).strip().lower(), "") not in ("", "confirmed", "probable")
               for tk in keys):
            continue
        gid = match_goalie((D.get("goalies") or {}).get(ab) or [], info)
        if gid is not None:
            goalie[ab] = gid
            seen.add(ab)
    return goalie or None


def starter_mixture(lst, confirmed_id=None, rest=None):
    """(goalie, weight) pairs. One pair when the starter is named or has taken most of the recent starts.

    Two goalies split the weight when neither has 75% of the recent starts. A confirmed
    id (the user, or an announced starter) is a single weight, unless that goalie is
    out, on injured reserve, or suspended: then the mixture is whoever can play.
    The betting gate still waits until both NHL starters are confirmed; this only
    stops the sim from pretending a guess is certain.
    """
    if not lst:
        return []
    healthy = [x for x in lst if not x.get("out")]
    pool = healthy if healthy else list(lst)
    if confirmed_id:
        cid = str(confirmed_id)
        g = next((x for x in pool if str(x.get("id")) == cid and not x.get("out")), None)
        if g is not None:
            return [(g, 1.0)]
    ordered = list(pool)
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


# Dec 2026 walk-forward (245 games): ice time was outside the sim's middle 80% in 31% of
# skater-games at toiSd 0.10 and 20% at 0.13. A skater's own shot night was drawn far
# wider than it is (gamma k 6): with k 30 the chance of going over his usual shots moved
# from 2 points low to within half a point, with better Brier and CRPS. OLD_SHAPE is the
# earlier set, for side-by-side replays.
OLD_SHAPE = {"toiSd": 0.1, "sogK": 6, "dress": False, "tierPrior": False, "prFloor": 0.05, "goalLvl": 1.0,
             "aOwn": False, "gkShot": 15, "paceK": 30, "teamLvl": 1.0, "sogLvl": 1.0}
# Dec 19 2026: the shared game noise (pace, paceK) and each team's shot night (gkShot) made a
# team's shots three times as spread out as real games (variance 102 against 35 left over
# after the sim's own miss) and game totals and goalie saves too wide with them. Both are
# now light (200, from 30 and 15); goalLvl 0.95 (from 0.93) keeps skater points level.
# Later Dec 19 2026 (walk-forward, 2025-26 every 3rd day Nov-Apr and 2026-27 Oct 25-Dec 18, 550
# games): team goals came out 0.37 and 0.13 a game short of the box scores while the listed
# skaters' goals were level, because only listed skaters scored. teamLvl 1.04 adds goals by
# depth players and call-ups to the team score, no one's prop: Over 6.5 called 40.0% -> 43.5%
# (went 47.8%) and 42.0% -> 45.4% (went 46.7%), total CRPS better both seasons, props unchanged.
# Regulars' shots ran 1-2.5% high and their Over at their own average 1 point high in both
# seasons; sogLvl 0.98 moves 2% of those shots to depth players (same team shots, saves, goals).
DEFAULTS = {"a0": 0.05, "a1": 0.2, "hfa": 0.06, "kShrink": 150, "toiSd": 0.13, "sogK": 30, "gkShot": 200, "paceK": 200,
            "astPerGoal": 1.7,
            "shK": 150, "mw": 0, "oppW": 1, "b2b": 0.04,
            "eng": True, "engPull": 0.65, "engLead": 0.16, "engTrail": 0.06,
            "gkMix": True, "blowToi": 0.04, "prFloor": 0.05, "tierPrior": True, "goalLvl": 0.95, "aOwn": True,
            "teamLvl": 1.04, "sogLvl": 0.98, "keep_full": False}


def _cat(rng, W, mask):
    """For runs where mask is set, pick a column of W (runs x players) in proportion to its weights."""
    idx = np.flatnonzero(mask)
    return idx, _pick(rng, np.cumsum(W[idx], axis=1))


def _pick(rng, c):
    """One column per row of the running totals c, in proportion to the weights."""
    u = rng.random(len(c)) * c[:, -1]
    return np.minimum((c < u[:, None]).sum(axis=1), c.shape[1] - 1)


def blowout_toi(mj, m_exp, lead, rate):
    """Ice time after the blowout cut: leading stars (expected TOI >= 17)
    lose up to 18% when the lead passes 2, and the cut minutes are
    redistributed to the rest of the bench so team TOI is preserved.
    Applied to mj BEFORE stats are drawn, so the cut actually reaches
    shots/goals/blocks instead of only relabelling the toi column."""
    mj = np.asarray(mj, dtype=float)
    m_exp = np.asarray(m_exp, dtype=float)
    cut = np.clip(rate * np.maximum(0.0, np.asarray(lead, dtype=float) - 2), 0, 0.18)
    if not np.any(cut) or mj.size == 0:
        return mj
    star = (m_exp >= 17)[:, None]
    out = mj * np.where(star, 1.0 - cut[None, :], 1.0)
    cut_total = (mj - out).sum(axis=0)
    bench_total = np.where(star, 0.0, mj).sum(axis=0)
    gain = np.where(bench_total > 0, cut_total / np.where(bench_total > 0, bench_total, 1.0), 0.0)
    out = np.where(star, out, out * (1.0 + gain[None, :]))
    return out


def _own_night(rng, o, shape):
    """A skater's own shooting night (mean 1). sogBell: a bell curve with spread
    1/sqrt(sogK) in place of the right-leaning gamma."""
    k = float(o.get("sogK", 6) or 6)
    if not o.get("sogBell"):
        return rng.gamma(k, 1 / k, shape)
    x = np.maximum(0.05, 1.0 + rng.standard_normal(shape) / np.sqrt(k))
    return x / x.mean()


def simulate(D, g, n=10000, seed=None, out=None, goalie=None, **kw):
    o = {**DEFAULTS, **kw}
    GL = float(o.get("goalLvl", 1.0) or 1.0)
    if seed is None:
        from .common import game_seed
        seed = game_seed("NHL", g.get("id"), g.get("home"), g.get("away"), g.get("day"))
    rng = np.random.default_rng(seed)
    L, out = D["lg"], out or {}
    is_out = lambda p: out[p["id"]] if p["id"] in out else p.get("out")
    is_q = lambda p: still_questionable(p, out)     # a posted lineup settles a questionable tag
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
        roster = [p for p in D["players"].get(s["t"], [])
                  if p["missed"] <= 5 or (out or {}).get(p["id"]) is False]   # lineup says he's back
        s["act"] = [p for p in roster if not is_out(p)][:(DRESS_LIST if o.get("dress", True) else 18)]
        # Skater injury shot impact: teammates do not absorb 100% of lost
        # shots. Team shot total falls by ~35% of the lost shot share;
        # questionable skaters count at play probability when qMix is on.
        def _shot_share(p_):
            try:
                return float(p_.get("rate", {}).get("sog") or 0) * float(p_.get("toi") or 0)
            except Exception:
                return 0.0
        total_share = sum(_shot_share(p_) for p_ in roster) or 1.0
        lost_share = sum(_shot_share(p_) for p_ in roster if is_out(p_)) / total_share
        q_share = 0.0
        if o.get("qMix", True):
            q_share = sum(_shot_share(p_) * (1 - float(p_.get("pp") or 0.75))
                          for p_ in s["act"] if is_q(p_)) / total_share
        s["shots"] *= max(0.82, 1.0 - 0.35 * lost_share - 0.35 * q_share)
        s["eGoals"] = s["shots"] * s["pGoal"]
    if o["mw"] > 0 and g.get("total") is not None and not o.get("_pilot"):
        # Lean toward the books by what their price says the average total is, not by the line
        # itself: a 6.5 line priced even means an average a bit under 6.5, and the sim's own
        # empty-net and tie goals come on top of the goals scored on a goalie. A small run of
        # the sim's own game gives its average and its chance at the line; the books' chance
        # moves that average along the sim's own spread of totals.
        pilot = simulate(D, g, n=min(n, 6000), seed=seed + 101, out=out, goalie=goalie,
                         **{**kw, "mw": 0, "_pilot": True})
        tot = pilot["total"].astype(float)
        mean_sim, sd_sim = float(tot.mean()), float(tot.std()) or 1.0
        # fairO is the books' no-push chance; count a push as half (as the
        # NFL sim does) so a whole-number total isn't read as an Under lean
        p_sim = float(np.mean(tot > g["total"])) + 0.5 * float(np.mean(tot == g["total"]))
        p_sim = min(max(p_sim, 0.02), 0.98)
        fair = min(max(float(g.get("fairO") if g.get("fairO") is not None else 0.5), 0.02), 0.98)
        from statistics import NormalDist
        nd = NormalDist()
        market_mean = mean_sim + (nd.inv_cdf(fair) - nd.inv_cdf(p_sim)) * sd_sim
        want = (1 - o["mw"]) * mean_sim + o["mw"] * market_mean
        on_goalie = pilot["eh"] + pilot["ea"]
        extras = mean_sim - on_goalie          # empty-net and tie goals the pilot added
        f = max(0.5, min(1.6, (want - extras) / on_goalie)) if on_goalie > 0 else 1.0
        for s in sides:
            s["shots"] *= f ** 0.5; s["pGoal"] *= f ** 0.5; s["eGoals"] = s["shots"] * s["pGoal"]
    PA = D["posAvg"]
    for s in sides:
        act = s["act"]
        m = [p["toi"] for p in act]
        # A skater counts for the share of nights he dresses (dress), so the ice time
        # and the team's shots go to the skaters who will be on the ice.
        # With injuries already taken out, a skater whose record says he dresses 60-85% of the
        # time is in the lineup 87-89% of the time: the floor is what those skaters did.
        pr_lo = float(o.get("prFloor", DEFAULTS["prFloor"]))
        pr = [min(1.0, max(pr_lo, float(p.get("pr", 1.0)))) if o.get("dress", True) and not is_q(p) else 1.0
              for p in act]
        for pos in ("F", "D"):
            idx = [i for i, p in enumerate(act) if p["pos"] == pos]
            want = 12 * 15.2 if pos == "F" else 6 * 20.3
            have = jsum(m[i] * pr[i] for i in idx) or 1
            # Skaters who dress play their own ice time: 17.6 minutes against a 17.6
            # average over those 195 games. Stretching a short or part-time list to fill
            # the position's minutes put them 10% over, so the fill is held near 1.
            scale = min(max(want / have, 0.9), 1.0) if o.get("dress", True) else want / have
            for i in idx:
                m[i] *= scale
        s["mExp"] = np.array(m, dtype=float)
        s["pr"] = pr
        s["rate"] = []
        for p in act:
            k = p["mins"] / (p["mins"] + o["kShrink"])
            pa = (PA.get(p.get("tier")) if o.get("tierPrior", True) else None) or PA[p["pos"]]
            s["rate"].append({st: k * p["rate"][st] + (1 - k) * pa[st] for st in _SK})
        e_s = jsum(s["rate"][i]["sog"] * m[i] * pr[i] for i in range(len(act))) or 1
        if o.get("dress", True):
            e_s /= DRESS_LISTED     # call-ups not on the list take their share of the shots
        s["sScale"] = s["shots"] / e_s
        s["shp"] = np.array([p["shp"] for p in act], dtype=float)
        # Defensemen shoot about 6% and forwards about 12%. A shared 9.5% prior
        # pulled defensemen up and forwards down. The rates are the shots and goals
        # already in this build, which stops at `today`.
        if o.get("posSh", True) and D.get("posSh"):
            s["shp"] = np.array([
                shrunk_sh(p.get("raw_g") or 0, p.get("raw_sog") or 0,
                          ((D.get("tierSh") or {}).get(p.get("tier")) if o.get("tierPrior", True) else None)
                          or D["posSh"].get(p["pos"], 0.095))
                for p in act], dtype=float)
        # Player shooting rates are shrunk toward a prior, so their goals add up short of
        # the team total. The team total (shots × team shooting, goalie-adjusted) matches
        # the league. Scale the player rates up to that total, leaving the empty-net mean
        # out so the late pull does not get counted twice.
        sog_exp = s["mExp"] * np.array(pr, dtype=float) * np.array([r["sog"] for r in s["rate"]], dtype=float) * s["sScale"]
        pg_bar = np.minimum(0.35, s["shp"] * s["pGoal"] / (L["sh"] or 1))
        exp_g = float(np.sum(sog_exp * pg_bar))
        # pGoal is goals per shot a goalie faces, so empty-net goals are not in it (they are added
        # below). The overtime goal is in those rates but comes back as the tie goal below, so
        # take its share out here to count it once.
        ot = max(0.0, TIE_RATE - L.get("so", 0.09)) / 2 if o.get("ties", True) else 0.0
        s["goalScale"] = goal_scale(exp_g, max(0.05, s["eGoals"] - ot)) if o.get("matchTeam", True) else 1.0

    N = n
    pace = rng.gamma(o["paceK"], 1 / o["paceK"], N)
    # Ice time for both sides first, so the blowout TOI cut can be applied
    # before any stats are drawn. The lead that drives the cut is a proxy
    # score drawn from each side's expected goals at this run's pace/shot
    # factor (the real score is not known until the stats exist, and
    # cutting toi after the fact left shots/goals untouched).
    for s in sides:
        P = len(s["act"])
        s["_tf"] = rng.gamma(o["gkShot"], 1 / o["gkShot"], N)
        mexp = s["mExp"][:, None]
        mj = mexp * np.exp(o["toiSd"] * rng.standard_normal((P, N)) - o["toiSd"] ** 2 / 2)
        played = [None] * P
        if o.get("qMix", True):
            for j, p_ in enumerate(s["act"]):
                pp = float(p_.get("pp") or 0.75) if is_q(p_) else 1.0
                if pp < 1.0:
                    on = rng.random(N) < pp
                    played[j] = on
                    mj[j] = np.where(on, mj[j] * 0.88, 0.0)
        for j in range(P):
            if played[j] is None and s["pr"][j] < 1.0:
                on = rng.random(N) < s["pr"][j]      # a healthy-scratch night
                played[j] = on
                mj[j] = np.where(on, mj[j], 0.0)
        s["played"] = played
        s["_mj"] = mj
    # Proxy drawn unconditionally so toggling blowToi keeps common random numbers.
    proxy = [rng.poisson(np.maximum(s["eGoals"] * pace * s["_tf"], 0.0)) for s in sides]
    if o.get("blowToi"):
        for i, s in enumerate(sides):
            s["_mj"] = blowout_toi(s["_mj"], s["mExp"], proxy[i] - proxy[1 - i],
                                   o["blowToi"])
    for s in sides:
        P = len(s["act"])
        tf, mj = s["_tf"], s["_mj"]
        R = s["rate"]
        rs = lambda k: np.array([r[k] for r in R], dtype=float)[:, None]
        sog = rng.poisson(np.maximum(0, rs("sog") * mj * s["sScale"] * float(o.get("sogLvl", DEFAULTS["sogLvl"]))
                                     * pace * tf * _own_night(rng, o, (P, N))))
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
            pg = np.minimum(0.35, s["shp"][:, None] * p_run / D["lg"]["sh"] * s.get("goalScale", 1.0) * GL)
        else:
            pg = np.minimum(0.35, s["shp"] * s["pGoal"] / D["lg"]["sh"] * s.get("goalScale", 1.0) * GL)[:, None]
        SL = float(o.get("sogLvl", DEFAULTS["sogLvl"]) or 1.0)
        if SL != 1.0:
            pg = np.minimum(0.35, pg / SL)   # sogLvl moves shots, not goals: a listed skater keeps his goals
        goals = rng.binomial(sog, np.broadcast_to(pg, sog.shape))
        blk = np.minimum(255, rng.poisson(np.maximum(0, rs("blk") * mj * pace * rng.gamma(4, 1 / 4, (P, N)))))
        hit = np.minimum(255, rng.poisson(np.maximum(0, rs("hit") * mj * rng.gamma(3, 1 / 3, (P, N)))))
        aw = rs("a")
        if o.get("aOwn", True) and P:
            # A skater cannot assist his own goals, so his assists come only from the rest of
            # the team's. His season assist rate was earned the same way, so his weight is
            # lifted by the share of goals he scores himself; without this a team's top
            # scorers came out 12-15% short on assists (Dec 2026 walk-forward).
            gw = rs("g")[:, 0] * s["mExp"]
            gsh = gw / max(float(gw.sum()), 1e-9)
            aw = aw / np.maximum(0.5, 1 - gsh)[:, None]
        s["sw"] = (aw * mj).T                                    # N x P assist weights (rate x ice time this game)
        s["hsog"], s["hg"], s["hblk"], s["hhit"], s["toi"] = sog, goals, blk, hit, mj
        s["shotsI"] = sog.sum(axis=0)
        if SL < 1.0:
            # the shots sogLvl took off the listed regulars go to depth players: same team shots and saves
            s["shotsI"] = s["shotsI"] + rng.poisson(np.maximum(0, (1 / SL - 1) * s["shotsI"]))
        if o.get("dress", True):
            # The shots left for skaters not on the list still reach the other goalie.
            s["shotsI"] = s["shotsI"] + rng.poisson(np.maximum(0, s["shots"] * (1 - DRESS_LISTED) * pace * tf))
        # Goals by skaters the sim doesn't list or credit (depth players, call-ups): real goals
        # for the team score, no one's prop. Without them team goals came out short of the
        # box scores while the listed skaters' goals were level (Dec 19 2026 walk-forward).
        TL = float(o.get("teamLvl", DEFAULTS["teamLvl"]) or 1.0)
        s["unl"] = (rng.poisson(np.maximum(0, (TL - 1) * float(np.mean(goals.sum(axis=0)))
                                           * np.asarray(pace * tf, float) / max(float(np.mean(pace * tf)), 1e-9)),
                                size=N).astype(np.int64) if TL > 1 else np.zeros(N, dtype=np.int64))
        s["shotsI"] = s["shotsI"] + s["unl"]
        s["score"] = goals.sum(axis=0) + s["unl"]
    # Empty-net goals count for the total, the team total, and the puck line. They are
    # real goals, so one skater on that side is credited. Shootouts are still separate.
    def credit(s, extra):
        """Give each added goal to a skater on that side, by shots x ice time."""
        if not len(s["act"]):
            s["score"] = s["score"] + extra
            return
        wts = np.array([s["rate"][j]["sog"] * float(s["mExp"][j]) for j in range(len(s["act"]))])
        W0 = np.broadcast_to(np.maximum(wts, 1e-6), (N, len(wts)))
        # Weight by that run's ice time, so a skater who didn't dress (TOI 0)
        # can't score the empty-net or OT goal (Dec 24 2026 review).
        rates = np.array([s["rate"][j]["sog"] for j in range(len(s["act"]))])
        toi = s.get("toi")
        if toi is not None and np.shape(toi) == (len(wts), N):
            W = (np.maximum(rates, 1e-6)[:, None] * np.asarray(toi, dtype=float)).T
            W = np.where(W.sum(axis=1, keepdims=True) > 0, W, W0)
        else:
            W = W0
        for q in range(int(np.max(extra)) if len(extra) else 0):
            mask = extra > q
            if mask.any():
                idx, j = _cat(rng, W, mask)
                np.add.at(s["hg"], (j, idx), 1)
                # the scoring shot counts in his shots on goal (empty net and OT included);
                # goalie saves come from shotsI, not from these
                np.add.at(s["hsog"], (j, idx), 1)
        s["score"] = s["hg"].sum(axis=0) + s.get("unl", 0)
    # Empty-net goals count for the total, the team total, the puck line and player goals.
    for s in sides:
        s["eng_goals"] = np.zeros(N); s["ot_goals"] = np.zeros(N)
    if o.get("eng", True):
        home_x, away_x, home_eng, away_eng = empty_net_goals(
            sides[0]["score"] - sides[1]["score"], rng, L.get("eng", 0.40))
        for extra, eng, s in ((home_x, home_eng, sides[0]), (away_x, away_eng, sides[1])):
            # True empty-net goals were not shots. A 6-on-5 goal was, on the
            # goalie who stayed in. Both count for the score and for a skater.
            s["eng_goals"] = np.asarray(eng, dtype=float)
            s["six_on_five"] = np.asarray(extra - eng, dtype=float)
            credit(s, extra)
    # A tie after 60 minutes ends with one more goal for the winner: in overtime (a skater scores
    # it) or the shootout (books count the winner as one goal, player props don't).
    tie = sides[0]["score"] == sides[1]["score"]
    pH = sides[0]["eGoals"] / (sides[0]["eGoals"] + sides[1]["eGoals"])
    hw = rng.random(N) < pH
    tie_rate = float(tie.mean())
    p_ot = min(1.0, max(0.0, 1 - L.get("so", 0.09) / tie_rate)) if tie_rate else 0.0
    in_ot = rng.random(N) < p_ot
    for k, s in enumerate(sides):
        won = tie & (hw if k == 0 else ~hw)
        s["score_reg"] = s["score"].copy()
        if o.get("ties", True):
            s["ot_goals"] = (won & in_ot).astype(float)
            credit(s, (won & in_ot).astype(int))
            s["score_count"] = s["score"].copy()  # reg + ENG + OT, no shootout
            s["score"] = s["score"] + (won & ~in_ot)
        else:
            s["score"] = s["score"] + won
            s["score_count"] = s["score"].copy()
    # assists on each goal (by assist rate x ice time, never the scorer)
    for s in sides:
        P = len(s["act"])
        ha = np.zeros((P, N), dtype=np.int64)
        C = np.cumsum(s["sw"], axis=1) if P else None      # each run's running assist weights
        for j in range(P):
            gj = s["hg"][j]
            for q in range(int(gj.max()) if P else 0):
                u1, u2 = rng.random(N), rng.random(N)
                g_ = np.flatnonzero(gj > q)                 # only the runs where he scored
                na = np.where(u1[g_] < o["a0"], 0, np.where(u2[g_] < o["a1"], 1, 2))
                used = np.full(N, -1)
                for a in range(2):
                    idx = g_[na > a]
                    if not len(idx):
                        continue
                    x = _pick(rng, C[idx])
                    bad = (x == j) | (x == used[idx])
                    if bad.any():
                        x[bad] = _pick(rng, C[idx[bad]])
                    ok = (x != j) & (x != used[idx])
                    np.add.at(ha, (x[ok], idx[ok]), 1)
                    used[idx[ok]] = x[ok]
        s["ha"] = ha
        s["hpts"] = s["hg"] + ha
    for k, s in enumerate(sides):
        opp = sides[1 - k]
        og = opp["hg"].sum(axis=0) if len(opp["act"]) else 0
        # shotsI is from before the pull. An empty-net goal is not a shot and
        # not a goal on this goalie. A 6-on-5 goal is both. The old code
        # subtracted every extra goal and added no shot, so those two misses
        # canceled and the save total was already right. Add the 6-on-5 shot
        # and subtract only the empty-net goal, which keeps that total.
        six = opp.get("six_on_five", 0)
        goals_on_goalie = np.maximum(0, og + opp.get("unl", 0) - opp.get("eng_goals", 0))
        shots_on_goalie = opp["shotsI"] + opp.get("ot_goals", 0) + six
        s["hsv"] = np.clip(shots_on_goalie - goals_on_goalie, 0, 255)
        # Starter-specific saves: if own goalie is questionable, saves only
        # count in runs he starts (conditional prop pricing).
        own_pp = None
        if o.get("qMix", True) and s.get("goalie") and s["goalie"].get("q"):
            own_pp = float(s["goalie"].get("pp") or 0.75)
        s["goalie_played"] = (rng.random(N) < own_pp) if own_pp and own_pp < 1 else None
    for s in sides:
        stats = []
        for j in range(len(s["act"])):
            st = {"hsog": s["hsog"][j], "hg": s["hg"][j], "ha": s["ha"][j], "hpts": s["hpts"][j],
                  "hblk": s["hblk"][j], "hhit": s["hhit"][j], "toi": s["toi"][j]}
            mask = (s.get("played") or [None] * len(s["act"]))[j]
            if not o.get("keep_full") and mask is not None and mask.any():
                st = {k: v[mask] for k, v in st.items()}
            stats.append(st)
        s["stats"] = stats
        hsv = s["hsv"]
        if (not o.get("keep_full") and s.get("goalie_played") is not None
                and s["goalie_played"].any()):
            hsv = hsv[s["goalie_played"]]
        s["gStats"] = {"hsv": hsv}
    # Every full-game market settles on the final score, the shootout winner's goal included
    # (books and Kalshi credit him one goal). Until Dec 20 2026 totals and puck lines used the
    # score without it ("counting"), which read about one game in ten a goal low. The counting
    # numbers are kept for the record; player stats never include the shootout.
    margin = (sides[0]["score"] - sides[1]["score"]).astype(np.int16)
    margin_counting = (sides[0]["score_count"] - sides[1]["score_count"]).astype(np.int16)
    total_final = (sides[0]["score"] + sides[1]["score"]).astype(np.int16)
    total = total_final
    total_counting = (sides[0]["score_count"] + sides[1]["score_count"]).astype(np.int16)
    return {"N": N, "sides": sides, "margin": margin, "margin_ml": margin,
            "margin_counting": margin_counting, "total": total,
            "total_final": total_final, "total_counting": total_counting,
            "eh": sides[0]["eGoals"], "ea": sides[1]["eGoals"]}
