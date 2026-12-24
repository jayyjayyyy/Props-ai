"""Tonight must paint saved games before slow automatic odds refreshes."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_tonight_renders_saved_slate_before_auto_pull():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as fh:
        src = fh.read()

    # There must be no eager auto-pull before the page/view dispatcher.
    dispatcher = src.index('if section == "🏟️ Tonight":')
    eager = src.find(
        "auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts)",
        src.index("if not show_sport_nav(section):"),
        dispatcher,
    )
    assert eager == -1

    # The saved board is rendered and added to the parlay pool before the
    # potentially slow refresh begins.
    branch = src[dispatcher:src.index('elif section == "📺 Live":', dispatcher)]
    render_at = branch.index("tonight_tab(")
    pool_at = branch.index('pools[(sport, "tonight")]')
    pull_at = branch.index(
        "auto_pull(sport, markets, sharp, exchanges, stale_min, min_prob, alts)"
    )
    assert render_at < pool_at < pull_at

    # Successful pulls trigger one rerun so newly saved prices are shown;
    # auto_at's existing throttle prevents a repeated pull loop.
    assert 'if _auto_text.startswith("Pulled ")' in branch
    assert "st.rerun()" in branch
    assert "auto_at" in branch
    assert "except Exception as _auto_pull_error:" in branch
    assert 'core.log_fail(f"{sport} auto-pull orchestration", _auto_pull_error)' in branch
    assert "Showing any available saved boards" in branch
    assert 'elif section == "📺 Live":' in src


if __name__ == "__main__":
    test_tonight_renders_saved_slate_before_auto_pull()
    print("test_auto_pull_render_recovery: OK")
