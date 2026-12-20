"""NFL sim against real box scores, by role, for the players who played (Dec 20 2026).

    python scripts/nfl_role_walkforward.py                 # the sim as shipped
    python scripts/nfl_role_walkforward.py --before        # without shareFix / idleVoid

scripts/nfl_walkforward.py scores every listed player in one pool. That hid a tilt: the sim
was level overall but short for the players books actually hang lines on. A lead back's
carries ran 9-11% low and a top receiver's catches 12-14% low in each of 2024, 2025 and 2026,
because (1) scaling the noisy shares back to one takes volume from the big roles and (2) every
player's numbers carried the 3-7% of days he is active and gets nothing, although a prop is
void when he does not play.

For each week the data is rebuilt from earlier weeks only and whoever was inactive is out.
A player counts when he has a box-score line that week. 2024-25 is the fitting set and 2026
the held-out one. Files download into ./_nfl_cache. Not part of CI.
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nfl_walkforward as W  # noqa: E402
from bsim import nfl, nfl_prep  # noqa: E402

WEEKS = {2024: range(5, 19), 2025: range(5, 19), 2026: range(5, 16)}
STAT = {"ryds": "rushing_yards", "car": "carries", "recyds": "receiving_yards", "rec": "receptions",
        "pyds": "passing_yards", "cmp": "completions"}


def run(season, weeks, n=1500, **kw):
    path, cut = W.path, W.cut
    T = {k: open(path(k, season)).read() for k in ("player", "team", "roster", "inj", "snaps")}
    games_t, prior = open(path("games")).read(), open(path("team", season - 1)).read()
    box = pd.read_csv(path("player", season), low_memory=False)
    box = box[box.season_type == "REG"]
    ros = pd.read_csv(path("roster", season), low_memory=False, usecols=["gsis_id", "week", "game_type", "status"])
    recs = []
    for wk in weeks:
        before = lambda col: (lambda row, k: row if float(row[k[col]] or 0) < wk else None)
        upto = lambda col: (lambda row, k: row if float(row[k[col]] or 0) <= wk else None)

        def blank(row, k):
            if row[k["season"]] == str(season) and row[k["game_type"]] != "REG":
                return None
            if row[k["season"]] == str(season) and float(row[k["week"]]) >= wk:
                row = list(row)
                for c in ("home_score", "away_score", "result", "total"):
                    row[k[c]] = ""
            return row
        D = nfl_prep.build({"player": cut(T["player"], before("week")), "team": cut(T["team"], before("week")),
                            "games": cut(games_t, blank), "roster": cut(T["roster"], upto("week")),
                            "injuries": cut(T["inj"], upto("week")), "prior": prior,
                            "snaps": cut(T["snaps"], before("week"))}, season)
        bw = box[box.week == wk].set_index("player_id")
        active = set(ros[(ros.week == wk) & (ros.game_type == "REG") & (ros.status == "ACT")].gsis_id)
        for g in D["games"]:
            if g["wk"] != wk:
                continue
            out = {p["id"]: (p["id"] not in bw.index) if p["pos"] == "QB" else (p["id"] not in active)
                   for t in (g["home"], g["away"]) for p in D["players"].get(t, []) if p["side"] == "O"}
            R = nfl.simulate(D, g, n=n, out=out, **kw)
            for s in R["sides"]:
                for p, st in zip(s["c"]["active"], s["stats"]):
                    b = bw.loc[p["id"]] if p["id"] in bw.index else None
                    if isinstance(b, pd.DataFrame):
                        b = b.iloc[0]
                    rec = {"season": season, "pos": p["pos"], "played": b is not None,
                           "s_car": p.get("car") or 0, "s_tgt": p.get("tgt") or 0}
                    for k, col in STAT.items():
                        a = np.asarray(st[k], float)
                        if not len(a):
                            continue
                        x = float(b[col]) if b is not None and b[col] == b[col] else 0.0
                        sub = a[:400]
                        rec.update({k + "_mu": float(a.mean()), k + "_med": float(np.median(a)), k + "_act": x,
                                    k + "_crps": float(np.abs(a - x).mean()
                                                       - 0.5 * np.abs(sub[:, None] - sub[None, :]).mean())})
                    recs.append(rec)
    return recs


ROLES = [("RB, 10+ carries a game: rush yds", lambda d: d[d.pos.isin(["RB", "FB"]) & (d.s_car >= 10)], "ryds"),
         ("RB, 10+ carries a game: carries", lambda d: d[d.pos.isin(["RB", "FB"]) & (d.s_car >= 10)], "car"),
         ("RB, 3-10 carries: rush yds", lambda d: d[d.pos.isin(["RB", "FB"]) & (d.s_car < 10) & (d.s_car >= 3)], "ryds"),
         ("QB: pass yds", lambda d: d[(d.pos == "QB") & (d.pyds_mu > 120)], "pyds"),
         ("QB: completions", lambda d: d[(d.pos == "QB") & (d.pyds_mu > 120)], "cmp"),
         ("7.5+ targets: rec yds", lambda d: d[d.pos.isin(["WR", "TE", "RB"]) & (d.s_tgt >= 7.5)], "recyds"),
         ("7.5+ targets: catches", lambda d: d[d.pos.isin(["WR", "TE", "RB"]) & (d.s_tgt >= 7.5)], "rec"),
         ("5.5-7.5 targets: rec yds", lambda d: d[d.pos.isin(["WR", "TE", "RB"]) & (d.s_tgt >= 5.5) & (d.s_tgt < 7.5)], "recyds"),
         ("5.5-7.5 targets: catches", lambda d: d[d.pos.isin(["WR", "TE", "RB"]) & (d.s_tgt >= 5.5) & (d.s_tgt < 7.5)], "rec"),
         ("3.5-5.5 targets: rec yds", lambda d: d[d.pos.isin(["WR", "TE", "RB"]) & (d.s_tgt >= 3.5) & (d.s_tgt < 5.5)], "recyds"),
         ("2-3.5 targets: rec yds", lambda d: d[d.pos.isin(["WR", "TE", "RB"]) & (d.s_tgt >= 2) & (d.s_tgt < 3.5)], "recyds")]


def report(recs):
    d = pd.DataFrame(recs)
    d = d[d.played]
    for seasons, label in (((2024, 2025), "2024-25 (fitted)"), ((2026,), "2026 (held out)")):
        print(f"== {label}: players with a box-score line")
        print(f"  {'role':34s}{'n':>6s}  level   actual over the sim's median   CRPS")
        for name, pick, k in ROLES:
            q = pick(d)
            q = q[q.season.isin(seasons)]
            if not len(q):
                continue
            over = (q[k + "_act"] > q[k + "_med"]).mean() + 0.5 * (q[k + "_act"] == q[k + "_med"]).mean()
            print(f"  {name:34s}{len(q):6d}  {q[k + '_mu'].sum() / q[k + '_act'].sum() - 1:+6.1%}   {over:.3f}"
                  f"                      {q[k + '_crps'].mean():.3f}")


if __name__ == "__main__":
    kw = {"shareFix": False, "idleVoid": False} if "--before" in sys.argv else {}
    out = []
    for season, weeks in WEEKS.items():
        out += run(season, weeks, **kw)
    report(out)
