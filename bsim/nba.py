"""NBA: data prep from ESPN box scores (sportsdataverse) + Monte Carlo game and player simulation.
Port of Betting Sim's nba.js. The simulation is vectorised over runs with numpy."""
from datetime import date

import numpy as np

from .common import num, z, r2, parse_csv, days_between, jsum, still_questionable, today_et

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


MIN_GAMES, MIN_DECAY = 10, 0.85     # a player's minutes: his last games, newest counting most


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
        recent = pl[-MIN_GAMES:]
        for i, r in enumerate(recent):
            wt = MIN_DECAY ** (len(recent) - 1 - i)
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
        p["pr"] = play_rate([r["game_date"] for r in pl if r["team_abbreviation"] == team], td, p["min"])
        for s in STATS:
            p["rate"][s] = tot[s] / mins if mins > 0 else 0
        rm = 0.0
        rt = {s: 0.0 for s in STATS}
        for r in recent:
            rm += num(r["minutes"])
            for s in STATS:
                rt[s] += z(num(r[_STAT_COL[s]]))
        p["rrate"] = {s: (rt[s] / rm if rm > 0 else p["rate"][s]) for s in STATS}
        # The same rates with newer games counting more (a game RATE_HALF games back counts half).
        hm, ht = 0.0, {s: 0.0 for s in STATS}
        for i, r in enumerate(pl):
            wt = 0.5 ** ((len(pl) - 1 - i) / RATE_HALF)
            hm += wt * num(r["minutes"])
            for s in STATS:
                ht[s] += wt * z(num(r[_STAT_COL[s]]))
        p["hrate"] = {s: (ht[s] / hm if hm > 0 else p["rate"][s]) for s in STATS}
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
# Dec 2026 walk-forward on 477 games (2025-26 and 2026-27 to Dec 16), public box scores,
# each game simulated from what was known that morning (scripts/sim_walkforward.py):
# - minSd 0.13 -> 0.22 on a bell curve (minBell). A rotation player's minutes landed
#   outside the sim's middle 80% in 40% of games once the level was right (20% under,
#   20% over); now 21%.
# - The spread that used to sit in the per-minute draws moves to the minutes, so those
#   draws tighten (gk x1.5), and a player's own scoring night is a bell curve with
#   k 11 (ptsBell) in place of a right-leaning gamma with k 6.1: real scoring had more
#   bad nights and fewer monster ones than the gamma drew.
# Second pass, same games (314 of them held out from every choice below):
# - elastic / prLift / outShare 0: who gets the minutes when a team is short. The sim
#   handed an absent player's minutes to teammates at his position and then stretched
#   everyone alike. In the box scores starters play their own minutes however short the
#   team is (0.96-1.02 of average), 20-28 minute players take about half a share, and
#   the bench takes two to three shares and gets into more games. fill_minutes does
#   that. Minutes error 4.93 -> 4.43 a player, Pts+Reb+Ast error 6.58 -> 6.40, and every
#   stat's Brier and CRPS improved on the held-out games.
# - minAbs 5.2: minutes miss by about the same number of minutes for every role (6.3
#   measured, 34-minute starters to 8-minute reserves), not by the same percentage.
# - ptsLean 0.2: the scoring night leans toward bad nights. With all three, points beat
#   the sim's median 52.4% of the time before and 50.7% after, and the Over chance went
#   from 2.3 points low to 1.0.
# Dec 30 2026, when a teammate is out (SIM_REVIEW.md "Who gets an absent player's minutes"):
# - posTilt 0.4 / posPad 30: his minutes lean toward the bench at his own position, fit on
#   2024-25 and 2025-26 and held out on 2026-27. 0.8 and up made minutes worse.
# - qPlan: on the runs a questionable player sits, teammates are planned as if he were out.
# OLD_SHAPE is the set before both passes, kept so scripts can replay it side by side.
OLD_SHAPE = {"minSd": 0.13, "minBell": False, "ptsBell": False, "rot": False,
             "minAbs": None, "ptsLean": 0.0, "elastic": None, "prLift": 0.0, "outShare": 0.6, "astUp": 0.0, "fg3Up": 0.0, "rateHalf": False,
             "minSlope": 0.0, "minHi": 1.0, "ptsRole": 0.0, "statRole": 0.0, "leanRole": 0.0, "ptsTilt": 0.0,
             "gk": {"pts": 6.1, "reb": 11.5, "ast": 11.6, "fg3m": 8.6, "stl": 4.3, "blk": 4.8, "tov": 7.8}, "gameSd": 0.0, "sideSd": 0.0, "posTilt": 0.0, "qPlan": False}
