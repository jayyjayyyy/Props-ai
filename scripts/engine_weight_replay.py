"""How much should the full-roster sim count against the stats model? Asked of past seasons.

For each test date both engines see only earlier games. The sim is rebuilt with the players who
really sat out; the stats model gets each player's log (this season and last). Both price the
Over at floor(median of his last 20) + 0.5, and the result is what he did. There are no
sportsbook prices here: this measures which engine is closer to what happened, not profit.

    BSIM_RAW=/tmp/bsim_raw python scripts/engine_weight_replay.py run nba 2026 STEP OUT.jsonl [SHARD OF]
    python scripts/engine_weight_replay.py score OUT.jsonl [OUT2.jsonl ...]

NO_OUTS=1 replays with the sim not told who sat out. Results: SIM_REVIEW.md.

Seasons are named by end year for the NBA and NHL (2026 = 2025-26), by start year for the NFL.
Tonight's context (injury nudges, team totals, defense) is not rebuilt, so the stats model is
its projection plus its hit-rate slices, weighted the way the live blend weights them.
"""
import csv
import io
import json
import os
import sys
from statistics import median

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
os.environ.setdefault("PROPS_JOB", "1")

MK = {"nba": {"Points": "pts", "Rebounds": "reb", "Assists": "ast", "Pts+Reb+Ast": "pts+reb+ast", "3PM": "fg3m"},
      "nhl": {"Shots on Goal": "hsog", "Points": "hpts", "Assists": "ha"},
      "nfl": {"Pass Yds": "pyds", "Rush Yds": "ryds", "Rec Yds": "recyds", "Receptions": "rec"}}
KEYS = ("proj", "l5", "l10", "season", "venue", "h2h")


def f(x):
    try:
        v = float(x)
        return v if v == v else 0.0
    except (TypeError, ValueError):
        return 0.0


def _rows(path):
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def logs(sport, season):
    """{player id: [game, ...]} oldest first, for this season and the one before."""
    raw, out = os.environ.get("BSIM_RAW", "/tmp/bsim_raw"), {}
    home = {}
    if sport == "nfl":
        import nfl_walkforward as w
        for r in _rows(w.path("games")):
            home[(r["season"], r["week"], r["home_team"])] = True
            home[(r["season"], r["week"], r["away_team"])] = False
    for y in (season - 1, season):
        if sport == "nba":
            for r in _rows(f"{raw}/nba_player_box_{y}.csv"):
                if r["season_type"] != "2" or not f(r["minutes"]) > 0:
                    continue
                st = {"points": r["points"], "rebounds": r["rebounds"], "assists": r["assists"],
                      "threePointFieldGoalsMade-threePointFieldGoalsAttempted":
                      f"{int(f(r['three_point_field_goals_made']))}-{int(f(r['three_point_field_goals_attempted']))}"}
                out.setdefault(r["athlete_id"], []).append(dict(
                    id=r["game_id"], date=r["game_date"][:10] + "T23:00:00+00:00", home=r["home_away"] == "home",
                    opp_id=r["opponent_team_abbreviation"], opp=r["opponent_team_abbreviation"], stats=st,
                    nums={"minutes": f(r["minutes"])}))
        elif sport == "nhl":
            from bsim import nhl
            pair = {}
            for r in _rows(f"{raw}/nhl_team_box_{y}.csv"):
                pair.setdefault(r["game_id"], set()).add(r["team_abbrev"])
            for r in _rows(f"{raw}/nhl_skater_box_{y}.csv"):
                if not nhl._reg(r):
                    continue
                toi = nhl.toi_min(r["toi"])
                st = {"goals": r["goals"], "assists": r["assists"], "shotsTotal": r["shots_on_goal"],
                      "points": r["points"]}
                out.setdefault(r["player_id"], []).append(dict(
                    id=r["game_id"], date=r["game_date"][:10] + "T23:00:00+00:00", home=r["home_away"] == "home",
                    opp_id="".join(pair.get(r["game_id"], set()) - {r["team_abbrev"]}), opp="", stats=st,
                    nums={"timeOnIcePerGame": toi, "minutes": toi}))
        else:
            for r in _rows(f"{raw}/nfl_p_{y}.csv"):
                if r["season_type"] != "REG":
                    continue
                wk = int(r["week"])
                st = {"passingYards": r["passing_yards"], "rushingYards": r["rushing_yards"],
                      "receivingYards": r["receiving_yards"], "receptions": r["receptions"],
                      "receivingTargets": r["targets"], "passingAttempts": r["attempts"],
                      "rushingAttempts": r["carries"], "completions": r["completions"]}
                day = np.datetime64(f"{y}-09-08") + np.timedelta64(7 * (wk - 1), "D")
                out.setdefault(r["player_id"], []).append(dict(
                    id=f"{y}-{wk}", date=f"{day}T17:00:00+00:00", home=home.get((str(y), r["week"], r["team"])),
                    opp_id=r["opponent_team"], opp=r["opponent_team"], stats=st,
                    nums={k: f(v) for k, v in st.items()}))
    for v in out.values():
        v.sort(key=lambda g: g["date"])
    return out


