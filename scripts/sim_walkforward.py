"""Walk-forward check of the full-roster sims (bsim) against real box scores.

For each test date the sim is rebuilt from games before that date only, every game
that day is simulated, and each player who played is scored against what he did:
level (sim average vs actual), the middle (how often he beat the sim's median),
the chance of going over his own season average, Brier and CRPS, and for the NBA
how often his minutes fell outside the sim's middle 80%.

    python scripts/sim_walkforward.py nba 2026 2025-12-10,2026-01-14 [--old]
    python scripts/sim_walkforward.py nhl 2027 2026-12-03,2026-12-12

Seasons are named by their end year (2026 = 2025-26). Files come from the public
sportsdataverse releases into $BSIM_RAW (/tmp/bsim_raw). --old replays the sim as it
was before Dec 18 2026 (NBA: nba.OLD_SHAPE; NHL: dress=False). Not part of CI.

Who is out: a player missing from the box score (NBA: or listed did-not-play for
anything but a coach's decision) is given to the sim as out, as the injury report
would; for the NHL only when his absence began before that day. Healthy scratches
are left for the sim to deal with, as they are live.
"""
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nba, nhl  # noqa: E402
from bsim.common import days_between, num, parse_csv  # noqa: E402

RAW = os.environ.get("BSIM_RAW", "/tmp/bsim_raw")
BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
FILES = {
    "nba": {"player": "espn_nba_player_boxscores/player_box_{y}.csv", "team": "espn_nba_team_boxscores/team_box_{y}.csv",
            "sched": "espn_nba_schedules/nba_schedule_{y}.csv"},
    "nhl": {"skater": "nhl_skater_boxscores/skater_box_{y}.csv", "goalie": "nhl_goalie_boxscores/goalie_box_{y}.csv",
            "team": "nhl_team_boxscores/team_box_{y}.csv", "sched": "nhl_schedules/nhl_schedule_{y}.csv",
            "roster": "nhl_rosters/rosters_{y}.csv"},
}
NBA_COL = {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "three_point_field_goals_made"}
NHL_COL = {"hsog": "shots_on_goal", "hg": "goals", "ha": "assists", "hpts": "points"}


def load(sport, season):
    os.makedirs(RAW, exist_ok=True)
    out = {}
    for key, rel in FILES[sport].items():
        rel = rel.format(y=season)
        path = os.path.join(RAW, f"{sport}_{os.path.basename(rel)}")
        if not os.path.exists(path) or os.path.getsize(path) < 1000:
            subprocess.check_call(["curl", "-fsSL", "-o", path, "-L", f"{BASE}/{rel}"])
        with open(path, encoding="utf-8") as fh:
            out[key] = fh.read()
    return out


def _score(rec, key, arr, actual, line):
    arr = arr.astype(float)
    sub = arr[:600]
    rec[key] = {"mu": float(arr.mean()), "med": float(np.median(arr)), "act": actual,
                "pit": float((arr < actual).mean() + 0.5 * (arr == actual).mean()),
                "crps": float(np.abs(arr - actual).mean() - 0.5 * np.abs(sub[:, None] - sub[None, :]).mean()),
                "pover": float((arr > line).mean()), "yover": float(actual > line)}


def _games(tb, d, date_key, team_key, ha_key, teams):
    last, today = {}, {}
    for r in tb:
        t = r[team_key]
        if r[date_key] < d and (t not in last or r[date_key] > last[t]):
            last[t] = r[date_key]
        if r[date_key] == d:
            today.setdefault(r["game_id"], {})[r[ha_key]] = t
    out = []
    for gid, ha in today.items():
        if "home" in ha and "away" in ha and ha["home"] in teams and ha["away"] in teams:
            rest = lambda t: round(days_between(last[t], d)) if t in last else 3
            out.append({"id": gid, "day": d, "home": ha["home"], "away": ha["away"],
                        "hrest": rest(ha["home"]), "arest": rest(ha["away"]), "neutral": False})
    return out


