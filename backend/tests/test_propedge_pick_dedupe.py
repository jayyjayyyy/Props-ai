# Pick dedupe (409 on identical save) + regression for picks list/delete and slate formatting fields
import os
import concurrent.futures as cf
import pytest
import requests

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL", os.environ.get("EXPO_BACKEND_URL", "")).rstrip("/")
TOKEN = "test_session_token_001"
H = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}

BASE_BODY = {
    "league": "nfl", "player_id": "TEST_dedupe_player", "player_name": "TEST_Dedupe Player",
    "team_abbr": "TST", "headshot": "", "stat_key": "passingYards", "stat_label": "Passing Yards",
    "line": 245.5, "side": "over", "probability": 61.2, "opponent_abbr": "OPP", "venue": "home",
    "game_date": "", "event_id": "TEST_evt_1", "odds": -110,
}


@pytest.fixture(scope="module")
def created():
    ids = []
    yield ids
    for pid in ids:
        requests.delete(f"{BASE_URL}/api/picks/{pid}", headers=H, timeout=30)


def _post(body):
    return requests.post(f"{BASE_URL}/api/picks", json=body, headers=H, timeout=60)


# Pick dedupe
class TestPickDedupe:
    def test_first_save_ok(self, created):
        r = _post(BASE_BODY)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["player_id"] == BASE_BODY["player_id"] and d["line"] == 245.5 and d["side"] == "over"
        assert d.get("id")
        created.append(d["id"])

    def test_duplicate_409(self, created):
        r = _post(BASE_BODY)
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == "You've already saved this pick"
        if r.status_code == 200:
            created.append(r.json()["id"])

    def test_duplicate_int_vs_float_line_409(self, created):
        r = _post({**BASE_BODY, "line": 245.50})
        if r.status_code == 200:
            created.append(r.json()["id"])
        assert r.status_code == 409

    def test_different_line_allowed(self, created):
        r = _post({**BASE_BODY, "line": 250.5})
        assert r.status_code == 200, r.text
        created.append(r.json()["id"])

    def test_different_side_allowed(self, created):
        r = _post({**BASE_BODY, "side": "under"})
        assert r.status_code == 200, r.text
        created.append(r.json()["id"])

    def test_different_event_allowed(self, created):
        r = _post({**BASE_BODY, "event_id": "TEST_evt_2"})
        assert r.status_code == 200, r.text
        created.append(r.json()["id"])

    def test_list_contains_single_copy(self, created):
        r = requests.get(f"{BASE_URL}/api/picks", headers=H, timeout=60)
        assert r.status_code == 200
        mine = [p for p in r.json() if p["player_id"] == "TEST_dedupe_player" and p["line"] == 245.5
                and p["side"] == "over" and p["event_id"] == "TEST_evt_1"]
        assert len(mine) == 1
        assert all("_id" not in p for p in r.json())

    def test_concurrent_double_tap_race(self, created):
        body = {**BASE_BODY, "line": 199.5, "event_id": "TEST_evt_race"}
        with cf.ThreadPoolExecutor(5) as ex:
            rs = list(ex.map(lambda _: _post(body), range(5)))
        codes = [r.status_code for r in rs]
        for r in rs:
            if r.status_code == 200:
                created.append(r.json()["id"])
        print("race status codes:", codes)
        assert codes.count(200) == 1, f"race created {codes.count(200)} duplicates: {codes}"

    def test_dedupe_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/picks", json=BASE_BODY, timeout=30)
        assert r.status_code == 401

    def test_delete_then_resave_allowed(self, created):
        pid = created.pop(0)
        r = requests.delete(f"{BASE_URL}/api/picks/{pid}", headers=H, timeout=30)
        assert r.status_code == 200
        r = _post(BASE_BODY)
        assert r.status_code == 200, r.text
        created.append(r.json()["id"])


# Slate fields used by edges formatting (no forced refresh)
class TestSlateFormatting:
    def test_nfl_slate_edges_and_implied(self):
        r = requests.get(f"{BASE_URL}/api/slate/nfl", headers=H, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        print("status", d.get("status"), "props", len(d.get("props", [])))
        if d.get("status") != "ready":
            pytest.skip(f"slate status {d.get('status')}")
        props = d["props"]
        neg = [p for p in props if p.get("edge") is not None and p["edge"] < 0]
        null_impl = [p for p in props if p.get("implied") is None]
        null_edge = [p for p in props if p.get("edge") is None]
        print(f"neg edges={len(neg)} null implied={len(null_impl)} null edge={len(null_edge)}")
        for p in props:
            assert isinstance(p["probability"], (int, float))
