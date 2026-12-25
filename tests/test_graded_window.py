"""The graded-history window: a full window is normal, rows are held slim, and the fit stays fast."""
import os
import re
import sys
import time

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("PROPS_JOB", "1")

import core  # noqa: E402
import learn  # noqa: E402
import logutil  # noqa: E402


def _row(i):
    return {"pick_key": f"k{i:06d}", "commence_time": f"2026-12-{20 - i // 1000:02d}T00:00:00+00:00",
            "sport": "NBA", "result": "win", "prob": 0.5, "market_prob": 0.5,
            "book_probs": {"fanduel": 0.51, "_meta_checks": {"l5": "p"}, "_meta_officials": ["A B"],
                           "_meta_mates_out_keys": ["some player"], "_meta_p_canonical": 0.5}}


def _serve(n):
    """A database holding n outcomes, 1,000 a page, in keyset order."""
    rows = [_row(i) for i in range(n)]

    def sb(method, table, params=None, **k):
        if table != "props_outcomes" or params.get("sport") == "neq.NBA":   # every row is NBA
            return []
        start = int(params.get("offset", 0))
        if "or" in params:
            last = re.search(r'pick_key\.gt\."([^"]+)"', params["or"]).group(1)
            start = int(last[1:]) + 1
        return [dict(r) for r in rows[start:start + 1000]]
    return sb


def _with_db(n, fn, window=None):
    old = core.sb, core.SB_ON, core.graded_window
    fails = list(logutil.FAILURES)
    logutil.FAILURES.clear()
    core.sb, core.SB_ON = _serve(n), True
    if window:
        core.graded_window = lambda: window
    try:
        return fn(), [f["where"] for f in logutil.FAILURES]
    finally:
        core.sb, core.SB_ON, core.graded_window = old
        logutil.FAILURES[:] = fails


def test_a_full_window_is_not_a_failed_read():
    rows, fails = _with_db(4000, lambda: core.graded_rows("sport,prob,result,book_probs"), window=2000)
    assert sorted(r["pick_key"] for r in rows) == [f"k{i:06d}" for i in range(2000)]   # the newest ones
    assert fails == []


def test_other_reads_still_report_a_cap():
    params = {"select": "pick_key,commence_time", "order": "commence_time.desc,pick_key.asc"}
    rows, fails = _with_db(4000, lambda: core._paged("props_outcomes", params, cap=2000))
    assert len(rows) == 2000 and fails == ["read props_outcomes cap"]


def test_learning_reads_past_the_old_limit():
    old = core.in_scheduled_job
    try:
        core.in_scheduled_job = lambda: True
        assert core.graded_window() == 100000
        core.in_scheduled_job = lambda: False     # the app's server has less memory
        assert core.graded_window() == 50000
    finally:
        core.in_scheduled_job = old
    rows, fails = _with_db(3000, lambda: core.graded_rows("sport,prob,result,book_probs"))
    assert len(rows) == 3000 and fails == []


def test_slim_rows_keep_everything_learning_reads():
    src = _row(1)
    got = core._slim_graded([src, None])
    assert got[1] is None
    want = {k: v for k, v in src["book_probs"].items() if k != "_meta_officials"}
    assert got[0] == {**src, "book_probs": want}
    assert "_meta_officials" in src["book_probs"]      # the caller's row is untouched


def test_nothing_reads_a_dropped_field():
    """A learner that starts using a dropped field must take it off core._UNREAD_META."""
    for name in sorted(core._UNREAD_META):
        for folder in ("", "jobs", "bsim"):
            for f in sorted(os.listdir(os.path.join(ROOT, folder))):
                if not f.endswith(".py"):
                    continue
                with open(os.path.join(ROOT, folder, f), encoding="utf-8") as fh:
                    text = fh.read()
                hits = len(re.findall(r"[\"']" + name + r"[\"']", text))
                # core.py: once where it is saved, once in _UNREAD_META.
                assert hits <= (2 if f == "core.py" and not folder else 0), (name, f, hits)


def test_player_fit_time_grows_with_the_rows_not_their_square():
    def rows(n):
        return [{"sport": "NBA", "event_id": f"e{i // 40}", "commence_time": f"2026-12-{1 + i * 20 // n:02d}T00:00:00+00:00",
                 "market": "Points", "selection": f"P{i % 90}", "side": "Over", "point": 1.5,
                 "result": "win" if i * 7 % 13 < 6 else "loss", "prob": 0.5,
                 "book_probs": {"_meta_mates_out": i % 3, "_meta_mates_out_keys": ["x y"],
                                "_meta_opp_out_keys": ["z w"]}} for i in range(n)]
    saved = {k: dict(v) for k, v in learn.STORES["shipped"].items()}

    def secs(data):
        best = 9e9
        for _ in range(2):
            t = time.process_time()
            learn.fit_player_bias(data)
            best = min(best, time.process_time() - t)
        return best
    try:
        small, big = rows(4000), rows(16000)
        a, b = secs(small), secs(big)
    finally:
        for k, v in saved.items():
            learn.STORES["shipped"][k].clear()
            learn.STORES["shipped"][k].update(v)
    # Four times the rows: about 4x the time, 16x with the old per-row sets.
    assert b < 9 * max(a, 0.05), (a, b)