def sims(sport, season, step, shard, of, n=2500):
    """Yields (day, game id, player id, name, position, regular?, {sim key: draws})."""
    if sport == "nfl":
        import nfl_walkforward as w
        yield from _nfl(w, season, [k for i, k in enumerate(range(6, 19)) if i % of == shard], n)
        return
    import sim_walkforward as w
    from bsim import nba, nhl
    from bsim.common import parse_csv
    c = w.load(sport, season)
    if sport == "nba":
        tb = [r for r in parse_csv(c["team"]) if r.get("season_type") == "2"]
        box = {}
        for r in parse_csv(c["player"]):
            if r.get("season_type") == "2":
                box.setdefault(r["game_id"], {})[r["athlete_id"]] = r
        cols = ("game_date", "team_abbreviation", "team_home_away")
    else:
        tb = [r for r in parse_csv(c["team"]) if nhl._reg(r)]
        box = {}
        for r in parse_csv(c["skater"]):
            if nhl._reg(r):
                box.setdefault(r["game_id"], {})[r["player_id"]] = r
        cols = ("game_date", "team_abbrev", "home_away")
    days = sorted({r["game_date"] for r in tb})
    days = [d for d in days if d >= f"{season - 1}-11-15"][::step][shard::of]
    for d in days:
        D = (nba if sport == "nba" else nhl).build(c, today=d)
        for g in w._games(tb, d, *cols, D["teams"]):
            bx, outs = box.get(g["id"], {}), {}
            for t in (g["home"], g["away"]):
                for p in D["players"].get(t, []):
                    r = bx.get(p["id"])
                    if sport == "nba":
                        outs[p["id"]] = r is None or (r.get("did_not_play") == "true"
                                                      and "COACH" not in (r.get("reason") or "").upper())
                    else:
                        outs[p["id"]] = not (r is not None and r["team_abbrev"] == t) and p["missed"] >= 1
            if os.environ.get("NO_OUTS"):   # stress test: nobody tells the sim who sat out
                outs = {}
            R = (nba if sport == "nba" else nhl).simulate(D, g, n=n, out=outs)
            for s in R["sides"]:
                for p, st in zip(s["act"], s["stats"]):
                    ok = (p["min"] >= 18 and p["gp"] >= 8) if sport == "nba" else p["toi"] >= 14
                    if ok and p["id"] in bx:
                        yield d + "T23:00:00+00:00", g["id"], p["id"], p["n"], p.get("pos", ""), st


def _nfl(w, season, weeks, n):
    import pandas as pd
    T = {k: open(w.path(k, season)).read() for k in ("player", "team", "roster", "inj", "snaps")}
    games_t, prior = open(w.path("games")).read(), open(w.path("team", season - 1)).read()
    box = pd.read_csv(w.path("player", season), low_memory=False)
    box = box[box.season_type == "REG"]
    ros = pd.read_csv(w.path("roster", season), low_memory=False, usecols=["gsis_id", "week", "game_type", "status"])
    for W in weeks:
        before = lambda col: (lambda row, k: row if float(row[k[col]] or 0) < W else None)
        upto = lambda col: (lambda row, k: row if float(row[k[col]] or 0) <= W else None)

        def blank(row, k):
            if row[k["season"]] == str(season) and row[k["game_type"]] != "REG":
                return None
            if row[k["season"]] == str(season) and float(row[k["week"]]) >= W:
                row = list(row)
                for c in ("home_score", "away_score", "result", "total"):
                    row[k[c]] = ""
            return row
        D = w.nfl_prep.build({"player": w.cut(T["player"], before("week")), "team": w.cut(T["team"], before("week")),
                              "games": w.cut(games_t, blank), "roster": w.cut(T["roster"], upto("week")),
                              "injuries": w.cut(T["inj"], upto("week")), "prior": prior,
                              "snaps": w.cut(T["snaps"], before("week"))}, season)
        played = set(box[box.week == W].player_id)
        active = set(ros[(ros.week == W) & (ros.game_type == "REG") & (ros.status == "ACT")].gsis_id)
        day = np.datetime64(f"{season}-09-08") + np.timedelta64(7 * (W - 1), "D")
        for g in D["games"]:
            if g["wk"] != W:
                continue
            out = {p["id"]: (p["id"] not in played) if p["pos"] == "QB" else (p["id"] not in active)
                   for t in (g["home"], g["away"]) for p in D["players"].get(t, []) if p["side"] == "O"}
            if os.environ.get("NO_OUTS"):
                out = {}
            R = w.nfl.simulate(D, g, n=n, out=out)
            for s in R["sides"]:
                for p, st in zip(s["c"]["active"], s["stats"]):
                    if p["id"] in played:
                        yield f"{day}T17:00:00+00:00", f"{season}-{W}-{g['home']}", p["id"], p.get("n", ""), p["pos"], st


