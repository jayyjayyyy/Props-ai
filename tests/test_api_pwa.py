"""FastAPI routes and PWA shell files."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402
from api.server import app  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
client = TestClient(app)


def test_real_data_needs_the_passcode():
    import api.data as api_data
    import ui_auth
    old = (api_data.supabase_on, api_data.demo_forced, api_data.tracker_payload, ui_auth._base_secret, dict(os.environ))
    api_data.supabase_on, api_data.demo_forced = (lambda: True), (lambda: False)
    api_data.tracker_payload = lambda: {"bets": ["mine"]}
    ui_auth._base_secret = lambda create=True: "k"
    os.environ.pop("APP_PIN_HASH", None)
    os.environ.pop("APP_LOCK", None)
    os.environ["APP_PIN"] = "river42"
    ui_auth._FAILS.clear()
    try:
        c = TestClient(app)
        assert c.get("/api/tracker").status_code == 401 and c.get("/openapi.json").status_code == 401
        assert "Passcode" in c.get("/").text and c.get("/sw.js").status_code == 200
        assert c.post("/login", content="code=nope").status_code == 401
        assert c.get("/api/tracker").status_code == 401
        assert c.post("/login", content="code=river42", follow_redirects=False).status_code == 303
        assert c.get("/api/tracker").json() == {"bets": ["mine"]}
        stranger = TestClient(app)
        for _ in range(5):
            stranger.post("/login", content="code=x")
        assert stranger.post("/login", content="code=river42").status_code == 429
        os.environ.pop("APP_PIN")
        assert TestClient(app).get("/api/tracker").status_code == 401   # no passcode set: closed, not open
        os.environ["APP_LOCK"] = "off"
        assert TestClient(app).get("/api/tracker").status_code == 200
    finally:
        (api_data.supabase_on, api_data.demo_forced, api_data.tracker_payload, ui_auth._base_secret) = old[:4]
        os.environ.clear()
        os.environ.update(old[4])
        ui_auth._FAILS.clear()


def test_health_and_explore_demo_fallback():
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["ok"] is True
    explore = client.get("/api/explore", params={"sort": "bet_score", "sport": "All"})
    assert explore.status_code == 200
    data = explore.json()
    assert data["n"] >= 1
    assert data["rows"][0]["player"]
    filtered = client.get("/api/explore", params={"q": "tatum", "sport": "NBA"})
    assert filtered.status_code == 200
    names = [r["player"].lower() for r in filtered.json()["rows"]]
    assert names and all("tatum" in n for n in names)
    gaps = client.get("/api/explore", params={"discrepancy": True, "sport": "NBA"})
    assert gaps.status_code == 200
    assert gaps.json()["n"] >= 1
    assert all(r["discrepancy"] for r in gaps.json()["rows"])


def test_live_demo_tracker_parlay_snapshots_and_tools():
    live = client.get("/api/live", params={"sport": "NBA", "demo": True, "slip": "Jayson Tatum"})
    assert live.status_code == 200
    payload = live.json()
    assert payload["sample"] is True
    plays = payload["games"][0]["plays"]
    assert plays and plays[0]["on_slip"] is True
    tracker = client.get("/api/tracker")
    assert tracker.status_code == 200
    assert "by_book" in tracker.json()["diagnostics"]
    parlay = client.get("/api/parlay", params={"n": 3, "mode": "Standard", "stake": 10})
    assert parlay.status_code == 200
    assert len(parlay.json()["legs"]) == 3
    snaps = client.get("/api/snapshots")
    assert snaps.status_code == 200
    assert snaps.json()["series"]
    bonus = client.post("/api/tools/bonus", json={
        "bonus_amount": 50, "bonus_odds": 150, "hedge_odds": -140})
    assert bonus.status_code == 200
    assert bonus.json()["best"]["conversion_pct"] > 0
    boost = client.post("/api/tools/boost", json={
        "fair_prob": 55, "base_odds": -110, "boost_pct": 50, "bankroll": 500})
    assert boost.status_code == 200
    assert boost.json()["boosted_odds"]
    novig = client.post("/api/tools/novig", json={"price_a": -120, "price_b": 100})
    assert novig.status_code == 200
    assert novig.json()["odds_a"]


def test_pwa_shell_files_and_index():
    index = client.get("/")
    assert index.status_code == 200
    assert "Better Bets" in index.text
    man = client.get("/manifest.json")
    assert man.status_code == 200
    assert man.json()["display"] == "standalone"
    sw = client.get("/sw.js")
    assert sw.status_code == 200
    for name in ("pwa/index.html", "pwa/styles.css", "pwa/app.js", "pwa/manifest.json", "pwa/sw.js"):
        assert os.path.isfile(os.path.join(ROOT, name)), name
    html = open(os.path.join(ROOT, "pwa/index.html"), encoding="utf-8").read()
    for tab in ("Explore", "Live", "Slip", "Tracker", "Tools"):
        assert tab in html
