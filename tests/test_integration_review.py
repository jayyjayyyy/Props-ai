"""Integration review (post PR #59): today's merges compose.

- Every local module core.py imports (plain or from-import) is in app.py's
  engine-helper freshen list, so a deploy can't leave core running new code
  against a stale helper (names.py was the gap: from-import, missed by the
  older ^import-only check).
- Quiet banner status (pull health + game memory) is collapsed into one
  expander; warnings stay visible. Two long caption lines atop every
  section pushed Tonight's cards down the phone.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name):
    return open(os.path.join(ROOT, name)).read()


def test_every_core_helper_is_freshened():
    local = {f[:-3] for f in os.listdir(ROOT) if f.endswith(".py")}
    core_src = _src("core.py")
    used = (set(re.findall(r"^import (\w+)", core_src, re.M))
            | set(re.findall(r"^from (\w+) import", core_src, re.M))) & local
    app_src = _src("app.py")
    first = app_src[app_src.index("freshen.freshen(("):]
    listed = set(re.findall(r'"(\w+)"', first[:first.index("))")]))
    assert used <= listed, f"core helpers missing from freshen list: {used - listed}"


def test_quiet_banner_status_is_collapsed_warnings_visible():
    src = _src("ui_panels.py")
    banner = src[src.index("def health_banner"):]
    banner = banner[:banner.index("\ndef ", 10)]
    assert 'st.warning("⚠️ Some data didn\'t update' in banner
    assert 'st.expander("🩺 Pull & game-memory status")' in banner
    # No bare caption loop outside the expander anymore.
    assert 'st.caption("🩺 " + line)' not in banner
