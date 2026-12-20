import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ui_auth


def test_lock_off_only_on_explicit_off():
    saved = {k: os.environ.pop(k, None) for k in ("APP_LOCK", "APP_PIN", "APP_PIN_HASH")}
    try:
        assert ui_auth.lock_off() is False            # nothing set: stays locked (fails closed)
        os.environ["APP_PIN"] = ""
        assert ui_auth.lock_off() is False            # a missing passcode never opens it
        for v in ("off", "OFF", " false ", "0", "no"):
            os.environ["APP_LOCK"] = v
            assert ui_auth.lock_off() is True, v
        for v in ("on", "yes", "1", "of"):
            os.environ["APP_LOCK"] = v
            assert ui_auth.lock_off() is False, v
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_gate_skips_when_off():
    src = open(os.path.join(os.path.dirname(__file__), "..", "ui_auth.py")).read()
    body = src[src.index("def gate():"):]
    assert body.index("if lock_off():") < body.index('st.session_state.get("unlocked")')


if __name__ == "__main__":
    test_lock_off_only_on_explicit_off()
    test_gate_skips_when_off()
    print("test_lock_off ok")
