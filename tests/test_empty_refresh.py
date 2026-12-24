"""An empty odds reply never wipes a good board or passes old prices off as new."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")

import core  # noqa: E402

NOW = datetime.now(timezone.utc)
G = {"id": "e1", "home_team": "Home Team", "away_team": "Away Team",
     "commence_time": (NOW + timedelta(hours=2)).isoformat()}


def _book(price):
    return {"key": "fanduel", "title": "FanDuel", "markets": [
        {"key": "h2h", "last_update": NOW.isoformat(), "outcomes": [{"name": "Home Team", "price": price}]}]}


def _refresh(info):
    names = ("load_raw", "wanted_markets", "get", "process_game", "odds_key")
    old, calls = {n: getattr(core, n) for n in names}, []

    def get(url, **k):
        calls.append(url.rsplit("/", 1)[1])
        return (info, 99) if url.endswith("/markets") else ({**G, "bookmakers": [_book(-140)]}, 90)
    core.load_raw = lambda eid: ({"regions": core.regions_for(True, True), "bookmakers": [_book(-105)]},
                                 (NOW - timedelta(minutes=151)).isoformat())
    core.wanted_markets = lambda *a, **k: ["h2h"]
    core.odds_key = lambda: "x"
    core.get = get
    core.process_game = lambda sport, g, ev, *a, **k: {
        "price": ev["bookmakers"][0]["markets"][0]["outcomes"][0]["price"]}
    try:
        return core.refresh_game("NFL", G, [], True, True, 30, 60), calls
    finally:
        for n, v in old.items():
            setattr(core, n, v)


def test_empty_or_odd_reply_pulls_everything_again():
    for info in ({}, {"bookmakers": []}, {"bookmakers": None}, [], None,
                 {"bookmakers": [{"key": "fanduel", "markets": []}]}):
        gv, calls = _refresh(info)
        assert calls == ["markets", "odds"] and gv["price"] == -140 and gv["refresh"]["full"], info


def test_a_real_nothing_moved_still_costs_one_call():
    quiet = {"bookmakers": [{"key": "fanduel", "markets": [
        {"key": "h2h", "last_update": (NOW - timedelta(hours=4)).isoformat()}]}]}
    gv, calls = _refresh(quiet)
    assert calls == ["markets"] and gv["price"] == -105 and gv["refresh"]["kept"] == ["h2h"]


def _save(rows, saved):
    old, posts = (core.sb, core.SB_ON), []

    def sb(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return saved
        posts.append(json[0])
    core.sb, core.SB_ON = sb, True
    try:
        return core.save_board({"id": "e1", "sport": "NFL", "game": G, "pulled": NOW.isoformat(), "rows": rows,
                                "ctx": {}, "inj": [], "markets": ()}), len(posts)
    finally:
        core.sb, core.SB_ON = old


def test_an_empty_board_never_replaces_a_saved_one():
    saved = [{"pulled_at": (NOW - timedelta(hours=3)).isoformat(), "commence_time": G["commence_time"]}]
    row = {"market": "Moneyline", "selection": "Home Team", "side": "Home Team", "point": None, "price": -110}
    assert _save([], saved) == (True, 0)
    assert _save([], []) == (True, 1)        # first look at a game with no prices yet
    assert _save([row], saved) == (True, 1)
