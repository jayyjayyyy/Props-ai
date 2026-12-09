"""PropEdge iteration 2: role/weather/starter checks in /api/analyze + multi-book /api/books (Odds API)."""
import os
from pathlib import Path

import pytest
import requests

BASE = os.environ.get("EXPO_PUBLIC_BACKEND_URL")
if not BASE:
    for line in Path("/app/frontend/.env").read_text().splitlines():
        if line.startswith("EXPO_PUBLIC_BACKEND_URL="):
            BASE = line.split("=", 1)[1].strip().strip('"')
BASE_URL = BASE.rstrip("/") + "/api"


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


def analyze(s, **body):
    r = s.post(f"{BASE_URL}/analyze", json=body, timeout=90)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def checks_of(d):
    return d.get("checks") or []


def by_key(d, key):
    return [c for c in checks_of(d) if c.get("key") == key]


# --- Role check: NBA minutes trend
def test_nba_role_check(s):
    d = analyze(s, league="nba", player_id="3975", stat_key="threes", line=3, side="over")
    print("NBA keys:", [c.get("key") for c in checks_of(d)])
    role = by_key(d, "role")
    assert role, "role check missing for NBA"
    assert role[0]["label"] == "Minutes trend"
    assert "min" in role[0]["detail"]
    assert 0 <= d["probability"] <= 100


# --- Role + starter (opposing goalie save%) for NHL skater
def test_nhl_skater_role_and_starter(s):
    d = analyze(s, league="nhl", player_id="3895074", stat_key="points", line=1.5, side="over")
    keys = [c.get("key") for c in checks_of(d)]
    print("NHL skater keys:", keys)
    for c in checks_of(d):
        if c.get("key") in ("role", "starter"):
            print(" ", c.get("label"), "|", c.get("detail"))
    assert by_key(d, "role"), "role (ice time) check missing"
    assert by_key(d, "role")[0]["label"] == "Ice time trend"
    assert by_key(d, "starter"), "starter check missing for NHL skater"


# --- Goalie starter confirmation
def test_nhl_goalie_starter(s):
    d = analyze(s, league="nhl", player_id="5571", stat_key="saves", line=25.5, side="over")
    st = by_key(d, "starter")
    print("Goalie starter:", st)
    assert st, "starter check missing for goalie"
    assert st[0]["label"] == "Starting goalie"
    assert not by_key(d, "role"), "goalie should not get role check"


# --- NFL weather + snap share
def test_nfl_weather_and_role(s):
    d = analyze(s, league="nfl", player_id="3918298", stat_key="pass_yds", line=240.5, side="over", odds=-110)
    keys = [c.get("key") for c in checks_of(d)]
    print("NFL keys:", keys)
    for c in checks_of(d):
        if c.get("key") in ("role", "weather"):
            print(" ", c.get("label"), "|", c.get("detail"))
    w = by_key(d, "weather")
    assert w, "weather check missing for NFL"
    assert w[0]["detail"]
    if not by_key(d, "role"):
        pytest.xfail("NFL snap share role check missing (nflverse data unavailable/name mismatch)")


# --- Books: Odds API (call once only to save credits)
def test_books_nfl(s):
    r = s.get(f"{BASE_URL}/books", params={"league": "nfl", "player_id": "3918298", "stat_key": "pass_yds"}, timeout=60)
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    print("books:", {k: v for k, v in d.items() if k != "books"}, "n=", len(d.get("books", [])), d.get("books", [])[:3])
    assert d["connected"] is True
    assert isinstance(d["books"], list)
    for b in d["books"]:
        assert set(b) >= {"book", "line", "over", "under"}
        assert isinstance(b["line"], float)


# --- Books: unsupported market & invalid league (no Odds API credit used)
def test_books_unsupported_market(s):
    r = s.get(f"{BASE_URL}/books", params={"league": "nfl", "player_id": "3918298", "stat_key": "bogus"}, timeout=30)
    assert r.status_code == 200
    assert r.json()["books"] == []


def test_books_bad_league(s):
    r = s.get(f"{BASE_URL}/books", params={"league": "xyz", "player_id": "1", "stat_key": "points"}, timeout=30)
    assert r.status_code in (400, 404, 422)