def run_nba(season, dates, n=2500, old=False):
    csvd = load("nba", season)
    kw = dict(nba.OLD_SHAPE) if old else {}
    box = {}
    for r in parse_csv(csvd["player"]):
        if r.get("season_type") == "2":
            box.setdefault(r["game_id"], {})[r["athlete_id"]] = r
    tb = [r for r in parse_csv(csvd["team"]) if r.get("season_type") == "2"]
    recs = []
    for d in dates:
        D = nba.build(csvd, today=d)
        for g in _games(tb, d, "game_date", "team_abbreviation", "team_home_away", D["teams"]):
            bx = box.get(g["id"])
            if not bx:
                continue
            outs = {}
            for t in (g["home"], g["away"]):
                for p in D["players"].get(t, []):
                    r = bx.get(p["id"])
                    outs[p["id"]] = r is None or (r.get("did_not_play") == "true"
                                                  and "COACH" not in (r.get("reason") or "").upper())
            R = nba.simulate(D, g, n=n, out=outs, **kw)
            for s in R["sides"]:
                for p, st in zip(s["act"], s["stats"]):
                    r = bx.get(p["id"])
                    if not r or r.get("did_not_play") == "true" or not num(r["minutes"]) > 0:
                        continue
                    if p["min"] < 18 or p["gp"] < 8:
                        continue                 # rotation players: the ones books hang props on
                    mins = st["min"].astype(float)
                    rec = {"g": g["id"], "act_min": num(r["minutes"]), "sim_min": float(mins.mean()),
                           "q10": float(np.quantile(mins, 0.1)), "q90": float(np.quantile(mins, 0.9))}
                    for k, col in NBA_COL.items():
                        _score(rec, k, st[k], num(r[col]), np.floor(p["avg"][k]) + 0.5)
                    pra = st["pts"] + st["reb"] + st["ast"]
                    _score(rec, "pra", pra, sum(num(r[NBA_COL[k]]) for k in ("pts", "reb", "ast")),
                           np.floor(p["avg"]["pts"] + p["avg"]["reb"] + p["avg"]["ast"]) + 0.5)
                    recs.append(rec)
    return recs, list(NBA_COL) + ["pra"]


def run_nhl(season, dates, n=1500, old=False):
    c = load("nhl", season)
    kw = dict(nhl.OLD_SHAPE) if old else {}
    box = {}
    for r in parse_csv(c["skater"]):
        if nhl._reg(r):
            box.setdefault(r["game_id"], {})[r["player_id"]] = r
    tb = [r for r in parse_csv(c["team"]) if nhl._reg(r)]
    recs = []
    for d in dates:
        D = nhl.build(c, today=d)
        for g in _games(tb, d, "game_date", "team_abbrev", "home_away", D["teams"]):
            bx = box.get(g["id"], {})
            outs = {}
            for t in (g["home"], g["away"]):
                for p in D["players"].get(t, []):
                    r = bx.get(p["id"])
                    plays = r is not None and r["team_abbrev"] == t
                    outs[p["id"]] = (not plays) and p["missed"] >= 1
            R = nhl.simulate(D, g, n=n, out=outs, **kw)
            for s in R["sides"]:
                for p, st in zip(s["act"], s["stats"]):
                    r = bx.get(p["id"])
                    if r is None or r["team_abbrev"] != s["t"] or p["toi"] < 12:
                        continue
                    toi = st["toi"].astype(float)
                    rec = {"g": g["id"], "act_min": nhl.toi_min(r["toi"]), "sim_min": float(toi.mean()),
                           "q10": float(np.quantile(toi, 0.1)), "q90": float(np.quantile(toi, 0.9))}
                    for k, col in NHL_COL.items():
                        line = np.floor(p["rate"]["sog"] * p["toi"]) + 0.5 if k == "hsog" else 0.5
                        _score(rec, k, st[k], num(r[col]), line)
                    recs.append(rec)
    return recs, list(NHL_COL)


def report(recs, stats, label):
    if not recs:
        print(label, "no games")
        return
    am, sm = np.array([r["act_min"] for r in recs]), np.array([r["sim_min"] for r in recs])
    lo = np.mean([r["act_min"] < r["q10"] for r in recs])
    hi = np.mean([r["act_min"] > r["q90"] for r in recs])
    print(f"== {label}: {len({r['g'] for r in recs})} games, {len(recs)} player-games; "
          f"minutes sim {sm.mean():.1f} actual {am.mean():.1f}, outside the sim's middle 80%: {100 * (lo + hi):.0f}%")
    print(f"{'stat':6}{'actual':>8}{'sim':>8}{'level':>8}{'beat median':>13}{'said over':>11}{'went over':>11}{'brier':>8}{'crps':>8}")
    for k in stats:
        f = lambda x: np.array([r[k][x] for r in recs])
        beat = np.mean(f("act") > f("med")) + 0.5 * np.mean(f("act") == f("med"))
        print(f"{k:6}{f('act').mean():8.3f}{f('mu').mean():8.3f}{100 * (f('mu').mean() / f('act').mean() - 1):+7.1f}%"
              f"{100 * beat:12.1f}%{f('pover').mean():11.3f}{f('yover').mean():11.3f}"
              f"{np.mean((f('pover') - f('yover')) ** 2):8.4f}{f('crps').mean():8.4f}")


if __name__ == "__main__":
    sport, season, dates = sys.argv[1].lower(), int(sys.argv[2]), sys.argv[3].split(",")
    old = "--old" in sys.argv
    recs, stats = (run_nba if sport == "nba" else run_nhl)(season, dates, old=old)
    report(recs, stats, f"{sport.upper()} {season} {'old sim' if old else 'current sim'}")
