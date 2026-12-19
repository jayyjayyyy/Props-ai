"""Phone layout fixes, Dec 18 2026 (source-level, like the other UI tests: no browser in CI)."""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def test_a_market_with_one_side_priced_uses_the_whole_row():
    app, css = _src("app.py"), _src("app_style.py")
    # No empty "—" box beside the only price: that cell spans both columns.
    assert "side_cell(a or b, solo=True) if bool(a) != bool(b) else side_cell(a) + side_cell(b)" in app
    assert 'cls += " solo"' in app
    assert ".sd.solo {grid-column: span 2;" in css
    # Both sides priced, or neither: the two-column row is unchanged.
    assert "def side_cell(r, solo=False):" in app


def test_parlay_legs_wrap_on_phones_instead_of_cutting_the_pick():
    css = _src("app_style.py")
    block = css[css.index("@media screen and (max-width: 640px)"):]
    block = block[:block.index("}\n  }") + 5]
    assert ".nl-w {white-space: normal;" in block and ".nl-w b {display: block;" in block
    # The pinned phone-density block must stay the last plain 640px media query.
    last = css[css.rindex("@media (max-width: 640px)"):]
    assert ".tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring" in last


def test_filter_chips_say_what_they_show():
    app = _src("app.py")
    assert 'VIEW_OPTS = ["All", "🔥 + ✅", "✅ only"]' in app          # stored values unchanged
    assert 'VIEW_LABEL = {"All": "All bets", "🔥 + ✅": "🔥 60%+ and ✅", "✅ only": "✅ Plays"}' in app
    assert "format_func=lambda v: VIEW_LABEL.get(v, v)" in app


def test_runner_up_parlays_fold_under_the_best_one():
    app = _src("app.py")
    sec = app[app.index("def best_parlay_section("):app.index("def parlay_tab(")]
    assert "more = st.expander(" in sec and "box = st if more is None else more" in sec
    assert "box.button(" in sec and "Two more 5-leg options below." not in sec
