"""PropEdge backend regression tests - ESPN-backed APIs + Picks CRUD."""
import os
import pytest
import requests

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/") + "/api" \
    if os.environ.get("EXPO_PUBLIC_BACKEND_URL") else None

# Fallback to frontend .env parse
if not BASE_URL:
    from pathlib import Path
    for line in Path("/app/frontend/.env").read_text().splitlines():
        if line.startswith("EXPO_PUBLIC_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip().strip('"') + "/api"
            break


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    # picks endpoints require auth since iteration 3 (seeded session from /app/memory/test_credentials.md)
    sess.headers.update({"Content-Type": "application/json", "Authorization": "Bearer test_session_token_001"})
    return sess


# -------------------------------------------------- root + search
def test_root(s):
    r = s.get(f"{BASE_URL}/", timeout=20)
    assert r.status_code == 200
    assert "message" in r.json()


def test_search_nba_curry(s):
    r = s.get(f"{BASE_URL}/players/search", params={"league": "nba", "q": "curry"}, timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data, list) and len(data) > 0
    assert any("curry" in p["name"].lower() for p in data)
    assert "id" in data[0] and "team_abbr" in data[0]


def test_search_invalid_league(s):
    r = s.get(f"{BASE_URL}/players/search", params={"league": "xxx", "q": "curry"}, timeout=20)
    assert r.status_code == 400


def test_search_min_length(s):
    r = s.get(f"{BASE_URL}/players/search", params={"league": "nba", "q": "a"}, timeout=20)
    assert r.status_code == 422


# -------------------------------------------------- teams
def test_teams_nba(s):
    r = s.get(f"{BASE_URL}/teams/nba", timeout=30)
    assert r.status_code == 200
    teams = r.json()
    assert isinstance(teams, list) and len(teams) >= 25
    assert all("id" in t and "abbr" in t and "name" in t for t in teams)


def test_teams_bad_league(s):
    r = s.get(f"{BASE_URL}/teams/zzz", timeout=20)
    assert r.status_code == 400


# -------------------------------------------------- player profile
def test_profile_nba_curry(s):
    r = s.get(f"{BASE_URL}/players/nba/3975", timeout=45)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["id"] == "3975"
    assert "curry" in (p["name"] or "").lower()
    assert isinstance(p["markets"], list) and len(p["markets"]) > 0
    assert "games_found" in p


def test_profile_nhl_mcdavid(s):
    r = s.get(f"{BASE_URL}/players/nhl/3895074", timeout=45)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["id"] == "3895074"
    assert isinstance(p["markets"], list)


# -------------------------------------------------- analyze
def test_analyze_curry_threes(s):
    body = {"league": "nba", "player_id": "3975", "stat_key": "threes",
            "line": 3, "side": "over", "odds": -120}
    r = s.post(f"{BASE_URL}/analyze", json=body, timeout=60)
    assert r.status_code == 200, r.text
    a = r.json()
    assert 0 < a["probability"] <= 100
    keys = {c["key"] for c in a["checks"]}
    assert {"projection", "last5", "last10", "season", "venue", "opponent", "injuries"}.issubset(keys)
    assert isinstance(a["game_log"], list)
    assert a["edge"] is not None  # odds supplied


def test_analyze_invalid_stat(s):
    body = {"league": "nba", "player_id": "3975", "stat_key": "garbage",
            "line": 1, "side": "over"}
    r = s.post(f"{BASE_URL}/analyze", json=body, timeout=60)
    assert r.status_code == 422


def test_analyze_invalid_side(s):
    body = {"league": "nba", "player_id": "3975", "stat_key": "threes",
            "line": 3, "side": "maybe"}
    r = s.post(f"{BASE_URL}/analyze", json=body, timeout=20)
    assert r.status_code == 422


# -------------------------------------------------- picks CRUD
@pytest.fixture(scope="module")
def created_pick_id(s):
    body = {
        "league": "nba", "player_id": "3975", "player_name": "TEST_Stephen Curry",
        "team_abbr": "GSW", "headshot": "", "stat_key": "threes",
        "stat_label": "3-Pointers Made", "line": 3, "side": "over",
        "probability": 55.5, "opponent_abbr": "LAL", "venue": "home",
        "game_date": "2026-12-20", "event_id": "TEST_EVENT_1", "odds": -115,
    }
    r = s.post(f"{BASE_URL}/picks", json=body, timeout=20)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["id"] and p["status"] == "upcoming"
    assert p["player_name"] == "TEST_Stephen Curry"
    yield p["id"]
    # cleanup
    s.delete(f"{BASE_URL}/picks/{p['id']}", timeout=20)


def test_list_picks_contains_created(s, created_pick_id):
    r = s.get(f"{BASE_URL}/picks", timeout=30)
    assert r.status_code == 200
    ids = [p["id"] for p in r.json()]
    assert created_pick_id in ids


def test_delete_invalid_id(s):
    r = s.delete(f"{BASE_URL}/picks/not-an-oid", timeout=20)
    assert r.status_code == 400


def test_delete_missing(s):
    r = s.delete(f"{BASE_URL}/picks/507f1f77bcf86cd799439011", timeout=20)
    assert r.status_code == 404
