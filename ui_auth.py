"""Passcode lock.

The passcode lives in APP_PIN (or a SHA-256 hex digest in APP_PIN_HASH), in the
environment or Streamlit secrets. It is not in source, not in the URL, and not
written back to the URL. Five failures lock this client out for 15 minutes.

Keep me signed in: after the passcode, this device stores a signed token that opens the app for
REMEMBER_DAYS, and each visit pushes that out again. The token holds only an expiry time and a
signature, never the passcode. It's signed with a random key kept in the props_settings table
(or APP_SESSION_SECRET, if set) mixed with the passcode, so changing the passcode, or Sign out on all
devices in Settings, ends every remembered sign-in.

Storage goes through a bidirectional Streamlit v2 component (inline JS in
ui_auth.py; remember_component/ is the legacy v1 fallback). The old
approach set document.cookie from components.html, whose sandboxed srcdoc iframe has an opaque
origin: the cookie never landed on the app's origin, so st.context.cookies never saw it and the
passcode was asked every visit. The component iframe is same-origin, so it can persist the token
in localStorage (and as a cookie) and hand it back to Python on the next visit.
"""
import hashlib
import hmac
import os
import secrets
import sys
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


def lock_off():
    """True when the owner turned the passcode lock off on purpose: APP_LOCK = "off"
    in the Streamlit secrets or environment. Only an explicit "off" counts, so a
    missing or mistyped APP_PIN still fails closed instead of opening the app."""
    v = os.environ.get("APP_LOCK") or core.secret("APP_LOCK") or ""
    return str(v).strip().lower() in ("off", "false", "0", "no")


# PBKDF2 is intentionally expensive enough to slow offline guessing while
# remaining practical for a single interactive unlock. The helper script
# generates this format for APP_PIN_HASH; legacy SHA-256 remains readable.
_PIN_HASH_SCHEME = "pbkdf2_sha256"
_PIN_HASH_ITERATIONS = 600_000


def _configured_pin_hash():
    raw = (os.environ.get("APP_PIN_HASH") or core.secret("APP_PIN_HASH") or "").strip()
    if raw:
        parts = raw.split("$")
        if len(parts) == 4 and parts[0] == _PIN_HASH_SCHEME:
            _, rounds, salt, digest = parts
            try:
                rounds_n = int(rounds)
            except (TypeError, ValueError):
                return None
            if (10_000 <= rounds_n <= 2_000_000
                    and len(salt) == 32
                    and all(c in "0123456789abcdefABCDEF" for c in salt)
                    and len(digest) == 64
                    and all(c in "0123456789abcdefABCDEF" for c in digest)):
                return (_PIN_HASH_SCHEME, rounds_n, salt.lower(), digest.lower())
            return None
        if len(raw) == 64 and all(c in "0123456789abcdefABCDEF" for c in raw):
            return ("sha256", 0, "", raw.lower())
        return None
    pin = os.environ.get("APP_PIN") or core.secret("APP_PIN") or ""
    if not pin:
        return None
    return ("sha256", 0, "", hashlib.sha256(pin.strip().lower().encode()).hexdigest())


def _configured_hash():
    """Stable verifier material used to derive remember-me signing keys."""
    configured = _configured_pin_hash()
    return configured[3] if configured else ""


