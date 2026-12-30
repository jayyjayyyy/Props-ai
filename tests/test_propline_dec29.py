"""PropLine trial and rushing Unders record: paper only, same rule as the main feed."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "jobs")]
import core  # noqa: E402
import live  # noqa: E402
import news_repull  # noqa: E402
import propline as pl  # noqa: E402
import propline_trial as job  # noqa: E402
import rush_under as ru  # noqa: E402

NOW = datetime(2026, 12, 30, 0, 30, tzinfo=timezone.utc)
START = "2026-12-30T01:00:00Z"
GAME = {"id": "main1", "home_team": "Los Angeles Clippers", "away_team": "Boston Celtics", "commence_time": START}


def _mk(book, over, under, **kw):
    return {"key": book, "title": book, "markets": [{
        "key": "player_points", "last_update": NOW.isoformat(), "suspended_at": None, "line_type": "main", **kw,
        "outcomes": [{"name": n, "description": "Jayson Tatum", "price": p, "point": 27.5}
                     for n, p in (("Over", over), ("Under", under))]}]}


def _ev(books, **kw):
    return {"id": 9, "home_team": "LA Clippers", "away_team": "Boston Celtics", "commence_time": START,
            "bookmakers": books, **kw}


def _good():
    return _ev([_mk("draftkings", 112, -140)] + [_mk(b, -110, -110) for b in ("fanduel", "ballybet", "bovada", "novig", "fanatics")])


def test_shape_uses_the_main_feeds_id_and_book_names_and_drops_dead_prices():
    ev = _ev([_mk("thescorebet", -110, -110), _mk("caesars", -110, -110), _mk("mystery", -110, -110),
              _mk("fanduel", -110, -110, suspended_at="2026-12-30T00:10:00Z"),
              _mk("ballybet", -110, -110, line_type="alternate")])
    out = pl.to_odds_api(ev, "main1")
    assert out["id"] == "main1" and [b["key"] for b in out["bookmakers"]] == ["espnbet", "williamhill_us"]
    assert out["bookmakers"][0]["title"] == "theScore Bet"
    for key, title in pl.BOOKS.values():   # a renamed book would silently stop counting as his
        assert core.price_first.BOOKS.get(title, key) == key


def test_one_market_per_player_becomes_one_market():
    b = _mk("draftkings", -110, -110)
    two = _mk("draftkings", -105, -115)["markets"][0]
    two["outcomes"] = [{**o, "description": "Jaylen Brown"} for o in two["outcomes"]]
    b["markets"].append(two)
    ms = pl.to_odds_api(_ev([b]), "x")["bookmakers"][0]["markets"]
    assert len(ms) == 1 and len(ms[0]["outcomes"]) == 4


def test_match_needs_both_teams_and_the_time():
    assert pl.match(_ev([]), [GAME]) is GAME
    assert pl.match(_ev([], commence_time="2026-12-31T01:00:00Z"), [GAME]) is None
    assert pl.match(_ev([], away_team="New York Knicks"), [GAME]) is None
    assert pl.match(_ev([]), [GAME, dict(GAME, id="b")]) is None
    assert pl.match({}, [GAME]) is None


def _run(monkey, get, state=None, clock=None, boards=None):
    saved, old = {}, {}
    fakes = {"SB_ON": True, "sb": lambda *a, **k: [{"value": json.dumps(state)}] if state else [], "save_setting": lambda k, v: saved.update({k: v}),
             "list_events": lambda s: [GAME] if s == "NBA" else [], "load_boards": lambda *a, **k: boards or {},
             "_paged": lambda *a, **k: []}
    for k, v in fakes.items():
        old[k] = getattr(core, k)
        setattr(core, k, v)
    os.environ["PROPLINE_API_KEY"] = "secret-key"
    try:
        return job.main(get=get, sleep=lambda s: None, clock=clock or (lambda: NOW)), saved
    finally:
        os.environ.pop("PROPLINE_API_KEY")
        for k, v in old.items():
            setattr(core, k, v)


def _resp(data, code=200):
    return NS(status_code=code, headers={}, json=lambda: data)


def test_job_finds_the_price_once_and_keeps_the_key_out_of_the_address():
    calls = []

    def get(url, params, headers, timeout):
        calls.append((url, params, headers))
        return _resp([_good()])
    state, saved = _run(None, get)
    assert len(calls) == job.POLLS and saved[pl.STATE_KEY] is state      # one request per poll, one sport near
    assert "secret" not in calls[0][0] + str(calls[0][1]) and calls[0][2]["X-API-Key"] == "secret-key"
    assert len(state["finds"]) == 1
    f = next(iter(state["finds"].values()))
    assert (f["e"], f["book"], f["price"], f["side"], f["ours"]) == ("main1", "DraftKings", 112, "Over", None)
    assert f["m"] == "Points" and 2.5 <= f["ev"] < 10
    assert state["used"]["n"] == job.POLLS and pl.report(state)["found_missed"] == 1


def test_job_marks_what_the_main_feed_also_shows():
    rows, _ = core.analyze(pl.to_odds_api(_good(), "main1"), "NBA", 10**7)
    boards = {"main1": {"game": GAME, "rows": rows, "pulled": NOW.isoformat()}}
    state, _ = _run(None, lambda *a, **k: _resp([_good()]), boards=boards)
    assert pl.report(state)["found"] == 1 and pl.report(state)["found_missed"] == 0


def test_job_stops_on_a_bad_key_the_cap_the_end_date_and_no_key():
    n = []

    def deny(*a, **k):
        n.append(1)
        return _resp({}, 429)
    _run(None, deny)
    assert len(n) == 1
    day = NOW.strftime("%Y-%m-%d")
    _run(None, deny, state={"used": {"day": day, "n": pl.DAY_CAP}})
    _run(None, deny, state={"since": (NOW - timedelta(days=pl.TRIAL_DAYS + 1)).isoformat()})
    _run(None, deny, clock=lambda: NOW - timedelta(hours=2))      # nothing near
    assert len(n) == 1
    os.environ.pop("PROPLINE_API_KEY", None)
    assert job.main(get=deny) is None and len(n) == 1


def test_a_failed_read_never_saves_over_the_record():
    old = core.sb
    try:
        for bad in (lambda *a, **k: None, lambda *a, **k: 1 / 0):
            core.sb = bad
            try:
                job.load_state(NOW)
                assert False, "should have raised"
            except (RuntimeError, ZeroDivisionError):
                pass
    finally:
        core.sb = old


def test_grading_from_the_box_score():
    s = pl.clean_state(None, NOW)
    r = {"event_id": "e", "market": "Points", "selection": "Jayson Tatum", "side": "Over", "point": 27.5, "price": 110,
         "book": "DraftKings", "ev_price": 4.0, "game": "a @ b", "commence_time": START}
    pl.record(s, [r, dict(r, selection="B B", side="Under"), dict(r, selection="C C")], "NBA", NOW)
    pl.record(s, [dict(r, price=150, point=26.5)], "NBA", NOW)     # later price never replaces the first
    out = [{"event_id": "e", "market": "Points", "selection": x, "actual": 28} for x in ("Jayson Tatum", "B B")]
    assert pl.grade(s, out, NOW + timedelta(hours=1)) == 0          # game still on
    assert pl.grade(s, out, NOW + timedelta(hours=6)) == 2
    f = s["finds"]
    assert [x.get("r") for x in f.values()] == ["win", "loss", None] and list(f.values())[0]["price"] == 110
    pl.grade(s, out, NOW + timedelta(days=5))
    rep = pl.report(s)
    assert list(f.values())[2]["r"] == "void" and rep["all"]["n"] == 2 and rep["all"]["status"] == "early"


def test_live_monitor_starts_it_only_with_a_key_and_a_close_game():
    calls = []

    def go(**k):
        calls.append(k["workflow"])
        return True
    near = {"NBA": [{"state": "pre", "start": NOW + timedelta(minutes=30)}]}
    far = {"NBA": [{"state": "pre", "start": NOW + timedelta(hours=2)}]}
    old = core.setting
    core.setting = lambda k: None
    try:
        os.environ.pop("PROPLINE_ON", None)
        assert not live.start_propline(near, NOW, go)
        os.environ["PROPLINE_ON"] = "true"
        assert not live.start_propline(far, NOW, go) and live.start_propline(near, NOW, go)
        core.setting = lambda k: {"since": (NOW - timedelta(days=30)).isoformat()}
        assert not live.start_propline(near, NOW, go)
    finally:
        core.setting = old
        os.environ.pop("PROPLINE_ON", None)
    assert calls == ["propline-trial.yml"]
    seen = []
    news_repull.dispatch_pull("t", "o/r", post=lambda u, **k: seen.append(u) or NS(status_code=204), workflow="propline-trial.yml")
    assert seen[0].endswith("/workflows/propline-trial.yml/dispatches")


def test_rush_unders_take_one_line_closest_to_even():
    def r(sel, p, price, res, side="Under", ev="e"):
        return {"event_id": ev, "market": "Rush Yds", "selection": sel, "side": side, "price": price,
                "market_prob": str(p), "result": res, "pick_key": f"{ev}{sel}{p}"}
    rows = [r("A", 0.31, 140, "loss"), r("A", 0.51, -110, "win"), r("A", 0.5, 100, "loss", side="Over"),
            r("B", 0.52, 210, "win"), r("C", None, -110, "win")]
    assert [x["pick_key"] for x in ru.picks(rows)] == ["eA0.51"]
    rep = ru.report(rows)
    assert rep["n"] == 1 and rep["status"] == "early" and ru.report([])["status"] == "early"
    many = [r(f"P{i}", 0.5, 110, "win" if i % 10 else "loss", ev=f"g{i % 70}") for i in range(350)]
    assert ru.report(many)["status"] == "ahead"


if __name__ == "__main__":
    for _n, _f in list(globals().items()):
        if _n.startswith("test_"):
            _f()
    print("propline ok")
