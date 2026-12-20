"""A teammate's first game back: how much do the others give up? (Dec 19 2026)

A returner is a regular (8+ games for this team this season at 20+ minutes) playing
today after missing the team's last 3+ games. For each other player on the floor:
base = his last-20 average; then
  ratio rule (what model.py does): mean of his games WITH the returner / mean of all,
      last 60, clipped 0.85-1.10, needs 3 with-games;
  reverse vacancy: base x (1 - a x s), s = sum over returners of (returner's last-20
      average x share of this player's last 20 games the returner MISSED) / team total.
Fit a on 2023-25, judge on 2025-27.

    python -I scripts/returning_backtest.py DATA_DIR
"""
import sys, collections
import pandas as pd
import numpy as np

D = sys.argv[1]
d = pd.concat([pd.read_csv(f"{D}/player_box_{y}.csv", low_memory=False,
                           usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "team_id", "minutes",
                                    "points", "rebounds", "assists", "three_point_field_goals_made"])
               for y in (2024, 2025, 2026, 2027)])
d = d[d.season_type == 2].dropna(subset=["athlete_id"])
d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
d["athlete_id"] = d["athlete_id"].astype(int)
d["game_date"] = pd.to_datetime(d["game_date"])
d = d.sort_values(["game_date", "game_id"])
d["pra"] = d.points + d.rebounds + d.assists
STATS = {"Points": "points", "Rebounds": "rebounds", "Assists": "assists", "3PM": "three_point_field_goals_made",
         "Pts+Reb+Ast": "pra"}
TEAM = {"Points": 114.0, "Rebounds": 44.0, "Assists": 26.5, "3PM": 13.0, "Pts+Reb+Ast": 184.5}
hist = collections.defaultdict(list)
season_min = collections.defaultdict(lambda: collections.defaultdict(list))
team_games = collections.defaultdict(list)   # (team, season) -> [gid]
recs = []
for gid, g in d.groupby("game_id", sort=False):
    season = int(g.season.iloc[0])
    for tid, tg in g.groupby("team_id"):
        on = tg[tg.minutes > 0]
        tl = team_games[(tid, season)]
        rets = []
        for pid in on.athlete_id:
            ms = season_min[(tid, season)].get(pid, [])
            if len(ms) >= 8 and np.mean(ms) >= 20 and len(tl) >= 3:
                pl = {x[0] for x in hist[pid][-40:]}
                if not any(x in pl for x in tl[-3:]):
                    rets.append(pid)
        if rets:
            avg = {m: {c: float(np.mean([x[1][c] for x in hist[m][-20:]])) for c in STATS.values()} for m in rets}
            played = {m: {x[0] for x in hist[m][-150:]} for m in rets}
            for _, r in on.iterrows():
                if r.athlete_id in rets:
                    continue
                h = hist[r.athlete_id]
                if len(h) < 20:
                    continue
                last20 = [x[0] for x in h[-20:]]
                missed = {m: sum(1 for x in last20 if x not in played[m]) / 20.0 for m in rets}
                for mk, col in STATS.items():
                    base = float(np.mean([x[1][col] for x in h[-20:]]))
                    if base <= 0.5:
                        continue
                    h60 = h[-60:]
                    with_ = [x[1][col] for x in h60 if any(x[0] in played[m] for m in rets)]
                    allv = [x[1][col] for x in h60]
                    ratio = 1.0
                    if len(with_) >= 3 and sum(allv):
                        ratio = max(0.85, min(1.1, (sum(with_) / len(with_)) / (sum(allv) / len(allv))))
                        if abs(ratio - 1) < 0.02:
                            ratio = 1.0
                    s = sum(avg[m][col] * missed[m] for m in rets) / TEAM[mk]
                    recs.append((season, mk, gid, float(r[col]), base, ratio, min(s, 0.6)))
        tl.append(gid)
        for _, r in tg.iterrows():
            if r.minutes > 0:
                hist[r.athlete_id].append((gid, {c: float(r[c]) for c in STATS.values()}))
                season_min[(tid, season)][r.athlete_id].append(r.minutes)
df = pd.DataFrame(recs, columns=["season", "mk", "gid", "actual", "base", "ratio", "s"])
if len(sys.argv) > 2:
    df.to_pickle(sys.argv[2])
print("records", len(df), "games", df.gid.nunique())
tr, te = df[df.season.isin([2024, 2025])], df[df.season.isin([2026, 2027])]
grid = np.round(np.arange(0, 1.21, 0.05), 2)
rv = lambda s, a: s.base * (1 - a * s.s).clip(lower=0.6)
def gain(s, pred, n_boot=300):
    dd = ((s.actual - s.base) ** 2 - (s.actual - pred) ** 2).values
    u, gi = np.unique(s.gid.values, return_inverse=True)
    sums, cnt = np.bincount(gi, weights=dd), np.bincount(gi)
    rng = np.random.default_rng(1)
    bs = [sums[p].sum() / cnt[p].sum() for p in (rng.integers(0, len(u), len(u)) for _ in range(n_boot))]
    return f"{dd.mean():+.4f} [{np.percentile(bs, 2.5):+.4f}, {np.percentile(bs, 97.5):+.4f}]"
print("fit 2023-25, judged 2025-27: drop in squared error vs no adjustment (95% CI)")
for mk in STATS:
    t, h = tr[tr.mk == mk], te[te.mk == mk]
    a = min(grid, key=lambda a: float(np.mean((t.actual - rv(t, a)) ** 2)))
    print(f"{mk:12s} n={len(h):5d} bias(actual-base) {np.mean(h.actual - h.base):+.3f} | ratio rule (full) {gain(h, h.base * h.ratio)} "
          f"| ratio rule at 12% weight {gain(h, h.base * (1 + 0.12 * (h.ratio - 1)))} | reverse vacancy a={a:.2f} {gain(h, rv(h, a))}")
