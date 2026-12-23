"""Mobile player summaries retain enough room to read the best-prop context."""
from pathlib import Path


def test_mobile_player_summary_clamps_to_two_readable_lines():
    css = (Path(__file__).resolve().parents[1] / "app_style.py").read_text(encoding="utf-8")
    assert "-webkit-line-clamp: 2 !important" in css
    assert "white-space: normal !important; display: -webkit-box !important" in css
    assert "text-overflow: clip !important" in css
    assert ".chs {flex: 0 0 auto; align-content: center;}" in css
