"""A player's own first games back after missing 3+ team games: how far below normal? (Dec 19 2026)

NBA (player_box_*.csv in NBA_DIR) and NHL (sk_*.csv in NHL_DIR), regular season,
walk-forward. base = his last-20 average before tonight; ratio = sum(actual)/sum(base)
for returners, divided by the same ratio for everyone else that night (so the usual
drift of a trailing average cancels). By games missed and by game number back.

    python -I scripts/return_from_absence.py NBA_DIR NHL_DIR
"""
import sys, collections
import pandas as pd
import numpy as np


def run(d, stats, min_col, min_reg, label):
    hist = collections.defaultdict(list); team_games = collections.defaultdict(list)
    season_n = collections.defaultdict(lambda: collections.defaultdict(list)); rows = []
    for gid, g in d.groupby("game_id", sort=False):
        season = g.season.iloc[0]
        for tid, tg in g.groupby("team_id"):
            tl = team_games[(tid, season)]
            for _, r in tg.iterrows():
                pid = r.pid
                ms = season_n[(tid, season)][pid]
                h = hist[pid]
                if len(h) >= 20 and len(ms) >= 8 and np.mean(ms) >= min_reg:
                    pl = [x[0] for x in h[-30:]]
                    plset = set(pl)
                    # team games missed immediately before each of his recent games
                    idx = {x: i for i, x in enumerate(tl)}
                    seq = [i for i in (idx.get(x) for x in pl) if i is not None]
                    missed, back = 0, 1
                    last_i = len(tl)
                    gaps = []
                    for i in reversed(seq):
                        gaps.append(last_i - i - 1); last_i = i
                    # gaps[0] = games missed right before tonight, gaps[1] = before his previous game, ...
                    for k, gp in enumerate(gaps[:3]):
                        if gp >= 3:
                            missed, back = gp, k + 1
                            break
                    base = {c: float(np.mean([x[1][c] for x in h[-20:]])) for c in list(stats) + [min_col]}
                    rows.append((season, missed, back if missed else 0, *[float(r[c]) for c in list(stats) + [min_col]],
                                 *[base[c] for c in list(stats) + [min_col]]))
            tl.append(gid)
            for _, r in tg.iterrows():
                hist[r.pid].append((gid, {c: float(r[c]) for c in list(stats) + [min_col]}))
                season_n[(tid, season)][r.pid].append(r[min_col])
    cols = list(stats) + [min_col]
    df = pd.DataFrame(rows, columns=["season", "missed", "back"] + ["a_" + c for c in cols] + ["b_" + c for c in cols])
    ctrl = df[df.missed == 0]
    print(f"== {label}: {len(df)} player-games, {int((df.back == 1).sum())} first games back")
    for name, sub in (("1st game back, missed 3-5", df[(df.back == 1) & df.missed.between(3, 5)]),
                      ("1st game back, missed 6-10", df[(df.back == 1) & df.missed.between(6, 10)]),
                      ("1st game back, missed 11+", df[(df.back == 1) & (df.missed >= 11)]),
                      ("2nd game back", df[df.back == 2]), ("3rd game back", df[df.back == 3])):
        if len(sub) < 40:
            continue
        line = f"  {name:28s} n={len(sub):5d}"
        for c in cols:
            rr = (sub["a_" + c].sum() / sub["b_" + c].sum()) / (ctrl["a_" + c].sum() / ctrl["b_" + c].sum())
            ratios = sub["a_" + c] / sub["b_" + c].clip(lower=0.5)
            se = ratios.std() / np.sqrt(len(sub))
            line += f" | {c[:10]} {rr - 1:+.1%} (±{2 * se:.1%})"
        print(line)
        for half, ss in (("older seasons", sub[sub.season <= sub.season.quantile(0.5)]), ("newer seasons", sub[sub.season > sub.season.quantile(0.5)])):
            if len(ss) >= 40:
                c0 = cols[0]
                print(f"      {half}: {c0} {(ss['a_' + c0].sum() / ss['b_' + c0].sum()) / (ctrl['a_' + c0].sum() / ctrl['b_' + c0].sum()) - 1:+.1%} (n={len(ss)})")


if __name__ == "__main__":
    N, H = sys.argv[1], sys.argv[2]
    d = pd.concat([pd.read_csv(f"{N}/player_box_{y}.csv", low_memory=False,
                               usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "team_id", "minutes",
                                        "points", "rebounds", "assists"]) for y in (2024, 2025, 2026, 2027)])
    d = d[d.season_type == 2].dropna(subset=["athlete_id"])
    d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
    d = d[d.minutes > 0].rename(columns={"athlete_id": "pid"}).sort_values(["game_date", "game_id"])
    run(d, ["points", "rebounds", "assists"], "minutes", 20, "NBA")
    h = pd.concat([pd.read_csv(f"{H}/sk_{y}.csv", low_memory=False,
                               usecols=["team_id", "player_id", "points", "shots_on_goal", "toi", "game_id", "season",
                                        "game_date"]) for y in (2024, 2025, 2026, 2027)])
    h = h[(h.game_id // 10000) % 100 == 2]
    h["min"] = h.toi.astype(str).str.split(":").map(lambda x: int(x[0]) + int(x[1]) / 60 if len(x) == 2 and x[0].isdigit() else 0.0)
    h = h.rename(columns={"player_id": "pid"}).sort_values(["game_date", "game_id"])
    run(h, ["shots_on_goal", "points"], "min", 14, "NHL")
