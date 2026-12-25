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


def _lineup(rows):
    return [(r["gates"]["Lineup"][0]) for r in rows]


def _held(inj, gv=None, lineup=None):
    gv = gv or _gv()
    entry = la.check_board(gv, TEAMS, now=NOW, check=_check(inj, lineup), reprice=_reprice([]))
    return gv, la.hold(gv, entry, TEAMS), entry


def test_a_new_scratch_fails_him_and_holds_the_rest_of_the_game():
    gv, news, _ = _held([BROWN])
    assert list(news.values()) == ["Jaylen Brown out"]
    # Tatum, Brown, the moneyline and Tatum's alternate line.
    assert _lineup(gv["rows"]) == ["pending", "fail", "pending", "pending"]
    assert "Jaylen Brown out since these odds" in gv["rows"][0]["gates"]["Lineup"][1]
    assert [r["sim"]["prob"] for r in gv["rows"]] == [55.0] * 4  # chances are left alone


def test_holding_is_undone_by_newer_news_and_never_stacks():
    before = _gv()
    gv, _, entry = _held([BROWN])
    la.hold(gv, entry, TEAMS)
    clear = la.check_board(before, TEAMS, now=NOW + timedelta(minutes=10), check=_check([]), reprice=_reprice([]))
    assert la.hold(gv, clear, TEAMS) == {} and gv == before
    # A fresh pull beats the check, and so does having no check.
    for pulled, got in (((NOW + timedelta(minutes=5)).isoformat(), entry), (before["pulled"], None)):
        gv = _gv(pulled=pulled)
        assert la.hold(gv, got, TEAMS) == {} and gv == _gv(pulled=pulled)


def test_good_news_waits_for_fresh_prices():
    # Out when the odds were pulled, off the report now: nothing becomes a play.
    gv = _gv([BROWN])
    gv["rows"][1]["gates"] = {"Lineup": ["fail", "Listed Out"]}
    gv, news, _ = _held([], gv)
    assert news and "pass" not in _lineup(gv["rows"])
    # Questionable then, starting now: still waiting.
    gv = _gv()
    gv["rows"][0]["gates"] = {"Lineup": ["pending", "Questionable"]}
    gv, news, _ = _held([], gv, {"jayson tatum": {"name": "Jayson Tatum", "active": True, "starter": True}})
    assert news == {} and _lineup(gv["rows"]) == ["pending", "pass", "pass", "pass"]


def test_only_news_that_matters_holds_a_game():
    bench = {"player": "Deep Bench", "team": HOME, "status": "Out"}
    gv, news, _ = _held([bench])
    assert news == {} and gv == _gv()
    # A new question mark holds that player only.
    gv, news, _ = _held([{**BROWN, "status": "Questionable"}])
    assert news == {} and _lineup(gv["rows"]) == ["pass", "pending", "pass", "pass"]


def test_only_a_different_goalie_is_news():
    gv = _gv()
    gv["ctx"]["e1"].update(probables={HOME: "Joe McOld"})
    entry = {"pulled": gv["pulled"], "checked_at": NOW.isoformat(),
             "ctx": {"probables": {HOME: "Al McNew"}},
             "material": {**la.material(la._board_states(gv)), f"goalie:{lc._pkey(HOME)}": "al mcnew"}}
    assert list(la.news_since(gv, entry).values()) == ["Al McNew now in goal"]
    assert la.news_since(_gv(), entry) == {}  # nobody was named before


def test_no_rule_set_can_turn_a_held_or_failed_bet_into_a_play():
    import core
    import signals
    for gates in ({"Lineup": ["pass", ""], "Price": ["pass", ""], "Matchup": ["pass", ""],
                   "Situation": ["pass", ""], "Risk": ["pass", ""]}, None):
        gv = _gv()
        for r in gv["rows"]:
            r.update(verdict="PLAY", prob=58.0, price=110, book="X", ev=5.0)
            r["gates"] = dict(gates) if gates else None
        gv, _, _ = _held([BROWN], gv)
        old = core.active_profile
        core.active_profile = lambda: {"id": "standard"}
        try:
            core.rejudge(gv, 60)
        finally:
            core.active_profile = old
        assert [signals.effective_verdict(r) for r in gv["rows"]] == ["PENDING", "OUT", "PENDING", "PENDING"]


