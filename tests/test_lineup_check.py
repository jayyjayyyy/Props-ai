"""Check Team Lineup: cache bust, live status, minute and prop adjustments."""
import hashlib
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import lineup_check as lc  # noqa: E402
import ui_propsmadness as pm  # noqa: E402
from names import player_key  # noqa: E402


def _src(name):
    return open(os.path.join(os.path.dirname(__file__), "..", name), encoding="utf-8").read()


PA = {k: 0.5 for k in ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov")}


def _guy(i, name, minutes, pr=1.0, pos="G"):
    return {"id": str(i), "n": name, "pos": pos, "min": minutes, "missed": 0, "out": False,
            "pr": pr, "mins": 2000, "rate": dict(PA), "hrate": dict(PA), "avg": {"pts": 10}}


def _board():
    bos = [
        _guy(1, "Jayson Tatum", 36),
        _guy(2, "Jaylen Brown", 34),
        _guy(3, "Derrick White", 30),
        _guy(4, "Jrue Holiday", 28),
        _guy(5, "Al Horford", 24, pos="F"),
        _guy(6, "Sam Hauser", 22, 0.9),
        _guy(7, "Payton Pritchard", 16, 0.55),
        _guy(8, "Luke Kornet", 14, 0.5, pos="C"),
        _guy(9, "Oshae Brissett", 12, 0.4, pos="F"),
    ]
    tor = [_guy(100 + i, f"Raptor {i}", 26 if i < 5 else 14, 1 if i < 5 else 0.5) for i in range(9)]
    teams = {t: {"off": 0, "def": 0, "pace": 100, "oreb": 1, "oast": 1, "o3": 1} for t in ("BOS", "TOR")}
    return {
        "lg": {"poss": 100, "ppp": 1.12}, "teams": teams,
        "posAvg": {"G": PA, "F": PA, "C": PA},
        "players": {"BOS": bos, "TOR": tor},
        "games": [{"id": "g1", "home": "BOS", "away": "TOR", "day": "2026-12-21"}],
    }


def _row(name, line=20.5):
    return {
        "sport": "NBA", "market": "Points", "selection": name, "side": "Over", "point": line,
        "price": -110, "prob": 52, "event_id": "e1", "team": "Boston Celtics",
        "home_team": "Boston Celtics", "away_team": "Toronto Raptors",
        "game": "Toronto Raptors @ Boston Celtics",
        "kalshi": {"ask_cents": 54, "action": "YES"},
        "sim": {"prob": 50.0, "median": line, "runs": 10},
    }


def _entry(name, starter, active=True, dnp=False):
    return {"name": name, "starter": starter, "active": active, "did_not_play": dnp}


def _lineup(entries):
    return {player_key(info["name"]): info for info in entries}


def _by_name(rows, name):
    return next(r for r in rows if r["selection"] == name)


def _project(D):
    def project(sport, rows, home, away, ctx):
        return lc.reprice(sport, rows, home, away, ctx, runs=800, D=D)
    return project


def test_refresh_busts_stale_caches_then_fetches():
    import time
    import core
    from bsim import data
    tmp = tempfile.mkdtemp()
    old_cache = data.CACHE
    saved = {
        "mem": dict(data._MEM),
        "inj": dict(core._injuries_raw._store),
        "sum": dict(core.summary_context._store),
        "get": dict(core.get._store),
        "day": dict(core._ESPN_DAY_MEMO),
    }
    url = data.ESPN_INJ.format(path=data.ESPN_PATH["NBA"])
    path = os.path.join(tmp, hashlib.md5(url.encode()).hexdigest())
    data.CACHE = tmp
    data._MEM["NBA"] = (time.time(), {"stale": True})
    core._injuries_raw._store[(("basketball/nba",), ())] = (time.time(), ("o", {"stale": True}), 32)
    core.summary_context._store[(("basketball/nba", "401"), ())] = (
        time.time(), ("o", {"lineup": {"stale": True}}), 32)
    core.get._store[(("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries",), ())] = (
        time.time(), ("o", ({"stale": True}, None)), 40)
    core._ESPN_DAY_MEMO[("basketball/nba", "20261221")] = (time.time(), [{"stale": True}])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("stale injury report")
    keeper = os.path.join(tmp, "keep-me")
    with open(keeper, "w", encoding="utf-8") as fh:
        fh.write("stats")
    row = _row("Jayson Tatum")
    row["ctx"] = {"espn_id": "401"}
    rid = pm.row_id(row)
    session = {
        "memo_rep_NBA": ("old", []), "memo_tl_NBA": ("old", []),
        "memo_rep_NFL": ("keep", []),
        "pm_sim_cache": {f"{rid}@20.50": {"ok": True, "sim": {"prob": 50}}, "other@1.00": {"ok": True}},
    }
    seen = {}

    def fetch_event(sport, home, away, start):
        seen["mem_gone"] = "NBA" not in data._MEM
        seen["file_gone"] = not os.path.exists(path)
        seen["inj_gone"] = (("basketball/nba",), ()) not in core._injuries_raw._store
        seen["sum_gone"] = (("basketball/nba", "401"), ()) not in core.summary_context._store
        seen["get_gone"] = ((
            "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries",), ()) not in core.get._store
        seen["day_gone"] = ("basketball/nba", "20261221") not in core._ESPN_DAY_MEMO
        seen["called"] = True
        return {"probables": {}, "probable_status": {}, "probable_ids": {}, "espn_id": "401"}

    def fetch_summary(sport, espn_id):
        seen["summary_id"] = espn_id
        return {"lineup": _lineup([_entry("Jayson Tatum", True)]), "teams": {
            "Boston Celtics": _lineup([_entry("Jayson Tatum", True)]),
        }}

    try:
        result = lc.check_lineup(
            [row], demo=False, session=session, bust=True, project=False, runs=10,
            fetch_event=fetch_event, fetch_summary=fetch_summary,
            fetch_injuries=lambda sport, teams: [])
    finally:
        data.CACHE = old_cache
        data._MEM.clear()
        data._MEM.update(saved["mem"])
        core._injuries_raw._store.clear()
        core._injuries_raw._store.update(saved["inj"])
        core.summary_context._store.clear()
        core.summary_context._store.update(saved["sum"])
        core.get._store.clear()
        core.get._store.update(saved["get"])
        core._ESPN_DAY_MEMO.clear()
        core._ESPN_DAY_MEMO.update(saved["day"])
    assert seen["called"] and seen["summary_id"] == "401"
    assert seen["mem_gone"] and seen["file_gone"] and seen["inj_gone"]
    assert seen["sum_gone"] and seen["get_gone"] and seen["day_gone"]
    assert os.path.exists(keeper)
    assert "memo_rep_NBA" not in session and "memo_tl_NBA" not in session
    assert session["memo_rep_NFL"][0] == "keep"
    assert f"{rid}@20.50" not in session["pm_sim_cache"]
    assert session["pm_sim_cache"]["other@1.00"]["ok"] is True
    assert result["ok"] is True
    assert result["games"] and result["games"][0]["teams"]
    # The cached board row itself is not rewritten.
    assert row.get("lineup_posted") is None
    applied = lc.overlay_rows([row, {"sport": "NHL", "selection": "Other"}], result["overlay"])
    assert applied[0] is not row and applied[0].get("lineup_posted") is True
    assert applied[1]["selection"] == "Other"


def test_scratch_sits_the_player_and_lifts_teammate_minutes_and_props():
    D = _board()
    rows = [_row("Jayson Tatum", 27.5), _row("Payton Pritchard", 10.5), _row("Sam Hauser", 9.5)]
    base, _, _ = lc.reprice("NBA", rows, "Boston Celtics", "Toronto Raptors", {}, runs=800, D=D)
    scratch = _lineup([
        _entry("Jayson Tatum", False, active=False, dnp=True),
        _entry("Jaylen Brown", True),
        _entry("Payton Pritchard", False),
        _entry("Sam Hauser", False),
        _entry("Derrick White", True),
    ])
    ctx = {
        "lineup": scratch,
        "lineup_teams": {"Boston Celtics": scratch},
        "injuries": [
            {"team": "Boston Celtics", "player": "Kristaps Porzingis", "status": "Injured Reserve"},
            {"team": "Boston Celtics", "player": "Neemias Queta", "status": "Questionable"},
        ],
    }
    out, win, _ = lc.reprice("NBA", rows, "Boston Celtics", "Toronto Raptors", ctx, runs=800, D=D)
    # Inputs stay cached-board safe.
    assert rows[0].get("exp_min") is None and rows[0]["sim"]["prob"] == 50.0
    tatum = _by_name(out, "Jayson Tatum")
    pritch = _by_name(out, "Payton Pritchard")
    hauser = _by_name(out, "Sam Hauser")
    assert tatum["exp_min"] == 0 and tatum["late_scratch"] is True
    assert tatum["sim"]["prob"] == 0.0 and tatum["sim"]["median"] == 0.0
    assert pm.lineup_badge(tatum)["label"] == "Late scratch"
    assert pm.status_badge(tatum)[0] in ("Out", "Lineup flag")
    base_p = _by_name(base, "Payton Pritchard")
    base_h = _by_name(base, "Sam Hauser")
    assert pritch["exp_min"] > base_p["exp_min"] + 3
    assert hauser["exp_min"] > base_h["exp_min"] + 2
    assert pritch["sim"]["prob"] > base_p["sim"]["prob"] + 5
    assert hauser["sim"]["median"] > base_h["sim"]["median"]
    assert pm.kalshi_view(pritch, pritch["sim"]["prob"])["net"] > pm.kalshi_view(
        base_p, base_p["sim"]["prob"])["net"]
    assert win and win["home"] > 0 and abs(win["home"] + win["away"] - 100) < 0.2
    view, _ = lc.build_game_view("NBA", "Boston Celtics", "Toronto Raptors", ctx, {})
    celtics = next(t for t in view["teams"] if t["name"] == "Boston Celtics")
    assert "Jayson Tatum" not in celtics["starters"]
    assert any(p["name"] == "Jayson Tatum" for p in celtics["out"])
    assert any(p["name"] == "Kristaps Porzingis" and "Reserve" in p["status"] for p in celtics["out"])
    assert any(p["name"] == "Neemias Queta" for p in celtics["questionable"])
    html = pm.lineup_panel_html({"ok": True, "refreshed_label": "Mon 9:41 PM ET", "games": [view]})
    assert "9:41 PM ET" in html and "Jayson Tatum" in html and "Porzingis" in html
    assert "pm-lineup" in html and "Questionable" in html


def test_confirmed_starter_lifts_minutes_props_and_badges():
    D = _board()
    rows = [_row("Payton Pritchard", 10.5), _row("Jayson Tatum", 27.5)]
    # Stale injury says Pritchard is out. A posted start overrides it.
    base, _, _ = lc.reprice("NBA", rows, "Boston Celtics", "Toronto Raptors", {
        "injuries": [{"team": "Boston Celtics", "player": "Payton Pritchard", "status": "Out"}],
    }, runs=800, D=D)
    sat = _by_name(base, "Payton Pritchard")
    assert sat["exp_min"] == 0 and sat["sim"]["prob"] == 0.0
    healthy, _, _ = lc.reprice("NBA", rows, "Boston Celtics", "Toronto Raptors", {}, runs=800, D=D)
    posted = _lineup([
        _entry("Payton Pritchard", True),
        _entry("Jayson Tatum", True),
        _entry("Sam Hauser", False),
    ])
    ctx = {
        "lineup": posted,
        "lineup_teams": {"Boston Celtics": posted},
        "injuries": [{"team": "Boston Celtics", "player": "Payton Pritchard", "status": "Out"}],
    }
    lifted, _, _ = lc.reprice("NBA", rows, "Boston Celtics", "Toronto Raptors", ctx, runs=800, D=D)
    before = _by_name(healthy, "Payton Pritchard")
    after = _by_name(lifted, "Payton Pritchard")
    assert after["exp_min"] > before["exp_min"] + 0.4
    assert after["sim"]["prob"] > before["sim"]["prob"] + 1
    assert after["sim"]["runs"] == 800 and before["sim"]["runs"] < 800
    assert pm.lineup_badge(after)["label"] == "Starter lift"
    assert pm.lineup_badge(_by_name(lifted, "Jayson Tatum"))["label"] == "Starter lift"
    assert pm.kalshi_view(after, after["sim"]["prob"])["net"] > pm.kalshi_view(
        before, before["sim"]["prob"])["net"]
    # Second check sees the change from out to starting.
    first_states = {"e1": {_player_key("Payton Pritchard"): "out"}}
    view, _ = lc.build_game_view("NBA", "Boston Celtics", "Toronto Raptors", ctx, first_states["e1"])
    # build_game_view previous is the state map itself when called directly.
    assert any("Payton Pritchard confirmed starting" in c for c in view["changes"])


def _player_key(name):
    return player_key(name)


def test_goalie_confirmation_and_scratch_change_are_reported():
    row = {
        "sport": "NHL", "market": "Points", "selection": "Connor McDavid", "side": "Over",
        "point": 1.5, "price": -140, "event_id": "nhl1", "team": "Edmonton Oilers",
        "home_team": "Edmonton Oilers", "away_team": "Calgary Flames",
        "game": "Calgary Flames @ Edmonton Oilers",
    }
    probable = {
        "probables": {"Calgary Flames": "Dustin Wolf", "Edmonton Oilers": "Stuart Skinner"},
        "probable_status": {"flames": "probable", "oilers": "probable"},
        "probable_ids": {
            "flames": {"name": "Dustin Wolf"}, "oilers": {"name": "Stuart Skinner"},
        },
        "espn_id": "900",
    }
    confirmed = dict(probable)
    confirmed["probable_status"] = {"flames": "confirmed", "oilers": "probable"}

    def event_for(payload):
        def fetch_event(sport, home, away, start):
            return payload
        return fetch_event

    first = lc.check_lineup(
        [row], bust=False, project=False,
        fetch_event=event_for(probable),
        fetch_summary=lambda sport, eid: {"lineup": {}, "teams": {}},
        fetch_injuries=lambda sport, teams: [])
    assert first["ok"]
    card = first["overlay"][pm.row_id(row)]
    badge = pm.goalie_badge(card)
    assert badge and "Probable" in badge["label"] and "Wolf" in badge["label"]
    second = lc.check_lineup(
        [row], bust=False, project=False, previous=first["states"],
        fetch_event=event_for(confirmed),
        fetch_summary=lambda sport, eid: {"lineup": {}, "teams": {}},
        fetch_injuries=lambda sport, teams: [])
    badge2 = pm.goalie_badge(second["overlay"][pm.row_id(row)])
    assert badge2 and "Confirmed" in badge2["label"] and badge2["tone"] == "go"
    assert any("Dustin Wolf confirmed in goal" in c for g in second["games"] for c in g["changes"])
    html = pm.lineup_panel_html(second)
    assert "Dustin Wolf" in html and "confirmed" in html.lower()


def test_demo_mode_and_fetch_failures_do_not_raise():
    row = _row("Jayson Tatum")
    calls = {"n": 0}

    def boom(*args):
        calls["n"] += 1
        raise RuntimeError("espn down")

    demo = lc.check_lineup([row], demo=True, fetch_injuries=boom, fetch_summary=boom, fetch_event=boom)
    assert demo["demo"] is True and demo["ok"] is False
    assert "Sample slate" in demo["notice"] and calls["n"] == 0
    assert demo["overlay"] == {}
    assert "Sample slate" in pm.lineup_panel_html(demo)

    failed = lc.check_lineup(
        [row], bust=False, project=False,
        fetch_injuries=boom, fetch_summary=lambda *a: {}, fetch_event=lambda *a: {})
    assert failed["ok"] is False and failed["overlay"] == {}
    assert "Couldn't refresh" in failed["notice"]
    assert row["sim"]["prob"] == 50.0

    empty = lc.check_lineup([], bust=False, project=False)
    assert empty["ok"] is False and "No games" in empty["notice"]

    def bad_project(*args):
        raise RuntimeError("sim blew up")

    survived = lc.check_lineup(
        [row], bust=False, project=bad_project,
        fetch_injuries=lambda *a: [],
        fetch_summary=lambda *a: {"missing_id": True},
        fetch_event=lambda *a: {"espn_id": "", "probables": {}, "probable_status": {}, "probable_ids": {}})
    assert survived["ok"] is True
    assert survived["overlay"]
    assert "didn't reprice" in (survived["games"][0].get("note") or "").lower()


def test_explore_and_research_buttons_do_not_share_widget_keys():
    app = _src("app.py")
    bar = app[app.index("def _pm_lineup_bar"):app.index("def _pm_board")]
    assert "lc.EXPLORE_KEY" in bar and "lc.RESEARCH_KEY" in bar
    assert lc.EXPLORE_KEY != lc.RESEARCH_KEY
    assert bar.count("st.button(") == 1
    board = app[app.index("def _pm_board"):app.index("def _pm_nudge_line")]
    research = app[app.index("def _pm_research"):app.index("def _pm_tracker")]
    assert '_pm_lineup_bar(' in board and '"explore"' in board
    assert '_pm_lineup_bar(' in research and '"research"' in research
    page = app[app.index("def _pm_page"):app.index("def _pm_demo_go")]
    assert "_pm_apply_lineup" in page
    css = pm.CSS
    assert ".pm-lineup" in css and ".pm-lineup-teams" in css
    assert "@media (max-width: 640px)" in css and "pm-lineup-teams {grid-template-columns: 1fr;}" in css
    from streamlit.testing.v1 import AppTest
    script = f"""
import streamlit as st
import lineup_check as lc
import ui_propsmadness as pm

row = {{
    "sport": "NBA", "market": "Points", "selection": "Jayson Tatum", "side": "Over",
    "point": 27.5, "event_id": "e1", "team": "Boston Celtics",
    "home_team": "Boston Celtics", "away_team": "New York Knicks",
}}

def boom(*args):
    raise RuntimeError("network down")

explore = st.button(lc.BUTTON_LABEL, key=lc.EXPLORE_KEY, width="stretch")
research = st.button(lc.BUTTON_LABEL, key=lc.RESEARCH_KEY, width="stretch")
if explore:
    st.session_state["panel"] = lc.check_lineup([row], demo=True)
if research:
    st.session_state["panel"] = lc.check_lineup(
        [row], bust=False, project=False, fetch_injuries=boom,
        fetch_summary=boom, fetch_event=boom)
panel = st.session_state.get("panel")
if isinstance(panel, dict):
    st.markdown(pm.lineup_panel_html(panel))
"""
    at = AppTest.from_string(script, default_timeout=30)
    at.run()
    assert not at.exception
    keys = [b.key for b in at.button]
    assert lc.EXPLORE_KEY in keys and lc.RESEARCH_KEY in keys
    assert keys.count(lc.EXPLORE_KEY) == 1 and keys.count(lc.RESEARCH_KEY) == 1
    next(b for b in at.button if b.key == lc.EXPLORE_KEY).click().run()
    assert not at.exception
    assert "Sample slate" in " ".join(m.value for m in at.markdown)
    failed = AppTest.from_string(script, default_timeout=30)
    failed.run()
    next(b for b in failed.button if b.key == lc.RESEARCH_KEY).click().run()
    assert not failed.exception
    body = " ".join(m.value for m in failed.markdown)
    assert "scoreboard" in body and "pm-note" in body



def test_team_matching_does_not_merge_teams_with_shared_nicknames():
    assert lc._same_team("Boston Red Sox", "Boston Red Sox") is True
    assert lc._same_team("Boston Red Sox", "Red Sox") is True
    assert lc._same_team("Boston Red Sox", "Chicago White Sox") is False
    assert lc._same_team("Los Angeles Clippers", "San Diego Clippers") is False
    assert lc._same_team("Boston Celtics", "Celtics") is True


def test_team_matching_rejects_partial_or_empty_names():
    assert lc._same_team("", "Boston Celtics") is False
    assert lc._same_team("Boston", "New York") is False
