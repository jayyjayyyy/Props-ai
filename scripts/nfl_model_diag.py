"""How right is the stats model's own curve on NFL props? (Dec 19 2026)

nflverse weekly stats 2022-2026 (p_YEAR.csv in DATA_DIR), regular season. For every
player-week with 5+ earlier games (last 20, this season and last), the app's projection
(model.model_prob: calendar recency weights, the market's curve) is scored against what he
did: level by projection tier, and Brier / reliability of the Over chance at lines below,
at and above his projection. Optional REG='{"Rec Yds": [share, level], ...}' applies a
regression to the mean (model.REGRESS_MEAN) for the run.

    python -I scripts/nfl_model_diag.py DATA_DIR [out.pkl]
"""
import json, math, os, sys, collections
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model  # noqa: E402

D = sys.argv[1]
cols = ["player_id", "position", "season", "week", "season_type", "team", "completions", "attempts", "passing_yards",
        "passing_tds", "carries", "rushing_yards", "rushing_tds", "receptions", "targets", "receiving_yards", "receiving_tds"]
d = pd.concat([pd.read_csv(f"{D}/p_{y}.csv", low_memory=False, usecols=cols) for y in (2022, 2023, 2024, 2025, 2026)])
d = d[(d.season_type == "REG") & d.position.isin(["QB", "WR", "TE", "RB"])].fillna(0).sort_values(["season", "week"])
MK = {"Pass Yds": ("QB", "attempts", 15, 120, (-30, 0, 30)), "Completions": ("QB", "attempts", 15, 10, (-3, 0, 3)),
      "Pass TDs": ("QB", "attempts", 15, 0.5, (-1, 0, 1)), "Rush Yds": (None, "carries", 5, 20, (-15, 0, 15)),
      "Rec Yds": (None, "targets", 3, 20, (-15, 0, 15)), "Receptions": (None, "targets", 3, 2, (-1, 0, 1)),
      "Rush+Rec Yds": (None, None, 0, 30, (-15, 0, 15)), "Anytime TD": (None, None, 0, 0.15, (0,))}
REG = json.loads(os.environ.get("REG", "{}"))
if REG:
    model.REGRESS_MEAN.setdefault("NFL", {}).update({k: tuple(v) for k, v in REG.items()})
hist = collections.defaultdict(list)
rows = []
for (season, week), wk in d.groupby(["season", "week"], sort=False):
    date = pd.Timestamp(year=season, month=9, day=7) + pd.Timedelta(days=7 * (week - 1))
    for r in wk.itertuples(index=False):
        st = {c: float(getattr(r, c)) for c in cols[6:]}
        h = [x for x in hist[r.player_id] if x[0] >= season - 1][-20:]
        if len(h) >= 5:
            prior = h[::-1]
            dates = [x[1].isoformat() for x in prior]
            w = model.date_weights(dates, model.RECENCY_HALF_LIFE["nfl"], as_of=date.isoformat())
            for mk, (pos, ucol, umin, mumin, offs) in MK.items():
                if pos and r.position != pos:
                    continue
                if mk in ("Rush+Rec Yds", "Anytime TD") and r.position == "QB":
                    continue
                if ucol and np.mean([x[2][ucol] for x in prior[:8]]) < umin:
                    continue
                vals = [model.value(mk, x[2]) for x in prior]
                if any(v is None for v in vals):
                    continue
                actual = model.value(mk, st)
                if actual is None:
                    continue
                mu0 = sum(a * b for a, b in zip(w, vals)) / sum(w)
                if mu0 < mumin:
                    continue
                base = 0.5 if mk == "Anytime TD" else math.floor(mu0) + 0.5
                for off in offs:
                    line = base + off
                    if line < 0.5:
                        continue
                    p, mu = model.model_prob(vals, line, "Over", mk, sport="NFL", weights=w)
                    rows.append((season, f"{season}-{week}-{r.team}", mk, off, mu0, mu, actual, min(0.99, max(0.01, p)),
                                 1.0 if actual > line else 0.0, r.position))
    for r in wk.itertuples(index=False):
        hist[r.player_id].append((season, date, {c: float(getattr(r, c)) for c in cols[6:]}))
df = pd.DataFrame(rows, columns=["season", "gid", "mk", "off", "mu0", "mu", "actual", "p", "y", "pos"])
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
    print(f"{mk:13s} n={len(one):5d} level actual/proj {one.actual.mean() / one.mu.mean() - 1:+.1%} ({lev}) | "
          f"Over said {s.p.mean():.3f} went {s.y.mean():.3f} | Brier {np.mean((s.p - s.y) ** 2):.4f} "
          + " ".join(f"[{int(yr)}: {np.mean((g.p - g.y) ** 2):.4f}]" for yr, g in s.groupby("season")))
    bins = pd.cut(s.p, [0, 0.2, 0.35, 0.45, 0.55, 0.65, 0.8, 1])
    print("              reliability (said -> went, n): " + "  ".join(
        f"{g.p.mean():.2f}->{g.y.mean():.2f} ({len(g)})" for _, g in s.groupby(bins, observed=True)))