MILD = {"temp_f": 50, "wind_mph": 8, "gust_mph": 12, "rain_pct": 10, "precip_in": 0}
WINDY = {**MILD, "wind_mph": 22, "gust_mph": 35}


def _nfl(weather=MILD):
    gv = _gv()
    gv["sport"] = "NFL"
    gv["ctx"]["e1"]["weather"] = weather
    for r in gv["rows"]:
        r["sport"] = "NFL"
    return gv


def _wx_check(gv, wx, calls, outdoor=True, previous=None, inj=()):
    return la.check_board(gv, TEAMS, previous=previous, now=NOW, check=_check(list(inj)),
                          reprice=_reprice(calls), forecast=lambda _: (outdoor, wx))


def test_only_a_forecast_that_matters_counts_as_moved():
    assert la.weather_moved("NFL", MILD, {**MILD, "wind_mph": 11, "gust_mph": 16, "rain_pct": 35}) == []
    assert la.weather_moved("NFL", MILD, {**MILD, "temp_f": 38}) == []  # cold only matters below freezing
    assert la.weather_moved("NFL", MILD, WINDY) == ["wind now 22 mph, gusts 35 (was 8, gusts 12)"]
    assert la.weather_moved("NFL", MILD, {**MILD, "rain_pct": 90}) == ["rain chance now 90% (was 10%)"]
    assert la.weather_moved("NFL", {**MILD, "temp_f": 30}, {**MILD, "temp_f": 15})
    assert la.weather_moved("NFL", None, WINDY) == ["wind now 22 mph, gusts 35"]  # none at the pull
    assert la.weather_moved("NFL", None, MILD) == [] and la.weather_moved("NFL", MILD, None) == []
    assert la.weather_moved("MLB", MILD, {**MILD, "temp_f": 65}) and not la.weather_moved("MLB", MILD, WINDY)
    assert la.weather_moved("NBA", MILD, WINDY) == []
    assert la.weather_moved("NFL", {**MILD, "rain_pct": 95}, {**MILD, "rain_pct": None}) == []  # missing isn't dry


def test_a_moved_forecast_reruns_the_sim_once():
    calls, gv = [], _nfl()
    same = _wx_check(gv, {**MILD, "wind_mph": 9}, calls)
    assert calls == [] and same["changes"] == [] and same["ctx"]["weather"]["wind_mph"] == 9
    entry = _wx_check(gv, WINDY, calls)
    assert calls == [la.RUNS] and entry["sims"] and "wind now 22" in entry["changes"][0]
    again = _wx_check(gv, {**WINDY, "wind_mph": 21}, calls, previous=entry)
    assert len(calls) == 1 and again["sims"] == entry["sims"] and again["sim_weather"] == WINDY
    _wx_check(gv, {**WINDY, "wind_mph": 32, "gust_mph": 50}, calls, previous=again)
    assert len(calls) == 2


def test_a_forecast_that_does_not_load_keeps_the_lineup_check():
    calls, gv = [], _nfl()
    entry = _wx_check(gv, None, calls, inj=[BROWN])
    assert entry["weather_missed"] and entry["material"] and "weather" not in entry["ctx"]
    assert "forecast didn't load" in la.status_line([la.brief(entry)], 1)
    # The last good one for this board carries over.
    windy = _wx_check(gv, WINDY, calls)
    kept = _wx_check(gv, None, calls, previous=windy)
    assert kept["ctx"]["weather"] == WINDY and kept["sims"] == windy["sims"] and len(calls) == 2
    indoors = _wx_check(gv, None, calls, outdoor=False)
    assert "weather_missed" not in indoors


