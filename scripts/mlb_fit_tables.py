"""Fit the MLB sim's league tables from Retrosheet play-by-play.

Inputs are Chadwick `cwevent` exports, one per season, made in a Retrosheet season folder
(https://github.com/chadwickbureau/retrosheet, seasons/YYYY):

    cwevent -y 2026 -n -f 0,2,3,4,8,9,10,11,14,15,26,27,28,33,34,35,40,41,43,47,58,59,60,61 \
        2026???.EV? > ev_2026.csv

    python scripts/mlb_fit_tables.py bsim/mlb_tables.json ev_2024.csv ev_2025.csv ev_2026.csv

Writes the league tables bsim/mlb.py reads:
  lg     plate-appearance outcome rates (K, BB, HBP, 1B, 2B, 3B, HR, ROE, OUT)
  plat   outcome multipliers by batter side vs pitcher hand (same / opposite)
  pat    for each outcome, base state and outs: how often each runner pattern happened
         (where the batter and each runner ended up, and the RBI credited), so double
         plays, sacrifice flies, first-to-third on a single and so on happen as often as
         they do in real games
  park   each home team's park: outcome rates there against the same team's road games
         (needs the cwgame export, game_YYYY.csv, next to each ev_YYYY.csv)
  nb     steals, wild pitches, pickoffs and the like between plate appearances, by base
         state and outs: how often one happens and what it does
Not part of CI.
"""
import csv
import json
import sys
from collections import Counter, defaultdict

OUTCOMES = ["K", "BB", "HBP", "1B", "2B", "3B", "HR", "ROE", "OUT"]
EV = {"3": "K", "14": "BB", "15": "BB", "16": "HBP", "17": "HBP", "20": "1B", "21": "2B",
      "22": "3B", "23": "HR", "18": "ROE", "2": "OUT", "19": "OUT"}
NB_EV = {"4", "5", "6", "8", "9", "10", "11", "12"}
MIN_SHARE = 0.002
PARK_K = 10000


def bases_of(r):
    return (1 if r["BASE1_RUN_ID"] else 0) | (2 if r["BASE2_RUN_ID"] else 0) | (4 if r["BASE3_RUN_ID"] else 0)


def dest(v):
    v = int(v or 0)
    return 4 if v >= 4 else v


def side(bat, pit):
    if bat == "B":
        bat = "L" if pit == "R" else "R"
    return "same" if bat == pit else "opp"


def away_teams(paths):
    """GAME_ID -> (visiting team, game-time temperature), from the cwgame export next to each
    cwevent file (game_YYYY.csv)."""
    import os
    out = {}
    for p in paths:
        g = os.path.join(os.path.dirname(p) or ".", os.path.basename(p).replace("ev_", "game_"))
        if os.path.exists(g):
            for r in csv.DictReader(open(g)):
                out[r["GAME_ID"]] = (r["AWAY_TEAM_ID"], int(r["TEMP_PARK_CT"] or 0))
    return out


def fit(paths):
    away = away_teams(paths)
    road = defaultdict(Counter)
    ptemp = defaultdict(lambda: [0, 0])
    cnt = Counter()
    plat = defaultdict(Counter)
    pat = defaultdict(Counter)
    nb_n, nb_pat = Counter(), defaultdict(Counter)
    pa_state = Counter()
    park = defaultdict(Counter)
    for path in paths:
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                b, outs = bases_of(r), int(r["OUTS_CT"])
                if r["BAT_EVENT_FL"] == "T":
                    o = EV.get(r["EVENT_CD"])
                    if not o:
                        continue
                    cnt[o] += 1
                    park[r["GAME_ID"][:3]][o] += 1
                    vis, tmp = away.get(r["GAME_ID"], (None, 0))
                    if vis:
                        road[vis][o] += 1
                    if tmp > 0:
                        ptemp[r["GAME_ID"][:3]][0] += tmp
                        ptemp[r["GAME_ID"][:3]][1] += 1
                    plat[side(r["BAT_HAND_CD"], r["PIT_HAND_CD"])][o] += 1
                    key = f"{o}|{b}|{outs}"
                    pat[key][(dest(r["BAT_DEST_ID"]), dest(r["RUN1_DEST_ID"]), dest(r["RUN2_DEST_ID"]),
                              dest(r["RUN3_DEST_ID"]), int(r["RBI_CT"] or 0))] += 1
                    pa_state[f"{b}|{outs}"] += 1
                elif r["EVENT_CD"] in NB_EV and b:
                    key = f"{b}|{outs}"
                    nb_n[key] += 1
                    nb_pat[key][(dest(r["RUN1_DEST_ID"]), dest(r["RUN2_DEST_ID"]), dest(r["RUN3_DEST_ID"]))] += 1
    tot = sum(cnt.values())
    lg = {o: cnt[o] / tot for o in OUTCOMES}
    pl = {}
    for s, c in plat.items():
        n = sum(c.values())
        pl[s] = {o: round((c[o] / n) / lg[o], 4) for o in OUTCOMES}

    def prune(c):
        n = sum(c.values())
        keep = [(k, v / n) for k, v in c.most_common() if v / n >= MIN_SHARE]
        z = sum(p for _, p in keep)
        return [[round(p / z, 5), *k] for k, p in keep]
    pats = {k: prune(c) for k, c in pat.items() if sum(c.values()) >= 20}
    # Park: everything that happened in a team's home park against everything in that team's
    # road games (the same team on both sides, so its own hitters and pitchers cancel out),
    # outcome by outcome, pulled toward 1 by PARK_K plate appearances on each side.
    pk = {}
    for t, c in park.items():
        rc = road.get(t)
        if not rc:
            continue
        n, m = sum(c.values()), sum(rc.values())
        pk[t] = {o: round(((c[o] + PARK_K * lg[o]) / (n + PARK_K)) / ((rc[o] + PARK_K * lg[o]) / (m + PARK_K)), 4)
                 for o in OUTCOMES if o != "OUT"}
    nb = {k: {"p": round(nb_n[k] / pa_state[k], 5), "pat": prune(nb_pat[k])}
          for k in nb_n if pa_state[k] >= 200 and nb_n[k] >= 20}
    return {"outcomes": OUTCOMES, "lg": {o: round(v, 5) for o, v in lg.items()}, "plat": pl,
            "pat": pats, "nb": nb, "park": pk, "parkTemp": {t: round(v[0] / v[1], 1) for t, v in ptemp.items() if v[1]},
            "n_pa": tot}


if __name__ == "__main__":
    out = fit(sys.argv[2:])
    with open(sys.argv[1], "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(out["n_pa"], "plate appearances;", len(out["pat"]), "patterns;", out["lg"], out["plat"])
