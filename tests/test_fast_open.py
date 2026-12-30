"""Saved learning, the shared-cache fix, the app watch and the flagged-bet record (Dec 30 2026)."""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))

import core
import learn
import learned_state as ls
import model


# ---------- saved learning ----------

def test_codec_round_trips_every_shape_learning_uses():
    curve = learn.fit_isotonic([i / 50 for i in range(50)], [1 if i % 3 else 0 for i in range(50)])
    v = {("NBA", "Points"): (1, 2.5), "s": {1, 2}, "f": frozenset({"a"}), 3: [None, True, "x"],
         "curve": curve}
    back = ls.dec(json.loads(json.dumps(ls.enc(v))))
    assert back[("NBA", "Points")] == (1, 2.5) and back["s"] == {1, 2} and back[3] == [None, True, "x"]
    assert back["f"] == frozenset({"a"})
    for p in (0.0, 0.11, 0.5, 0.93, 1.0):
        assert back["curve"](p) == curve(p)


def test_codec_refuses_what_it_cannot_rebuild():
    try:
        ls.enc({"f": lambda: 1})
    except TypeError:
        return
    raise AssertionError("a plain function must not be saved")


def test_restore_puts_back_exactly_what_was_saved_and_keeps_the_same_objects():
    before = ls.capture()
    blob = ls.pack(before, {"version": ls.code_version(), "n": 7})
    lw, cw = core.LEARNED_WEIGHT, model.CHECK_W
    saved_lw, saved_cw = dict(lw), dict(cw)
    try:
        lw["junk"] = 1
        cw.clear()
        meta, state = ls.unpack(blob)
        assert meta["n"] == 7 and ls.restore(state)
        assert core.LEARNED_WEIGHT is lw and model.CHECK_W is cw     # in place: readers hold these
        assert json.dumps(ls.enc(ls.capture()), sort_keys=True) == json.dumps(ls.enc(before), sort_keys=True)
    finally:
        lw.clear(); lw.update(saved_lw); cw.clear(); cw.update(saved_cw)


def test_restore_is_all_or_nothing():
    state = ls.unpack(ls.pack(ls.capture(), {}))[1]
    short = dict(state); short.pop(sorted(short)[0])
    assert ls.restore(short) is False
    wrong = dict(state); k = next(k for k, v in state.items() if isinstance(v, dict)); wrong[k] = [1]
    assert ls.restore(wrong) is False
    assert ls.unpack("not a blob") is None and ls.unpack(None) is None


class _fake_settings:
    """Stand-in settings table, with the engine's own put back afterwards."""
    def __enter__(self):
        self.store, self.old = {}, (core.save_setting, core.setting, dict(core._LEARNED_FROM))
        core.save_setting = lambda k, v: self.store.__setitem__(k, v)
        core.setting = lambda k, *a: self.store.get(k)
        core._LEARNED_FROM.update(at=None, n=0)
        return self.store

    def __exit__(self, *exc):
        core.save_setting, core.setting = self.old[0], self.old[1]
        core._LEARNED_FROM.update(self.old[2])


def test_job_saves_and_app_loads():
    marker = dict(core.LEARNED_WEIGHT)
    with _fake_settings() as store:
        core.LEARNED_WEIGHT["_t"] = 0.33
        assert core._save_learned(1234, (1, "x")) is True
        assert ls.KEY in store and json.loads(store[ls.META])["n"] == 1234
        core.LEARNED_WEIGHT.pop("_t")
        assert core._restore_learned(time.time()) == 1234
        assert core.LEARNED_WEIGHT.pop("_t") == 0.33
        assert core.LEARN_REPORT["learned_by"]["where"] == "scheduled job"
    assert dict(core.LEARNED_WEIGHT) == marker        # the restore put the saved weights back


