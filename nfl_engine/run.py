"""Daily NFL job: learn from finished games, lock picks for upcoming ones, grade the locked ones.

    python -m nfl_engine.run DATA_DIR

Writes picks.csv (append only), results.csv and README.md (the readable summary) to DATA_DIR.
Uses nflverse's free games file: no odds credits, no database, nothing the live app reads.

The books' no-vig price is published until the engine proves it is better. Proof is a running
likelihood ratio, engine vs books, on games the engine had not seen. At 20x the engine takes over;
if the books then beat it 20x from that point, they take back over. The ratio can be checked every
day without lucky streaks piling up into a false win.
"""
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nfl_engine.data import URL, features, load, no_vig
from nfl_engine.learner import Learner

ET = ZoneInfo("America/New_York")
TRUST, MEMORY = 1000.0, 1.0     # chosen on seasons through 2018 (scripts/nfl_engine_backtest.py)
PROOF, TEST_FROM = np.log(20), 2019
MIN_FINISHED = 5000             # a short download must never be learned from or saved
PICKS = ["game_id", "locked_at", "kickoff", "away", "home", "away_ml", "home_ml",
         "p_books", "p_engine", "p_final", "source"]


def loss(p, y):
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def learn(done, X):
    """Replay finished games in order. Returns (model, who is in charge, log proof, takeovers)."""
    m, live, proof, log = Learner(X.shape[1], TRUST, MEMORY), "books", 0.0, []
    y, p = (done.result > 0).values * 1.0, done.p.values
    day, season = done.gameday.values, done.season.values
    i = 0
    while i < len(done):
        j = i
        while j < len(done) and day[j] == day[i]:
            j += 1
        guess = [m.predict(p[k], X[k]) for k in range(i, j)]     # price the whole day first
        for k in range(i, j):
            if season[k] >= TEST_FROM:
                gain = loss(p[k], y[k]) - loss(guess[k - i], y[k])
                proof += gain if live == "books" else -gain
            m.learn(p[k], X[k], y[k])
        if proof >= PROOF:
            live, proof = ("engine" if live == "books" else "books"), 0.0
            log.append((day[i], live))
        i = j
    return m, live, proof, log


def read(path, cols):
    return pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=cols)


def last_locks(picks):
    return picks.sort_values("locked_at", kind="stable").drop_duplicates("game_id", keep="last")


def main(folder, source=URL, now=None, min_finished=MIN_FINISHED):
    now = now or datetime.now(ET)
    g = load(source)
    g = g[g.home_moneyline.notna() & g.away_moneyline.notna()].copy()
    g["p"] = no_vig(g.home_moneyline, g.away_moneyline)
    X = features(g)
    if not np.isfinite(X).all():
        raise SystemExit("Missing values in the games file. Nothing was saved.")
    done = (g.result.notna() & (g.result != 0)).values
    if done.sum() < min_finished:
        raise SystemExit(f"Only {done.sum()} finished games came back. Nothing was saved.")
    m, live, proof, log = learn(g[done], X[done])

    picks = read(os.path.join(folder, "picks.csv"), PICKS)
    last = {r.game_id: r for r in last_locks(picks).itertuples()}
    new, todo = [], g.result.isna().values
    for r, x in zip(g[todo].itertuples(), X[todo]):
        if not isinstance(r.gametime, str):
            continue
        kick = datetime.fromisoformat(f"{r.gameday}T{r.gametime}").replace(tzinfo=ET)
        if kick <= now:
            continue                                             # started: too late to predict
        engine = float(m.predict(r.p, x))
        final = engine if live == "engine" else r.p
        old = last.get(r.game_id)
        if old is not None and (old.home_ml, old.away_ml, old.source) == (r.home_moneyline, r.away_moneyline, live):
            continue
        new.append([r.game_id, now.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds"), kick.isoformat(),
                    r.away_team, r.home_team, r.away_moneyline, r.home_moneyline,
                    round(r.p, 5), round(engine, 5), round(final, 5), live])
    if new:                                                      # append only: old rows are never rewritten
        path = os.path.join(folder, "picks.csv")
        pd.DataFrame(new, columns=PICKS).to_csv(path, mode="a", index=False, header=not os.path.exists(path))
        picks = read(path, PICKS)

    res = g[g.result.notna() & g.game_id.isin(picks.game_id)]
    res = pd.DataFrame({"game_id": res.game_id, "home_margin": res.result, "p_close": res.p.round(5)})
    res.to_csv(os.path.join(folder, "results.csv"), index=False)
    text = summary(picks, res, live, proof, log, int(done.sum()), now)
    with open(os.path.join(folder, "README.md"), "w") as f:
        f.write(text)
    print(f"Locked {len(new)} new prices.\n\n{text}")
    return live


def summary(picks, res, live, proof, log, n, now):
    out = ["# NFL engine", "", f"Learned from {n:,} finished games. **In charge: {live}.** "
           f"Proof for the other side: {np.exp(proof):.1f}x of the 20x needed.", ""]
    out += [f"- {d}: {who} took over" for d, who in log]
    lock = last_locks(picks)
    g = lock.merge(res[res.home_margin != 0], on="game_id")
    if len(g):
        y = (g.home_margin > 0) * 1.0
        right = lambda p: f"{((p > .5) == (y > 0)).mean():.0%}"
        out += [f"## Locked picks so far: {len(g)} graded", "", "| | Right | Log loss (lower is better) |", "|---|---|---|"]
        out += [f"| {name} | {right(g[c])} | {loss(g[c], y).mean():.4f} |"
                for name, c in (("Published", "p_final"), ("Books", "p_books"), ("Engine", "p_engine"))] + [""]
    up = lock[pd.to_datetime(lock.kickoff, utc=True) > pd.Timestamp(now)] if len(lock) else lock
    if len(up):
        up = up.assign(c=(up.p_final - .5).abs()).sort_values("c", ascending=False)
        out += ["## Upcoming", "", "| Date | Game | Favorite | Chance | Engine |", "|---|---|---|---|---|"]
        for r in up.itertuples():
            h = r.p_final >= .5
            out.append(f"| {r.kickoff[:10]} | {r.away} @ {r.home} | {r.home if h else r.away} | "
                       f"{r.p_final if h else 1 - r.p_final:.0%} | {r.p_engine if h else 1 - r.p_engine:.0%} |")
        out += ["", "These are chances, not an edge over the books."]
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    main(sys.argv[1])
