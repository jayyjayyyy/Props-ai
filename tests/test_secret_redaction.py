"""Secret redaction: requests error strings embed the full URL, and the
Odds API key travels as ?apiKey=... -- an unhandled 401/connection error
used to show the live key in the app, logs, and the ntfy failure push.

Pure tests: fake responses/exceptions, no network.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import logutil
from logutil import redact

KEY = "oddskey1234567890abcdef"


def test_redact_odds_url_keeps_the_rest():
    msg = (f"401 Client Error: Unauthorized for url: "
           f"https://api.the-odds-api.com/v4/sports/basketball_nba/odds"
           f"?apiKey={KEY}&regions=us&markets=h2h")
    out = redact(msg)
    assert KEY not in out
    assert "apiKey=***" in out and "regions=us" in out and "401" in out


def test_redact_connection_error_url():
    msg = (f"HTTPSConnectionPool(host='api.the-odds-api.com', port=443): "
           f"Max retries exceeded with url: /v4/sports?apiKey={KEY} "
           f"(Caused by NewConnectionError)")
    assert KEY not in redact(msg)


def test_redact_other_credential_shapes():
    cases = [
        "Authorization: Bearer abc.def.ghi",
        "apikey: sb_secret_1234567890",
        '{"password": "hunter2", "pin": "1234"}',
        "https://user:p4ss@example.com/x?key=AIzaSy12345678901234567890123456789012",
        "token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signaturepart",
        "access_token=xyz123&other=1",
    ]
    for c in cases:
        out = redact(c)
        for secret in ("abc.def.ghi", "sb_secret_1234567890", "hunter2",
                       "1234", "p4ss", "AIzaSy", "eyJhbGci", "xyz123"):
            assert secret not in out, (c, out)


def test_redact_leaves_ordinary_text_alone():
    for msg in ["Supabase GET props_picks HTTP 403",
                "key=eq.odds_api_key&select=value",
                "credits left: 412, token count 3",
                "401 Client Error for url: https://site.api.espn.com/x?dates=20261216",
                ""]:
        assert redact(msg) == msg, msg
    assert redact(None) == ""
    assert redact(42) == "42"


def test_log_fail_stores_redacted_error():
    logutil.FAILURES.clear()
    logutil.log_fail("core.get", RuntimeError(f"boom ?apiKey={KEY}"))
    assert logutil.FAILURES and KEY not in logutil.FAILURES[-1]["error"]
    logutil.FAILURES.clear()


def test_core_get_sanitizes_but_keeps_status():
    import requests
    import core

    class Resp:
        status_code = 401
        headers = {}
        url = f"https://api.the-odds-api.com/v4/sports?apiKey={KEY}"

        def raise_for_status(self):
            raise requests.HTTPError(
                f"401 Client Error for url: {self.url}", response=self)

    orig = core.requests.get
    core.requests.get = lambda *a, **k: Resp()
    try:
        core.get("https://api.the-odds-api.com/v4/sports", apiKey=KEY)
        raise AssertionError("should have raised")
    except requests.HTTPError as e:
        assert KEY not in str(e) and "401" in str(e)
        assert e.response.status_code == 401  # callers check this
    finally:
        core.requests.get = orig


def test_core_get_connection_error_sanitized():
    import requests
    import core

    def boom(*a, **k):
        raise requests.ConnectionError(
            f"Max retries exceeded with url: /v4/sports?apiKey={KEY}")

    orig = core.requests.get
    core.requests.get = boom
    try:
        core.get("https://api.the-odds-api.com/v4/sports", apiKey=KEY)
        raise AssertionError("should have raised")
    except requests.ConnectionError as e:
        assert KEY not in str(e)
    finally:
        core.requests.get = orig


def test_check_odds_key_message_redacted():
    import core

    def boom(*a, **k):
        raise RuntimeError(f"down: ?apiKey={KEY}")

    orig = core.requests.get
    core.requests.get = boom
    try:
        ok, _l, _u, msg = core.check_odds_key(KEY)
        assert not ok and KEY not in msg
    finally:
        core.requests.get = orig


def test_notify_redacts_push_body():
    import core
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

    orig_post, orig_topic = core.requests.post, core.NTFY_TOPIC
    core.requests.post = lambda url, timeout=None, json=None: (
        sent.update(json or {}), Resp())[1]
    core.NTFY_TOPIC = "test-topic"
    try:
        assert core.notify("fail", f"nba main lines: ?apiKey={KEY}") is True
        assert KEY not in sent["message"] and sent["topic"] == "test-topic"
    finally:
        core.requests.post, core.NTFY_TOPIC = orig_post, orig_topic


def test_no_unredacted_exception_sinks_in_app_or_core():
    """Dec 20 audit: a few error messages printed the raw exception, bypassing
    redact(). Safe only because the raiser pre-scrubbed -- pin them all."""
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parent.parent
    bad = []
    for name in ("app.py", "core.py"):
        src = (root / name).read_text()
        for m in re.finditer(r'\{(?:e|exc)\}', src):
            bad.append(f"{name}:{src[:m.start()].count(chr(10)) + 1}")
        if "KALSHI_WARNINGS = [str(exc)]" in src:
            bad.append(f"{name}:KALSHI_WARNINGS")
    assert not bad, f"unredacted exception sinks: {bad}"
