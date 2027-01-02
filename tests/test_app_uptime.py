import os
import sys
from unittest.mock import Mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import app_uptime


class _Response:
    def __init__(self, body=b"ok", status=200):
        self.body, self.status = body, status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _n=-1):
        return self.body

    def getcode(self):
        return self.status


def test_health_check_calls_streamlit_health_endpoint():
    seen = []
    def opener(req, timeout):
        seen.append((req.full_url, timeout))
        return _Response()
    got = app_uptime.health_check("https://example.test/", opener=opener)
    assert got == {"url": "https://example.test/_stcore/health",
                   "status": 200, "body": "ok"}
    assert seen == [("https://example.test/_stcore/health", 15)]


def test_health_check_rejects_non_ok_body():
    try:
        app_uptime.health_check("https://example.test",
                                opener=lambda *_a, **_k: _Response(b"maintenance"))
    except RuntimeError as exc:
        assert "maintenance" in str(exc)
    else:
        raise AssertionError("non-ok health response was accepted")


def test_health_check_rejects_non_200_status():
    try:
        app_uptime.health_check("https://example.test",
                                opener=lambda *_a, **_k: _Response(b"ok", 503))
    except RuntimeError as exc:
        assert "503" in str(exc)
    else:
        raise AssertionError("non-200 health response was accepted")



class _JsonResponse(_Response):
    def __init__(self, payload, status=200):
        super().__init__(__import__("json").dumps(payload).encode(), status)


def test_sync_issue_updates_existing_outage_without_duplicates():
    calls = []
    def opener(req, timeout):
        calls.append((req.method, req.full_url, req.data))
        if req.method == "GET":
            return _JsonResponse([
                {"number": 390, "title": app_uptime.ISSUE_TITLE},
                {"number": 391, "title": app_uptime.ISSUE_TITLE,
                 "pull_request": {"url": "https://api.github.com/pulls/391"}},
            ])
        return _JsonResponse({"state": "open"})
    result = app_uptime.sync_issue("owner/repo", "token", "https://app.test",
                                  failure="timed out", opener=opener)
    assert result == "updated"
    assert [c[0] for c in calls] == ["GET", "PATCH"]
    assert calls[1][1].endswith("/issues/390")


def test_sync_issue_closes_existing_outage_after_recovery():
    calls = []
    def opener(req, timeout):
        calls.append((req.method, req.full_url))
        if req.method == "GET":
            return _JsonResponse([{"number": 390, "title": app_uptime.ISSUE_TITLE}])
        return _JsonResponse({"state": "closed"})
    result = app_uptime.sync_issue("owner/repo", "token", "https://app.test",
                                  opener=opener)
    assert result == "closed"
    assert calls == [
        ("GET", "https://api.github.com/repos/owner/repo/issues?state=open&per_page=100"),
        ("PATCH", "https://api.github.com/repos/owner/repo/issues/390"),
    ]


def test_sync_issue_creates_only_when_no_outage_issue_exists():
    calls = []
    def opener(req, timeout):
        calls.append(req.method)
        return _JsonResponse([] if req.method == "GET" else {"number": 392})
    result = app_uptime.sync_issue("owner/repo", "token", "https://app.test",
                                  failure="HTTP 503", opener=opener)
    assert result == "created"
    assert calls == ["GET", "POST"]
