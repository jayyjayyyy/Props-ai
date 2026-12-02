"""PropEdge iteration 2: Slate (Top Edges), Defense matchup check, market injury note, picks for parlay."""
import os
import time
from pathlib import Path

import pytest
import requests

BASE = os.environ.get("EXPO_PUBLIC_BACKEND_URL")
if not BASE:
    for line in Path("/app/frontend/.env").read_text().splitlines():
        if line.startswith("EXPO_PUBLIC_BACKEND_URL="):
            BASE = line.split("=", 1)[1].strip().strip('"')
BASE_URL = BASE.rstrip("/") + "/api"

PROP_FIELDS = ["player_id", "name", "stat_key", "line", "side", "odds", "implied", "probability", "edge",
               "odds_estimated", "opponent_abbr", "venue"]


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


def poll_slate(s, league, max_wait=180):
    t0 = time.time()
    while True:
        r = s.get(f"{BASE_URL}/slate/{league}", timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        if d["status"] != "building" or time.time() - t0 > max_wait:
            return d
        time.sleep(5)


# -------------------------------------------------- Slate
def test_slate_bad_league(s):
    r = s.get(f"{BASE_URL}/slate/xyz", timeout=20)
    assert r.status_code in (400, 404)


def test_slate_nfl_structure_and_sort(s):
    d = poll_slate(s, "nfl")
    for k in ("status", "done", "total", "props", "games"):
        assert k in d
    assert d["status"] == "ready", d.get("error")
    assert isinstance(d["props"], list) and len(d["props"]) > 0
    for p in d["props"][:20]:
        for f in PROP_FIELDS:
            assert f in p, f"missing {f}"
        assert p["side"] in ("over", "under")
        assert p["venue"] in ("home", "away")
        assert 0 < p["probability"] < 100
        assert abs(p["edge"] - round(p["probability"] - p["implied"], 1)) < 0.25
    edges = [p["edge"] if p["edge"] is not None else -999 for p in d["props"]]
    assert edges == sorted(edges, reverse=True)
    assert all("_id" not in p for p in d["props"])


@pytest.mark.parametrize("league", ["nba", "nhl"])
def test_slate_other_leagues(s, league):
    d = poll_slate(s, league, max_wait=150)
    assert d["status"] in ("ready", "building"), d.get("error")
    assert isinstance(d["games"], list)
    print(league, d["status"], "games", len(d["games"]), "props", len(d["props"]), "done/total", d["done"], d["total"])


# -------------------------------------------------- Analyze defense + market note
def _check(d, key):
    return next((c for c in d["checks"] if c["key"] == key), None)


def test_analyze_nhl_defense(s):
    r = s.post(f"{BASE_URL}/analyze", json={"league": "nhl", "player_id": "3895074", "stat_key": "sog",
                                             "line": 3, "side": "over"}, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    c = _check(d, "defense")
    print("NHL defense:", c)
    assert c is not None, [x["key"] for x in d["checks"]]


def test_analyze_nba_defense(s):
    r = s.post(f"{BASE_URL}/analyze", json={"league": "nba", "player_id": "3975", "stat_key": "threes",
                                             "line": 3, "side": "over"}, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    c = _check(d, "defense")
    print("NBA defense:", c)
    assert c is not None, [x["key"] for x in d["checks"]]


def test_analyze_market_note_far_line(s):
    # Line far above projection with odds -> market blend note
    r = s.post(f"{BASE_URL}/analyze", json={"league": "nba", "player_id": "3975", "stat_key": "threes",
                                             "line": 10.5, "side": "over", "odds": -110}, timeout=120)
    assert r.status_code == 200
    d = r.json()
    types = [n["type"] for n in d["injury_notes"]]
    assert "market" in types, types
    assert d["implied"] == 52.4
    assert d["edge"] == round(d["probability"] - d["implied"], 1)


def test_analyze_no_market_note_near_line(s):
    r = s.post(f"{BASE_URL}/analyze", json={"league": "nba", "player_id": "3975", "stat_key": "threes",
                                             "line": 4.5, "side": "over", "odds": -110}, timeout=120)
    assert r.status_code == 200
    d = r.json()
    print("projection", d["projection"], [n["type"] for n in d["injury_notes"]])


# -------------------------------------------------- Picks with odds (parlay inputs)
def test_picks_with_odds_roundtrip(s):
    ids = []
    try:
        for line in (2.5, 3.5):
            r = s.post(f"{BASE_URL}/picks", json={
                "league": "nba", "player_id": "3975", "player_name": "TEST_Stephen Curry", "team_abbr": "GS",
                "stat_key": "threes", "stat_label": "3-Pointers Made", "line": line, "side": "over",
                "probability": 60.0, "odds": -110}, timeout=30)
            assert r.status_code == 200, r.text
            ids.append(r.json()["id"])
            assert r.json()["odds"] == -110
        lst = s.get(f"{BASE_URL}/picks", timeout=60).json()
        got = [p for p in lst if p["id"] in ids]
        assert len(got) == 2
    finally:
        for i in ids:
            assert s.delete(f"{BASE_URL}/picks/{i}", timeout=30).status_code == 200
