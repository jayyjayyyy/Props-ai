"""Walk-forward backtest of how a player's stat moves when a regular teammate is out
(Dec 19 2026; results in SIM_REVIEW.md, "Teammates out: what the data said").

DATA_DIR holds sportsdataverse player_box_{2024..2027}.csv. Each player-game where a
regular teammate (6+ of the team's last 10 this season, 20+ minutes) did not play is
predicted from earlier games only (last-20 average), then adjusted by: the old flat
+2%/teammate, per-teammate with/without ratios at several shrink strengths
(model.pair_effects), and the usage-vacancy share. Saves records to OUT (pickle);
scripts/vacancy_eval.py fits on 2024-25 and scores 2026-27 with game-blocked CIs.

    python -I scripts/vacancy_backtest.py DATA_DIR OUT.pkl"""
import sys, math, collections
import pandas as pd
import numpy as np

D = sys.argv[1]
frames = []
for y in (2024, 2025, 2026, 2027):
    d = pd.read_csv(f"{D}/player_box_{y}.csv", low_memory=False,
                    usecols=["game_id", "season", "season_type", "game_date", "athlete_id", "athlete_display_name",
                             "team_id", "minutes", "points", "rebounds", "assists",
                             "three_point_field_goals_made", "did_not_play"])
    frames.append(d)
d = pd.concat(frames)
d = d[d.season_type.isin([2, 3])]
d["minutes"] = pd.to_numeric(d["minutes"], errors="coerce").fillna(0)
d = d.dropna(subset=["athlete_id"])
d["athlete_id"] = d["athlete_id"].astype(int)
d["game_date"] = pd.to_datetime(d["game_date"])
d = d.sort_values(["game_date", "game_id"])
d["pra"] = d.points + d.rebounds + d.assists
STATS = {"Points": "points", "Rebounds": "rebounds", "Assists": "assists", "3PM": "three_point_field_goals_made",
         "Pts+Reb+Ast": "pra"}

played = d[d.minutes > 0]
# per-player history of games played (newest appended as we go)
hist = collections.defaultdict(list)       # pid -> [(date, gid, {stat: v})]
played_ids = collections.defaultdict(set)  # pid -> game ids he played
team_games = collections.defaultdict(list) # team -> [gid] in order
team_roster_min = collections.defaultdict(lambda: collections.defaultdict(list))  # team -> pid -> [(gid, min)]
game_season = {}

TAUS = [0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50, None]   # None = raw (no shrink)
recs = []   # (season, stat, actual, base, n_out, {tau: factor}, flat_factor)

def pair(rows_p, mate_played, tau):
    vals = rows_p[-82:]
    if len(vals) < 7:
        return None
    allv = [v for _, _, v in vals]
    mu = sum(allv) / len(allv)
    if mu <= 0:
        return None
    var = sum((v - mu) ** 2 for v in allv) / max(1, len(allv) - 1)
    cv2 = max(var / (mu * mu), 0.01)
    shared = [dt for dt, gid, _ in vals if gid in mate_played]
    if len(mate_played) < 3 or not shared:
        return None
    since = min(shared)
    wo = [v for dt, gid, v in vals if gid not in mate_played and dt >= since]
    wi = [v for dt, gid, v in vals if gid in mate_played]
    if len(wo) < 2 or len(wi) < 5:
        return None
    m_wo, m_wi = sum(wo) / len(wo), sum(wi) / len(wi)
    raw = math.log((m_wo + 0.5) / (m_wi + 0.5))
    se2 = cv2 * (1 / len(wo) + 1 / len(wi))
    if tau is None:
        return raw
    return raw * tau ** 2 / (tau ** 2 + se2) if tau > 0 else 0.0

for gid, g in d.groupby("game_id", sort=False):
    date = g.game_date.iloc[0]
    season = int(g.season.iloc[0])
    for tid, tg in g.groupby("team_id"):
        tl = team_games[tid]
        # only this season's games: last season's regulars who left the team
        # in the summer must not read as "out" in October
        recent = [x for x in tl[-10:] if game_season.get(x) == season]
        here = set(tg[tg.minutes > 0].athlete_id)
        # regulars: played >= 6 of team's last 10, averaging >= 20 min in them
        outs = []
        for pid, lst in team_roster_min[tid].items():
            last = [(x, m) for x, m in lst if x in set(recent)]
            if len(recent) >= 8 and len(last) >= 6 and np.mean([m for _, m in last]) >= 20 and pid not in here:
                outs.append(pid)
        if outs:
            def base_of(pid, col):
                h_ = hist[pid][-20:]
                return float(np.mean([x[2][col] for x in h_])) if len(h_) >= 5 else 0.0
            lost = {col: sum(base_of(m, col) for m in outs) for col in STATS.values()}
            remain = {col: sum(base_of(p, col) for p in tg[tg.minutes > 0].athlete_id) for col in STATS.values()}
            for _, r in tg[tg.minutes > 0].iterrows():
                pid = r.athlete_id
                h = hist[pid]
                if len(h) < 20:
                    continue
                for mk, col in STATS.items():
                    rows_p = [(dt, x, s[col]) for dt, x, s in h][::-1][:82][::-1]
                    base = float(np.mean([v for _, _, v in rows_p[-20:]]))
                    if base <= 0.5:
                        continue
                    facs = {}
                    for tau in TAUS:
                        L = 0.0
                        ok = False
                        for m in outs:
                            e = pair(list(reversed(list(reversed(rows_p)))), played_ids[m], tau)
                            if e is not None:
                                L += e
                                ok = True
                        facs[tau] = math.exp(max(-0.4, min(0.4, L))) if ok else None
                    if facs[0.15] is None:
                        continue
                    flat = 1 + min(0.02 * len(outs), 0.06)
                    share = lost[col] / (lost[col] + remain[col]) if lost[col] + remain[col] > 0 else 0.0
                    recs.append((season, mk, float(r[col]), base, len(outs), facs, flat, share, gid, tid, lost[col]))
        # update history after scoring this game
        tl.append(gid)
        game_season[gid] = season
        for _, r in tg.iterrows():
            pid = r.athlete_id
            team_roster_min[tid][pid].append((gid, r.minutes))
            if r.minutes > 0:
                played_ids[pid].add(gid)
                hist[pid].append((date, gid, {c: float(r[c]) for c in STATS.values()}))

print("records:", len(recs))
df = pd.DataFrame([(s, mk, a, b, n, fl, sh, gi, ti, lo, *[f[t] for t in TAUS]) for s, mk, a, b, n, f, fl, sh, gi, ti, lo in recs],
                  columns=["season", "mk", "actual", "base", "n_out", "flat", "lost_share", "gid", "tid", "lost"] + [f"t{t}" for t in TAUS])
df.to_pickle(sys.argv[2] if len(sys.argv) > 2 else "pair_recs.pkl")
