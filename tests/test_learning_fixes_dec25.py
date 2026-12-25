"""Learning fixes of Dec 25 2026: absences can be learned, a refit sees tonight's grades,
and NBA alternate lines no longer push the other sports' games out of the window."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")

import core  # noqa: E402
import learn  # noqa: E402


def _absences(effect, seed, games=150, stars=12, mates=7):
    """Games where 3 of 12 stars sit; star i moves his teammates' Overs by +/- effect."""
    rnd = random.Random(seed)
    items = []
    for g in range(games):
        out = rnd.sample(range(stars), 3)
        for _ in range(mates):
            p = rnd.uniform(0.4, 0.6)
            z = math.log(p / (1 - p)) + sum(effect if i % 2 else -effect for i in out)
            y = float(rnd.random() < 1 / (1 + math.exp(-z)))
            items.append((p, y, {"event_id": g}, 3, tuple(f"S{i}" for i in out), None, 1.0))
    return items


def _fit(items):
    return learn._intercepts(items, lambda it: list(it[4]), learn.ABSENT_K,
                             learn.ABSENT_MIN_GAMES, learn.PLAYER_CAP)


def test_a_real_absence_effect_is_learned_with_the_right_sign():
    for seed in range(5):
        offs = _fit(_absences(0.35, seed))
        assert offs, "nothing learned from a large, steady effect"
        right = sum((v > 0) == bool(int(k[1:]) % 2) for k, v in offs.items())
        assert right >= 0.8 * len(offs), offs


def test_no_absence_effect_stays_near_zero():
    size = []
    for seed in range(20):
        offs = _fit(_absences(0.0, seed))
        size += [abs(offs.get(f"S{i}", 0.0)) for i in range(12)]
    assert sum(size) / len(size) < 0.03


def test_refit_drops_the_kept_copy_only_when_grades_changed():
    cleared, fp = [], ["a"]
    old = core._learn_impl, core._graded_fingerprint, core.LEARN_TTL, core._graded_picks
    saved = dict(core._LEARN_MEMO)

    def picks():
        return []
    picks.clear = lambda: cleared.append(1)
    core._learn_impl, core._graded_fingerprint = (lambda: 1), (lambda: fp[0])
    core.LEARN_TTL, core._graded_picks = 0, picks
    core._LEARN_MEMO.clear(); core._LEARN_MEMO.update(t=0.0, n=0)
    try:
        core.learn(); core.learn()
        assert not cleared                     # first fit, then nothing new
        fp[0] = "b"; core.learn()
        assert len(cleared) == 1               # new grades: read them
        fp[0] = None; core.learn()
        assert len(cleared) == 1               # can't tell: keep the copy
        core.learn(force=True)
        assert len(cleared) == 2
    finally:
        core._learn_impl, core._graded_fingerprint, core.LEARN_TTL, core._graded_picks = old
        core._LEARN_MEMO.clear(); core._LEARN_MEMO.update(saved)


def test_small_sports_keep_games_older_than_a_full_window():
    calls = []
    t = lambda d: f"2026-12-{d:02d}T00:00:00+00:00"
    newest = [{"pick_key": f"n{i}", "sport": "NBA", "commence_time": t(20)} for i in range(5)]
    newest += [{"pick_key": "f1", "sport": "NFL", "commence_time": t(19)}]
    older = [{"pick_key": "f1", "sport": "NFL", "commence_time": t(19)},
             {"pick_key": "f0", "sport": "NFL", "commence_time": t(6)}]

    def paged(table, params, **kw):
        calls.append((table, params, kw))
        if table == "props_picks":
            return []
        return [dict(r) for r in (older if "sport" in params else newest)]
    old = core._paged, core.SB_ON, core.graded_window
    core._paged, core.SB_ON = paged, True
    try:
        core.graded_window = lambda: 6
        got = core.graded_rows("sport,result")
        assert [r["pick_key"] for r in got].count("f1") == 1 and got[-1]["pick_key"] == "f0"
        extra = [c for c in calls if "sport" in c[1]]
        assert len(extra) == 1 and extra[0][1]["sport"] == "neq.NBA"
        assert extra[0][1]["commence_time"] == f"lte.{t(19)}"
        calls.clear()
        core.graded_window = lambda: 7         # window not full: nothing older exists
        core.graded_rows("sport,result")
        assert not [c for c in calls if "sport" in c[1]]
    finally:
        core._paged, core.SB_ON, core.graded_window = old
