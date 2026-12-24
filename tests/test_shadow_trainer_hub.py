"""Regression guards for the dedicated Shadow Trainer research hub."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _app():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as fh:
        return fh.read()


def test_shadow_trainer_has_a_dedicated_tools_destination():
    app = _app()
    assert '"🧠 Shadow Trainer"' in app
    assert '"🧰 Tools": ["🔍 Scan", "💎 Diamond Finder", "🧠 Shadow Trainer"' in app
    assert 'elif section == "🧠 Shadow Trainer":' in app
    assert 'shadow_trainer_tab(sport)' in app


def test_shadow_hub_exposes_independent_market_gates_and_role_experiment():
    app = _app()
    panel = app[app.index("def shadow_trainer_tab"):app.index("def role_shift_shadow_panel")]
    for field in ("history_test_rows", "graded_shadow", "graded_shadow_games",
                  "market_reports", "promotion_ready_markets", "role_shift_shadow",
                  "test_games", "test_rows", "promotion_gate"):
        assert field in panel
    assert "live probabilities, rankings, gates, or recommendations" in panel
    assert "paired out-of-sample" in panel
    assert "one market cannot supply another market's sample" in panel


def test_shadow_hub_does_not_trigger_training_or_odds_pulls():
    app = _app()
    panel = app[app.index("def shadow_trainer_tab"):app.index("def role_shift_shadow_panel")]
    assert "maybe_run(" not in panel
    assert "boards_cached(" not in panel
    assert "pull_lines(" not in panel
