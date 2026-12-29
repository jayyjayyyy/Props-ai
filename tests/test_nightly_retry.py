"""The nightly check is asked again once when the database cancels a slow read."""
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))
os.environ.setdefault("PROPS_JOB", "1")

import grade  # noqa: E402
import judge  # noqa: E402

REPORT = {"night": "2026-12-28", "verdict": "no_clear_change", "flags": [], "switch": {}, "judge": None}


def _run(fails):
    calls, old = [], judge.run

    def fake(_core):
        calls.append(1)
        if len(calls) <= fails:
            raise RuntimeError("Supabase GET props_outcomes HTTP 500")
        return REPORT
    judge.run = fake
    try:
        return grade.nightly_check(wait_s=0), len(calls)
    finally:
        judge.run = old


def test_a_good_check_runs_once():
    assert _run(0) == (True, 1)


def test_one_failed_read_is_tried_again():
    assert _run(1) == (True, 2)


def test_two_failures_stop_without_crashing_the_grading():
    assert _run(5) == (False, 2)