DEFAULTS = {"hfa": 2.4, "b2b": 0.75, "mw": 0, "injF": 0, "injM": 0.5, "kShrink": 40, "recW": 0.35, "minSd": 0.22, "exitP": 0.02,
            "minBell": True, "ptsBell": True, "rot": True,
            "minAbs": 5.2, "ptsLean": 0.2, "elastic": (30.0, 0.7), "prLift": 2.0, "outShare": 0.0, "astUp": 0.75, "fg3Up": 0.75, "rateHalf": True,
            "minSlope": 0.14, "minHi": 0.55, "ptsRole": 1.5, "statRole": 2.0, "leanRole": 1.5, "ptsTilt": 0.03,
            "blow": 0.60, "benchBlow": 0.15, "posTilt": 0.4, "posPad": 30.0, "qPlan": True,
            "gk": {"pts": 11.0, "reb": 17.25, "ast": 17.4, "fg3m": 12.9, "stl": 6.45, "blk": 7.2, "tov": 11.7},
            "teamK": 40,
            "ppSd": 0.065, "possSd": 3.5, "oppW": 1, "freshN": 1,
            "gameSd": 3.9, "sideSd": 6.4, "keep_full": False}


# Bumped when the sim's level or spread changes enough that results graded on the old
# numbers should not train the calibration curve for the new ones (sim_cal.MIN_SIM_V).
# 2: Dec 2026, bench participation (rot) and the minutes / scoring-night shapes.
VERSION = 3

# How often a bench player gets into a game. "min" is his minutes in the games he
# played, so a ten-minute man who sits every other night is not a ten-minute man on
# an average night. Sharing 240 minutes among everyone on the active list gave about
# 14 of them per team to players who never checked in (290 games, 2025-26 and
# 2026-27: 12.2 active, 10.6 played), which left the real rotation 4.7% short of
# minutes and, with per-minute rates that were right to 2%, every counting stat 3-8%
# low. Players at ROT_FULL minutes or more play whenever they are active (98-100%).
RATE_HALF = 20.0
ROT_FULL = 20.0     # minutes at which a player is simply in the rotation
ROT_GAMES = 10      # team games looked back over
ROT_PRIOR_K = 4     # games' worth of the minutes-based starting rate
# Minutes the listed players share of each 240. Call-ups and players back from a long
# absence are not on the sim's list and took about 1.5% (237.8 of 241.5 with overtime).
ROT_LISTED = 236.5


def play_rate(played_dates, team_dates, minutes):
    """Share of his team's recent games an active player gets into (0-1).

    Counted over the ROT_GAMES team games up to the last one he played, so a current
    absence (injury, handled by the injury report and `missed`) is not read as a
    coach's decision. Games before he joined the team are not counted either."""
    if minutes is not None and minutes >= ROT_FULL:
        return 1.0
    # Starting rate from his minutes: a 16-minute man plays most nights, a 5-minute
    # man about half of them (2025-26: 90% and 45-50%).
    rate = 0.45 + 0.5 * min(1.0, max(0.0, float(minutes or 0.0)) / ROT_FULL)
    played = sorted(set(played_dates or []))
    if not played:
        return r2(rate, 3)
    seen = set(played)
    window = [d for d in (team_dates or []) if played[0] <= d <= played[-1]][-ROT_GAMES:]
    got = len([d for d in window if d in seen])
    return r2(min(1.0, (got + rate * ROT_PRIOR_K) / (len(window) + ROT_PRIOR_K)), 3)


def _gamma(rng, k, n):
    """Gamma draws with shape k and mean 1."""
    return rng.gamma(k, 1.0 / k, n)


