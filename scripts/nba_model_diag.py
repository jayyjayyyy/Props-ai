"""How right is the stats model's own curve on NBA props? (Dec 19 2026)

sportsdataverse player_box_{2025,2026,2027}.csv in DATA_DIR, regular season. For every
rotation player-game (10+ earlier games, last 40 across this season and last, 18+ minutes),
model.model_prob as the app feeds it is scored against what he did: level by projection
tier, and Brier / reliability of the Over chance at lines around his projection.

    python -I scripts/nba_model_diag.py DATA_DIR [out.pkl]
"""
import math, os, sys, collections
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model  # noqa: E402

D = sys.argv[1]
ren = {"points": "points", "rebounds": "rebounds", "assists": "assists", "three_point_field_goals_made": "threes",
       "steals": "steals", "blocks": "blocks", "turnovers": "turnovers"}
d = pd.concat([pd.read_csv(f"{D}/player_box_{y}.csv", low_memory=False,
                           usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "team_id", "minutes"] + list(ren))
               for y in (2025, 2026, 2027)])
d = d[d.season_type == 2].dropna(subset=["athlete_id"])
d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
d = d[d.minutes > 0].sort_values(["game_date", "game_id"])
MK = {"Points": (6, (-3, -1.5, 0, 1.5, 3)), "Rebounds": (2, (-2, -1, 0, 1, 2)), "Assists": (1.5, (-2, -1, 0, 1, 2)),
      "3PM": (0.8, (-1, 0, 1)), "Pts+Reb+Ast": (10, (-4, -2, 0, 2, 4)), "Pts+Reb": (8, (-3, 0, 3)), "Pts+Ast": (8, (-3, 0, 3)),
      "Reb+Ast": (4, (-2, 0, 2)), "Steals": (0.6, (0, 1)), "Blocks": (0.5, (0, 1)), "Turnovers": (1.0, (-1, 0, 1))}
import json
SKEW = json.loads(os.environ.get("SKEW", "{}"))       # {"Points": shift, ...}: price these on the lopsided curve
ONLY = set(json.loads(os.environ.get("ONLY", "[]")))
if ONLY:
    MK = {k: v for k, v in MK.items() if k in ONLY}
for k, v in SKEW.items():
    model.SKEW_SHIFT[k] = float(v)
def stats_of(r):
    return {"points": r.points, "rebounds": r.rebounds, "assists": r.assists, "steals": r.steals, "blocks": r.blocks,
            "turnovers": r.turnovers, "threePointFieldGoalsMade": r.three_point_field_goals_made, "minutes": r.minutes}
hist = collections.defaultdict(list); rows = []
for gid, g in d.groupby("game_id", sort=False):
    season = int(g.season.iloc[0]); date = str(g.game_date.iloc[0])
    for r in g.itertuples(index=False):
        h = [x for x in hist[r.athlete_id] if x[0] >= season - 1][-40:]
        if season >= 2026 and len(h) >= 10 and np.mean([x[2]["minutes"] for x in h[-10:]]) >= 18:
            prior = h[::-1]
            w = model.date_weights([x[1] for x in prior], model.RECENCY_HALF_LIFE["nba"], as_of=date)
            st = stats_of(r)
            for mk, (mumin, offs) in MK.items():
                vals = [model.value(mk, x[2]) for x in prior]
                actual = model.value(mk, st)
                if actual is None or any(v is None for v in vals):
                    continue
                mu0 = sum(a * b for a, b in zip(w, vals)) / sum(w)
                if mu0 < mumin:
                    continue
                base = math.floor(mu0) + 0.5
                for off in offs:
                    line = base + off
                    if line < 0.5:
                        continue
                    p, mu = model.model_prob(vals, line, "Over", mk, sport="NBA", weights=w,
                                             shape="skew" if mk in SKEW else None)
                    rows.append((season, gid, mk, off, mu0, mu, actual, min(0.99, max(0.01, p)), 1.0 if actual > line else 0.0))
    for r in g.itertuples(index=False):
        hist[r.athlete_id].append((season, date, stats_of(r)))
df = pd.DataFrame(rows, columns=["season", "gid", "mk", "off", "mu0", "mu", "actual", "p", "y"])
if len(sys.argv) > 2:
    df.to_pickle(sys.argv[2])
print("rows", len(df))
for mk in MK:
    s = df[df.mk == mk]
    if not len(s):
        continue
    one = s[s.off == 0]
    t = pd.qcut(one.mu0, 3, labels=["low", "mid", "high"])
    lev = " ".join(f"{k}: {g.actual.mean() / g.mu.mean() - 1:+.1%}" for k, g in one.groupby(t, observed=True))
    print(f"{mk:12s} n={len(one):6d} level {one.actual.mean() / one.mu.mean() - 1:+.1%} ({lev}) | said {s.p.mean():.3f} went {s.y.mean():.3f} | Brier "
          + " ".join(f"[{int(yr)}: {np.mean((g_.p - g_.y) ** 2):.4f}]" for yr, g_ in s.groupby("season")))
    bins = pd.cut(s.p, [0, 0.2, 0.35, 0.45, 0.55, 0.65, 0.8, 1])
    print("             said -> went: " + "  ".join(f"{g_.p.mean():.2f}->{g_.y.mean():.2f} ({len(g_)})" for _, g_ in s.groupby(bins, observed=True)))
