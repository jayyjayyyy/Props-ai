"""Walk-forward check of the full-roster NFL sim on real weekly box scores (nflverse).

    python scripts/nfl_walkforward.py            # the sim as shipped
    python scripts/nfl_walkforward.py --old      # the sim before the Dec 18 2026 pass (nfl.OLD_SHAPE)

For each week it rebuilds the data from earlier weeks only, marks out whoever was inactive on
game day (quarterbacks: whoever did not play), simulates every game and compares each listed
player with what he did. Files download into ./_nfl_cache. Not part of CI.
"""
import csv
import io
import os
import sys
import urllib.request

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nfl, nfl_prep  # noqa: E402

NFLV = "https://github.com/nflverse/nflverse-data/releases/download"
URL = {"player": NFLV + "/stats_player/stats_player_week_{y}.csv", "team": NFLV + "/stats_team/stats_team_week_{y}.csv",
       "roster": NFLV + "/weekly_rosters/roster_weekly_{y}.csv", "inj": NFLV + "/injuries/injuries_{y}.csv",
       "snaps": NFLV + "/snap_counts/snap_counts_{y}.csv",
       "games": "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"}
CACHE = "_nfl_cache"
WEEKS = {2025: range(6, 19), 2026: range(6, 16)}
STAT = {"pyds": "passing_yards", "cmp": "completions", "ptd": "passing_tds", "ryds": "rushing_yards", "car": "carries",
        "recyds": "receiving_yards", "rec": "receptions"}
ROLE = {"pyds": (("QB",), 150), "cmp": (("QB",), 12), "ptd": (("QB",), 0.8), "ryds": (("RB",), 25), "car": (("RB",), 6),
        "recyds": (("WR", "TE", "RB"), 20), "rec": (("WR", "TE", "RB"), 2)}


def path(kind, y=None):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, "games.csv" if kind == "games" else f"{kind}_{y}.csv")
    if not os.path.exists(p):
        urllib.request.urlretrieve(URL[kind].format(y=y), p)
    return p


def cut(text, keep):
    rd = csv.reader(io.StringIO(text))
    head = next(rd)
    k = {c: i for i, c in enumerate(head)}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(head)
    for row in rd:
        r = keep(row, k)
        if r is not None:
            w.writerow(r)
    return out.getvalue()


def run(season, weeks, n=3000, **kw):
    T = {k: open(path(k, season)).read() for k in ("player", "team", "roster", "inj", "snaps")}
    games_t, prior = open(path("games")).read(), open(path("team", season - 1)).read()
    box = pd.read_csv(path("player", season), low_memory=False)
    box = box[box.season_type == "REG"]
    ros = pd.read_csv(path("roster", season), low_memory=False, usecols=["gsis_id", "week", "game_type", "status"])
    recs = []
    for W in weeks:
        before = lambda col: (lambda row, k: row if float(row[k[col]] or 0) < W else None)
        upto = lambda col: (lambda row, k: row if float(row[k[col]] or 0) <= W else None)

        def blank(row, k):
            if row[k["season"]] == str(season) and row[k["game_type"]] != "REG":
                return None
            if row[k["season"]] == str(season) and float(row[k["week"]]) >= W:
                row = list(row)
                for c in ("home_score", "away_score", "result", "total"):
                    row[k[c]] = ""
            return row
        D = nfl_prep.build({"player": cut(T["player"], before("week")), "team": cut(T["team"], before("week")),
                            "games": cut(games_t, blank), "roster": cut(T["roster"], upto("week")),
                            "injuries": cut(T["inj"], upto("week")), "prior": prior,
                            "snaps": cut(T["snaps"], before("week"))}, season)
        bw = box[box.week == W].set_index("player_id")
        active = set(ros[(ros.week == W) & (ros.game_type == "REG") & (ros.status == "ACT")].gsis_id)
        for g in D["games"]:
            if g["wk"] != W:
                continue
            out = {p["id"]: (p["id"] not in bw.index) if p["pos"] == "QB" else (p["id"] not in active)
                   for t in (g["home"], g["away"]) for p in D["players"].get(t, []) if p["side"] == "O"}
            R = nfl.simulate(D, g, n=n, out=out, **kw)
            for s in R["sides"]:
                for p, st in zip(s["c"]["active"], s["stats"]):
                    b = bw.loc[p["id"]] if p["id"] in bw.index else None
                    if isinstance(b, pd.DataFrame):
                        b = b.iloc[0]
                    rec = {"season": season, "pos": p["pos"]}
                    val = lambda col: float(b[col]) if b is not None and b[col] == b[col] else 0.0
                    for k, col in STAT.items():
                        a = np.asarray(st[k], float)
                        if not len(a):
                            continue
                        x, sub = val(col), a[:500]
                        rec.update({k + "_mu": float(a.mean()), k + "_med": float(np.median(a)), k + "_act": x,
                                    k + "_crps": float(np.abs(a - x).mean()
                                                       - 0.5 * np.abs(sub[:, None] - sub[None, :]).mean())})
                    a = np.asarray(st["td"], float)
                    if len(a):
                        rec.update({"td_p": float((a >= 1).mean()), "td_mu": float(a.mean()),
                                    "td_act": val("rushing_tds") + val("receiving_tds")})
                    recs.append(rec)
    return recs


def report(recs):
    d = pd.DataFrame(recs)
    print(f"{len(d)} player-games")
    print("stat     n   level  actual over the sim's median   CRPS")
    for k, (pos, floor) in ROLE.items():
        q = d[d.pos.isin(pos) & (d[k + "_mu"] >= floor)]
        over = (q[k + "_act"] > q[k + "_med"]).mean() + 0.5 * (q[k + "_act"] == q[k + "_med"]).mean()
        print(f"{k:7s}{len(q):5d}  {q[k + '_mu'].sum() / q[k + '_act'].sum() - 1:+.1%}   {over:.3f}"
              f"                        {q[k + '_crps'].mean():.3f}")
    q = d[d.td_mu >= 0.15]
    y = (q.td_act >= 1).astype(float)
    print(f"anytime TD {len(q)}: said {q.td_p.mean():.3f}, went {y.mean():.3f}, Brier {((q.td_p - y) ** 2).mean():.4f}")


if __name__ == "__main__":
    kw = dict(nfl.OLD_SHAPE) if "--old" in sys.argv else {}
    out = []
    for season, weeks in WEEKS.items():
        out += run(season, weeks, **kw)
    report(out)
