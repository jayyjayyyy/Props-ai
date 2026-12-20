"""learn() refits only when something new was graded (or force / every LEARN_MAX_SKIP)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")

import core  # noqa: E402


def test_refit_only_when_new_grades():
    calls, fp = [], [("2026-12-20T14:00", "2026-12-20T13:00")]
    orig_impl, orig_fp, orig_ttl = core._learn_impl, core._graded_fingerprint, core.LEARN_TTL
    saved = dict(core._LEARN_MEMO)
    core._learn_impl = lambda: calls.append(1) or len(calls)
    core._graded_fingerprint = lambda: fp[0]
    core.LEARN_TTL = 0          # every call is past the TTL
    core._LEARN_MEMO.clear(); core._LEARN_MEMO.update(t=0.0, n=0)
    try:
        assert core.learn() == 1 and len(calls) == 1          # first fit
        assert core.learn() == 1 and len(calls) == 1          # nothing new graded: no refit
        fp[0] = ("2026-12-20T16:00", "2026-12-20T13:00")
        assert core.learn() == 2 and len(calls) == 2          # new grades: refit
        assert core.learn(force=True) == 3                    # a manual retrain always refits
        core._LEARN_MEMO["fit_t"] -= core.LEARN_MAX_SKIP + 1
        assert core.learn() == 4                              # safety refit after LEARN_MAX_SKIP
        fp[0] = None
        assert core.learn() == 5                              # can't tell: refit, as before
    finally:
        core._learn_impl, core._graded_fingerprint, core.LEARN_TTL = orig_impl, orig_fp, orig_ttl
        core._LEARN_MEMO.clear(); core._LEARN_MEMO.update(saved)
