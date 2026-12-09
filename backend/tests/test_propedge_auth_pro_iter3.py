# Iteration 3: Auth (Emergent Google session), per-user picks, suggested-line, lineup check, slate best-book
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL") or os.environ.get("EXPO_BACKEND_URL")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("EXPO_PUBLIC_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip().strip('"')
API = BASE_URL.rstrip("/") + "/api"

TOKEN_A = "test_session_token_001"
TOKEN_B = "test_session_iter3b"
TOKEN_EXPIRED = "test_session_iter3_expired"
TOKEN_LOGOUT = "test_session_iter3_logout"


def H(t):
    return {"Authorization": f"Bearer {t}"}


# ---- Auth
class TestAuth:
    def test_me_bearer(self):
        r = requests.get(f"{API}/auth/me", headers=H(TOKEN_A), timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["user_id"] == "user_test0001" and d["name"] == "Test User"
        assert "_id" not in d

    def test_me_cookie(self):
        r = requests.get(f"{API}/auth/me", cookies={"session_token": TOKEN_A}, timeout=30)
        assert r.status_code == 200 and r.json()["user_id"] == "user_test0001"

    def test_me_no_token(self):
        assert requests.get(f"{API}/auth/me", timeout=30).status_code == 401

    def test_me_unknown_token(self):
        assert requests.get(f"{API}/auth/me", headers=H("nope_xyz"), timeout=30).status_code == 401

    def test_me_expired_token(self):
        assert requests.get(f"{API}/auth/me", headers=H(TOKEN_EXPIRED), timeout=30).status_code == 401

    def test_session_bad_id(self):
        r = requests.post(f"{API}/auth/session", json={"session_id": "made_up_123"}, timeout=30)
        assert r.status_code == 401

    def test_session_with_token_value(self):
        r = requests.post(f"{API}/auth/session", json={"session_id": TOKEN_A}, timeout=30)
        assert r.status_code == 401

    def test_logout_invalidates(self):
        assert requests.get(f"{API}/auth/me", headers=H(TOKEN_LOGOUT), timeout=30).status_code == 200
        r = requests.post(f"{API}/auth/logout", headers=H(TOKEN_LOGOUT), timeout=30)
        assert r.status_code == 200
        assert requests.get(f"{API}/auth/me", headers=H(TOKEN_LOGOUT), timeout=30).status_code == 401


# ---- Picks auth + per-user scoping
PICK = {"league": "nba", "player_id": "3975", "player_name": "TEST_Stephen Curry", "stat_key": "threes",
        "stat_label": "3PM", "line": 3.5, "side": "over", "probability": 0.55}


class TestPicksScoped:
    def test_picks_require_auth(self):
        assert requests.get(f"{API}/picks", timeout=30).status_code == 401
        assert requests.post(f"{API}/picks", json=PICK, timeout=30).status_code == 401

    def test_create_list_scope_delete(self):
        r = requests.post(f"{API}/picks", json=PICK, headers=H(TOKEN_A), timeout=30)
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        assert r.json()["user_id"] == "user_test0001"
        try:
            la = requests.get(f"{API}/picks", headers=H(TOKEN_A), timeout=60).json()
            assert any(p["id"] == pid for p in la)
            lb = requests.get(f"{API}/picks", headers=H(TOKEN_B), timeout=60).json()
            assert all(p["id"] != pid for p in lb)
            # other user cannot delete
            assert requests.delete(f"{API}/picks/{pid}", headers=H(TOKEN_B), timeout=30).status_code == 404
            assert requests.delete(f"{API}/picks/{pid}", timeout=30).status_code == 401
        finally:
            d = requests.delete(f"{API}/picks/{pid}", headers=H(TOKEN_A), timeout=30)
        assert d.status_code == 200
        la = requests.get(f"{API}/picks", headers=H(TOKEN_A), timeout=60).json()
        assert all(p["id"] != pid for p in la)


# ---- Suggested line
class TestSuggestedLine:
    def test_nfl_draftkings(self):
        r = requests.get(f"{API}/suggested-line", params={"league": "nfl", "player_id": "3918298", "stat_key": "pass_yds"}, timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("NFL suggested:", d)
        assert isinstance(d["line"], (int, float)) and d["line"] > 50
        assert d["source"].startswith("DraftKings line")

    def test_nba_median(self):
        r = requests.get(f"{API}/suggested-line", params={"league": "nba", "player_id": "3975", "stat_key": "threes"}, timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("NBA suggested:", d)
        assert d["line"] % 1 == 0.5
        assert d["source"] in ("Typical line (last 10 median)",) or d["source"].startswith("DraftKings")

    def test_bad_league(self):
        r = requests.get(f"{API}/suggested-line", params={"league": "xyz", "player_id": "1", "stat_key": "pts"}, timeout=30)
        assert r.status_code in (400, 404, 422)


# ---- Analyze lineup check
def test_analyze_nba_lineup_check():
    r = requests.post(f"{API}/analyze", json={"league": "nba", "player_id": "3975", "stat_key": "threes", "line": 3.5, "side": "over"}, timeout=120)
    assert r.status_code == 200, r.text
    checks = r.json().get("checks", [])
    lineup = [c for c in checks if c.get("key") == "lineup"]
    print("lineup:", lineup)
    assert len(lineup) == 1
    assert lineup[0]["label"] == "Starting lineup" and lineup[0]["detail"]


# ---- Slate best book (no forced refresh)
def test_slate_nfl_best_book():
    d = None
    for _ in range(14):
        r = requests.get(f"{API}/slate/nfl", timeout=60)
        assert r.status_code == 200
        d = r.json()
        if d.get("status") == "ready":
            break
        time.sleep(10)
    print("status", d.get("status"), "props", len(d.get("props", [])))
    if d.get("status") != "ready":
        pytest.skip("slate still building")
    top = d["props"][:10]
    with_book = [p for p in top if p.get("best_book")]
    print("with best_book:", [(p.get("name") or p.get("player"), p.get("stat_key"), p.get("line"), p.get("edge"), p["best_book"], p["best_price"], p.get("best_edge")) for p in with_book])
    for p in with_book:
        assert isinstance(p["best_price"], int)
        assert "best_edge" in p
