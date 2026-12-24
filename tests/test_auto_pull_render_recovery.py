"""A transient auto-pull failure must not blank the Tonight view.

The board loader below the auto-pull stage has its own saved-board
fallback. This regression guard keeps unexpected pull/orchestration
errors from escaping before that renderer gets a chance to run.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_tonight_auto_pull_has_a_render_isolation_boundary():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as fh:
        src = fh.read()

    start = src.index('if section == "🏟️ Tonight":')
    end = src.index("# The parlay builder", start)
    block = src[start:end]

    assert "try:" in block
    assert "auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts)" in block
    assert "except Exception as _auto_pull_error:" in block
    assert 'core.log_fail(f"{sport} auto-pull orchestration", _auto_pull_error)' in block
    assert 'st.session_state["auto_msg"]' in block
    assert "Showing any available saved boards" in block

    # The recovery branch must continue into the normal page dispatch,
    # not return early or skip tonight_tab().
    assert "return" not in block
    assert 'elif section == "🏟️ Tonight":' in src
    assert "tonight_tab(sport, markets, sharp, exchanges, stale_min," in src


if __name__ == "__main__":
    test_tonight_auto_pull_has_a_render_isolation_boundary()
    print("test_auto_pull_render_recovery: OK")
