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
