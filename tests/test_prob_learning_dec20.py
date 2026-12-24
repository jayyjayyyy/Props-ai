"""Dec 20 probability/learning fixes (approved after the PR #186 audit).

- NFL sim: idle/exit/blowout-sit players lose touchdown share with their
  touches, not just targets/carries.
- Learning gates count effective (game-weighted) bets, not raw rows:
  alt-line ladders cannot switch projection checks or who's-out layers.
- Calibration parents split by family: the props' Over lean never tilts
  a moneyline/spread.
- Warehouse partial reads return None (fall back whole), never a
  silently truncated training set.
- Doubleheader matching requires start-time proximity even for a lone hit.
- Database-size guard: unknown size is visible, never silent, never pauses.
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")
os.environ.setdefault("WAREHOUSE_OFF", "1")

import core  # noqa: E402
import learn  # noqa: E402
import logutil  # noqa: E402
import warehouse_store as ws  # noqa: E402
from bsim import nfl  # noqa: E402


# ---------- NFL touchdown share follows availability ----------

def test_idle_players_score_no_touchdowns():
    with open(os.path.join(os.path.dirname(__file__), "fixtures_nfl_game.json"),
              encoding="utf-8") as fh:
        f = json.load(fh)
    # Everyone idles: no targets, no carries -- and now no touchdowns.
    s = nfl.simulate(f["D"], f["g"], n=4000, seed=3, idle=(1.0, 1.0),
                     idleVoid=False)["sides"][0]
    for j, st in enumerate(s["stats"]):
        if j == s["qbIdx"]:
            continue
        assert float(st["td"].max()) == 0.0, (j, st["td"].mean())
        assert float(st["rec"].max()) == 0.0 and float(st["car"].max()) == 0.0


def test_touchdowns_still_happen_when_players_play():
    with open(os.path.join(os.path.dirname(__file__), "fixtures_nfl_game.json"),
              encoding="utf-8") as fh:
        f = json.load(fh)
    s = nfl.simulate(f["D"], f["g"], n=8000, seed=3, idle=(0.0, 0.0))["sides"][0]
    total_td = sum(float(st["td"].mean()) for st in s["stats"])
    assert total_td > 0.5, total_td


# ---------- learning gates count games, not rows ----------

def _stack_rows(n_games, dup=1):
    rows = []
    for i in range(n_games):
        for d in range(dup):
            rows.append({"sport": "NBA", "market": "Points", "side": "Over",
                         "selection": "Al", "point": 20.5 + d,
                         "event_id": f"g{i}", "result": "loss",
                         "market_prob": 0.5,
                         "model_checks": {"defense": 0.6}})  # lean always wrong
    return rows


def test_alt_lines_cannot_switch_a_projection_check():
    import model as _m
    saved = (set(_m.STACK_OFF), dict(_m.STACK_OFF_BY_SPORT))
    try:
        # 60 games x 20 alt lines = 1,200 rows but 60 effective bets:
        # under the 1,000 minimum, so the prior holds.
        off = learn.fit_stack_members(_stack_rows(60, dup=20))
        assert "defense" not in off, learn.LAST_STACK
        assert learn.LAST_STACK["*"]["defense"]["n"] == 60
        assert learn.LAST_STACK["*"]["defense"]["rows"] == 1200
        # The same evidence across 1,200 different games does switch it.
        off = learn.fit_stack_members(_stack_rows(1200))
        assert "defense" in off, learn.LAST_STACK
    finally:
        _m.STACK_OFF.clear(); _m.STACK_OFF.update(saved[0])
        _m.STACK_OFF_BY_SPORT.clear(); _m.STACK_OFF_BY_SPORT.update(saved[1])


def test_absent_gate_counts_effective_bets():
    rows = []
    for i in range(30):                     # 30 games, 20 alt lines each
        for d in range(20):
            rows.append({"sport": "NBA", "market": "Points", "side": "Over",
                         "selection": "Al", "point": 20.5 + d,
                         "event_id": f"g{i}", "result": "win", "prob": 0.5,
                         "commence_time": "2026-12-01T00:00:00Z",
                         "book_probs": {"_meta_mates_out_keys": ["gone guy"],
                                        "_meta_opp_out_keys": ["their stopper"]}})
    res = learn.fit_player_bias(rows)
    assert res["NBA"]["absent"] is False and res["NBA"]["opp"] is False
    rep = learn.LAST_PLAYER["NBA"]
    assert "need more" in rep["absent"]["reason"], rep
    assert "need more" in rep["opp"]["reason"], rep


# ---------- calibration: Over lean stays off team markets ----------

def test_over_lean_does_not_tilt_moneyline():
    rows = []
    for i in range(80):                     # Overs run hot in NHL props
        for j in range(6):
            rows.append({"sport": "NHL", "market": "Points", "side": "Over",
                         "selection": f"P{j}", "event_id": f"g{i}",
                         "result": "win" if (i + j) % 10 < 7 else "loss",
                         "model_prob": 0.5, "market_prob": 0.5,
                         "commence_time": "2026-12-01T00:00:00Z"})
    for i in range(60):                     # moneylines are a coin flip
        rows.append({"sport": "NHL", "market": "Moneyline", "side": "Boston Bruins",
                     "selection": "Boston Bruins", "event_id": f"m{i}",
                     "result": "win" if i % 2 else "loss",
                     "model_prob": 0.5, "market_prob": 0.5,
                     "commence_time": "2026-12-01T00:00:00Z"})
    saved = dict(learn.STATE)
    try:
        learn.fit(rows)
        over = learn.calibrated(0.5, None, "NHL", "Points", side="Over")
        ml = learn.calibrated(0.5, None, "NHL", "Moneyline", side="Boston Bruins")
        assert over > 0.55, over            # the lean is real, for Overs
        assert abs(ml - 0.5) < 0.01, ml     # ...and never reaches the moneyline
    finally:
        learn.STATE.clear(); learn.STATE.update(saved)


# ---------- warehouse partial reads fall back whole ----------

def test_warehouse_partial_read_is_none(monkeypatch=None):
    saved = (ws.token, ws.manifest, ws.iter_rows)
    man = {"files": {"games_NBA_2023.jsonl.gz": {"rows": 2},
                     "games_NBA_2024.jsonl.gz": {"rows": 2}}}
    ws.token = lambda: "x"
    ws.manifest = lambda get=None: man
    try:
        ws.iter_rows = lambda name, get=None: iter([{"a": 1}, {"a": 2}])
        assert len(ws.games("NBA", [2023, 2024])) == 4
        # One season short of its manifest count: no partial training set.
        ws.iter_rows = lambda name, get=None: iter([{"a": 1}] if "2024" in name
                                                   else [{"a": 1}, {"a": 2}])
        assert ws.games("NBA", [2023, 2024]) is None
        # One season missing from the manifest entirely.
        assert ws.games("NBA", [2023, 2099]) is None
        # One season corrupt.
        def boom(name, get=None):
            if "2024" in name:
                raise ValueError("bad gzip")
            return iter([{"a": 1}, {"a": 2}])
        ws.iter_rows = boom
        assert ws.players("NBA", [2023, 2024]) is None
    finally:
        ws.token, ws.manifest, ws.iter_rows = saved


def test_shadow_load_falls_back_when_warehouse_read_fails():
    import shadow_trainer as stn
    saved = (ws.available, ws.seasons, ws.games, ws.players, stn._load_league_db)
    asked = []
    ws.available = lambda: True
    ws.seasons = lambda kind, league: [2023, 2024]
    ws.games = lambda league, seasons: None        # corrupt season file
    ws.players = lambda league, seasons: []
    stn._load_league_db = lambda sb, league, seasons, deadline, clock=None: \
        (asked.append(list(seasons)) or ([], []))
    try:
        stn._load_league(None, "NBA", [2023, 2024], deadline=1e18)
        assert asked == [[2023, 2024]], asked      # whole seasons to Supabase
    finally:
        ws.available, ws.seasons, ws.games, ws.players, stn._load_league_db = saved


# ---------- doubleheaders: proximity required ----------

def test_doubleheader_lone_hit_must_be_near():
    def game(gid, start):
        return {"id": gid, "date": start, "competitions": [{"competitors": [
            {"team": {"displayName": "Boston Red Sox"}, "homeAway": "home"},
            {"team": {"displayName": "New York Yankees"}, "homeAway": "away"}]}]}
    saved = core.espn_day
    try:
        # Only game 1 (1pm ET) is listed; the bet is on game 2 (6pm ET).
        core.espn_day = lambda path, day: [game("g1", "2026-12-15T18:00:00Z")]
        start2 = datetime(2026, 12, 15, 23, 0, tzinfo=timezone.utc)
        e, _comp = core.espn_match("baseball/mlb", start2,
                                   "Boston Red Sox", "New York Yankees")
        assert e is None, e
        # The same lone hit near its own start still matches.
        start1 = datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
        e, _comp = core.espn_match("baseball/mlb", start1,
                                   "Boston Red Sox", "New York Yankees")
        assert e["id"] == "g1"
    finally:
        core.espn_day = saved


# ---------- database guard: unknown is visible ----------

def test_db_size_unknown_warns_and_never_pauses():
    info, warns = logutil.db_size_lines({"mb": None, "limit_mb": 500, "paused": False})
    assert info == [] and warns and "db_size.sql" in warns[0]
    out = core.db_space_check(size_mb=None, save=False)
    assert out["paused"] is False and out["known"] is False
    # NHL game total keeps its wider guard on purpose (app scored level or
    # better than the books there); the tight markets stay tight.
    assert learn.default_cap("NHL", "Game Total") == learn.GUARD_CAP
    assert learn.default_cap("NHL", "Moneyline") == 0.01
    assert learn.default_cap("NHL", "Team Total") == 0.01



# ---------- event-weight identities must be sport-scoped and nonblank ----------

def test_group_weights_do_not_cluster_whitespace_event_ids():
    rows = [
        {"sport": "NBA", "market": "Points", "side": "Over",
         "selection": "Player A", "event_id": "   "},
        {"sport": "NBA", "market": "Points", "side": "Over",
         "selection": "Player A", "event_id": ""},
    ]
    assert learn.group_weights(rows) == [1.0, 1.0]


def test_group_weights_scope_event_ids_by_sport():
    rows = [
        {"sport": "NBA", "market": "Points", "side": "Over",
         "selection": "Player A", "event_id": "123"},
        {"sport": "NFL", "market": "Points", "side": "Over",
         "selection": "Player A", "event_id": "123"},
    ]
    assert learn.group_weights(rows) == [1.0, 1.0]


def test_group_weights_normalize_same_sport_event_and_prop_identity():
    rows = [
        {"sport": "NBA", "market": "Points", "side": "Over",
         "selection": " Player A ", "event_id": " G-1 "},
        {"sport": "nba", "market": " points ", "side": "over",
         "selection": "player a", "event_id": "g-1"},
    ]
    assert learn.group_weights(rows) == [0.5, 0.5]
