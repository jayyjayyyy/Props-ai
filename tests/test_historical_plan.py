"""Historical odds plan limitation (Dec 16 screenshot): a 401 from the
historical endpoint while live odds work means the plan excludes
historical data. The app must say so in plain English (no raw URL),
remember it so it never retries/spends again, and fall back to the
earliest snapshot it saved itself. Live odds paths are untouched.

Pure tests: fake responses/settings, no network.
"""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
import core

KEY = "oddskey1234567890abcdef"


class _Resp:
    def __init__(self, status=401, payload=None):
        self.status_code = status
        self.headers = {"x-requests-remaining": "4000", "x-requests-last": "0"}
        self.text = ""
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(
                f"{self.status_code} Client Error for url: "
                f"https://api.the-odds-api.com/v4/historical/sports/x"
                f"?apiKey={KEY}", response=self)

    def json(self):
        return self._payload


def _setup(monkeypatch_sb=False):
    saved = {}
    orig = {k: getattr(core, k) for k in
            ("SB_ON", "odds_key", "save_setting", "setting", "clear_setting")}
    core.SB_ON = monkeypatch_sb
    core.odds_key = lambda: KEY
    core.save_setting = lambda n, v: saved.__setitem__(n, v)
    core.setting = lambda n: saved.get(n)
    core.clear_setting = lambda n: saved.pop(n, None)
    core._HIST_UNAVAILABLE.clear()
    core.hist_get.clear()
    return saved, orig


def _restore(orig):
    for k, v in orig.items():
        setattr(core, k, v)
    core._HIST_UNAVAILABLE.clear()
    core.hist_get.clear()


def test_401_is_plain_remembered_and_never_retried():
    saved, orig = _setup(monkeypatch_sb=True)
    calls = []
    orig_get = core.requests.get
    core.requests.get = lambda *a, **k: calls.append(1) or _Resp(401)
    try:
        try:
            core.hist_get("icehockey_nhl/events/x/odds", markets="h2h")
            raise AssertionError("should have raised")
        except core.HistoricalOddsUnavailable as e:
            msg = str(e)
            assert "isn't included in your Odds API plan" in msg
            assert "http" not in msg and KEY not in msg and "401" not in msg
            assert e.status == 401
        # remembered in settings, tied to this key
        rec = saved[core.HIST_UNAVAILABLE_SETTING]
        assert rec["unavailable"] and rec["status"] == 401
        assert KEY not in str(rec)
        assert core.historical_unavailable()
        # second attempt: no network call at all
        try:
            core.hist_get("icehockey_nhl/events/y/odds", markets="h2h")
            raise AssertionError("should have raised")
        except core.HistoricalOddsUnavailable:
            pass
        assert len(calls) == 1
    finally:
        core.requests.get = orig_get
        _restore(orig)


def test_key_change_or_expiry_allows_retry_and_success_clears():
    saved, orig = _setup(monkeypatch_sb=True)
    orig_get = core.requests.get
    try:
        old = {"unavailable": True, "status": 401,
               "key_fp": "different-key",
               "at": datetime.now(timezone.utc).isoformat()}
        saved[core.HIST_UNAVAILABLE_SETTING] = old
        assert core.historical_unavailable() is None  # key changed
        core.requests.get = lambda *a, **k: _Resp(
            200, {"data": {"bookmakers": []}, "timestamp": "2026-12-16T00:00:00Z"})
        data, _left, _last = core.hist_get("icehockey_nhl/events/x/odds")
        assert data["data"] == {"bookmakers": []}
        assert core.HIST_UNAVAILABLE_SETTING not in saved  # cleared
        # expired record for the current key also retries
        core._HIST_UNAVAILABLE.clear()
        saved[core.HIST_UNAVAILABLE_SETTING] = {
            "unavailable": True, "status": 403,
            "key_fp": core._hist_key_fingerprint(),
            "at": (datetime.now(timezone.utc)
                   - timedelta(days=core.HIST_UNAVAILABLE_DAYS + 1)).isoformat()}
        assert core.historical_unavailable() is None
    finally:
        core.requests.get = orig_get
        _restore(orig)


def test_other_errors_still_surface_sanitized():
    saved, orig = _setup()
    orig_get = core.requests.get
    core.requests.get = lambda *a, **k: _Resp(500)
    try:
        core.hist_get("icehockey_nhl/events/x/odds")
        raise AssertionError("should have raised")
    except requests.HTTPError as e:
        assert KEY not in str(e) and "500" in str(e)
    assert not saved and core.historical_unavailable() is None
    core.requests.get = orig_get
    _restore(orig)


def test_saved_opening_snapshot_fallback():
    saved, orig = _setup(monkeypatch_sb=True)
    orig_sb = core.sb
    seen = {}

    def fake_sb(method, table, params=None, **kw):
        seen.update(method=method, table=table, params=params)
        return [{"taken_at": "2026-12-16T14:05:00+00:00"}]

    core.sb = fake_sb
    try:
        out = core.saved_opening_snapshot("evt123")
        assert out == {"taken_at": "2026-12-16T14:05:00+00:00"}
        assert seen["table"] == "props_snapshots"
        assert seen["params"]["order"] == "taken_at.asc"
        assert seen["params"]["limit"] == "1"
        core.sb = lambda *a, **k: []
        assert core.saved_opening_snapshot("evt123") is None
    finally:
        core.sb = orig_sb
        _restore(orig)


def test_app_has_no_raw_historical_error():
    src = open(os.path.join(ROOT, "app.py")).read()
    assert "Historical odds error" not in src
    assert "HistoricalOddsUnavailable" in src
    assert "saved_opening_snapshot" in src