def _hot(rng, k, n, bell=True, lean=0.0):
    """A player's own scoring night, mean 1 and spread 1/sqrt(k). bell: a bell curve cut
    off at 0.05 in place of the gamma, which leans right."""
    if not bell:
        return _gamma(rng, k, n)
    z = rng.standard_normal(n)
    if lean:
        z = z - lean * (z * z - 1.0)      # leans toward bad nights; average still 0
    x = np.maximum(0.05, 1.0 + z / np.sqrt(k))
    return x / x.mean()


def fill_minutes(m, pr, target, elastic, lift=0.0):
    """Each player's minutes stretched or squeezed so the expected total is `target`,
    by how much his role actually gives: m_i * c ** e_i with e_i = E0 / m_i - E1 (kept
    between 0.1 and 3.5), and c solved so the total fits. lift raises a bench player's
    chance of playing when the team is short (c > 1). Returns (minutes, play rates)."""
    e0, e1 = elastic
    el = [min(3.5, max(0.1, e0 / max(x, 1.0) - e1)) for x in m]

    def rates(lc):
        if lift <= 0 or lc <= 0:
            return pr
        return [1.0 - (1.0 - q_) * np.exp(-lift * lc) for q_ in pr]

    def total(lc):
        return jsum(min(42.0, x * np.exp(lc * e)) * q_ for x, e, q_ in zip(m, el, rates(lc)))
    lo, hi = -1.5, 2.5
    for _ in range(50):
        mid = (lo + hi) / 2
        if total(mid) < target:
            lo = mid
        else:
            hi = mid
    lc = (lo + hi) / 2
    return [x * float(np.exp(lc * e)) for x, e in zip(m, el)], [float(q_) for q_ in rates(lc)]


def vacated(act, out_p, pad=0.0):
    """Share of each position's minutes left open by the players who are out (0-1).

    An absence already in the teammates' averages counts less: after k missed games his
    old minutes are MIN_DECAY ** k of what their recency-weighted averages still reflect."""
    open_, left = {}, {}
    for p in act:
        left[p["pos"]] = left.get(p["pos"], 0.0) + p["min"]
    for q in out_p:
        open_[q["pos"]] = open_.get(q["pos"], 0.0) + q["min"] * MIN_DECAY ** (q.get("missed") or 0)
    return {k: v / max(v + left.get(k, 0.0) + pad, 1.0) for k, v in open_.items()}


def position_tilt(m, act, out_p, tilt, elastic, pad=0.0):
    """Lean an absent player's minutes toward teammates at his position, the bench more
    than the starters (same role curve as fill_minutes). The team total is refit after."""
    v = vacated(act, out_p, pad) if tilt and out_p else {}
    if not v:
        return m
    e0, e1 = elastic
    tot = jsum(m) or 1.0
    mean = jsum(x * v.get(p["pos"], 0.0) for x, p in zip(m, act)) / tot
    return [x * float(np.exp(tilt * min(3.5, max(0.1, e0 / max(x, 1.0) - e1)) * (v.get(p["pos"], 0.0) - mean)))
            for x, p in zip(m, act)]


def out_share(o, q):
    """Share of an absent player's minutes handed to teammates at his position."""
    return float(o.get("outShare", 0.0) or 0.0)


MIN_BELL_FROM = 20.0
MIN_MID, MIN_TOP_FROM = 26.0, 30.0
PTS_ROLE_MID = 13.0
STAT_ROLE_MID = {"reb": 4.5, "ast": 3.0, "fg3m": 1.6}     # minutes from which a player's night is a bell curve


def _minutes(rng, mexp, sd, n, slope=0.0, hi=1.0):
    """P x n minutes around each player's expected minutes, missing by about the same
    number of minutes whatever his role (see minAbs in DEFAULTS). A regular's night is
    a bell curve; a bench player's cannot go below zero and runs long on the high side,
    so his is a gamma with the same average and spread."""
    mexp = np.asarray(mexp, dtype=float)
    out = np.empty((len(mexp), n))
    for j, m in enumerate(mexp):
        # A bench player's minutes swing more than a starter's (slope), and a starter rarely
        # plays far above his usual minutes (hi trims the high side from MIN_TOP_FROM up).
        sd_j = min(max(sd + slope * (MIN_MID - m), 0.7 * sd), 1.45 * sd)
        if m >= MIN_BELL_FROM:
            z = rng.standard_normal(n)
            if hi != 1.0 and m >= MIN_TOP_FROM:
                z = np.where(z > 0, z * hi, z)
            out[j] = np.maximum(0.0, m + sd_j * z)
        elif m > 0:
            k = max(0.6, (m / sd_j) ** 2)
            out[j] = rng.gamma(k, m / k, n)
        else:
            out[j] = 0.0
    return out