def make_pin_hash(code, iterations=_PIN_HASH_ITERATIONS, salt=None):
    """Return a salted PBKDF2-SHA256 APP_PIN_HASH value."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Passcode must not be empty.")
    iterations = int(iterations)
    if not 10_000 <= iterations <= 2_000_000:
        raise ValueError("PBKDF2 iterations must be between 10000 and 2000000.")
    salt_hex = salt or secrets.token_hex(16)
    if len(salt_hex) != 32 or any(c not in "0123456789abcdefABCDEF" for c in salt_hex):
        raise ValueError("Salt must be 16 bytes encoded as 32 hex characters.")
    digest = hashlib.pbkdf2_hmac(
        "sha256", code.strip().lower().encode(), bytes.fromhex(salt_hex), iterations
    ).hex()
    return f"{_PIN_HASH_SCHEME}\${iterations}\${salt_hex.lower()}\${digest}"


def _verify_pin_hash(code, configured):
    if not configured or not isinstance(code, str) or not code.strip():
        return False
    scheme, rounds, salt, expected = configured
    if scheme == _PIN_HASH_SCHEME:
        got = hashlib.pbkdf2_hmac(
            "sha256", code.strip().lower().encode(), bytes.fromhex(salt), rounds
        ).hex()
    else:
        got = hashlib.sha256(code.strip().lower().encode()).hexdigest()
    return hmac.compare_digest(got, expected)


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
    return _verify_pin_hash(code, _configured_pin_hash())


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
        core.log_fail("remember", exc, optional=True)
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


_component = None

# Inline JS for the v2 component: runs in the app page itself (no iframe,
# no separate frontend files for Streamlit Cloud to serve), so
# localStorage/cookies here are the app origin's and survive visits.
_REMEMBER_JS = """
export default function(component) {
  const { data, setStateValue } = component;
  const args = data || {};
  const name = args.cookie || "bba_remember";
  let stored = "";
  try { stored = window.localStorage.getItem(name) || ""; } catch (e) {}
  if (!stored) {
    const parts = document.cookie ? document.cookie.split(";") : [];
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i].trim();
      if (part.indexOf(name + "=") === 0) stored = part.slice(name.length + 1);
    }
  }
  if (args.op === "set" && args.token) {
    stored = args.token;
    try { window.localStorage.setItem(name, stored); } catch (e) {}
    try {
      document.cookie = name + "=" + stored + "; max-age=" +
        (args.max_age || 7776000) + "; path=/; secure; samesite=lax";
    } catch (e) {}
  } else if (args.op === "clear") {
    stored = "";
    try { window.localStorage.removeItem(name); } catch (e) {}
    try {
      document.cookie = name + "=; max-age=0; path=/; secure; samesite=lax";
    } catch (e) {}
  }
  const value = { token: stored, op_done: args.op_id || 0 };
  const fingerprint = JSON.stringify(value);
  if (window.__bbaRememberLast !== fingerprint) {
    window.__bbaRememberLast = fingerprint;
    setStateValue("state", value);
  }
}
"""


def _remember_mount():
    """The v2 mount callable, registered once per process.

    Cached outside this module (sys.modules) because app.py reloads
    ui_auth after deploys -- and, via the freshen/LOADED_AT interplay,
    effectively every rerun. Re-registering a component each rerun is
    exactly what the v2 docs warn against, and the old v1
    declare_component path raised on Streamlit Cloud (the
    "remember component" banner), so the token never stored.
    """
    cache = sys.modules.setdefault("_bba_remember_mount", {})
    if "mount" not in cache:
        cache["mount"] = st.components.v2.component(
            "bba_remember_v3", js=_REMEMBER_JS)
    return cache["mount"]


def _remember_component():
    """Legacy v1 fallback for Streamlit without components.v2."""
    global _component
    if _component is None:
        import streamlit.components.v1 as components
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "remember_component")
        _component = components.declare_component("bba_remember_v2", path=path)
    return _component


def _render_remember(args):
    """Mount the storage component; return its {token, op_done} dict
    or None while it has not answered yet this session."""
    if getattr(getattr(st, "components", None), "v2", None) is not None:
        result = _remember_mount()(
            data=args, key="bba_remember_device",
            default={"state": None}, on_state_change=lambda: None)
        return getattr(result, "state", None)
    return _remember_component()(key="bba_remember_device", default=None, **args)


def _queue_op(op, token=""):
    """Queue a store/clear for the device; kept until the component acks it,
    so a rerun mid-write re-sends the same op instead of losing it."""
    n = int(st.session_state.get("_remember_op_n") or 0) + 1
    st.session_state["_remember_op_n"] = n
    st.session_state["_remember_op"] = {"id": n, "op": op, "token": token}


def _device_token():
    """Render the storage component once and return (token, acked).

    token is None while the component has not answered yet this session,
    else the stored token ("" when the device holds none). A queued op is
    sent with the render and dropped once the component acks its id.
    Component trouble is NOT a data failure: it must never trip the
    "Data stale or failed" banner (optional=True keeps it out), and a
    later answer clears any entry an older build left there.
    """
    pending = st.session_state.get("_remember_op") or {}
    try:
        value = _render_remember({
            "op": pending.get("op") or "read",
            "token": pending.get("token") or "",
            "op_id": pending.get("id") or 0,
            "cookie": COOKIE,
            "max_age": REMEMBER_DAYS * 86400,
        })
    except Exception as exc:  # component unavailable: fall back to passcode
        core.log_fail("remember_component", exc, optional=True)
        if pending:
            st.session_state["_remember_failed"] = True
        return "", True
    if not isinstance(value, dict):
        return None, False
    clear = getattr(core, "clear_where", None)
    if clear:
        clear("remember_component", "remember")
    if pending and value.get("op_done") == pending.get("id"):
        st.session_state.pop("_remember_op", None)
    tok = value.get("token")
    return (tok if isinstance(tok, str) else ""), True


def token_decision(token, key, now=None):
    """What to do with a stored token: "unlock", "clear", or "keep".

    "keep" when the signing key could not be read (transient settings
    failure): the token may still be good, so never wipe it on a guess.
    """
    if not token:
        return "keep"
    if not key:
        return "keep"
    return "unlock" if token_ok(token, key, now) else "clear"


def sign_out(everywhere=False):
    st.session_state.unlocked = False
    st.session_state.signed_out = True   # ignore any token until the clear lands
    st.session_state["_remember_checked"] = True
    _queue_op("clear")
    if everywhere and core.SB_ON:
        core.clear_setting(_KEY_SETTING)   # a new key is made at the next sign-in


def account_section():
    st.subheader("🔒 Sign in")
    if lock_off():
        st.warning("The passcode lock is off (APP_LOCK = \"off\"). Anyone who has this app's link can open "
                   "it, see your bets and spend your odds credits, unless the app itself is private in "
                   "Streamlit's sharing settings. Remove APP_LOCK from the secrets to turn the lock back on.")
        return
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
    if lock_off():
        st.session_state.unlocked = True
        return
    if st.session_state.get("unlocked"):
        if st.session_state.get("_remember_op"):
            _device_token()   # deliver/ack the queued store or clear
        if st.session_state.pop("_remember_failed", False):
            st.caption("⚠️ Couldn't remember this device, so you'll enter the passcode again next visit.")
        return
    if not st.session_state.get("signed_out"):
        # Legacy cookie first (instant when present), then device storage.
        tok = _cookie()
        if not tok and not st.session_state.get("_remember_checked"):
            tok, answered = _device_token()
            if answered:
                st.session_state["_remember_checked"] = True
            tok = tok or ""
        if tok:
            key = _remember_key(create=False)
            decision = token_decision(tok, key)
            if decision == "unlock":
                st.session_state.unlocked = True
                st.session_state["_remember_checked"] = True
                _queue_op("set", make_token(key))   # push the expiry out again
                _device_token()
                return
            if decision == "clear":
                _queue_op("clear")   # expired/revoked: wipe it off the device
    st.markdown(
        '<div class="lock-hero"><div class="mark">Better Bets <i>AI</i></div>'
        '<p>Locked. The passcode stays on this screen.</p></div>',
        unsafe_allow_html=True)
    if st.session_state.get("_remember_op"):
        _device_token()   # a sign-out / revoked token clears here
    if not _configured_hash():
        st.error("Set APP_PIN in the Streamlit secrets (or the server environment) to open this page, "
                 "or set APP_LOCK = \"off\" to run without a passcode. The passcode is not stored in the app.")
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
            st.session_state["_remember_checked"] = True
            _FAILS.pop(key, None)
            if remember:
                rk = _remember_key()
                if rk:
                    _queue_op("set", make_token(rk))
                else:
                    st.session_state["_remember_failed"] = True
            st.rerun()
        _FAILS.setdefault(key, []).append(time.time())
        if _wait(key):
            st.error("Too many tries. Locked for 15 minutes.")
        else:
            st.error("That passcode doesn't match.")
    st.stop()
