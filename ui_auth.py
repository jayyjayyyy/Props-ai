"""Passcode lock.

The passcode lives in APP_PIN (or a SHA-256 hex digest in APP_PIN_HASH), in the
environment or Streamlit secrets. It is not in source, not in the URL, and not
written back to the URL. Five failures lock this client out for 15 minutes.

Keep me signed in: after the passcode, this device gets a signed cookie that opens the app for
REMEMBER_DAYS, and each visit pushes that out again. The cookie holds only an expiry time and a
signature, never the passcode. It's signed with a random key kept in the props_settings table
(or APP_SESSION_SECRET, if set) mixed with the passcode, so changing the passcode, or Sign out on all
devices in Settings, ends every remembered sign-in.
"""
import hashlib
import hmac
import os
import secrets
import time

try:
    import streamlit as st
except ImportError:  # pure helpers stay importable/testable without Streamlit;
    st = None       # render functions are only called inside the app

import core

_FAILS = {}
LOCK_AFTER = 5
LOCK_SECS = 15 * 60
COOKIE = "bba_remember"
REMEMBER_DAYS = 90
_KEY_SETTING = "remember_secret"


def _configured_hash():
    digest = (os.environ.get("APP_PIN_HASH") or core.secret("APP_PIN_HASH") or "").strip().lower()
    if digest:
        # A corrupted hash must fail closed as "not configured", not
        # silently compare against a digest that can never match.
        return digest if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest) else ""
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
    # Prune stale clients too: _FAILS is process-global and only the
    # accessed key was ever cleaned, so it grew one entry per client
    # IP forever on a long-lived server.
    for k in [k for k, v in _FAILS.items()
              if k != key and (not v or now - v[-1] >= LOCK_SECS)]:
        del _FAILS[k]
    xs = [t for t in _FAILS.get(key, []) if now - t < LOCK_SECS]
    _FAILS[key] = xs
    if len(xs) < LOCK_AFTER:
        return 0
    return max(1, int(LOCK_SECS - (now - xs[0])))


def pin_ok(code):
    digest = _configured_hash()
    if not digest or not isinstance(code, str) or not code.strip():
        return False
    got = hashlib.sha256(code.strip().lower().encode()).hexdigest()
    return hmac.compare_digest(got, digest)


def _base_secret(create=True):
    env = (os.environ.get("APP_SESSION_SECRET") or core.secret("APP_SESSION_SECRET") or "").strip()
    if env:
        return env
    if not core.SB_ON:
        return ""
    try:
        base = core.setting(_KEY_SETTING) or ""
        if not base and create:
            # Insert-if-absent + read back: two devices signing in at
            # once must end up with the SAME secret, not overwrite
            # each other and sign the first one out.
            base = core.save_setting_if_absent(
                _KEY_SETTING, secrets.token_hex(32)) or ""
        return base
    except Exception as exc:
        core.log_fail("remember", exc)
        return ""


def _remember_key(create=True):
    digest, base = _configured_hash(), _base_secret(create)
    if not digest or not base:
        return None
    return hmac.new(base.encode(), digest.encode(), hashlib.sha256).digest()


def make_token(key, now=None):
    exp = int((now or time.time()) + REMEMBER_DAYS * 86400)
    return f"{exp}.{hmac.new(key, f'v1|{exp}'.encode(), hashlib.sha256).hexdigest()}"


def token_ok(token, key, now=None):
    if not key or not isinstance(token, str) or len(token) > 200 or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    # Bound the digit count before int(): a huge cookie expiry raised
    # ValueError (int-string limit) and crashed the lock screen, and a
    # non-ASCII signature crashed compare_digest.
    if not exp.isdigit() or len(exp) > 12 or len(sig) != 64 or not sig.isascii():
        return False
    now = now or time.time()
    if not (now < int(exp) <= now + REMEMBER_DAYS * 86400 + 60):
        return False
    good = hmac.new(key, f"v1|{exp}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig)


def _cookie():
    try:
        return (st.context.cookies or {}).get(COOKIE) or ""
    except Exception:
        return ""


def _write_cookie():
    """Set or clear the cookie on this device. Runs a one-line script in a hidden frame."""
    op = st.session_state.pop("_cookie_op", None)
    if not op:
        return
    import streamlit.components.v1 as components
    if op[0] == "set":
        js = f'document.cookie = "{COOKIE}={op[1]}; max-age={REMEMBER_DAYS * 86400}; path=/; secure; samesite=lax";'
    else:
        js = f'document.cookie = "{COOKIE}=; max-age=0; path=/; secure; samesite=lax";'
    components.html(f"<script>{js}</script>", height=0)


def sign_out(everywhere=False):
    st.session_state.unlocked = False
    st.session_state.signed_out = True   # this tab still carries the old cookie until it reloads
    st.session_state["_cookie_op"] = ("clear",)
    if everywhere and core.SB_ON:
        core.clear_setting(_KEY_SETTING)   # a new key is made at the next sign-in


def account_section():
    st.subheader("🔒 Sign in")
    st.caption(f"Keep me signed in remembers this device for {REMEMBER_DAYS} days, starting over each time you "
               "open the app. Changing the passcode also signs out every device.")
    a, b = st.columns(2)
    a.button("Sign out", width="stretch", on_click=sign_out)
    b.button("Sign out on all devices", width="stretch", on_click=sign_out, kwargs={"everywhere": True},
             disabled=not core.SB_ON or bool(os.environ.get("APP_SESSION_SECRET") or core.secret("APP_SESSION_SECRET")),
             help="Ends every remembered sign-in, including this one.")


def gate():
    """Stop the page until the passcode is entered. A ?pin= query is discarded, not honored."""
    try:
        if "pin" in st.query_params:
            del st.query_params["pin"]
    except Exception:
        pass
    if st.session_state.get("unlocked"):
        _write_cookie()
        return
    tok = "" if st.session_state.get("signed_out") else _cookie()
    if tok:
        key = _remember_key(create=False)
        if token_ok(tok, key):
            st.session_state.unlocked = True
            st.session_state["_cookie_op"] = ("set", make_token(key))   # push the expiry out again
            _write_cookie()
            return
    st.markdown(
        '<div class="lock-hero"><div class="mark">Better Bets <i>AI</i></div>'
        '<p>Locked. The passcode stays on this screen.</p></div>',
        unsafe_allow_html=True)
    _write_cookie()   # a sign-out clears the cookie here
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
    remember = st.checkbox("Keep me signed in on this device", value=True,
                           help=f"Opens without the passcode for {REMEMBER_DAYS} days after each visit. "
                                "Use Sign out in ⚙️ Settings to end it.")
    if st.button("Unlock", type="primary"):
        if pin_ok(code):
            st.session_state.unlocked = True
            st.session_state.signed_out = False
            _FAILS.pop(key, None)
            rk = _remember_key() if remember else None
            if rk:
                st.session_state["_cookie_op"] = ("set", make_token(rk))
            st.rerun()
        _FAILS.setdefault(key, []).append(time.time())
        if _wait(key):
            st.error("Too many tries. Locked for 15 minutes.")
        else:
            st.error("That passcode doesn't match.")
    st.stop()
