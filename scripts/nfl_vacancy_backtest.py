"""NFL: when a regular pass-catcher or runner is out, do his teammates get his share? (Dec 19 2026)

nflverse weekly player stats (stats_player_week_{2022..2026}.csv in DATA_DIR), regular
season, walk-forward. Out = a player with 4+ games for this team this season (averaging
4+ targets, or 8+ carries) with no stat line today whose latest game was for this team.
For each teammate with a line today: base = his last-8 average; vacancy = base x
(1 + a x s / (1 - s)), s = sum of the absent players' last-8 average of the stat, each
weighted by the share of the teammate's last 8 games he played in, over a team's average
total. Fit a on 2022-24, judge on 2025-26.

    python -I scripts/nfl_vacancy_backtest.py DATA_DIR
"""
import sys, collections
import pandas as pd
import numpy as np

D = sys.argv[1]
cols = ["player_id", "position", "season", "week", "season_type", "team", "targets", "receptions", "receiving_yards",
        "carries", "rushing_yards"]
d = pd.concat([pd.read_csv(f"{D}/p_{y}.csv", low_memory=False, usecols=cols) for y in (2022, 2023, 2024, 2025, 2026)])
d = d[(d.season_type == "REG") & d.position.isin(["WR", "TE", "RB", "FB"])].fillna(0)
d = d.sort_values(["season", "week"])
STATS = {"Receptions": ("receptions", "targets", 2.0), "Rec Yds": ("receiving_yards", "targets", 2.0),
         "Rush Yds": ("rushing_yards", "carries", 4.0)}
TEAM = {"Receptions": 21.5, "Rec Yds": 228.0, "Rush Yds": 115.0}
W = 8
hist = collections.defaultdict(list)     # pid -> [((season, week), {col: v})]
last_team = {}
season_use = collections.defaultdict(lambda: collections.defaultdict(list))   # (team, season) -> pid -> [(targets, carries)]
recs = []
for (season, week, team), tg in d.groupby(["season", "week", "team"], sort=False):
    gkey = (season, week, team)
    here = set(tg.player_id)
    outs = {}
    for pid, use in season_use[(team, season)].items():
        if len(use) >= 4 and pid not in here and last_team.get(pid) == team:
            t, c = np.mean([u[0] for u in use]), np.mean([u[1] for u in use])
            if t >= 4 or c >= 8:
                outs[pid] = (t, c)
    if outs:
        avg = {m: {c: float(np.mean([x[1][c] for x in hist[m][-W:]])) for c in ("receptions", "receiving_yards", "rushing_yards")}
               for m in outs}
        played = {m: {x[0] for x in hist[m][-40:]} for m in outs}
        for _, r in tg.iterrows():
            h = hist[r.player_id]
            if len(h) < 6:
                continue
            lastw = [x[0] for x in h[-W:]]
            frac = {m: sum(1 for x in lastw if x in played[m]) / len(lastw) for m in outs}
            for mk, (col, usecol, minuse) in STATS.items():
                if np.mean([x[1][usecol] for x in h[-W:]]) < minuse:
                    continue
                base = float(np.mean([x[1][col] for x in h[-W:]]))
                if base <= 0.5:
                    continue
                s_all = sum(avg[m][col] for m in outs) / TEAM[mk]
                s_w = sum(avg[m][col] * frac[m] for m in outs) / TEAM[mk]
                n_rel = sum(1 for m in outs if avg[m][col] > 0.1 * TEAM[mk] / 5)
                recs.append((season, mk, f"{season}-{week}-{team}", float(r[col]), base, min(s_all, 0.6), min(s_w, 0.6),
                             len(outs), n_rel, r.position))
    for _, r in tg.iterrows():
        hist[r.player_id].append(((season, week), {c: float(r[c]) for c in
                                                   ("receptions", "receiving_yards", "rushing_yards", "targets", "carries")}))
        last_team[r.player_id] = team
        season_use[(team, season)][r.player_id].append((r.targets, r.carries))
df = pd.DataFrame(recs, columns=["season", "mk", "gid", "actual", "base", "s_all", "s_w", "n_out", "n_rel", "pos"])
if len(sys.argv) > 2:
    df.to_pickle(sys.argv[2])
print("records", len(df), "team-games", df.gid.nunique())
tr, te = df[df.season <= 2024], df[df.season >= 2025]
grid = np.round(np.arange(0, 1.01, 0.05), 2)
vac = lambda s, a, c: s.base * (1 + a * s[c] / (1 - s[c]))
def gain(s, pred, n_boot=400):
    dd = ((s.actual - s.base) ** 2 - (s.actual - pred) ** 2).values
    u, gi = np.unique(s.gid.values, return_inverse=True)
    sums, cnt = np.bincount(gi, weights=dd), np.bincount(gi)
    rng = np.random.default_rng(1)
    bs = [sums[p].sum() / cnt[p].sum() for p in (rng.integers(0, len(u), len(u)) for _ in range(n_boot))]
    return f"{dd.mean():+.3f} [{np.percentile(bs, 2.5):+.3f}, {np.percentile(bs, 97.5):+.3f}]"
print("fit 2022-24, judged 2025-26: drop in squared error vs no adjustment (95% CI)")
for mk in STATS:
    t, h = tr[tr.mk == mk], te[te.mk == mk]
    a_w = min(grid, key=lambda a: float(np.mean((t.actual - vac(t, a, "s_w")) ** 2)))
    a_all = min(grid, key=lambda a: float(np.mean((t.actual - vac(t, a, "s_all")) ** 2)))
    flat = h.base * (1 + np.minimum(0.02 * h.n_out, 0.06))
    print(f"{mk:11s} n={len(h):5d} mse {np.mean((h.actual - h.base) ** 2):8.1f} | flat +2%/out {gain(h, flat)} | flat at cap +6% {gain(h, h.base * 1.06)} "
          f"| vacancy unweighted a={a_all:.2f} {gain(h, vac(h, a_all, 's_all'))} | weighted a={a_w:.2f} {gain(h, vac(h, a_w, 's_w'))}")
    for yr in (2025, 2026):
        hy = h[h.season == yr]
        print(f"{'':11s}   {yr}: weighted {gain(hy, vac(hy, a_w, 's_w'))}")
