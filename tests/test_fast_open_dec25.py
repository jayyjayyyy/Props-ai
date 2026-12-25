"""Dec 25 2026: opening a game no longer waits on relearning."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core  # noqa: E402


class _State:
    """Swap core's learning pieces for fakes, and put them back."""
    def __init__(self, job=False, **memo):
        self.job, self.memo = job, memo

    def __enter__(self):
        self.saved = (core.learn, core._learn_impl, core._graded_fingerprint, core.in_scheduled_job,
                      core.fit_market_blend_soon, dict(core._LEARN_MEMO))
        core.in_scheduled_job = lambda: self.job
        core._LEARN_MEMO.clear()
        core._LEARN_MEMO.update({"t": 0.0, "n": 0, **self.memo})

    def __exit__(self, *a):
        (core.learn, core._learn_impl, core._graded_fingerprint, core.in_scheduled_job,
         core.fit_market_blend_soon) = self.saved[:5]
        core._LEARN_MEMO.clear()
        core._LEARN_MEMO.update(self.saved[5])


def test_app_waits_only_when_nothing_is_learned_yet():
    for job, memo, want in ((False, {}, "wait"),
                            (False, {"t": 1.0, "fit_t": time.time() - 3600}, "background"),
                            (False, {"t": 1.0, "fit_t": time.time() - core.LEARN_MAX_SKIP - 1}, "wait"),
                            (True, {"t": 1.0, "fit_t": time.time()}, "wait")):
        did = []
        with _State(job, **memo):
            core.learn = lambda: did.append("wait")
            core.fit_market_blend_soon = lambda wait_s=0: did.append("background")
            core._learn_for_pricing()
        assert did == [want], (job, memo, did)


def test_a_refit_waits_for_the_board_being_priced():
    order, inside, go = [], threading.Event(), threading.Event()
    with _State(False, t=1.0, fit_t=time.time()):
        core.fit_market_blend_soon = lambda wait_s=0: None
        core._graded_fingerprint = lambda: None
        core._learn_impl = lambda: order.append("refit") or 1

        @core._pricing
        def price():
            inside.set()
            go.wait(5)
            order.append("priced")
        a = threading.Thread(target=price)
        a.start()
        assert inside.wait(5)
        b = threading.Thread(target=lambda: core.learn(force=True))
        b.start()
        time.sleep(0.2)
        assert order == []                       # the refit is holding off
        go.set()
        a.join(5)
        b.join(5)
    assert order == ["priced", "refit"] and core._PRICING_N[0] == 0


def test_a_failed_pull_does_not_block_later_refits():
    with _State(False, t=1.0, fit_t=time.time()):
        core.fit_market_blend_soon = lambda wait_s=0: None

        @core._pricing
        def broken():
            raise ValueError("no odds")
        try:
            broken()
        except ValueError:
            pass
    assert core._PRICING_N[0] == 0


def test_the_blend_fit_uses_the_rows_it_is_given():
    old, reads, memo = core.graded_rows, [], dict(core._BLEND_MEMO)
    core.graded_rows = lambda *a, **k: reads.append(1) or []
    row = {"sport": "NBA", "market": "Points", "result": "win", "event_id": "e", "market_prob": .5}
    try:
        core._fit_market_blend([{**row, "sim_prob": .55}], {}, force=True)
        assert reads == []
        core._fit_market_blend([row], {}, force=True)      # an older database: no sim numbers
        core._fit_market_blend([], {}, force=True)
        assert reads == [1, 1]
    finally:
        core.graded_rows = old
        core._BLEND_MEMO.clear()
        core._BLEND_MEMO.update(memo)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