# A stat a book would post for him: his last-20 median has to reach this.
FLOOR = {"Points": 6, "Rebounds": 3, "Assists": 2, "Pts+Reb+Ast": 12, "3PM": 1, "Shots on Goal": 1,
         "Pass Yds": 120, "Rush Yds": 15, "Rec Yds": 12, "Receptions": 2}


def run(sport, season, step, path, shard=0, of=1):
    import core
    import model
    from bsim import dfs

    def offline(*a, **k):
        raise RuntimeError("offline replay")
    core.get = core.get_obj = offline
    if hasattr(model, "get"):
        model.get = offline
    L, lab, n = logs(sport, season), sport.upper(), 0
    with open(path, "w") as fh:
        for day, gid, pid, name, pos, st in sims(sport, season, step, shard, of):
            log = L.get(pid) or []
            today = [g for g in log if g["date"][:10] == day[:10]]
            past = [g for g in log if g["date"] < day][::-1]
            if not today or len(past) < 10:
                continue
            for mk, sk in MK[sport].items():
                vals = [v for g in past[:20] if (v := model.value(mk, g["stats"])) is not None]
                act = model.value(mk, today[0]["stats"])
                if len(vals) < 10 or act is None:
                    continue
                m = median(vals)
                if m < FLOOR.get(mk, 0) and not (sport == "nhl" and mk in ("Points", "Assists")):
                    continue
                line = np.floor(m) + 0.5
                arr = sum(np.asarray(st[k], float) for k in sk.split("+")) if all(k in st for k in sk.split("+")) else None
                if arr is None or not len(arr):
                    continue
                r = model.evaluate(lab, pid, name, pos, mk, line, "Over", games=past, home=today[0]["home"],
                                   opp_id=today[0]["opp_id"] or None, game_time=day)
                if not r:
                    continue
                raw = float((arr > line).mean())
                ck = {c["key"]: round(c["prob"], 4) for c in r["checks"] if c["key"] in KEYS and c.get("prob") is not None}
                fh.write(json.dumps({"s": lab, "y": season, "g": gid, "d": day[:10], "n": name, "m": mk, "l": line,
                                     "raw": round(raw, 4), "sim": round(float(dfs.calibrate(raw, sk)), 4), "ck": ck,
                                     "a": act, "o": int(act > line)}) + "\n")
                n += 1
            fh.flush()
    print(sport, season, "rows", n)


def score(paths, n_boot=500):
    """Squared error by sim share, per league and season, and the share changes with game-blocked 95% ranges."""
    import model
    B, by = model.BASE_W, {}
    for path in paths:
        with open(path) as fh:
            for ln in fh:
                r = json.loads(ln)
                ws = {k: B[k] + (B["proj"] + 0.25 if k == "proj" else 0) for k in r["ck"]}
                r["mod"] = sum(r["ck"][k] * w for k, w in ws.items()) / sum(ws.values())
                by.setdefault((r["s"], r["y"]), []).append(r)
    rng = np.random.default_rng(4)
    for key, rs in sorted(by.items()):
        mod, sim, y = (np.array([r[k] for r in rs], float) for k in ("mod", "sim", "o"))
        err = {w: ((1 - w) * mod + w * sim - y) ** 2 for w in (0, .25, .5, .75, 1)}
        gid = np.unique([r["g"] for r in rs], return_inverse=True)[1]
        cnt = np.bincount(gid)
        print(*key, "games", len(cnt), "rows", len(rs), {w: round(float(e.mean()), 5) for w, e in err.items()})
        for a, b in ((.25, .5), (.5, .75)):
            x = np.bincount(gid, err[a] - err[b])
            pick = rng.integers(0, len(cnt), (n_boot, len(cnt)))
            boot = x[pick].sum(1) / cnt[pick].sum(1)
            print(f"   {a} -> {b}: {x.sum() / cnt.sum():+.5f} [{np.percentile(boot, 2.5):+.5f}, {np.percentile(boot, 97.5):+.5f}]")


if __name__ == "__main__" and sys.argv[1] == "score":
    score(sys.argv[2:])
if __name__ == "__main__" and sys.argv[1] == "run":
    run(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5], *[int(x) for x in sys.argv[6:8]])
