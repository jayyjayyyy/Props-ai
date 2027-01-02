"""Remember-me persistence: token decisions + the storage component wiring.

The bug: the cookie was set from components.html, whose sandboxed srcdoc
iframe has an opaque origin, so it never landed on the app's origin and
the passcode was asked every visit. Storage now goes through the declared
remember_component (same-origin), which persists in localStorage/cookie
and returns the token to Python.
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.modules.setdefault("core", types.SimpleNamespace(
    secret=lambda *a, **k: "", SB_ON=False,
    setting=lambda *a, **k: "", save_setting_if_absent=lambda *a, **k: "",
    clear_setting=lambda *a, **k: None, log_fail=lambda *a, **k: None))
import ui_auth  # noqa: E402


def test_token_decision_unlock_clear_keep():
    key = b"k" * 32
    now = int(time.time())
    good = ui_auth.make_token(key, now)
    assert ui_auth.token_decision(good, key, now + 60) == "unlock"
    # Expired or wrong-key tokens are wiped off the device.
    assert ui_auth.token_decision(good, key, now + 91 * 86400) == "clear"
    assert ui_auth.token_decision(good, b"other" * 8, now) == "clear"
    assert ui_auth.token_decision("junk", key, now) == "clear"
    # No token, or the signing key could not be read (transient settings
    # failure): keep whatever is stored, never wipe on a guess.
    assert ui_auth.token_decision("", key, now) == "keep"
    assert ui_auth.token_decision(good, None, now) == "keep"


def test_component_files_and_protocol():
    html_path = os.path.join(ROOT, "remember_component", "index.html")
    assert os.path.isfile(html_path), "component frontend must ship in repo"
    html = open(html_path).read()
    for needle in ("streamlit:componentReady", "streamlit:setComponentValue",
                   "streamlit:render", "localStorage", "document.cookie",
                   "op_done"):
        assert needle in html, needle
    src = open(os.path.join(ROOT, "ui_auth.py")).read()
    # v2 inline component is the live path (the v1 declare_component
    # path raised on Streamlit Cloud and bannered "remember
    # component"); v1 stays only as a fallback for old Streamlit.
    assert "components.v2.component" in src
    assert "setStateValue" in src
    assert "declare_component" in src
    # Component trouble is not a data failure: it must not trip the
    # "Data stale or failed" banner, and success clears old entries.
    assert 'log_fail("remember_component", exc, optional=True)' in src
    assert 'clear("remember_component", "remember")' in src
    # The broken path must not come back.
    assert "components.html(" not in src
    assert "_write_cookie" not in src


def test_component_failure_never_banners_and_success_clears():
    calls = []
    ui_auth.core = types.SimpleNamespace(
        log_fail=lambda where, exc, **k: calls.append(("fail", where, k)),
        clear_where=lambda *labels: calls.append(("clear", labels)))
    state = {"_remember_op": {"id": 3, "op": "set", "token": "tok"}}
    ui_auth.st = types.SimpleNamespace(session_state=state)
    orig = ui_auth._render_remember
    try:
        def boom(args):
            raise RuntimeError("component unavailable")
        ui_auth._render_remember = boom
        assert ui_auth._device_token() == ("", True)
        # Logged optional (excluded from the data banner), op kept for
        # retry, and the user gets the could-not-save warning.
        assert calls == [("fail", "remember_component", {"optional": True})]
        assert state["_remember_op"]["id"] == 3
        assert state["_remember_failed"] is True
        ui_auth._render_remember = lambda args: {"token": "tok", "op_done": 3}
        assert ui_auth._device_token() == ("tok", True)
        assert ("clear", ("remember_component", "remember")) in calls
        assert "_remember_op" not in state  # acked store dropped
    finally:
        ui_auth._render_remember = orig


def test_queue_op_acks_and_resends_until_acked():
    state = {}
    ui_auth.st = types.SimpleNamespace(session_state=state)
    ui_auth._queue_op("set", "tok1")
    first = dict(state["_remember_op"])
    assert first["op"] == "set" and first["token"] == "tok1"
    ui_auth._queue_op("clear")
    second = state["_remember_op"]
    assert second["id"] > first["id"] and second["op"] == "clear"


if __name__ == "__main__":
    test_token_decision_unlock_clear_keep()
    test_component_files_and_protocol()
    test_queue_op_acks_and_resends_until_acked()
    test_component_failure_never_banners_and_success_clears()
    print("remember login ok")


def test_salted_pbkdf2_passcode_hash_and_legacy_compatibility():
    import hashlib

    code = "BetterBets-2027!"
    encoded = ui_auth.make_pin_hash(code, iterations=10_000,
                                    salt="00112233445566778899aabbccddeeff")
    parts = encoded.split("$")
    assert parts[:3] == ["pbkdf2_sha256", "10000",
                         "00112233445566778899aabbccddeeff"]
    expected = hashlib.pbkdf2_hmac(
        "sha256", code.lower().encode(),
        bytes.fromhex(parts[2]), 10_000).hex()
    assert parts[3] == expected
    old_env = {k: os.environ.pop(k, None) for k in ("APP_PIN", "APP_PIN_HASH")}
    try:
        os.environ["APP_PIN_HASH"] = encoded
        assert ui_auth.pin_ok(code)
        assert ui_auth.pin_ok(code.upper())
        assert not ui_auth.pin_ok("wrong")
        assert ui_auth._configured_hash() == expected
        os.environ["APP_PIN_HASH"] = hashlib.sha256(code.lower().encode()).hexdigest()
        assert ui_auth.pin_ok(code)
        assert not ui_auth.pin_ok("wrong")
        os.environ["APP_PIN_HASH"] = "pbkdf2_sha256$999999999999$bad$bad"
        assert not ui_auth.pin_ok(code)
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
