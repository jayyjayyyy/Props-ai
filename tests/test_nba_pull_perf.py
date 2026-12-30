"""NBA slate-pull speed: sim first pass, selective cache eviction,
shared injuries fetch, parallel board reads/pulls.

The wait: board pulls use a 10k first pass and selectively deepen close
calls to 100k; the interactive full-game Sim tab now defaults to 50k.
Refresh cleared the
whole get() cache before every game, re-downloading the league injury
report per game; games and board chunks pulled strictly sequentially.
"""
import inspect
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402
from bsim import engine  # noqa: E402
from bsim.common import DEEP_RUNS, FIRST_RUNS, GAME_RUNS  # noqa: E402


def test_prop_checks_first_pass_then_deep_only_close():
    sig = inspect.signature(engine.prop_checks)
    assert sig.parameters["n"].default == FIRST_RUNS == 10000
    assert sig.parameters["deep"].default == DEEP_RUNS == 100000
    # Full-game Sim tab uses 50k by default; deep props still get 100k.
    assert GAME_RUNS == 50000
    assert GAME_RUNS < DEEP_RUNS
    src = inspect.getsource(engine.prop_checks)
    assert "deep > n" in src and "close_call" in src
    app = open(os.path.join(ROOT, "app.py")).read()
    slider_sim = app.split("def _pm_run_sim(")[1].split("def _pm_run_mlb(")[0]
    assert "n=50000, deep=100000" in slider_sim
    assert "actual_runs" in slider_sim and "deepened for a close call" in slider_sim


def test_evict_cached_odds_is_selective():
    core.get.clear()
    calls = []
    orig = core.requests.get

    class Resp:
        headers = {"x-requests-remaining": "100"}

        def __init__(self, url):
            self.url = url

        def raise_for_status(self):
            pass

        def json(self):
            return {"url": self.url}

    core.requests.get = lambda url, params=None, timeout=None: (
        calls.append(url) or Resp(url))
    try:
        odds = "https://api.example/sports/basketball_nba/events/ev1/odds"
        other = "https://api.example/sports/basketball_nba/events/ev2/odds"
        espn = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
        for u in (odds, other, espn):
            core.get(u)
        assert len(calls) == 3
        core.evict_cached_odds("ev1")
        core.get(odds)   # evicted: refetched
        core.get(other)  # other game: still cached
        core.get(espn)   # ESPN: still cached (the old clear() nuked it)
        assert calls.count(odds) == 2
        assert calls.count(other) == 1
        assert calls.count(espn) == 1
    finally:
        core.requests.get = orig
        core.get.clear()


def test_injuries_fetched_once_per_league():
    core._injuries_raw.clear()
    core.get.clear()
    calls = []
    payload = {"injuries": [
        {"displayName": "Boston Celtics", "injuries": [
            {"athlete": {"displayName": "A Player"}, "status": "Out",
             "shortComment": "knee"}]},
        {"displayName": "Miami Heat", "injuries": [
            {"athlete": {"displayName": "B Player"}, "status": "Questionable",
             "shortComment": "ankle"}]},
    ]}
    orig = core.requests.get

    class Resp:
        headers = {}

        def raise_for_status(self):
            pass

        def json(self):
            return payload

    core.requests.get = lambda url, params=None, timeout=None: (
        calls.append(url) or Resp())
    try:
        a = core.injuries("basketball/nba", ("Boston Celtics", "Miami Heat"))
        b = core.injuries("basketball/nba", ("Miami Heat", "Boston Celtics"))
        c = core.injuries("basketball/nba", ("Boston Celtics",))
        assert len(calls) == 1, calls
        assert {i["player"] for i in a} == {"A Player", "B Player"}
        assert {i["player"] for i in b} == {"A Player", "B Player"}
        assert [i["player"] for i in c] == ["A Player"]
    finally:
        core.requests.get = orig
        core._injuries_raw.clear()
        core.get.clear()


def test_load_boards_chunks_concurrent_and_complete():
    orig_sb, orig_on = core.sb, core.SB_ON
    core.SB_ON = True

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if params.get("select") == "event_id,pulled_at":
            return [{"event_id": f"ev{i}"} for i in range(9)]
        time.sleep(0.25)  # each chunk read is a slow multi-MB round-trip
        ids = params["event_id"][4:-1].split(",")
        return [{"event_id": i, "sport": "NBA", "home_team": "H",
                 "away_team": "A", "commence_time": "2999-01-01T00:00:00+00:00",
                 "pulled_at": "2026-12-16T00:00:00+00:00", "rows": [],
                 "ctx": {}} for i in ids]

    core.sb = fake_sb
    try:
        t0 = time.time()
        boards = core.load_boards("NBA")
        elapsed = time.time() - t0
    finally:
        core.sb, core.SB_ON = orig_sb, orig_on
    assert sorted(boards) == [f"ev{i}" for i in range(9)]
    # 3 chunks x 0.25s sequential = 0.75s; concurrent should be ~0.25s.
    assert elapsed < 0.6, elapsed


def test_slate_pull_wiring_parallel_and_selective():
    app = open(os.path.join(ROOT, "app.py")).read()
    assert "_pull_games_parallel" in app
    refresh = app.split("def refresh_tonight_board")[1].split("def best_tonight")[0]
    assert "bg_refresh.start(" in refresh  # two at a time, on its own thread
    assert "core.evict_cached_odds(g[\"id\"])" in refresh
    assert "core.get.clear()" not in refresh
    auto = app.split("def auto_pull(sport")[1].split("# ---------- 🎲 Sim")[0]
    assert "pull_watched(" in auto  # two at a time, through _pull_games_parallel
    assert "core.evict_cached_odds(g[\"id\"])" in auto
    assert "core.get.clear()" not in auto
