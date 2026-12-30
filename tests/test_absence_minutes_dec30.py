"""Who gets an absent NBA player's minutes, and when a questionable tag stops counting."""
import copy
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nba  # noqa: E402
from bsim.common import still_questionable  # noqa: E402

RATE = {"pts": 0.5, "reb": 0.18, "ast": 0.11, "fg3m": 0.055, "stl": 0.03, "blk": 0.02, "tov": 0.06}


def _p(pid, pos, mins):
    return {"id": pid, "n": pid, "pos": pos, "min": mins, "gp": 30, "mins": mins * 30, "missed": 0, "out": False,
            "q": False, "pp": 1.0, "pr": 1.0, "st": int(mins > 26), "rate": dict(RATE), "rrate": dict(RATE),
            "hrate": dict(RATE), "avg": {k: v * mins for k, v in RATE.items()}}


def _world():
    team = lambda t: [_p(t + n, pos, m) for n, pos, m in (
        ("g1", "G", 34), ("g2", "G", 32), ("f1", "F", 33), ("f2", "F", 30), ("c1", "C", 30),
        ("g3", "G", 20), ("f3", "F", 20), ("c2", "C", 16), ("g4", "G", 13), ("f4", "F", 12))]
    T = {"off": 0.0, "def": 0.0, "pace": 99.0}
    D = {"lg": {"poss": 99.0, "ppp": 1.14}, "teams": {"H": dict(T), "A": dict(T)},
         "players": {"H": team("h"), "A": team("a")}, "posAvg": {k: dict(RATE) for k in "GFC"}}
    return D, {"id": "1", "home": "H", "away": "A", "day": "2026-12-30", "hrest": 2, "arest": 2}


def _home(D, g, **kw):
    R = nba.simulate(D, g, n=6000, seed=3, **kw)
    s = R["sides"][0]
    return {p["id"]: st for p, st in zip(s["act"], s["stats"])}


def _mean(x, pid, k):
    return float(np.mean(x[pid][k]))


def test_backup_at_his_position_gains_most():
    D, g = _world()
    full, short = _home(D, g), _home(D, g, out={"hg1": True})
    gain = lambda pid, k="min": _mean(short, pid, k) - _mean(full, pid, k)
    assert gain("hg3") > gain("hf3") + 0.5          # same minutes a night, only the position differs
    assert gain("hg3") > gain("hg2")                # the bench gains more than the other starter
    for k in ("pts", "reb", "ast"):
        assert gain("hg3", k) > 0
    # the other team is untouched and the floor time still adds up
    assert abs(sum(_mean(short, p, "min") for p in short) - sum(_mean(full, p, "min") for p in full)) < 3


def test_center_out_goes_to_the_backup_center():
    D, g = _world()
    full, short = _home(D, g), _home(D, g, out={"hc1": True})
    assert _mean(short, "hc2", "min") - _mean(full, "hc2", "min") > 3
    assert _mean(short, "hc2", "reb") > _mean(full, "hc2", "reb") * 1.15


def test_nobody_out_changes_nothing():
    D, g = _world()
    a, b = _home(D, g), _home(D, g, posTilt=0.0, qPlan=False)
    for pid in a:
        assert np.array_equal(a[pid]["pts"], b[pid]["pts"])


def test_questionable_who_sits_matches_listed_out():
    D, g = _world()
    out = _home(D, g, out={"hg1": True})
    D2 = copy.deepcopy(D)
    D2["players"]["H"][0].update(q=True, pp=1e-9)
    gap = lambda x: [abs(_mean(out, pid, "min") - _mean(x, pid, "min")) for pid in out]
    new, old = gap(_home(D2, g)), gap(_home(D2, g, qPlan=False))
    assert max(new) < 1.2
    assert sum(new) < 0.5 * sum(old)


def test_posted_lineup_settles_a_questionable_tag():
    D, g = _world()
    D["players"]["H"][0].update(q=True, pp=0.75)
    open_, confirmed = _home(D, g, keep_full=True), _home(D, g, out={"hg1": False}, keep_full=True)
    assert np.mean(open_["hg1"]["min"] == 0) > 0.2
    assert np.mean(confirmed["hg1"]["min"] == 0) < 0.01
    assert _mean(confirmed, "hg1", "min") > 30


def test_still_questionable():
    p = {"id": "x", "q": True}
    assert still_questionable(p, None) and still_questionable(p, {})
    assert not still_questionable(p, {"x": False})
    assert still_questionable({**p, "force_q": True}, {"x": False})
    assert not still_questionable({"id": "x", "q": False}, {})
