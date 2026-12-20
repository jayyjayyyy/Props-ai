"""Teammates out for a long time: does the vacancy bump double count? (Dec 19 2026)

Like vacancy_backtest.py, but "out" is everyone the injury report would list: any
player with 8+ games for this team this season at 20+ minutes who is not playing
today (and has not played for another team since), however long he has been out.
For each playing teammate: base = his last-20 average; lost = sum of the absent
players' last-20 averages; lost_w = the same, each weighted by the share of the
teammate's last 20 games that the absent player PLAYED in (0 when he has been out the
whole stretch, so the base already reflects life without him).

    python -I scripts/vacancy_longterm.py DATA_DIR OUT.pkl
"""
import sys, collections
import pandas as pd
import numpy as np

D = sys.argv[1]
frames = [pd.read_csv(f"{D}/player_box_{y}.csv", low_memory=False,
                      usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "team_id", "minutes",
                               "points", "rebounds", "assists", "three_point_field_goals_made"])
          for y in (2024, 2025, 2026, 2027)]
d = pd.concat(frames)
d = d[d.season_type == 2].dropna(subset=["athlete_id"])
d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
d["athlete_id"] = d["athlete_id"].astype(int)
d["game_date"] = pd.to_datetime(d["game_date"])
d = d.sort_values(["game_date", "game_id"])
d["pra"] = d.points + d.rebounds + d.assists
STATS = {"Points": "points", "Rebounds": "rebounds", "Assists": "assists", "3PM": "three_point_field_goals_made",
         "Pts+Reb+Ast": "pra"}
TEAM = {"Points": 114.0, "Rebounds": 44.0, "Assists": 26.5, "3PM": 13.0, "Pts+Reb+Ast": 184.5}

hist = collections.defaultdict(list)        # pid -> [(gid, {col: v})] games played
last_team = {}                              # pid -> team of his latest game
season_min = collections.defaultdict(lambda: collections.defaultdict(list))  # (team, season) -> pid -> [min]
recs = []
for gid, g in d.groupby("game_id", sort=False):
    season = int(g.season.iloc[0])
    for tid, tg in g.groupby("team_id"):
        on = tg[tg.minutes > 0]
        here = set(on.athlete_id)
        outs = [pid for pid, ms in season_min[(tid, season)].items()
                if len(ms) >= 8 and np.mean(ms) >= 20 and pid not in here and last_team.get(pid) == tid]
        if outs:
            avg = {m: {c: float(np.mean([x[1][c] for x in hist[m][-20:]])) for c in STATS.values()} for m in outs}
            played = {m: {x[0] for x in hist[m][-120:]} for m in outs}
            for _, r in on.iterrows():
                h = hist[r.athlete_id]
                if len(h) < 20:
                    continue
                last20 = [x[0] for x in h[-20:]]
                frac = {m: sum(1 for x in last20 if x in played[m]) / 20.0 for m in outs}
                for mk, col in STATS.items():
                    base = float(np.mean([x[1][col] for x in h[-20:]]))
                    if base <= 0.5:
                        continue
                    lost = sum(avg[m][col] for m in outs)
                    lost_w = sum(avg[m][col] * frac[m] for m in outs)
                    recs.append((season, mk, gid, float(r[col]), base, lost / TEAM[mk], lost_w / TEAM[mk],
                                 min(frac.values()), len(outs)))
        for _, r in tg.iterrows():
            if r.minutes > 0:
                hist[r.athlete_id].append((gid, {c: float(r[c]) for c in STATS.values()}))
                last_team[r.athlete_id] = tid
                season_min[(tid, season)][r.athlete_id].append(r.minutes)
df = pd.DataFrame(recs, columns=["season", "mk", "gid", "actual", "base", "s_all", "s_w", "min_frac", "n_out"])
df.to_pickle(sys.argv[2])
print("records", len(df))
for c in ("s_all", "s_w"):
    df[c] = df[c].clip(upper=0.6)
tr, te = df[df.season.isin([2024, 2025])], df[df.season.isin([2026, 2027])]
grid = np.round(np.arange(0, 0.61, 0.05), 2)
vac = lambda s, a, c: s.base * (1 + a * s[c] / (1 - s[c]))
def gain(s, pred, n_boot=300):
    dd = ((s.actual - s.base) ** 2 - (s.actual - pred) ** 2).values
    u, gi = np.unique(s.gid.values, return_inverse=True)
    sums, cnt = np.bincount(gi, weights=dd), np.bincount(gi)
    rng = np.random.default_rng(1)
    bs = [sums[p].sum() / cnt[p].sum() for p in (rng.integers(0, len(u), len(u)) for _ in range(n_boot))]
    return f"{dd.mean():+.4f} [{np.percentile(bs, 2.5):+.4f}, {np.percentile(bs, 97.5):+.4f}]"
print("fit 2024-25, judged 2026-27: drop in squared error vs no adjustment (95% CI)")
for mk in STATS:
    t, h = tr[tr.mk == mk], te[te.mk == mk]
    a_all = min(grid, key=lambda a: float(np.mean((t.actual - vac(t, a, "s_all")) ** 2)))
    a_w = min(grid, key=lambda a: float(np.mean((t.actual - vac(t, a, "s_w")) ** 2)))
    lt = h[h.min_frac < 0.25]
    print(f"{mk:12s} n={len(h):6d}  everyone out, a={a_all:.2f}: {gain(h, vac(h, a_all, 's_all'))}   "
          f"weighted by games shared, a={a_w:.2f}: {gain(h, vac(h, a_w, 's_w'))}")
    print(f"{'':12s} shipped a=0.25 on everyone out: {gain(h, vac(h, 0.25 if mk != '3PM' else 0.15, 's_all'))}   "
          f"| long-term-out subset n={len(lt)}: shipped {gain(lt, vac(lt, 0.25 if mk != '3PM' else 0.15, 's_all'))} "
          f"weighted {gain(lt, vac(lt, a_w, 's_w'))}")
