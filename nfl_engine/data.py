"""Real NFL games -> leak-free pre-game features + no-vig prices, in date order."""
import numpy as np
import pandas as pd

URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"

def dec(a):
    a = np.asarray(a, float)
    return np.where(a > 0, 1 + a / 100, 1 + 100 / np.abs(a))

def no_vig(a, b, k_iters=50):
    """Power method: find k with pa^k + pb^k = 1. Handles favourites better than a plain split."""
    pa, pb = 1 / dec(a), 1 / dec(b)
    lo, hi = np.full(pa.shape, .5), np.full(pa.shape, 2.)
    for _ in range(k_iters):
        k = (lo + hi) / 2
        big = pa ** k + pb ** k > 1
        lo, hi = np.where(big, k, lo), np.where(big, hi, k)
    return pa ** k

def load(path=URL):
    g = pd.read_csv(path).sort_values(["gameday", "gametime", "game_id"], kind="stable").reset_index(drop=True)
    elo, qb, form, tot, ats, seen = {}, {}, {}, {}, {}, {}
    out = []
    for day, block in g.groupby("gameday", sort=True):   # whole day is priced before any of it is learned
        for r in block.itertuples():
            h, a = r.home_team, r.away_team
            for t in (h, a):
                if t in elo and seen[t] != r.season:
                    elo[t] *= .67; form[t] = 0.; tot[t] = 0.; ats[t] = 0.
                if t not in elo: elo[t] = form[t] = tot[t] = ats[t] = 0.
                seen[t] = r.season
            hfa = 0 if r.location == "Neutral" else 45
            e = 1 / (1 + 10 ** (-(elo[h] - elo[a] + hfa) / 400))
            chg = lambda t, q: float(t in qb and isinstance(q, str) and qb[t] != q)
            out.append((r.Index, e, form[h] - form[a], ats[h] - ats[a], tot[h] + tot[a],
                        chg(h, r.home_qb_id) - chg(a, r.away_qb_id)))
        for r in block.itertuples():
            if np.isnan(r.result): continue
            h, a = r.home_team, r.away_team
            hfa = 0 if r.location == "Neutral" else 45
            d = elo[h] - elo[a] + hfa
            e = 1 / (1 + 10 ** (-d / 400)); s = .5 + .5 * np.sign(r.result)
            m = np.log(abs(r.result) + 1) * 2.2 / (2.2 + .001 * (d if r.result > 0 else -d))
            elo[h] += 20 * m * (s - e); elo[a] -= 20 * m * (s - e)
            form[h] += .2 * (r.result / 10 - form[h]); form[a] += .2 * (-r.result / 10 - form[a])
            if not np.isnan(r.spread_line):
                c = (r.result - r.spread_line) / 10
                ats[h] += .2 * (c - ats[h]); ats[a] += .2 * (-c - ats[a])
            if not np.isnan(r.total_line):
                c = (r.total - r.total_line) / 10
                tot[h] += .2 * (c - tot[h]); tot[a] += .2 * (c - tot[a])
            for t, q in ((h, r.home_qb_id), (a, r.away_qb_id)):
                if isinstance(q, str): qb[t] = q
    f = pd.DataFrame(out, columns=["i", "elo_p", "form", "ats", "tot", "qbchg"]).set_index("i")
    return g.join(f)


def features(d):
    """The moneyline checks. Everything here is known before kickoff."""
    lg = lambda p: np.log(p / (1 - p))
    return np.column_stack([np.ones(len(d)), lg(d.elo_p) - lg(d.p), d.form, d.ats,
                            (d.home_rest - d.away_rest).clip(-7, 7) / 7, d.qbchg, d.div_game - .35]).astype(float)
