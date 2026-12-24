"""Regression checks for the Aurora command-center visual refresh."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _source(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_aurora_surface_and_mobile_navigation_styles_are_present():
    css = _source("app_style.py")
    start = css.index("Aurora product refresh")
    end = css.index("</style>", start)
    shell = css[start:end]
    assert "--bb-bg: #080D17" in shell
    assert "--bb-mint: #45E5AC" in shell
    assert ".st-key-nav_views" in shell
    assert ".st-key-nav_pages" in shell
    assert ".bb-board-pulse" in shell
    assert "@media (max-width:639.98px)" in shell
    assert "@media (prefers-reduced-motion:reduce)" in shell


def test_slate_pulse_and_best_prop_guidance_are_presentation_only():
    app = _source("app.py")
    digest = app[app.index("def tonight_digest("):app.index("def tonight_slate_header(")]
    assert "bb-board-pulse" in digest
    assert "signals.digest_counts(cards)" in digest
    best = app[app.index("def best_tonight("):app.index("def toggle_leg(")]
    assert "Ranked across the full saved slate" in best
    assert "visible_best = best" in best
    assert "auto_parlay(pool" in best
