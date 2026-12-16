"""Information architecture: plain English, first screen, progressive disclosure."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import experience  # noqa: E402

APP = (pathlib.Path(__file__).resolve().parent.parent / "app.py").read_text()

# Every non-home section explains itself in one plain line.
for section in ("🎲 Sim", "🧾 Analyze a bet", "🧮 Check a prop", "🔍 Scan",
                "🎰 Parlay", "🏁 Recap", "📈 Record"):
    intro = experience.section_intro(section)
    assert intro and len(intro) < 220, section
# Home and Settings explain themselves; no redundant caption.
assert experience.section_intro("🏟️ Tonight") == ""
assert experience.section_intro("⚙️ Settings") == ""
assert experience.section_intro("nonsense") == ""

legend = experience.verdict_legend()
for word in ("PLAY", "HIGH %", "Pending", "passed every check",
             "waiting on news", "don't force"):
    assert word in legend, word

# Wiring: legend under the digest, purpose line under the nav.
assert "st.caption(experience.verdict_legend())" in APP
assert "_intro = experience.section_intro(section)" in APP

# Jargon renamed in place, with the meaning attached.
assert "prices moving fast" in APP and "} steam</span>" not in APP
assert "Confidence <b>{c}</b>/10" in APP
assert "expected profit per 1u staked" in APP
assert "% value</span>" in APP and "% EV</span>" not in APP
assert '"Value %"' in APP and '"Value / 1u"' in APP
assert "Closing-line value vs the price you got" in APP
assert "Beat the closing price (model picks)" in APP
assert "Are the %s honest? (calibration)" in APP
assert "Minimum value edge (%)" in APP

# First screen shorter: 10-seconds detail renders below the cards, and a
# fresh board folds refresh away (stale keeps it visible/primary).
assert "_ten_detail = tonight_10s(pool, pool_games)" in APP
assert APP.index("show(best, \"gate\"") < APP.index(
    "Tonight in 10 seconds — safest, biggest edge\", expanded=False):\n"
    "                st.markdown(H(_ten_detail)")
assert "Board is fresh — refresh options" in APP
assert "age > 60 and not far:\n            _refresh_btn()" in APP

# Sidebar: everyday filters visible, credit knobs + scan settings folded.
assert 'st.expander("⚙️ Advanced — odds sources & credits"' in APP
assert 'st.expander("🔍 Scan settings"' in APP
# Widget keys unchanged by the regrouping (saved prefs/views still apply).
for key in ('key="f_alts"', 'key="f_sharp"', 'key="f_exchanges"',
            'key="f_stale"', 'key="f_density"', 'key="show_flex"'):
    assert key in APP, key

# Empty states tell Justin the next step.
assert "Tap ➕ Parlay on any card in Tonight" in APP
assert "check 🏁 Recap for last night's scores" in APP

print("plain-english IA ok")
