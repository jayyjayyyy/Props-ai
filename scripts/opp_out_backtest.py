"""NBA: does a player do more when the opponent is missing regulars? (Dec 19 2026)

Opponent regular = 8+ games for that team this season at 24+ minutes, not playing
tonight, latest game for that team. For each rotation player (20+ games, 18+ min):
base = last-20 average; ratio actual/base by how many opponent regulars are out, at his
position group and overall, relative to nights with none out. The model's check is +4%
per same-position opponent regular out, up to +10%.

    python -I scripts/opp_out_backtest.py NBA_DIR
"""
import sys, collections
import pandas as pd
import numpy as np

D = sys.argv[1]
d = pd.concat([pd.read_csv(f"{D}/player_box_{y}.csv", low_memory=False,
                           usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "team_id", "minutes",
                                    "points", "rebounds", "assists", "athlete_position_abbreviation"])
               for y in (2024, 2025, 2026, 2027)])
d = d[d.season_type == 2].dropna(subset=["athlete_id"])
d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
d = d[d.minutes > 0].sort_values(["game_date", "game_id"])
grp = lambda p: "C" if str(p).upper() == "C" else ("G" if "G" in str(p).upper() else "F")
d["grp"] = d.athlete_position_abbreviation.map(grp)
STATS = ["points", "rebounds", "assists"]
hist = collections.defaultdict(list); last_team = {}; pos = {}
season_min = collections.defaultdict(lambda: collections.defaultdict(list)); rows = []
for gid, g in d.groupby("game_id", sort=False):
    season = int(g.season.iloc[0])
    teams = list(g.team_id.unique())
    if len(teams) != 2:
        continue
    outs = {}
    for tid in teams:
        here = set(g[g.team_id == tid].athlete_id)
        outs[tid] = [p for p, ms in season_min[(tid, season)].items()
                     if len(ms) >= 8 and np.mean(ms) >= 24 and p not in here and last_team.get(p) == tid]
    for tid in teams:
        opp = teams[1] if tid == teams[0] else teams[0]
        o = outs[opp]
        for _, r in g[g.team_id == tid].iterrows():
            h = hist[r.athlete_id]
            if len(h) < 20 or np.mean([x["minutes"] for x in h[-20:]]) < 18:
                continue
            same = sum(1 for p in o if pos.get(p) == r.grp)
            rows.append((season, gid, len(o), same, len(outs[tid]), *[float(r[c]) for c in STATS],
                         *[float(np.mean([x[c] for x in h[-20:]])) for c in STATS]))
    for _, r in g.iterrows():
        hist[r.athlete_id].append({c: float(r[c]) for c in STATS + ["minutes"]})
        last_team[r.athlete_id] = r.team_id; pos[r.athlete_id] = r.grp
        season_min[(r.team_id, season)][r.athlete_id].append(r.minutes)
df = pd.DataFrame(rows, columns=["season", "gid", "opp_out", "same", "own_out"] + ["a_" + c for c in STATS] + ["b_" + c for c in STATS])
print("player-games", len(df))
def table(col, cuts, sub, label):
    ctrl = sub[sub[col] == 0]
    for name, f in cuts:
        s = sub[f(sub[col])]
        if len(s) < 200:
            continue
        line = f"  {label} {name:10s} n={len(s):6d}"
        for c in STATS:
            rr = (s["a_" + c].sum() / s["b_" + c].sum()) / (ctrl["a_" + c].sum() / ctrl["b_" + c].sum())
            # game-blocked SE of the ratio
            gs = s.groupby("gid").apply(lambda x: x["a_" + c].sum() / max(x["b_" + c].sum(), 1e-9), include_groups=False)
            line += f" | {c} {rr - 1:+.1%} (±{2 * gs.std() / np.sqrt(len(gs)):.1%})"
        print(line)
for nm, sub in (("2023-25", df[df.season <= 2025]), ("2025-27", df[df.season >= 2026])):
    print(nm, "(own team at full strength only)" )
    s0 = sub[sub.own_out == 0]
    table("same", [("1 out", lambda x: x == 1), ("2+ out", lambda x: x >= 2)], s0, "same-position opp regulars:")
    table("opp_out", [("1 out", lambda x: x == 1), ("2 out", lambda x: x == 2), ("3+ out", lambda x: x >= 3)], s0, "any opp regulars:")
