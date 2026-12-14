"""Passcode lock.

The passcode lives in APP_PIN (or a SHA-256 hex digest in APP_PIN_HASH), in the
environment or Streamlit secrets. It is not in source, not in the URL, and not
written back to the URL. Five failures lock this client out for 15 minutes.
"""
import hashlib
import hmac
import os
import time

import streamlit as st

import core

_FAILS = {}
LOCK_AFTER = 5
LOCK_SECS = 15 * 60


def _configured_hash():
    digest = (os.environ.get("APP_PIN_HASH") or core.secret("APP_PIN_HASH") or "").strip().lower()
    if digest:
        return digest
    pin = os.environ.get("APP_PIN") or core.secret("APP_PIN") or ""
    if not pin:
        return ""
    return hashlib.sha256(pin.strip().lower().encode()).hexdigest()


def _client():
    try:
        ip = getattr(st.context, "ip_address", None) or ""
    except Exception:
        ip = ""
    return ip or "session"


def _wait(key):
    now = time.time()
    xs = [t for t in _FAILS.get(key, []) if now - t < LOCK_SECS]
    _FAILS[key] = xs
    if len(xs) < LOCK_AFTER:
        return 0
    return max(1, int(LOCK_SECS - (now - xs[0])))


def pin_ok(code):
    digest = _configured_hash()
    if not digest or not (code or "").strip():
        return False
    got = hashlib.sha256(code.strip().lower().encode()).hexdigest()
    return hmac.compare_digest(got, digest)


def gate():
    """Stop the page until the passcode is entered. A ?pin= query is discarded, not honored."""
    try:
        if "pin" in st.query_params:
            del st.query_params["pin"]
    except Exception:
        pass
    if st.session_state.get("unlocked"):
        return
    st.markdown(
        '<div class="lock-hero"><div class="mark">Better Bets <i>AI</i></div>'
        '<p>Locked. The passcode stays on this screen.</p></div>',
        unsafe_allow_html=True)
    if not _configured_hash():
        st.error("Set APP_PIN in the Streamlit secrets (or the server environment) to open this page. "
                 "The passcode is not stored in the app.")
        st.stop()
    key = _client()
    wait = _wait(key)
    st.caption("Enter the passcode. It stays on this page and is not added to the link.")
    if wait:
        st.error(f"Too many tries. Locked for {max(wait // 60, 1)} more minute(s).")
        st.stop()
    code = st.text_input("Passcode", type="password")
    if st.button("Unlock", type="primary"):
        if pin_ok(code):
            st.session_state.unlocked = True
            _FAILS.pop(key, None)
            st.rerun()
        _FAILS.setdefault(key, []).append(time.time())
        if _wait(key):
            st.error("Too many tries. Locked for 15 minutes.")
        else:
            st.error("That passcode doesn't match.")
    st.stop()
