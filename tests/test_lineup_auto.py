"""Automatic lineup check about an hour before each game (lineup_auto.py)."""
import copy
import os
import sys
import types
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")
import lineup_auto as la  # noqa: E402
import lineup_check as lc  # noqa: E402

NOW = datetime(2026, 12, 25, 0, 20, tzinfo=timezone.utc)
START = "2026-12-25T01:15:00+00:00"
HOME, AWAY = "Boston Celtics", "New York Knicks"


def _row(who, team, **extra):
    return {"sport": "NBA", "event_id": "e1", "selection": who, "market": "Points", "side": "Over",
            "point": 20.5, "home": HOME, "away": AWAY, "game": f"{AWAY} @ {HOME}", "team": team,
            "sim": {"prob": 55.0, "runs": 10000}, "gates": {"Lineup": ["pass", "ok"]}, **extra}


def _gv(inj=(), pulled="2026-12-25T00:00:00+00:00"):
    return {"id": "e1", "sport": "NBA", "pulled": pulled, "inj": list(inj),
            "ctx": {"e1": {"espn_id": "401", "lineup": {}}},
            "game": {"id": "e1", "home_team": HOME, "away_team": AWAY, "commence_time": START},
            "rows": [_row("Jayson Tatum", "BOS"), _row("Jaylen Brown", "BOS"),
                     _row("Boston Celtics", "BOS", market="Moneyline"),
                     _row("Jayson Tatum", "BOS", alt=True, point=30.5)]}


def _check(inj, lineup=None, fail=False):
    def go(rows, **k):
        return lc.check_lineup(
            rows, previous=k.get("previous"), project=k.get("project"), now=k.get("now"), bust=False,
            fetch_injuries=lambda *a: None if fail else inj,
            fetch_summary=lambda *a: {"lineup": lineup or {}, "teams": {}},
            fetch_event=lambda *a: {"espn_id": "401", "probables": {}, "probable_status": {},
                                    "probable_ids": {}})
    return go


def test_abbreviated_team_still_matches_the_injury_report():
    # Real saved boards say BOS; the report says Boston Celtics.
    row = _row("Jaylen Brown", "BOS")
    for ctx in ({"abbr": {"celtics": "BOS", "knicks": "NYK"}}, {}):
        got = lc.stamp_rows([row], {**ctx, "injuries": [BROWN]})[0]
        assert got["gates"]["Lineup"][0] == "fail" and got["sim"]["void"], ctx
    # A same-named player listed for the other team is not him.
    other = {"abbr": {"celtics": "BOS", "knicks": "NYK"},
             "injuries": [{**BROWN, "team": AWAY}]}
    assert lc.stamp_rows([row], other)[0]["gates"]["Lineup"][0] == "pass"


def _reprice(calls):
    def go(sport, rows, home, away, ctx, runs=0):
        calls.append(runs)
        out = lc.stamp_rows(rows, ctx, runs=runs)
        for r in out:
            if not r["sim"].get("sat"):
                r["sim"] = {"prob": 63.0, "median": 24.0, "runs": runs, "src": "lineup check", "minutes": 38.0}
        return out, None, ""
    return go


BROWN = {"player": "Jaylen Brown", "team": HOME, "status": "Out"}
TEAMS = {"Moneyline"}


def test_nothing_new_keeps_the_boards_own_sim():
    calls = []
    entry = la.check_board(_gv([BROWN]), TEAMS, now=NOW, check=_check([BROWN]), reprice=_reprice(calls))
    assert entry and entry["sims"] == {} and calls == []


def test_a_new_scratch_reprices_teammates_and_sits_him():
    calls, gv = [], _gv()
    before = copy.deepcopy(gv)
    entry = la.check_board(gv, TEAMS, now=NOW, check=_check([BROWN]), reprice=_reprice(calls))
    assert calls == [la.RUNS] and len(entry["sims"]) == 1  # team bets and alternate lines stay out
    assert gv == before and entry["changes"] == ["Jaylen Brown out"]
    rows = la.apply(gv["rows"][:2], la.unpack(la.pack({"e1": entry}))["e1"], gv["pulled"])
    tatum, brown = rows
    assert tatum["sim"]["prob"] == 63.0 and tatum["exp_min"] == 38.0
    assert brown["sim"]["void"] and brown["gates"]["Lineup"][0] == "fail"
    assert gv == before  # the cached board is never written
    # Same news on the next run: no second sim.
    again = la.check_board(gv, TEAMS, previous=entry, now=NOW + timedelta(minutes=10),
                           check=_check([BROWN]), reprice=_reprice(calls))
    assert len(calls) == 1 and again["sims"] == entry["sims"]


def test_starters_posting_later_reprice():
    calls = []
    lineup = {"jayson tatum": {"name": "Jayson Tatum", "active": True, "starter": True}}
    entry = la.check_board(_gv(), TEAMS, now=NOW, check=_check([], lineup), reprice=_reprice(calls))
    assert calls and entry["posted"] and "starter" in entry["material"].values()