def minutes_cap(ot):
    """Most minutes one player can play: 48 regulation + 5 per overtime.
    (The old flat 53 cap let ~1% of star runs exceed 48 in regulation.)"""
    return 48.0 + 5.0 * np.asarray(ot, dtype=float)


def plan_minutes(act, out_p, o, is_q, kw):
    """Expected minutes and play rates for the players available, given who is out."""
    m = [p["min"] for p in act]
    for q in out_p:
        same = [i for i, p in enumerate(act) if p["pos"] == q["pos"]]
        tot = jsum(m[i] for i in same)
        if tot > 0:
            add = [out_share(o, q) * q["min"] * m[i] / tot for i in same]
            for i, a in zip(same, add):
                m[i] += a
    # Bench players who do not play every night count for the share of nights
    # they do (rot), so the 240 minutes go to the players who will be on the floor.
    pr = [float(p.get("pr", 1.0)) if o.get("rot", True) and not is_q(p) else 1.0 for p in act]
    pr = [min(1.0, max(0.05, x)) for x in pr]
    # A posted lineup: confirmed starters play, and (if startLift > 0) their
    # minutes move toward a starter's night while the confirmed bench gives
    # some back. The team total is refit just below, so the nudge is a share.
    starters = set(o.get("starters") or ())
    benched = set(o.get("benched") or ())
    # 0.25: posted starters' minutes and points Brier improved on 6 of 8
    # walk-forward dates (Dec 21 2026). 0.5 and 1.0 won fewer dates.
    # Passed startLift overrides this, including 0.
    if "startLift" in kw:
        lift = float(kw.get("startLift") or 0)
    else:
        lift = 0.25 if (starters or benched) else 0.0
    if starters or benched:
        for i, p in enumerate(act):
            if p["id"] in starters:
                pr[i] = 1.0
                if lift and m[i] < 28:
                    m[i] = m[i] + lift * (28 - m[i])
            elif p["id"] in benched and lift and m[i] > 22:
                m[i] = max(8.0, m[i] - lift * 0.4 * (m[i] - 18))
    if o.get("elastic"):
        m = position_tilt(m, act, out_p, float(o.get("posTilt", 0) or 0), o["elastic"],
                          float(o.get("posPad", 0) or 0))
        m, pr = fill_minutes(m, pr, ROT_LISTED, o["elastic"], float(o.get("prLift", 0) or 0))
    else:
        sm = jsum(x * q_ for x, q_ in zip(m, pr)) or 1
        m = [x * ROT_LISTED / sm for x in m]
    m = [min(42, x) for x in m]
    return m, pr


