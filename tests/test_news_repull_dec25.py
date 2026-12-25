"""Dec 25 2026: re-price a game when injury news breaks."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))

import core  # noqa: E402
import news_repull as nr  # noqa: E402
import watchlist  # noqa: E402

NOW = datetime(2026, 12, 25, 22, 0, tzinfo=timezone.utc)   # 5 PM Eastern


def test_starter_level_lines():
    rows = [{"selection": "Jaylen Brown", "market": "Points", "point": 23.5},
            {"selection": "Bench Guy", "market": "Points", "point": 5.5},
            {"selection": "Big Man", "market": "Rebounds", "point": 8.5},
            {"selection": "Odd Row", "market": "Points", "point": "n/a"}]
    assert nr.is_starter("NBA", "Jaylen Brown", rows)
    assert nr.is_starter("NBA", "Big Man", rows)
    assert not nr.is_starter("NBA", "Bench Guy", rows)
    assert not nr.is_starter("NBA", "Odd Row", rows)
    assert not nr.is_starter("NBA", "Not Listed", rows)
    assert nr.is_starter("NHL", "Top Line", [{"selection": "Top Line", "market": "Shots on Goal", "point": 3.5}])
    assert not nr.is_starter("XFL", "Anyone", rows)


def test_queue_one_entry_per_game_and_daily_cap():
    st, added = nr.enqueue(None, [("NBA", "e1", "A", "starter"), ("NBA", "e1", "B", "starter"),
                                  ("NBA", "e2", "C", "your bets or picks")], NOW, max_per_day=2)
    assert added == ["e1", "e2"] and st["count"] == 2 and st["games"]["e1"]["players"] == ["A", "B"]
    st, added = nr.enqueue(st, [("NBA", "e3", "D", "starter")], NOW + timedelta(minutes=10), max_per_day=2)
    assert added == [] and "e3" not in st["games"]                 # capped for the day
    later = NOW + timedelta(minutes=20)
    st, added = nr.enqueue(st, [("NBA", "e1", "E", "starter")], later, max_per_day=2)
    assert added == ["e1"] and st["games"]["e1"]["at"] == later.isoformat()   # queued game: no new cost
    tomorrow = NOW + timedelta(hours=20)
    assert nr.clean_state(st, tomorrow)["count"] == 0 and nr.clean_state(st, tomorrow)["games"] == {}


def test_due_only_when_the_board_is_older_than_the_news():
    st, _ = nr.enqueue(None, [("NBA", "e1", "A", "starter")], NOW)
    news = nr.news_minutes(st, NOW + timedelta(minutes=10))
    assert abs(news["e1"] - 10) < 1e-6
    assert nr.due("e1", 60, 120, news)            # board 60 min old, news 10 min ago
    assert not nr.due("e1", 5, 120, news)         # board pulled after the news
    assert not nr.due("e1", 60, -5, news)         # game already started
    assert not nr.due("e2", 60, 120, news)
    # The pull's due check: a 2-hour-old board 3 hours out isn't due on its own, is with news.
    assert not watchlist.pull_due("e1", 180, 120, set(), set(), pregame_min=45, every_min=360)
    assert watchlist.pull_due("e1", 180, 120, set(), set(), pregame_min=45, every_min=360, news=news)


def test_news_game_is_not_held_by_the_daily_pace():
    """Dec 25 2026: Train spent the day's pull budget, so an early scratch would have waited
    for the last 90 minutes. A news pull answers to the credit floor only."""
    import pull as job
    st, _ = nr.enqueue(None, [("NBA", "e1", "A", "starter")], NOW)
    news = nr.news_minutes(st, NOW + timedelta(minutes=10))
    assert job.news_due("e1", 300, 240, news)
    assert not job.news_due("e2", 300, 240, news) and not job.news_due("e1", 300, 240, {})
    src = open(os.path.join(ROOT, "jobs", "pull.py"), encoding="utf-8").read()
    one = src[src.index("def pull_one("):src.index("coverage = run_due(")]
    assert one.index("credits_ok(left") < one.index('not job.get("news") and not paced(')   # floor first


def test_dispatch_starts_the_pull():
    calls = []

    class R:
        status_code = 204
    ok = nr.dispatch_pull("tok", "jayyjayyyy/Props-ai", post=lambda url, **k: calls.append((url, k)) or R())
    assert ok and calls[0][0].endswith("/actions/workflows/pull-odds.yml/dispatches")
    assert calls[0][1]["json"] == {"ref": "main"}
    assert not nr.dispatch_pull(None, None)


def test_live_monitor_queues_a_starter_and_your_bets():
    import live as job
    g = [{"state": "pre", "start": NOW + timedelta(hours=4), "id": "espn1",
          "home": {"name": "NYK Team", "abbr": "NYK"}, "away": {"name": "BOS Team", "abbr": "BOS"}}]
    saved = (job.board_for, job.open_bets_window, core.sb, core.player_index, job.board_rows)
    job.board_for = lambda sport, gm: ("ev1", {"team_map": {"bos": "2"}}, set())
    job.open_bets_window = lambda lo, hi: []
    core.sb = lambda method, table, params=None, **k: []
    core.player_index = lambda path, ctx: {core.pkey("Star Guy"): (1, "bos", "F", ""),
                                           core.pkey("Bench Guy"): (2, "bos", "G", "")}
    job.board_rows = lambda eid: [{"selection": "Star Guy", "market": "Points", "point": 24.5},
                                  {"selection": "Bench Guy", "market": "Points", "point": 4.5}]
    inj = lambda path, teams: [{"player": "Star Guy", "status": "Out"}, {"player": "Bench Guy", "status": "Out"}]
    try:
        q, ledger, pushes = [], {}, []
        n = job.scratch_watch({"NBA": g}, NOW, ledger, notify=lambda *a, **k: pushes.append(a) or True,
                              injuries=inj, queue=q)
        assert n == 0 and not pushes                       # nothing of yours: no push
        assert q == [("NBA", "ev1", "Star Guy", "starter")]  # but the starter's game is re-priced
        q2 = []
        job.scratch_watch({"NBA": g}, NOW, ledger, notify=lambda *a, **k: True, injuries=inj, queue=q2)
        assert q2 == []                                     # once per player
    finally:
        job.board_for, job.open_bets_window, core.sb, core.player_index, job.board_rows = saved


def test_queue_news_saves_and_dispatches():
    import live as job
    saved = (core.setting_fresh, core.save_setting)
    store = {}
    core.setting_fresh = lambda k: store.get(k)
    core.save_setting = lambda k, v: store.__setitem__(k, v)
    started = []
    try:
        n = job.queue_news([("NBA", "ev1", "Star Guy", "starter")], NOW, dispatch=lambda: started.append(1) or True)
        assert n == 1 and started == [1] and "ev1" in store[nr.STATE_KEY]["games"]
        assert job.queue_news([], NOW, dispatch=lambda: started.append(1)) == 0 and started == [1]
    finally:
        core.setting_fresh, core.save_setting = saved


def test_workflow_can_start_the_pull_and_watches_six_hours_out():
    y = open(os.path.join(ROOT, ".github", "workflows", "live-monitor.yml")).read()
    assert "actions: write" in y and "GH_DISPATCH_TOKEN: ${{ github.token }}" in y
    assert '"*/10 18-23 * * *"' in y
    import live as job
    assert job.SCRATCH_WINDOW_MIN == 360


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
