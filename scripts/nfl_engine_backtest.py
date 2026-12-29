"""NFL engine vs the books, 2006 on. Settings are chosen on seasons through 2018, scored on 2019+.

    python scripts/nfl_engine_backtest.py [games.csv]
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nfl_engine.data import URL, dec, load, no_vig  # noqa: E402
from nfl_engine.learner import Learner  # noqa: E402

g = load(sys.argv[1] if len(sys.argv) > 1 else URL)
lg = lambda p: np.log(p / (1 - p)); L = lambda p, y: -(y * np.log(p) + (1 - y) * np.log(1 - p))
def frame(kind):
    d = g[g.result.notna()].copy()
    A, B = {"moneyline": ("home_moneyline", "away_moneyline"), "spread": ("home_spread_odds", "away_spread_odds"), "total": ("over_odds", "under_odds")}[kind]
    d = d[d[A].notna() & d[B].notna()]
    m = {"moneyline": d.result, "spread": d.result - d.spread_line, "total": d.total - d.total_line}[kind]
    d = d[(m != 0) & m.notna()]; m = m[d.index]
    d["y"] = (m > 0).astype(float); d["p"] = no_vig(d[A], d[B]); d["oa"] = dec(d[A]); d["ob"] = dec(d[B])
    rest = (d.home_rest - d.away_rest).clip(-7, 7) / 7
    if kind == "total":
        # The file has game-day wind, not the forecast, so wind is left out.
        X = [np.ones(len(d)), d.tot, (d.total_line - 44) / 7]
    else: X = [np.ones(len(d)), lg(d.elo_p) - lg(d.p) if kind == "moneyline" else lg(d.elo_p) - d.spread_line / 7, d.form, d.ats, rest, d.qbchg, d.div_game - .35]
    return d, np.column_stack([np.asarray(x, float) for x in X])
def walk(d, X, trust, mem):
    m = Learner(X.shape[1], trust, mem); P = np.zeros(len(d)); y, p = d.y.values, d.p.values
    for _, ix in pd.Series(range(len(d))).groupby(d.gameday.values):
        ix = ix.values
        for i in ix: P[i] = m.predict(p[i], X[i])
        for i in ix: m.learn(p[i], X[i], y[i])
    return P, m
def ci(v, wk):                     # error margin by week, so same-week games are not counted as independent
    s = pd.Series(v).groupby(np.asarray(wk)).agg(["sum", "count"]); mu = v.mean()
    e = np.sqrt(((s["sum"] - mu * s["count"]) ** 2).sum()) / len(v); return mu, 1.96 * e
if __name__ == "__main__":
    for kind in ("moneyline", "spread", "total"):
        d, X = frame(kind); tune = (d.season <= 2018).values; te = ~tune; wk = (d.season * 100 + d.week).values
        best = min(((L(walk(d[tune], X[tune], t, m)[0], d.y.values[tune]).mean(), t, m) for t in (30, 100, 300, 1000) for m in (1., .9995, .999)))
        P, mod = walk(d, X, *best[1:]); y = d.y.values; p = d.p.values
        print(f"\n== {kind}: {len(d)} games {d.season.min()}-{d.season.max()}, test 2019+ = {te.sum()}  settings {best[1:]}")
        rows = [("books", p), ("engine", P), ("coin flip", np.full(len(p), .5))]
        if kind == "moneyline": rows.append(("ratings only", d.elo_p.values))
        for n, q in rows: print(f"  {n:13s} log loss {L(q,y)[te].mean():.4f}  picks right {((q>.5)==y)[te].mean()*100:.1f}%  ")
        mu, e = ci((L(p, y) - L(P, y))[te], wk[te]); print(f"  engine minus books (+ = better): {mu*1000:+.2f} ± {e*1000:.2f} per 1000")
        print("  weights", mod.w.round(3))
        for lim in (0, .01, .02):
            ea, eb = P * d.oa.values - 1, (1 - P) * d.ob.values - 1
            side = np.where(ea > eb, 1, 0); ev = np.maximum(ea, eb); b = te & (ev > lim)
            pr = np.where(side == 1, np.where(y == 1, d.oa - 1, -1), np.where(y == 0, d.ob - 1, -1))
            if b.sum() > 20: r, e = ci(pr[b], wk[b]); print(f"  bet when edge>{lim:.0%}: {b.sum()} bets, hit {(pr[b]>0).mean()*100:.1f}%, return {r*100:+.1f}% ± {e*100:.1f}")
    d, X = frame("moneyline"); y, p = d.y.values, d.p.values
    fp = np.maximum(p, 1 - p); win = np.where(p > .5, y, 1 - y); o = np.where(p > .5, d.oa, d.ob); pr = np.where(win == 1, o - 1, -1)
    wk = (d.season * 100 + d.week).values
    print("\n== every favourite, all seasons")
    for a, b in ((.5, .55), (.55, .6), (.6, .65), (.65, .7), (.7, .75), (.75, .8), (.8, .85), (.85, 1)):
        k = (fp >= a) & (fp < b); r, e = ci(pr[k], wk[k]); print(f"  {a:.0%}-{b:.0%}: n {k.sum()} books say {fp[k].mean()*100:.1f} hit {win[k].mean()*100:.1f} return {r*100:+.1f} ± {e*100:.1f}")