def test_a_moved_forecast_holds_the_game_and_shows_the_new_one():
    import core
    import signals
    gv, before = _nfl(), _nfl()
    entry = la.unpack(la.pack({"e1": _wx_check(gv, WINDY, [])}))["e1"]
    for _ in range(2):  # never stacks
        news = la.hold(gv, entry, TEAMS)
        assert list(news.values()) == ["wind now 22 mph, gusts 35 (was 8, gusts 12)"]
        assert set(_lineup(gv["rows"])) == {"pending"} and gv["ctx"]["e1"]["weather"] == WINDY
    for r in gv["rows"]:
        r.update(prob=58.0, price=110, ev=5.0)
        core.set_verdict(r, 60)
        assert signals.effective_verdict(r) == "PENDING"
    # Back to the forecast it was priced on, or no check: the board as pulled.
    gv = _nfl()
    la.hold(gv, entry, TEAMS)
    assert la.hold(gv, None, TEAMS) == {} and gv == before
    # Explore's rows get the new forecast and the new chances.
    rows = la.apply(before["rows"][:1], entry, before["pulled"])
    assert rows[0]["ctx"]["weather"] == WINDY and rows[0]["sim"]["prob"] == 63.0
    assert la.status_line([la.brief(entry)], 1).startswith("Lineups and weather auto-checked")


def test_run_reads_the_forecast_from_core():
    store, asked = {}, []
    core = _core({"e1": _nfl()}, {"e1": START}, store)
    core.game_weather = lambda sport, info, start: asked.append((sport, start)) or ("stadium", WINDY)
    la.run(core, NOW, check=_check([]), reprice=_reprice([]))
    assert asked == [("NFL", START)]
    assert la.unpack(store[la.SETTING_KEY])["e1"]["ctx"]["weather"] == WINDY

    def boom(*a):
        raise RuntimeError("down")
    core.game_weather = boom
    out = la.run(core, NOW + timedelta(minutes=10), check=_check([]), reprice=_reprice([]))
    assert out["checked"] == 1 and out["failed"] == 0


def test_where_weather_applies():
    import core
    old = core.weather_at, core.weather
    core.weather_at, core.weather = lambda *a: "stadium", lambda *a: "city"
    try:
        def nfl(abbr, indoor):
            return core.game_weather("NFL", {"abbr": {"x": abbr}, "home_away": {"x": "home"}, "indoor": indoor}, START)
        assert nfl("PHI", False) == ("stadium", "stadium") and nfl("DET", None) == ("dome", None)
        assert nfl("HOU", True) == ("dome", None) and nfl("HOU", None)[0] == "retractable-unknown"
        assert nfl("", False) == ("", None)
        assert core.game_weather("MLB", {"indoor": False, "city": "Boston"}, START) == ("city", "city")
        assert core.game_weather("MLB", {"indoor": True, "city": "Boston"}, START) == ("", None)
        assert core.game_weather("NBA", {"indoor": True, "city": "Boston"}, START) == ("", None)
    finally:
        core.weather_at, core.weather = old


def test_every_page_judges_with_the_news_on():
    root = os.path.join(os.path.dirname(__file__), "..")
    src = open(os.path.join(root, "app.py"), encoding="utf-8").read()
    assert src.count("core.rejudge(") == 1 and "board_age_min, rejudge" not in src
    fn = src[src.index("def rejudge("):src.index("def lineup_news_line(")]
    assert "lineup_auto.hold(" in fn and "log_fail" in fn
    judged = src[src.index("def judged("):src.index("def board_cards(")]
    assert "lineup_checks()" in judged  # a new check re-judges the board at once
    assert "lineup_news_line(" in src[src.index("def tonight_tab("):]
    # A held pick leaves the ranked list, so Waiting has to look at the whole board.
    waiting = src[src.index('if _best_tier == "Pending":'):][:500]
    assert "for r in pool" in waiting and '"PENDING"' in waiting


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
