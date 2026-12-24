"""Dec 24 2026 fourth review pass: regression tests."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np


def test_nfl_touchdowns_follow_touches():
    from bsim import nfl
    f = json.load(open(os.path.join(HERE, "fixtures_nfl_game.json")))
    R = nfl.simulate(f["D"], f["g"], n=8000, seed=11, idleVoid=False)
    s = R["sides"][0]
    for j in range(len(s["c"]["active"])):
        st = s["stats"][j]
        touched = (st["rec"] + st["car"]) > 0
        assert not np.any((st["td"] > 0) & ~touched)


def test_effective_n_is_cluster_robust():
    import random
    import engine_intelligence as ei
    random.seed(4)
    ids, ys = [], []
    for g in range(500):
        for _ in range(random.randint(5, 50)):
            ids.append(("NBA", str(g)))
            ys.append(1 if random.random() < 0.5 else 0)
    n_eff = ei._effective_n(ids, ys)
    assert n_eff > 0.5 * len(ys)        # independent outcomes: close to n
    same = [1 if int(i[1]) % 2 else 0 for i in ids]  # every prop in a game lands together
    assert ei._effective_n(ids, same) < 1000


def test_stale_injury_cache_is_not_used():
    import time
    from bsim import data
    url = "https://example.invalid/inj"
    import hashlib
    path = os.path.join(data.CACHE, hashlib.md5(url.encode()).hexdigest())
    os.makedirs(data.CACHE, exist_ok=True)
    open(path, "w").write("{}")
    old_t = time.time() - 10 * 86400
    os.utime(path, (old_t, old_t))
    orig = data.requests.get
    data.requests.get = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down"))
    try:
        try:
            data._fetch(url, 60, max_stale=7200)
            raised = False
        except Exception:
            raised = True
        assert raised
        assert data._fetch(url, 60) == "{}"      # box-score files keep any age
    finally:
        data.requests.get = orig
        os.remove(path)


def test_lineup_team_initials():
    from lineup_check import _same_team as same
    assert same("NY Knicks", "New York Knicks") and same("OKC Thunder", "Oklahoma City Thunder")
    assert not same("Boston Red Sox", "Chicago White Sox") and not same("NY Giants", "San Francisco Giants")


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
    print("review dec24 tests passed")