def simulate(D, g, n=10000, seed=None, out=None, **kw):
    """One game played n times. g may carry total/spread (home favored by) for the market blend (mw)."""
    o = {**DEFAULTS, **kw}
    if seed is None:
        from .common import game_seed
        seed = game_seed("NBA", g.get("id"), g.get("home"), g.get("away"), g.get("day"))
    rng = np.random.default_rng(seed)
    L, out = D["lg"], out or {}
    is_out = lambda p: out[p["id"]] if p["id"] in out else p.get("out")
    # Questionable until the posted lineup settles it: out[id] False means he is in.
    is_q = lambda p: still_questionable(p, out)
    sides = [{"t": g["home"], "o": g["away"], "home": 1}, {"t": g["away"], "o": g["home"], "home": 0}]
    for s in sides:
        T, O = D["teams"][s["t"]], D["teams"][s["o"]]
        # A long absence drops a player, unless the posted lineup has him active
        # (out[id] is False): his first game back was never simulated before.
        roster = [p for p in D["players"].get(s["t"], [])
                  if p["missed"] <= 6 or out.get(p["id"]) is False]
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
        out_p = [p for p in D["players"].get(s["t"], []) if p["missed"] <= 6 and is_out(p)]
        m, pr = plan_minutes(act, out_p, o, is_q, kw)
        s["mExp"] = np.array(m, dtype=float)
        s["pr"] = pr
        rate = []
        for p in act:
            ms = p["mins"]
            k = ms / (ms + o["kShrink"])
            pa = PA.get(p["pos"]) or PA["F"]
            if o.get("rateHalf", True) and p.get("hrate"):
                own = p["hrate"]
            else:
                own = {st: (1 - o["recW"]) * p["rate"][st] + o["recW"] * p["rrate"][st] for st in STATS}
            rate.append({st: k * own[st] + (1 - k) * pa[st] for st in STATS})
        # Usage vacancy (vacU, per stat, off by default): with lost production share
        # s["lost"] out, the players left take more of what minutes alone give them.
        # Points are left to ptsScale below (the team's points are shared out anyway).
        vu = o.get("vacU") or {}
        if vu and s["lost"] > 0:
            f_ = s["lost"] / max(1 - s["lost"], 0.3)
            for i in range(len(rate)):
                rate[i] = {st: rate[i][st] * (1 + float(vu.get(st, 0) or 0) * f_) for st in rate[i]}
        s["rate"] = rate
        s["env"] = {"reb": (T.get("oreb") or 1) ** 0.7, "ast": (T.get("oast") or 1) ** 0.7,
                    "fg3m": (T.get("o3") or 1) ** 0.7}
        # Expected points count a part-time player for the nights he plays.
        e_pts = jsum(rate[i]["pts"] * m[i] * pr[i] for i in range(len(act))) or 1
        # ...and the listed players score their share of minutes' worth of the team's points.
        s["ptsScale"] = s["e"] / e_pts * ((ROT_LISTED / 240.0) if o.get("rot", True) else 1.0)
        # Bigger scorers take a slightly bigger share of the team's points than rate x minutes says.
        tilt = float(o.get("ptsTilt", 0) or 0)
        if tilt and act:
            ej = [rate[i]["pts"] * m[i] * s["ptsScale"] for i in range(len(act))]
            f = [(max(e, 1.0) / PTS_ROLE_MID) ** tilt for e in ej]
            norm_ = jsum(ej[i] * pr[i] for i in range(len(act))) / (jsum(ej[i] * f[i] * pr[i] for i in range(len(act))) or 1)
            for i in range(len(act)):
                rate[i] = {**rate[i], "pts": rate[i]["pts"] * f[i] * norm_}
        # Short-handed, the players left also pass and shoot threes more, not only score more.
        up = min(max(s["e"] / e_pts, 0.8), 1.5)
        s["astUp"], s["fg3Up"] = up ** float(o.get("astUp", 0) or 0), up ** float(o.get("fg3Up", 0) or 0)
        # On the nights a questionable player sits, his teammates get the minutes, points,
        # passes and threes they would get if he were listed out (qPlan). Rescaling
        # everyone alike handed starters about 3 minutes too many and the bench 2 too few.
        s["sit"] = {}
        if o.get("qPlan", True) and o.get("qMix", True) and o.get("elastic"):
            for j, q in enumerate(act):
                if not is_q(q) or float(q.get("pp") or 1.0) >= 1.0:
                    continue
                keep = [i for i in range(len(act)) if i != j]
                m2, pr2 = plan_minutes([act[i] for i in keep], out_p + [q], o, is_q, kw)
                e2 = jsum(rate[i]["pts"] * x * y for i, x, y in zip(keep, m2, pr2)) or 1
                e1 = jsum(rate[i]["pts"] * m[i] * pr[i] for i in range(len(act))) or 1
                r_m, r_pr = np.ones(len(act)), np.ones(len(act))
                for i, x, y in zip(keep, m2, pr2):
                    r_m[i], r_pr[i] = x / max(m[i], 0.1), y / max(pr[i], 0.01)
                s["sit"][j] = {"min": r_m, "pr": r_pr, "up": min(max(e1 / e2, 0.8), 1.5)}

    N = n
    pz = rng.standard_normal(N)
    poss_i = poss + o["possSd"] * pz
    sh = rng.standard_normal(N)
    sc = [poss_i * s["pp"] * (1 + o["ppSd"] * (0.35 * sh + 0.94 * rng.standard_normal(N))) for s in sides]
    # Dec 19 2026: game totals and margins came out too narrow against real games (total
    # 14.3 points spread where the sim's own miss was 18-19, margin 10 against 14-15). The
    # players' own nights were fit with the core team score, so the extra spread goes on the
    # game score only (shared: gameSd, each side: sideSd) and the players still read the core.
    xr = np.random.default_rng(rng.integers(1 << 62))
    shared = xr.standard_normal(N) * float(o.get("gameSd", 0) or 0)
    extra = [shared + xr.standard_normal(N) * float(o.get("sideSd", 0) or 0) for _ in sides]
    sc = [x + e for x, e in zip(sc, extra)]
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
    c0, c1 = np.floor(sc[0] - extra[0] + 0.5), np.floor(sc[1] - extra[1] + 0.5)
    sides[0]["core"], sides[1]["core"] = c0, c1
    pace_f = poss_i / L["poss"]
    blow = np.maximum(0, np.abs(c0 - c1) - 14)
    # One shooting night per team, shared by every teammate, so points move together
    # and with the total. Mean 1, so a single player's rate is unchanged.
    for s in sides:
        s["teamHot"] = _gamma(rng, o["teamK"], N)
    for s in sides:
        act, P = s["act"], len(s["act"])
        # Listed players share ROT_LISTED of each 240 (see above); the old 240 with rot off.
        tm = (240 + 25 * ot) * ((ROT_LISTED / 240.0) if o.get("rot", True) else 1.0)
        mexp = s["mExp"][:, None]                                    # P x 1
        if o.get("minAbs"):
            x = _minutes(rng, s["mExp"], float(o["minAbs"]), N, float(o.get("minSlope", 0) or 0),
                         float(o.get("minHi", 1) or 1))
        elif o.get("minBell", True):
            # Minutes miss evenly on both sides (a little more on the low side), which a
            # log curve gets backwards: it puts the long tail on the high side.
            x = mexp * np.maximum(0.0, 1.0 + o["minSd"] * rng.standard_normal((P, N)))
        else:
            x = mexp * np.exp(o["minSd"] * rng.standard_normal((P, N)) - o["minSd"] ** 2 / 2)
        played = [None] * P
        if o.get("qMix", True):
            up_run = np.ones(N)
            m_run, pr_run = np.ones((P, N)), np.ones((P, N))
            for j, p_ in enumerate(act):
                pp = float(p_.get("pp") or 1.0) if is_q(p_) else 1.0
                if pp < 1.0:
                    on = rng.random(N) < pp
                    played[j] = on
                    # If he plays, minutes are usually reduced.
                    x[j] = np.where(on, x[j] * 0.85, 0.0)
                    alt = s["sit"].get(j)
                    if alt:
                        m_run *= np.where(on, 1.0, alt["min"][:, None])
                        pr_run *= np.where(on, 1.0, alt["pr"][:, None])
                        up_run *= np.where(on, 1.0, alt["up"])
            x = x * m_run
            for j in range(P):
                if played[j] is None and s["pr"][j] < 1.0:
                    # A coach's-decision night: he sits and the others share his minutes.
                    on = rng.random(N) < s["pr"][j] * pr_run[j]
                    played[j] = on
                    x[j] = np.where(on, x[j], 0.0)
        else:
            up_run = 1.0
        up_run = np.minimum(up_run, 1.5)
        pass_up, three_up = up_run ** float(o.get("astUp", 0) or 0), up_run ** float(o.get("fg3Up", 0) or 0)
        s["played"] = played
        # Dec 21 2026: giving the cut minutes to the 16-26 minute tier before this
        # rescale (so the cut would stick) was swept at blow 0.15-0.60. It did not
        # beat the rescale on blowout points Brier and CRPS in most windows, and
        # the slate as a whole did not improve. Left as it is. SIM_REVIEW.md.
        x = x - (blow > 0) * (mexp > 26) * (o["blow"] * blow * (mexp - 20) / 15)
        # Rotation players do not gain minutes in blowouts; only a thin garbage-time bump.
        x = x + (blow > 0) * (mexp < 16) * (o["benchBlow"] * blow * 0.5)
        # ...but not to a player who sat that night (the bump came after the sit mask)
        for j, on_ in enumerate(played):
            if on_ is not None:
                x[j] = np.where(on_, x[j], 0.0)
        ex = rng.random((P, N)) < o["exitP"]
        x = np.where(ex, x * rng.random((P, N)), x)
        mm = np.maximum(0, x)
        ms = mm.sum(axis=0)
        f = np.where(ms > 0, tm / np.where(ms > 0, ms, 1), 0)
        sF = s["core"] / np.maximum(60, s["e"] * (240 + 25 * ot) / 240)
        stats = []
        for j in range(P):
            mj = np.minimum(minutes_cap(ot), mm[j] * f)
            R, on = s["rate"][j], mj > 0
            # A small scorer's night swings more than a big scorer's, beyond what the count alone gives.
            role_g = float(o.get("ptsRole", 0) or 0)
            k_pts = o["gk"]["pts"]
            if role_g:
                e_j = R["pts"] * float(s["mExp"][j]) * s["ptsScale"]
                k_pts = min(max(k_pts * (max(e_j, 1.0) / PTS_ROLE_MID) ** role_g, 0.35 * k_pts), 3.0 * k_pts)
            lean = float(o.get("ptsLean", 0) or 0)
            lean_g = float(o.get("leanRole", 0) or 0)
            if lean_g:
                # A big scorer's usual night is at or above his average, with the odd bad one
                # (a blowout, foul trouble) pulling the average down; a small scorer's is the reverse.
                e_l = R["pts"] * float(s["mExp"][j]) * s["ptsScale"]
                lean *= min(max((max(e_l, 1.0) / PTS_ROLE_MID) ** lean_g, 0.5), 2.0)
            hot = _hot(rng, k_pts, N, o.get("ptsBell", True), lean)
            night = s["teamHot"]
            stat_g = float(o.get("statRole", 0) or 0)

            def g_(k):
                kk = o["gk"][k]
                if stat_g and k in STAT_ROLE_MID:
                    e_k = R[k] * float(s["mExp"][j])
                    kk = min(max(kk * (max(e_k, 0.2) / STAT_ROLE_MID[k]) ** stat_g, 0.5 * kk), 3.0 * kk)
                return _gamma(rng, kk, N)
            lam = lambda v: np.where(on, np.maximum(v, 0), 0)
            st = {"min": mj.astype(np.float32)}
            st["pts"] = np.minimum(255, rng.poisson(lam(R["pts"] * mj * s["ptsScale"] * up_run * sF * night * hot)))
            st["fg3m"] = np.minimum(255, rng.poisson(lam(R["fg3m"] * mj * s["env"]["fg3m"] * s["fg3Up"] * three_up * pace_f * night * hot ** 0.8 * g_("fg3m"))))
            st["reb"] = np.minimum(255, rng.poisson(lam(R["reb"] * mj * s["env"]["reb"] * pace_f * g_("reb"))))
            st["ast"] = np.minimum(255, rng.poisson(lam(R["ast"] * mj * s["env"]["ast"] * s["astUp"] * pass_up * pace_f * night * g_("ast"))))
            st["stl"] = rng.poisson(lam(R["stl"] * mj * pace_f * g_("stl")))
            st["blk"] = rng.poisson(lam(R["blk"] * mj * pace_f * g_("blk")))
            st["tov"] = rng.poisson(lam(R["tov"] * mj * pace_f * g_("tov")))
            for k in STATS:
                st[k] = st[k].astype(np.int16)
            # keep_full leaves every run in place (zeros on a night he sat) so
            # same-game legs stay aligned. Default still prices a prop on the
            # nights he played, which is how the books settle it.
            if (not o.get("keep_full") and s.get("played") and s["played"][j] is not None
                    and s["played"][j].any()):
                mask = s["played"][j]
                st = {k: v[mask] for k, v in st.items()}
            stats.append(st)
        s["stats"] = stats
    return {"N": N, "sides": sides, "margin": margin, "total": total, "eh": eh, "ea": ea,
            "modelTotal": model_total, "modelMargin": model_margin, "poss": poss}
