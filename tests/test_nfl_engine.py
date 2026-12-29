"""NFL engine: no future data in the features, locked picks stay locked, and the gate holds."""
import os
import sys
import tempfile
from datetime import datetime

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nfl_engine import run  # noqa: E402
from nfl_engine.data import load, no_vig  # noqa: E402
from nfl_engine.learner import sig  # noqa: E402


def _games(folder, name="g.csv", unplayed=4, flip_from=None):
    r, rows = np.random.default_rng(1), []
    for i in range(200):
        a, h = r.choice(list("ABCDEFGH"), 2, replace=False)
        day = pd.Timestamp("2025-09-01") + pd.Timedelta(days=i // 4)
        margin, total = int(r.integers(1, 20) * r.choice([-1, 1])), int(r.integers(20, 60))
        if flip_from is not None and str(day.date()) >= flip_from:
            margin, total = -margin + 3, total + 9
        played = i < 200 - unplayed
        rows.append(dict(game_id=f"g{i}", season=2025, gameday=str(day.date()), gametime="13:00", away_team=a,
                         home_team=h, location="Home", result=margin if played else np.nan,
                         total=total if played else np.nan, spread_line=2.5, total_line=44.5, home_moneyline=-140,
                         away_moneyline=120, home_rest=7, away_rest=7, div_game=0, home_qb_id="q" + h, away_qb_id="q" + a))
    path = os.path.join(folder, name)
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_vig_is_removed():
    a, b = no_vig([-359.0, 130.0], [287.0, -150.0]), no_vig([287.0, -150.0], [-359.0, 130.0])
    assert np.allclose(a + b, 1) and a[0] > .7 and a[1] < .5


def test_features_never_see_the_future():
    cols, cut = ["elo_p", "form", "ats", "tot", "qbchg"], "2025-10-01"
    with tempfile.TemporaryDirectory() as t:
        x, z = load(_games(t)), load(_games(t, "z.csv", flip_from=cut))
    early = x.gameday <= cut
    assert np.allclose(x[early][cols], z[early][cols])
    assert not np.allclose(x[~early][cols], z[~early][cols])


def test_picks_lock_before_kickoff_and_never_change():
    with tempfile.TemporaryDirectory() as t:
        src, before = _games(t), datetime(2025, 10, 20, 12, 0, tzinfo=run.ET)
        late = datetime(2025, 10, 20, 13, 0, tzinfo=run.ET)
        os.mkdir(t + "/late")
        run.main(t + "/late", src, late, 10)
        assert not os.path.exists(t + "/late/picks.csv")
        run.main(t, src, before, 10)
        first = open(t + "/picks.csv").read()
        assert first.count("\n") == 5 and ",books\n" in first
        run.main(t, src, before, 10)
        assert open(t + "/picks.csv").read() == first
        run.main(t, _games(t, "done.csv", unplayed=0), datetime(2025, 10, 21, tzinfo=run.ET), 10)
        assert open(t + "/picks.csv").read() == first
        assert len(pd.read_csv(t + "/results.csv")) == 4 and "4 graded" in open(t + "/README.md").read()


def test_short_download_saves_nothing():
    with tempfile.TemporaryDirectory() as t:
        try:
            run.main(t, _games(t))
            raise AssertionError("a short file was accepted")
        except SystemExit:
            pass
        assert not os.path.exists(t + "/picks.csv")


def _takes_over(edge, seed, n=2200):
    r = np.random.default_rng(seed)
    X, p = np.column_stack([np.ones(n), r.normal(size=(n, 6))]), r.uniform(.25, .8, n)
    y = r.random(n) < sig(np.log(p / (1 - p)) + edge * X[:, 1])
    d = pd.DataFrame(dict(result=np.where(y, 3.0, -3.0), p=p, gameday=np.arange(n) // 14, season=2019))
    return any(who == "engine" for _, who in run.learn(d, X)[3])


def test_gate_ignores_luck_and_finds_a_real_edge():
    assert sum(_takes_over(0, i) for i in range(40)) <= 3
    assert sum(_takes_over(.4, i) for i in range(10)) >= 9