def test_app_learns_for_itself_when_saved_state_is_old_or_from_other_code():
    with _fake_settings() as store:
        assert core._restore_learned(time.time()) is None                 # nothing saved
        core._save_learned(10, None)
        assert core._restore_learned(time.time() + ls.MAX_AGE_S + 60) is None   # over a day old
        meta = json.loads(store[ls.META]); meta["version"] = "older-code"
        store[ls.META] = json.dumps(meta)
        assert core._restore_learned(time.time()) is None                 # saved by different code
        store[ls.META] = "{broken"
        assert core._restore_learned(time.time()) is None


def test_saved_keys_cover_the_stores_learning_fills():
    names = ls.names()
    for mod, key in (("core", "LEARNED_WEIGHT"), ("core", "BLEND_W"), ("core", "CLOSE_SOURCES"),
                     ("core", "FLAGGED_RECORD"), ("model", "CHECK_W"), ("model", "STACK_OFF"),
                     ("learn", "STATE")):
        assert (mod, key) in names or f"{mod}:{key}" in names or [mod, key] in list(names), (mod, key)
    assert ls.KEY in core.BIG_SETTING_KEYS


# ---------- shared cache ----------

def test_cache_runs_one_fetch_for_threads_that_miss_together():
    calls = []

    @core.cache(60, max_entries=4, max_bytes=65536)
    def slow(x):
        calls.append(x)
        time.sleep(0.2)
        return {"x": x}

    out = []
    ts = [threading.Thread(target=lambda: out.append(slow(1))) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(calls) == 1 and out == [{"x": 1}] * 8
    slow(2)
    assert len(calls) == 2


def test_cache_waiters_fetch_for_themselves_when_the_first_call_fails():
    n = [0]

    @core.cache(60, max_entries=4, max_bytes=65536)
    def flaky():
        n[0] += 1
        time.sleep(0.1)
        if n[0] == 1:
            raise RuntimeError("down")
        return "ok"

    got = []

    def run():
        try:
            got.append(flaky())
        except RuntimeError:
            got.append("err")

    ts = [threading.Thread(target=run) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert got.count("err") == 1 and got.count("ok") == 3


def test_cache_allows_a_function_to_call_itself():
    @core.cache(60, max_entries=4, max_bytes=65536)
    def fact(n):
        return 1 if n <= 1 else n * fact(n - 1)

    assert fact(5) == 120


# ---------- app watch ----------

def test_app_watch_alerts_once_after_two_downs_and_clears():
    import app_watch as w
    st, act = w.step({}, "down", "t0")
    assert act is None
    st, act = w.step(st, "down", "t1")
    assert act is None                      # never seen up: could be a status we misread
    st, act = w.step(st, "up", "t2")
    assert act is None and st["seen_up"]
    st, act = w.step(st, "down", "t3")
    assert act is None
    st, act = w.step(st, "unknown", "t4")
    assert act is None and st["down"] == 1  # a blip changes nothing
    st, act = w.step(st, "down", "t5")
    assert act == "alert" and st["since"] == "t3"
    st, act = w.step(st, "down", "t6")
    assert act is None                      # once
    st, act = w.step(st, "up", "t7")
    assert act == "clear" and not st["alerted"]


def test_app_watch_reads_the_status_page():
    import app_watch as w

    class R:
        def __init__(self, body): self.body = body
        def json(self):
            if self.body is None:
                raise ValueError
            return self.body

    assert w.check(get=lambda *a, **k: R({"status": 5})) == "up"
    assert w.check(get=lambda *a, **k: R({"status": 4})) == "down"
    assert w.check(get=lambda *a, **k: R(None)) == "unknown"
    assert w.check(get=lambda *a, **k: R({"status": "5"})) == "unknown"
    assert w.check(get=lambda *a, **k: (_ for _ in ()).throw(OSError())) == "unknown"


# ---------- the record of flagged bets ----------

def _rows(n_games, win_every, prob=0.60, price=-110, book="DraftKings"):
    return [{"event_id": f"g{g}", "selection": f"P{g}", "market": "Points", "side": "Over",
             "point": 20.5, "prob": prob, "price": price, "book": book, "sport": "NBA",
             "result": "win" if g % win_every == 0 else "loss"} for g in range(n_games)]


def test_flagged_record_marks_down_when_flagged_bets_lost():
    rec = learn.flagged_record(_rows(200, 3))          # shown about +14.5%, hit one in three
    assert rec["games"] == 200 and rec["shown"] > 0.1 and rec["real"] < 0
    assert rec["keep"] == 0.0


def test_flagged_record_leaves_ev_alone_when_bets_paid_or_record_is_thin():
    assert learn.flagged_record(_rows(200, 1))["keep"] == 1.0
    assert learn.flagged_record(_rows(40, 3))["keep"] is None      # under 60 games
    assert learn.flagged_record([])["keep"] is None


def test_flagged_record_counts_only_his_books_and_real_flags():
    rows = _rows(100, 3) + _rows(100, 3, book="Bovada") + _rows(100, 3, prob=0.50)
    rec = learn.flagged_record(rows, {"DraftKings"})
    assert rec["lines"] == 100
    stale = _rows(100, 3)
    for r in stale:
        r["book_probs"] = {"_meta_stale": True}
    assert learn.flagged_record(stale)["lines"] == 0


def test_ev_note_shows_only_when_the_record_marks_it_down():
    old = dict(core.FLAGGED_RECORD)
    try:
        core.FLAGGED_RECORD.clear()
        assert core.ev_backed({"ev": 5.0}) == ""
        core.FLAGGED_RECORD.update(keep=0.4)
        assert core.ev_backed({"ev": 5.0}) == " (record backs +2.0%)"
        assert core.ev_backed({"ev": 1.0}) == "" and core.ev_backed({"ev": None}) == ""
        core.FLAGGED_RECORD.update(keep=1.0)
        assert core.ev_backed({"ev": 5.0}) == ""
    finally:
        core.FLAGGED_RECORD.clear(); core.FLAGGED_RECORD.update(old)


def test_record_line_reads_plainly():
    old = dict(core.FLAGGED_RECORD)
    try:
        core.FLAGGED_RECORD.clear()
        assert core.flagged_line() == ""
        core.FLAGGED_RECORD.update(lines=1913, games=240, shown=0.0622, real=0.0037, se=0.0293, keep=0.98)
        line = core.flagged_line()
        assert "1,913 graded over 240 games" in line and "+6.2%" in line and "+0.4%" in line
        assert "98%" in line
    finally:
        core.FLAGGED_RECORD.clear(); core.FLAGGED_RECORD.update(old)


# ---------- sim calibration: no refit when nothing new was graded ----------

class _Core:
    def __init__(self):
        self.store, self.reads, self.fp = {}, 0, ("2026-12-30T01:00:00+00:00", None)

    def _graded_fingerprint(self):
        return self.fp

    def setting(self, k, *a):
        return self.store.get(k)

    def save_setting(self, k, v):
        self.store[k] = v

    def graded_rows(self, *a, **k):
        self.reads += 1
        return [{"sport": "NBA", "result": "win"}]


def test_sim_refit_reads_graded_rows_only_when_grades_changed():
    import sim_cal
    c = _Core()
    sim_cal.refit_from_core(c)
    assert c.reads == 1 and c.store[sim_cal.SEEN_KEY]["fp"][1] == c.fp[0]
    sim_cal.refit_from_core(c)
    assert c.reads == 1                                   # nothing new graded: no read
    c.fp = ("2026-12-30T04:00:00+00:00", None)
    sim_cal.refit_from_core(c)
    assert c.reads == 2                                   # a new grade: refit
    c.store[sim_cal.SEEN_KEY]["at"] = "2026-12-01T00:00:00+00:00"
    sim_cal.refit_from_core(c)
    assert c.reads == 3                                   # stale marker: refit anyway
    c.fp = None
    sim_cal.refit_from_core(c)
    assert c.reads == 4                                   # can't tell: refit as before
