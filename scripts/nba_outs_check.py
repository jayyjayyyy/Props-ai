"""See SIM_REVIEW.md, "Stats model and injuries (Dec 2026)". Needs the sportsdataverse NBA files
(pb_YEAR.csv player box, team_YEAR.csv team box, sched_YEAR.csv schedule) in a folder,
default ./data. Run: python3 scripts/<this file> 2026 <dates or cutoff> [folder]"""
import sys, json, numpy as np
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from bsim import nba
from bsim.common import parse_csv, num
DL = sys.argv[3] if len(sys.argv) > 3 else "data"
yr = sys.argv[1]; dates = sys.argv[2].split(",")
csv = {"player": open(f"{DL}/pb_{yr}.csv").read(), "team": open(f"{DL}/team_{yr}.csv").read(),
       "sched": open(f"{DL}/sched_{yr}.csv").read()}
pb = [r for r in parse_csv(csv["player"]) if r.get("season_type") == "2"]
played = {}
for r in pb:
    if r.get("did_not_play") != "true" and num(r["minutes"]) > 0:
        played.setdefault(r["game_id"], {})[r["athlete_id"]] = num(r["points"])
tb, gdate, home_of, tdates = {}, {}, {}, {}
for r in parse_csv(csv["team"]):
    if r.get("season_type") != "2":
        continue
    tb.setdefault(r["game_id"], {})[r["team_abbreviation"]] = num(r["team_score"])
    gdate[r["game_id"]] = r["game_date"]
    tdates.setdefault(r["team_abbreviation"], set()).add(r["game_date"])
    if r["team_home_away"] == "home":
        home_of[r["game_id"]] = (r["team_abbreviation"], r["opponent_team_abbreviation"])
from datetime import date as _d, timedelta
def rest(t, d):
    prev = (_d.fromisoformat(d) - timedelta(days=1)).isoformat()
    return 1 if prev in tdates.get(t, ()) else 2
variants = [("no outs", False, 0, 0), ("real outs", True, 0, 0), ("injM=0.5", True, 0, 0.5), ("injM=1", True, 0, 1.0), ("injM=1.5", True, 0, 1.5)]
res = {v[0]: {"over": [], "diff": [], "terr": [], "merr": [], "lost": []} for v in variants}
for d in dates:
    D = nba.build(csv, today=d)
    gs = [{"id": gid, "day": d, "home": h, "away": a, "hrest": rest(h, d), "arest": rest(a, d)}
          for gid, (h, a) in home_of.items() if gdate[gid] == d and gid in played and h in D["teams"] and a in D["teams"]]
    for i, g in enumerate(gs):
        act = played[g["id"]]
        out = {}
        for t in (g["home"], g["away"]):
            for p in D["players"].get(t, []):
                if p["missed"] <= 6:
                    out[p["id"]] = p["id"] not in act
        sc = tb[g["id"]]
        for name, use, inj, im in variants:
            R = nba.simulate(D, g, n=2000, seed=11 + i, out=out if use else {}, injF=inj, injM=im)
            r = res[name]
            if g["home"] in sc and g["away"] in sc:
                r["terr"].append(float(np.mean(R["total"])) - (sc[g["home"]] + sc[g["away"]]))
                r["merr"].append(abs(float(np.mean(R["margin"])) - (sc[g["home"]] - sc[g["away"]])))
                r["lost"].append(max(s["lost"] for s in R["sides"]))
            for s in R["sides"]:
                for p, st in zip(s["act"], s["stats"]):
                    if p["id"] not in act:
                        continue
                    pts = st["pts"]
                    if pts.mean() < 8:
                        continue
                    med = float(np.median(pts))
                    a = act[p["id"]]
                    if a == med:
                        continue
                    r["over"].append(a > med); r["diff"].append(a - float(pts.mean()))
for name, r in res.items():
    terr = np.array(r["terr"]); lost = np.array(r["lost"])
    big = lost > 0.15
    print(f"{name:22s} players={len(r['over'])} over_median={np.mean(r['over']):.3f} mean(actual-sim)={np.mean(r['diff']):+.2f} | "
          f"games={len(terr)} total bias={terr.mean():+.2f} total MAE={np.abs(terr).mean():.2f} margin MAE={np.mean(r['merr']):.2f}"
          f" | star-out games n={big.sum()} total bias={terr[big].mean() if big.any() else float('nan'):+.2f} margin MAE={np.array(r['merr'])[big].mean() if big.any() else float('nan'):.2f}")
