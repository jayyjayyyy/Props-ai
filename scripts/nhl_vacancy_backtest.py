"""NHL: when a regular forward or defenseman is out, do his teammates' shots/points rise? (Dec 19 2026)

sportsdataverse skater_box_{2024..2027}.csv in DATA_DIR, regular season, walk-forward.
Out = 10+ games for this team this season at 15+ minutes, not dressed today, latest game
for this team. Each teammate dressed: base = last-20 average; vacancy = base x
(1 + a x s / (1 - s)), s = absent players' last-20 average, each weighted by the share of
the teammate's last 20 games he played in, over a team's average total. Fit 2023-25,
judge 2025-27.   python -I scripts/nhl_vacancy_backtest.py DATA_DIR
"""
import sys, collections
import pandas as pd
import numpy as np

D = sys.argv[1]
d = pd.concat([pd.read_csv(f"{D}/sk_{y}.csv", low_memory=False,
                           usecols=["team_id", "player_id", "goals", "assists", "points", "shots_on_goal", "toi",
                                    "game_id", "season", "game_date"]) for y in (2024, 2025, 2026, 2027)])
d = d[(d.game_id // 10000) % 100 == 2]           # regular season
d["min"] = d.toi.astype(str).str.split(":").map(lambda x: int(x[0]) + int(x[1]) / 60 if len(x) == 2 and x[0].isdigit() else 0.0)
d = d.sort_values(["game_date", "game_id"])
STATS = {"Shots on Goal": "shots_on_goal", "Points": "points", "Goals": "goals", "Assists": "assists"}
TEAM = {"Shots on Goal": 28.5, "Points": 8.2, "Goals": 3.05, "Assists": 5.15}
hist = collections.defaultdict(list); last_team = {}
season_min = collections.defaultdict(lambda: collections.defaultdict(list)); recs = []
for gid, g in d.groupby("game_id", sort=False):
    season = int(g.season.iloc[0])
    for tid, tg in g.groupby("team_id"):
        here = set(tg.player_id)
        outs = [p for p, ms in season_min[(tid, season)].items()
                if len(ms) >= 10 and np.mean(ms) >= 15 and p not in here and last_team.get(p) == tid]
        if outs:
            avg = {m: {c: float(np.mean([x[1][c] for x in hist[m][-20:]])) for c in STATS.values()} for m in outs}
            played = {m: {x[0] for x in hist[m][-120:]} for m in outs}
            for _, r in tg.iterrows():
                h = hist[r.player_id]
                if len(h) < 20 or np.mean([x[1]["min"] for x in h[-20:]]) < 12:
                    continue
                last20 = [x[0] for x in h[-20:]]
                frac = {m: sum(1 for x in last20 if x in played[m]) / 20.0 for m in outs}
                for mk, col in STATS.items():
                    base = float(np.mean([x[1][col] for x in h[-20:]]))
                    if base <= 0.05:
                        continue
                    recs.append((season, mk, gid, float(r[col]), base, min(sum(avg[m][col] * frac[m] for m in outs) / TEAM[mk], 0.6),
                                 len(outs)))
        for _, r in tg.iterrows():
            hist[r.player_id].append((gid, {**{c: float(r[c]) for c in STATS.values()}, "min": r["min"]}))
            last_team[r.player_id] = tid
            season_min[(tid, season)][r.player_id].append(r["min"])
df = pd.DataFrame(recs, columns=["season", "mk", "gid", "actual", "base", "s", "n_out"])
print("records", len(df), "seasons", sorted(df.season.unique()))
ss = sorted(df.season.unique())
tr, te = df[df.season.isin(ss[:2])], df[df.season.isin(ss[2:])]
grid = np.round(np.arange(0, 1.01, 0.05), 2)
def gain(s, p0, p1, n_boot=300):
    dd = ((s.actual - p0) ** 2 - (s.actual - p1) ** 2).values
    u, gi = np.unique(s.gid.values, return_inverse=True)
    sums, cnt = np.bincount(gi, weights=dd), np.bincount(gi)
    rng = np.random.default_rng(1)
    bs = [sums[p].sum() / cnt[p].sum() for p in (rng.integers(0, len(u), len(u)) for _ in range(n_boot))]
    return f"{dd.mean():+.5f} [{np.percentile(bs, 2.5):+.5f}, {np.percentile(bs, 97.5):+.5f}]"
for mk in STATS:
    t, h = tr[tr.mk == mk], te[te.mk == mk]
    x = (t.s / (1 - t.s)).values * t.base.values
    b = np.linalg.lstsq(np.column_stack([t.base.values, x]), (t.actual - t.base).values, rcond=None)[0]
    lvl = float(np.linalg.lstsq(t.base.values[:, None], (t.actual - t.base).values, rcond=None)[0][0])
    p0 = h.base * (1 + lvl)
    q = pd.qcut(h.s, 4, duplicates="drop")
    print(f"{mk:14s} n={len(h):6d} level {b[0]:+.3f} a {b[1]:+.2f} | vs level-only: flat +2%/out {gain(h, p0, p0 * (1 + np.minimum(0.02 * h.n_out, 0.06)))} "
          f"| vacancy {gain(h, p0, h.base * (1 + b[0]) * (1 + b[1] * h.s / (1 - h.s)))} | actual/base by lost-share quartile "
          f"{[round(float(g_.actual.sum() / g_.base.sum()), 3) for _, g_ in h.groupby(q, observed=True)]}")
