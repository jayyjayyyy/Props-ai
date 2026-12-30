"""The board pull meter: moves with real work, never backwards, never done early. Offline."""
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bg_refresh as bg  # noqa: E402
import pull_progress as pp  # noqa: E402

KEYS = [k for k, _, _ in pp.STEPS]


def test_moves_inside_a_game_and_reaches_100_only_at_the_end():
    t = pp.Tracker([("a", "A"), ("b", "B")])
    assert t.snapshot()["frac"] == 0
    seen = []
    for gid in ("a", "b"):
        t.begin(gid)
        with pp.watching(t, gid):
            for k in KEYS[1:]:
                pp.step(k)
                seen.append(t.snapshot()["frac"])
        t.end(gid)
        seen.append(t.snapshot()["frac"])
    assert seen == sorted(seen) and len(set(seen)) > 8
    assert seen[-1] == 1.0 and max(seen[:-1]) < 1.0


def test_learning_never_moves_it_back_and_pages_move_it_on():
    t = pp.Tracker([("a", "A")])
    t.begin("a")
    with pp.watching(t, "a"):
        before = t.snapshot()["frac"]
        pp.page_read()  # nobody is learning: not counted
        with pp.learning():
            pp.step("learn")
            first = t.snapshot()["frac"]
            for _ in range(200):
                pp.page_read()
            later = t.snapshot()["frac"]
        pp.step("news")
        assert before <= first < later <= t.snapshot()["frac"] < 1
        pp.step("learn")  # a late or repeated step can't rewind it
        assert t.at["a"] == "news"
    assert not pp.is_learning()


def test_time_left_waits_for_a_finished_game_and_skips_the_catch_up():
    t = pp.Tracker([(i, str(i)) for i in range(4)], workers=2)
    t.begin(0)
    assert t.snapshot()["left_s"] is None
    t.began["0"] -= 150
    t.step("0", "learn")
    t.learn_from["0"] -= 120
    t.step("0", "news")
    t.end(0)
    assert 25 < t.took["0"] < 35  # 150 s, less the 120 s catch-up
    assert 40 < t.snapshot()["left_s"] < 50  # three games of 30 s, two at a time
    assert pp.left_words(None) == "" and pp.left_words(20) == "less than a minute left"
    assert pp.left_words(130) == "about 2 min left"


def test_a_step_outside_a_pull_or_on_another_thread_does_nothing():
    pp.step("sim")
    t = pp.Tracker([("a", "A")])
    t.begin("a")
    with pp.watching(t, "a"):
        th = threading.Thread(target=pp.step, args=("sim",))
        th.start(); th.join()
    assert t.at["a"] == "odds"


def test_background_refresh_reports_steps_and_failures():
    gate = threading.Event()

    def pull(g):
        pp.step("sim")
        gate.wait(5)
        if g["id"] == "y":
            raise ValueError
        return {}
    games = [{"id": i, "away_team": "Boston Celtics", "home_team": "Portland Trail Blazers"} for i in "xyz"]
    bg.start("PP", games, pull, left=1000, workers=2)
    end = time.time() + 5
    while time.time() < end and [r["step"] for r in bg.snapshot("PP")["progress"]["now"]] != ["sim", "sim"]:
        time.sleep(0.01)
    snap = bg.snapshot("PP")["progress"]
    assert snap["now"][0]["name"] == "Celtics @ Trail Blazers" and snap["waiting"] == 1 and snap["frac"] > 0.2
    gate.set()
    while bg.active("PP") and time.time() < end:
        time.sleep(0.01)
    snap = bg.snapshot("PP")["progress"]
    assert (snap["done"], snap["failed"], snap["frac"]) == (2, 1, 1.0)


def test_html_is_escaped():
    t = pp.Tracker([("a", "<b>x")])
    t.begin("a")
    out = pp.html(t.snapshot(), "<i>t") + pp.rows_html(t.snapshot())
    assert "<b>x" not in out and "<i>t" not in out and "Downloading odds" in out


def test_core_reports_every_step_and_the_app_shows_them():
    core = open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
    for k in KEYS[1:]:
        assert f'pull_progress.step("{k}")' in core, k
    app = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    for fn, end in (("def _pull_missing", "def best_tonight"), ("def tonight_tab", "offline_note"),
                    ("def auto_pull(sport", "# ---------- 🎲 Sim")):
        assert "pull_watched(" in app.split(fn)[1].split(end)[0], fn


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