def test_a_newer_board_beats_the_check():
    gv = _gv()
    entry = la.check_board(gv, TEAMS, now=NOW, check=_check([BROWN]), reprice=_reprice([]))
    rows = gv["rows"][:2]
    later = (NOW + timedelta(minutes=18)).isoformat()
    assert all(a is b for a, b in zip(la.apply(rows, entry, later), rows))
    assert all(a is b for a, b in zip(la.apply(rows, None, gv["pulled"]), rows))
    # Checked after a different board than the one on screen: statuses yes, sims no.
    other = la.apply(rows, entry, "2026-12-25T00:10:00+00:00")
    assert other[0]["sim"]["prob"] == 55.0 and other[1]["gates"]["Lineup"][0] == "fail"


def test_a_dead_feed_is_not_a_clean_lineup():
    assert la.check_board(_gv(), TEAMS, now=NOW, check=_check([], fail=True), reprice=_reprice([])) is None


def test_the_sim_gets_the_games_lines_and_saved_weather():
    board = [_row("Jayson Tatum", "BOS"),
             _row("", "", market="Game Total", side="Over", point=219.5, prob=50, prob_market=51),
             _row("", "", market="Spread", side=HOME, point=-4.5, prob=50, prob_market=52)]
    got = lc.with_game_lines(board[:1], board, HOME)
    assert got[0]["ctx"]["sim_lines"]["tot"] == 219.5 and got[0]["ctx"]["sim_lines"]["spread"] == 4.5
    assert "ctx" not in board[0]
    assert lc.with_game_lines(board[:1], board[:1], HOME) == board[:1]
    wx = lc._saved_weather([{"ctx": {"weather": {"wind_mph": 9, "gust_mph": 30, "temp_f": 64, "precip_in": .05}}}])
    assert wx["gust"] == 30 and wx["precip"] == "rain" and wx["src"]
    assert lc._saved_weather([{"ctx": {}}, {}]) is None


class _Core(types.SimpleNamespace):
    pass


def _core(boards, starts, store):
    def sb(method, table, params=None, **k):
        lo, hi = [p.split(".", 2)[2] if p.count(".") > 1 else p for p in params["and"].strip("()").split(",")]
        a, b = la._when(lo), la._when(hi)
        return [{"sport": "NBA", "event_id": e, "commence_time": s} for e, s in starts.items()
                if a < la._when(s) <= b]
    return _Core(sb=sb, setting_fresh=lambda n: store.get(n), save_setting=lambda n, v: store.update({n: v}),
                 load_boards=lambda sport, ids: {i: boards[i] for i in ids if i in boards},
                 TEAM_MARKETS=TEAMS, redact=str)


def test_run_only_touches_games_inside_the_window():
    store = {}
    core = _core({"e1": _gv()}, {"e1": START, "far": "2026-12-25T03:00:00+00:00"}, store)
    out = la.run(core, NOW, check=_check([BROWN]), reprice=_reprice([]))
    assert out == {"due": 1, "checked": 1, "repriced": 1, "failed": 0}
    assert list(la.unpack(store[la.SETTING_KEY])) == ["e1"]
    # Two jobs landing together: the second one leaves it alone.
    assert la.run(core, NOW + timedelta(minutes=1), check=_check([]), reprice=_reprice([]))["checked"] == 0
    # A failed feed keeps the last good check.
    out = la.run(core, NOW + timedelta(minutes=10), check=_check([], fail=True), reprice=_reprice([]))
    assert out["failed"] == 1 and "e1" in la.unpack(store[la.SETTING_KEY])
    # Started games are dropped once another check saves.
    assert la.prune(la.unpack(store[la.SETTING_KEY]), NOW + timedelta(hours=3)) == {}
    # Too early: nothing is due and nothing is written.
    assert la.run(core, NOW - timedelta(hours=2), check=_check([]))["due"] == 0


def test_unreadable_saves_and_status_lines():
    for bad in (None, {}, {"z": "nope"}, [], "x"):
        assert la.unpack(bad) == {} and la.unpack_cached(bad if isinstance(bad, dict) else {}) == {}
    assert la.status_line([], 0) == ""
    assert "about an hour before" in la.status_line([], 3)
    line = la.status_line([{"checked_at": NOW.isoformat(), "changes": ["Jaylen Brown out"]}], 3)
    assert "1 of 3 games" in line and "7:20 PM ET" in line and "Jaylen Brown out" in line


def test_both_jobs_and_the_app_are_wired():
    root = os.path.join(os.path.dirname(__file__), "..")
    src = {n: open(os.path.join(root, n), encoding="utf-8").read()
           for n in ("jobs/live.py", "jobs/pull.py", "app.py")}
    assert "lineup_auto.run(core" in src["jobs/live.py"] and "lineup_auto.run(core" in src["jobs/pull.py"]
    live = src["app.py"][src["app.py"].index("def _pm_live_rows"):src["app.py"].index("_PM_LABELS")]
    assert "_pm_auto_lineup(" in live and "log_fail" in live
    import core
    assert la.SETTING_KEY in core.BIG_SETTING_KEYS


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
