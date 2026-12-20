"""How much of a defense-vs-position factor shows up in a player's next game? (Dec 19 2026)

NBA (player_box_*.csv in NBA_DIR): each defending team's season-to-date allowed stat to a
position group (G / F / C) per game over the league's, shrunk n/(n+3) as model.defense_factor
does. NFL (p_*.csv in NFL_DIR): each defense's allowed team total per game over the league's.
For every player-game: base = his trailing average; fits actual = base x (1 + level + b x
(factor - 1)). The model applies b = 0.6. Reported for two halves of the seasons, and by
how many games the factor rests on.

    python -I scripts/dvp_slope.py NBA_DIR NFL_DIR
"""
import sys, collections
import numpy as np
import pandas as pd


def fit(df, label):
    for nm, s in (("older", df[df.half == 0]), ("newer", df[df.half == 1])):
        out = []
        for mk, g in s.groupby("mk"):
            X = np.column_stack([g.base.values, g.base.values * (g.f.values - 1)])
            b = np.linalg.lstsq(X, (g.actual - g.base).values, rcond=None)[0]
            # game-blocked bootstrap of the slope
            u, gi = np.unique(g.gid.values, return_inverse=True)
            rng = np.random.default_rng(1); bs = []
            idx_by = [np.where(gi == k)[0] for k in range(len(u))]
            for _ in range(60):
                pick = np.concatenate([idx_by[k] for k in rng.integers(0, len(u), len(u))])
                bs.append(np.linalg.lstsq(X[pick], (g.actual - g.base).values[pick], rcond=None)[0][1])
            out.append(f"{mk}: b={b[1]:+.2f} [{np.percentile(bs, 2.5):+.2f}, {np.percentile(bs, 97.5):+.2f}] (sd of factor {g.f.std():.3f}, n={len(g)})")
        print(f"  {label} {nm}: " + " | ".join(out))


def nba(D):
    d = pd.concat([pd.read_csv(f"{D}/player_box_{y}.csv", low_memory=False,
                               usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "team_id", "minutes",
                                        "points", "rebounds", "assists", "three_point_field_goals_made",
                                        "athlete_position_abbreviation"]) for y in (2024, 2025, 2026, 2027)])
    d = d[d.season_type == 2].dropna(subset=["athlete_id"])
    d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
    d = d[d.minutes > 0].sort_values(["game_date", "game_id"])
    grp = lambda p: "C" if str(p).upper() == "C" else ("G" if "G" in str(p).upper() else "F")
    d["grp"] = d.athlete_position_abbreviation.map(grp)
    ST = {"Points": "points", "Rebounds": "rebounds", "Assists": "assists", "3PM": "three_point_field_goals_made"}
    hist = collections.defaultdict(list)
    allowed = collections.defaultdict(list)          # (season, team, grp) -> [{col: v}]
    league = collections.defaultdict(list)           # (season, grp) -> [{col: v}]
    rows = []
    for gid, g in d.groupby("game_id", sort=False):
        season = int(g.season.iloc[0]); teams = list(g.team_id.unique())
        if len(teams) != 2:
            continue
        for tid in teams:
            opp = teams[1] if tid == teams[0] else teams[0]
            for r in g[g.team_id == tid].itertuples(index=False):
                h = hist[r.athlete_id]
                al = allowed[(season, opp, r.grp)]
                if len(h) >= 20 and np.mean([x["minutes"] for x in h[-20:]]) >= 18 and len(al) >= 4:
                    lg = league[(season, r.grp)]
                    for mk, col in ST.items():
                        base = float(np.mean([x[col] for x in h[-20:]]))
                        lm = np.mean([x[col] for x in lg])
                        if base <= 0.5 or lm <= 0:
                            continue
                        raw = np.mean([x[col] for x in al]) / lm
                        raw6 = np.mean([x[col] for x in al[-6:]]) / lm
                        n = len(al)
                        rows.append((season, gid, mk, float(getattr(r, col)), base, 1 + (raw - 1) * n / (n + 3),
                                     1 + (raw6 - 1) * min(n, 6) / (min(n, 6) + 3), n))
        for tid in teams:
            opp = teams[1] if tid == teams[0] else teams[0]
            sub = g[g.team_id == tid]
            for gname, gg in sub.groupby("grp"):
                rec = {c: float(gg[c].sum()) for c in ST.values()}
                allowed[(season, opp, gname)].append(rec); league[(season, gname)].append(rec)
        for r in g.itertuples(index=False):
            hist[r.athlete_id].append({**{c: float(getattr(r, c)) for c in ST.values()}, "minutes": r.minutes})
    df = pd.DataFrame(rows, columns=["season", "gid", "mk", "actual", "base", "f", "f6", "n"])
    df["half"] = (df.season >= 2026).astype(int)
    print("NBA player-game-stats", len(df))
    fit(df, "season-to-date factor")
    fit(df.assign(f=df.f6), "last-6-games factor ")
    fit(df[df.n >= 20], "season-to-date, 20+ games")


def nfl(D):
    cols = ["player_id", "position", "season", "week", "season_type", "team", "opponent_team", "attempts", "passing_yards",
            "completions", "carries", "rushing_yards", "receptions", "targets", "receiving_yards"]
    d = pd.concat([pd.read_csv(f"{D}/p_{y}.csv", low_memory=False, usecols=cols) for y in (2022, 2023, 2024, 2025, 2026)])
    d = d[(d.season_type == "REG") & d.position.isin(["QB", "WR", "TE", "RB"])].fillna(0).sort_values(["season", "week"])
    ST = {"Pass Yds": ("passing_yards", "attempts", 15), "Rush Yds": ("rushing_yards", "carries", 5),
          "Rec Yds": ("receiving_yards", "targets", 3), "Receptions": ("receptions", "targets", 3)}
    hist = collections.defaultdict(list); allowed = collections.defaultdict(list); league = collections.defaultdict(list)
    rows = []
    for (season, week), wk in d.groupby(["season", "week"], sort=False):
        for r in wk.itertuples(index=False):
            h = [x for x in hist[r.player_id] if x[0] >= season - 1][-8:]
            al = allowed[(season, r.opponent_team)]
            if len(h) >= 5 and len(al) >= 3:
                lg = league[season]
                for mk, (col, ucol, umin) in ST.items():
                    if np.mean([x[1][ucol] for x in h]) < umin:
                        continue
                    base = float(np.mean([x[1][col] for x in h]))
                    lm = np.mean([x[col] for x in lg])
                    if base <= 1 or lm <= 0:
                        continue
                    n = len(al)
                    raw = np.mean([x[col] for x in al]) / lm
                    rows.append((season, f"{season}-{week}-{r.team}", mk, float(getattr(r, col)), base, 1 + (raw - 1) * n / (n + 3), n))
        for (team, opp), tg in wk.groupby(["team", "opponent_team"]):
            rec = {c: float(tg[c].sum()) for c in ("passing_yards", "rushing_yards", "receiving_yards", "receptions")}
            allowed[(season, opp)].append(rec); league[season].append(rec)
        for r in wk.itertuples(index=False):
            hist[r.player_id].append((season, {c: float(getattr(r, c)) for c in cols[7:]}))
    df = pd.DataFrame(rows, columns=["season", "gid", "mk", "actual", "base", "f", "n"])
    df["half"] = (df.season >= 2025).astype(int)
    print("NFL player-game-stats", len(df))
    fit(df, "season-to-date factor")
    fit(df[df.n >= 8], "season-to-date, 8+ games")


if __name__ == "__main__":
    nba(sys.argv[1]); nfl(sys.argv[2])
