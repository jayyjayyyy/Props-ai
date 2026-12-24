"""ESPN's league injury report stops at 25 a team; team rosters fill in the rest."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")

import core  # noqa: E402
import feeds  # noqa: E402
from bsim import data  # noqa: E402

NOW = datetime.now(timezone.utc)
ago = lambda days: (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%MZ")


def _p(name, status=None, days=1):
    return {"displayName": name, "injuries": [{"status": status, "date": ago(days)}] if status else []}


ROSTER = {"athletes": [
    {"position": "offense", "items": [_p("Healthy Guy"), _p("Back Again", "Injured Reserve", 57),
                                      _p("Fresh Question", "Questionable", 2), _p("Just News", "Active", 1)]},
    {"position": "injuredReserveOrOut", "items": [_p("Star Passer", "Injured Reserve", 17), _p("Long Gone", "Out", 230),
                                                  _p("No Note")]},
    {"position": "suspended", "items": [_p("Banned Man")]},
    {"position": "practiceSquad", "items": [_p("Squad Player", "Questionable", 1)]}]}
WANT = {"Fresh Question": "Questionable", "Star Passer": "Injured Reserve", "Long Gone": "Out", "No Note": "Out",
        "Banned Man": "Suspension"}


def _team(name, tid, n):
    return {"id": tid, "displayName": name, "injuries": [
        {"athlete": {"displayName": f"{name} News {i}"}, "status": "Active", "shortComment": "x"} for i in range(n)]}


def test_roster_keeps_current_absences_and_drops_old_ones():
    got = {r["athlete"]["displayName"]: r["status"] for r in feeds.roster_injuries(ROSTER, NOW)}
    assert got == WANT
    assert feeds.roster_injuries({}) is None and feeds.roster_injuries({"athletes": []}) is None


def _board(n, get_obj):
    old = core._injuries_raw, core.get_obj
    core._injuries_raw = lambda path: {"injuries": [_team("Philadelphia Eagles", "21", n), _team("Houston Texans", "34", 3)]}
    core.get_obj = get_obj
    core._roster_injuries.clear()
    try:
        return core.injuries("football/nfl", ("Houston Texans", "Philadelphia Eagles"))
    finally:
        core._injuries_raw, core.get_obj = old
        core._roster_injuries.clear()


def test_board_injuries_fill_only_the_team_cut_short():
    asked = []

    def ok(url, **k):
        asked.append(url)
        return ROSTER, None
    rows = _board(25, ok)
    assert len(asked) == 1 and "/teams/21/roster" in asked[0]
    extra = {r["player"]: (r["team"], r["status"]) for r in rows if " News " not in r["player"]}
    assert extra == {k: ("Philadelphia Eagles", v) for k, v in WANT.items()}
    asked.clear()
    assert len(_board(24, ok)) == 27 and not asked


def test_a_failed_roster_keeps_the_league_report():
    def down(url, **k):
        raise ValueError("down")
    assert len(_board(25, down)) == 28


def _sim(roster_reply):
    old = data._fetch

    def fetch(url, ttl, **k):
        if url.endswith("/injuries"):
            return json.dumps({"injuries": [_team("Philadelphia Eagles", "21", 25)]})
        if roster_reply is None:
            raise OSError("down")
        return json.dumps(roster_reply)
    data._fetch = fetch
    D = {"injury_week": 16, "players": {"PHI": [{"n": "Star Passer", "st": "IR"}, {"n": "Back Again", "st": "IR"},
                                                {"n": "Healthy Guy", "st": ""}]}}
    try:
        data._nfl_live_injuries(D)
    finally:
        data._fetch = old
        data._INJ_SHORT.clear()
    return [p["st"] for p in D["players"]["PHI"]]


def test_sim_no_longer_plays_someone_on_injured_reserve():
    assert _sim(ROSTER) == ["IR", "", ""]
    assert _sim(None) == ["IR", "IR", ""]   # no roster: keep the official list
