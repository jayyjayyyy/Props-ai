"""Batch 3: PWA client filtering, shared live snapshots, offline cache, read-only Kalshi sync."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

import api.data as api_data
import kalshi_portfolio as kp
import live_pbp
from api.server import app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
client = TestClient(app)


def _rsa_pem():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    return key, pem


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class _AuthSession:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {})})
        path = url.split(".com", 1)[-1]
        payload = self.routes.get(path) or self.routes.get(url)
        if payload is None:
            for key, value in self.routes.items():
                if path.endswith(key) or key in path:
                    payload = value
                    break
        if payload is None:
            raise RuntimeError("offline " + path)
        if callable(payload):
            payload = payload(path, params, headers)
        return payload if isinstance(payload, _Resp) else _Resp(payload)


def test_unconfigured_sync_returns_setup_hint_without_keys():
    old = {k: os.environ.pop(k, None) for k in (
        "KALSHI_API_KEY_ID", "KALSHI_PRIVATE_KEY_PEM", "KALSHI_PRIVATE_KEY_PATH")}
    try:
        status = kp.setup_status()
        assert status["configured"] is False
        assert "KALSHI_API_KEY_ID" in status["hint"]
        assert "KALSHI_PRIVATE_KEY_PEM" in status["hint"]
        result = kp.sync()
        assert result["ok"] is False
        assert result["configured"] is False
        assert "read-only" in result["hint"].lower() or "KALSHI_API_KEY_ID" in result["hint"]
        blob = json.dumps(result)
        assert "BEGIN" not in blob
        assert "PRIVATE KEY" not in blob
    finally:
        for k, v in old.items():
            if v is not None:
                os.environ[k] = v


def test_rsa_pss_signing_uses_path_without_query_and_never_posts():
    key, pem = _rsa_pem()
    ts = "1700000000000"
    path = "/trade-api/v2/portfolio/fills"
    sig = kp.sign_request(pem, ts, "GET", path + "?limit=5")
    key.public_key().verify(
        base64.b64decode(sig),
        f"{ts}GET{path}".encode("utf-8"),
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
        hashes.SHA256(),
    )
    headers = kp.auth_headers("GET", path + "?cursor=abc", key_id="kid-test", pem=pem, now_ms=int(ts))
    assert headers["KALSHI-ACCESS-KEY"] == "kid-test"
    assert headers["KALSHI-ACCESS-TIMESTAMP"] == ts
    assert headers["KALSHI-ACCESS-SIGNATURE"]
    src = open(os.path.join(ROOT, "kalshi_portfolio.py"), encoding="utf-8").read()
    assert "/portfolio/orders" not in src
    assert "place_order" not in src
    assert 'session.post' not in src
    assert ".post(" not in src
    client_ro = kp.ReadOnlyKalshi(session=_AuthSession({}), key_id="kid-test", pem=pem)
    try:
        client_ro.get("/portfolio/orders")
        raise AssertionError("orders path must be refused")
    except RuntimeError as exc:
        assert "read-only" in str(exc)


def test_sync_dedupes_fills_and_records_maker_taker_fees():
    key, pem = _rsa_pem()
    fill = {
        "fill_id": "fill-1",
        "order_id": "ord-1",
        "ticker": "KXNBAPTS-26DEC28BOSNYK-TEST-25",
        "outcome_side": "yes",
        "action": "buy",
        "count_fp": "4.00",
        "yes_price_dollars": "0.5400",
        "no_price_dollars": "0.4600",
        "is_taker": False,
        "fee_cost": "0.0100",
        "created_time": "2026-12-28T23:00:00Z",
    }
    session = _AuthSession({
        "/trade-api/v2/portfolio/fills": {"fills": [fill, dict(fill)], "cursor": ""},
        "/trade-api/v2/portfolio/positions": {
            "market_positions": [{
                "ticker": fill["ticker"],
                "position_fp": "4.00",
                "market_exposure_dollars": "2.16",
                "fees_paid_dollars": "0.01",
            }],
            "cursor": "",
        },
        "/trade-api/v2/portfolio/settlements": {"settlements": [], "cursor": ""},
    })
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        first = kp.sync(client=kp.ReadOnlyKalshi(session=session, key_id="kid", pem=pem),
                        store=path, persist=False)
        assert first["ok"] is True
        assert len(first["fills"]) == 1
        bet = first["bets"][0]
        assert bet["fill_cents"] == 54
        assert bet["fill_fee"] == 0.01
        assert bet["is_taker"] is False
        assert bet["kalshi_fill_id"] == "fill-1"
        second = kp.sync(client=kp.ReadOnlyKalshi(session=session, key_id="kid", pem=pem),
                         store=path, persist=False)
        assert second["added"] == 0
        assert len(second["fills"]) == 1
        headers = session.calls[0]["headers"]
        assert "KALSHI-ACCESS-SIGNATURE" in headers
        assert all("/portfolio/orders" not in c["url"] for c in session.calls)
        stored = json.dumps(kp.load_store(path))
        assert pem not in stored
        assert "PRIVATE KEY" not in stored
    finally:
        os.remove(path)


def test_true_fill_clv_uses_candlesticks_when_snapshot_missing():
    bet = {"kalshi_ticker": "KXNBAGAME-TEST", "kalshi_fill_id": "f2",
           "fill_cents": 48, "side": "YES"}
    close, source = kp.close_from_snapshots_or_candles(bet, snapshots=[])
    assert close is None and source is None
    candles = [{"yes_ask": {"close": "0.57"}}]
    close, source = kp.close_from_snapshots_or_candles(bet, candles=candles)
    assert source == "candlestick"
    assert close == 57
    assert kp.true_fill_clv(48, 57) == 9
    key, pem = _rsa_pem()
    session = _AuthSession({
        "/candlesticks": {"candlesticks": [{"yes_ask": {"close_dollars": "0.61"}}]},
    })
    report = kp.clv_for_bets(
        [bet], snapshots=[],
        client=kp.ReadOnlyKalshi(session=session, key_id="kid", pem=pem),
        commence_by_ticker={"KXNBAGAME-TEST": "2026-12-28T23:00:00Z"},
    )
    assert report["n"] == 1
    assert report["rows"][0]["close_source"] == "candlestick"
    assert report["rows"][0]["clv_cents"] == 13


def test_sell_or_hold_compares_bid_minus_fee_to_fair():
    hold = kp.sell_or_hold(0.40, 0.55, in_game=False)
    assert hold["action"] == "HOLD"
    assert hold["advisory"] is True
    assert hold["experimental"] is False
    sell = kp.sell_or_hold(0.70, 0.50, in_game=True)
    assert sell["action"] == "SELL"
    assert sell["experimental"] is True
    assert "experimental" in sell["label"].lower()
    advised = kp.advise_positions(
        [{"ticker": "T1", "position_fp": "3", "market_exposure_dollars": "1.2"}],
        quotes=[{"ticker": "T1", "yes_bid": 0.62, "no_bid": 0.35}],
        board_rows=[{"kalshi": {"ticker": "T1"}, "prob": 0.50}],
    )
    assert advised and advised[0]["advice"]["action"] in ("SELL", "HOLD")


def test_live_snapshot_is_shared_and_kalshi_quotes_cached():
    api_data._LIVE_SNAP.clear()
    live_pbp._KALSHI_QUOTE_CACHE.clear()
    calls = {"n": 0}
    orig = api_data._build_live_snapshot

    def wrapped(sport="NBA", demo=False):
        calls["n"] += 1
        return orig(sport=sport, demo=True)

    api_data._build_live_snapshot = wrapped
    try:
        a = api_data.live_payload("NBA", slip_names=["Jayson Tatum"], demo=True)
        b = api_data.live_payload("NBA", slip_names=["Jayson Tatum"], demo=True)
        assert calls["n"] == 1
        assert a["games"] and b["games"]
        assert a["games"][0]["plays"][0]["on_slip"] is True
        board = client.get("/api/board", params={"sport": "NBA"})
        assert board.status_code == 200
        body = board.json()
        assert body["compact"] is True
        assert body["n"] >= 1
        live = client.get("/api/live", params={"sport": "NBA", "demo": True})
        assert live.status_code == 200
        assert live.json()["sample"] is True
    finally:
        api_data._build_live_snapshot = orig
        api_data._LIVE_SNAP.clear()


def test_pwa_js_filters_locally_and_sw_writes_board_cache():
    js = open(os.path.join(ROOT, "pwa", "app.js"), encoding="utf-8").read()
    sw = open(os.path.join(ROOT, "pwa", "sw.js"), encoding="utf-8").read()
    html = open(os.path.join(ROOT, "pwa", "index.html"), encoding="utf-8").read()
    assert "/api/board?" in js
    assert "function filterExplore" in js
    assert "Show more" in js or "explore-more" in js
    assert "visibilitychange" in js
    assert "document.hidden" in js
    assert 'addEventListener("input", loadExplore)' not in js
    assert "better-bets-pwa-v2" in sw
    assert "X-Saved-At" in sw
    assert "putBoard" in sw
    assert "Offline — showing saved board from" in js
    assert "offline-banner" in html
    node = subprocess.run(["node", "--check", os.path.join(ROOT, "pwa", "app.js")],
                          capture_output=True, text=True)
    assert node.returncode == 0, node.stderr
    node_sw = subprocess.run(["node", "--check", os.path.join(ROOT, "pwa", "sw.js")],
                             capture_output=True, text=True)
    assert node_sw.returncode == 0, node_sw.stderr


def test_kalshi_sync_saves_each_fill_once_with_its_result():
    import core
    db, down = [], [False]

    def sb(method, table, params=None, json=None, prefer=None):
        if down[0]:
            raise RuntimeError("timeout")
        if method == "GET":
            start = int(params.get("offset") or 0)
            return [dict(r) for r in db[start:start + min(1000, int(params["limit"]))]]
        if method == "PATCH":
            for r in db:
                if "eq." + r["pick_key"] == params["pick_key"]:
                    r.update(json)
            return None
        db.extend({**r, "id": len(db) + 1} for r in json)

    bets = [{"pick_key": f"kalshi|f{i}", "kalshi_fill_id": f"f{i}", "stake": 5} for i in range(1200)]
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = sb, True
    try:
        assert kp.persist_bets_to_supabase(bets) == 1200
        assert kp.persist_bets_to_supabase(bets) == 0 and len(db) == 1200   # past the 1000-row page
        down[0] = True
        assert kp.persist_bets_to_supabase(bets) == 0
        down[0] = False
        assert len(db) == 1200                                              # a failed read adds nothing
        bets[3].update(result="win", graded_at="2026-12-30T00:00:00+00:00")
        kp.persist_bets_to_supabase(bets)
        assert db[3]["result"] == "win" and db[3]["graded_at"] and not db[4].get("result")
    finally:
        core.sb, core.SB_ON = old


def test_android_offline_snapshot_keeps_bridges():
    java = open(os.path.join(ROOT, "android", "app", "src", "main", "java", "com", "jayy",
                             "propsai", "MainActivity.java"), encoding="utf-8").read()
    assert "saveSnapshot" in java
    assert "showOfflineBoard" in java
    assert "Retry" in java
    assert "betterbets://retry" in java
    assert "public void underdog(String text)" in java
    assert "public void kalshi(String text, String url)" in java
    assert "showMenu(" in java
    # Source-level Java check: braces balance and the class still compiles as text.
    assert java.count("{") == java.count("}")
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if sdk and os.path.isdir(sdk):
        jars = []
        for dirpath, _, files in os.walk(sdk):
            for name in files:
                if name == "android.jar":
                    jars.append(os.path.join(dirpath, name))
        if jars:
            out = tempfile.mkdtemp()
            compiled = subprocess.run(
                ["javac", "-classpath", jars[-1], "-d", out,
                 os.path.join(ROOT, "android", "app", "src", "main", "java", "com",
                              "jayy", "propsai", "MainActivity.java")],
                capture_output=True, text=True)
            assert compiled.returncode == 0, compiled.stderr


def test_secrets_are_not_hardcoded_in_batch3_sources():
    paths = [
        "kalshi_portfolio.py", "pwa/app.js", "pwa/sw.js", "api/data.py",
        "android/app/src/main/java/com/jayy/propsai/MainActivity.java",
    ]
    for rel in paths:
        text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        assert "BEGIN RSA PRIVATE KEY" not in text
        assert "BEGIN PRIVATE KEY" not in text
        assert "APP_PIN" not in text
