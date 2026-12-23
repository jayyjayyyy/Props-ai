"""The player search stays visible without opening the market-filter expander."""
from pathlib import Path


def test_player_search_is_visible_above_the_player_list():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    header = next(i for i, line in enumerate(lines) if 'st.subheader("Every player")' in line)
    search = next(i for i, line in enumerate(lines) if 'search = st.text_input(' in line and i > header)
    assert search > header
    # Four spaces means the control is in game_view's main flow, not nested
    # inside the collapsed Filters expander (whose contents use eight spaces).
    assert lines[search].startswith("    search =")
    assert '"Find a player"' in "\\n".join(lines[search:search + 5])
    assert 'placeholder="Search players…"' in "\\n".join(lines[search:search + 5])
